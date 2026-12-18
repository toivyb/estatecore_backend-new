"""Encryption for stored secrets (Stripe keys, mail/WhatsApp passwords, integration logins, gate settings).

The key is its own thing, not derived from the login-signing SECRET_KEY, so changing SECRET_KEY no longer locks the
saved secrets away:
  * INTEGRATION_ENC_KEY in .env (a Fernet key), or else
  * instance/secrets.key, made once automatically (and included in backups).
Older keys still open old secrets: INTEGRATION_ENC_KEY_OLD (comma separated) and, for secrets saved before this
change, the old SECRET_KEY-derived key (also from SECRET_KEY_OLD if SECRET_KEY was changed). At start-up everything
is re-encrypted with the current key (rotate_all), after which the old keys can be dropped.

If a secret can't be opened with any key, that is recorded (Server settings shows it) instead of failing silently.
"""
import base64
import hashlib
import json
import os
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from flask import current_app, has_app_context

_key_cache = {}


def key_path():
    if os.environ.get("SECRETS_KEY_FILE"):
        return os.environ["SECRETS_KEY_FILE"]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "instance", "secrets.key")


def _file_key():
    path = key_path()
    if path in _key_cache:
        return _key_cache[path]
    if not os.path.isfile(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(Fernet.generate_key())
        except FileExistsError:                   # another process made it a moment ago
            pass
    with open(path, "rb") as f:
        key = f.read().strip()
    Fernet(key)                                   # a damaged key file fails loudly here
    _key_cache[path] = key
    return key


def _legacy(secret):
    return base64.urlsafe_b64encode(hashlib.sha256(("integrations|" + secret).encode()).digest())


def _keys():
    primary = os.environ.get("INTEGRATION_ENC_KEY") or _file_key()
    keys = [primary]
    for k in (os.environ.get("INTEGRATION_ENC_KEY_OLD") or "").split(","):
        if k.strip():
            keys.append(k.strip())
    if has_app_context():
        keys.append(_legacy(current_app.config["SECRET_KEY"]))
    if os.environ.get("SECRET_KEY_OLD"):
        keys.append(_legacy(os.environ["SECRET_KEY_OLD"]))
    out = []
    for k in keys:
        kb = k if isinstance(k, bytes) else k.encode()
        if kb not in out:
            out.append(kb)
    return [Fernet(k) for k in out]


def _fernet():
    return MultiFernet(_keys())


def encrypt_config(cfg):
    return _fernet().encrypt(json.dumps(cfg).encode()).decode()


def secret_fingerprint(value, purpose="door-code"):
    """HMAC of a short secret (a 4-digit door code) for equality/collision checks without storing it.

    Keyed with the current encryption key, so a leaked database alone cannot be brute-forced over the
    10,000 possible codes. If the key rotates, rotate_all() recomputes door-code fingerprints.
    """
    import hmac
    primary = os.environ.get("INTEGRATION_ENC_KEY") or _file_key()
    if isinstance(primary, str):
        primary = primary.encode()
    key = hashlib.sha256(b"fingerprint|" + primary).digest()
    return hmac.new(key, f"{purpose}|{value}".encode(), hashlib.sha256).hexdigest()


def _alarm(what):
    """Remember that saved secrets couldn't be opened, for Server settings and the log."""
    try:
        current_app.logger.error("Saved secrets (%s) couldn't be unlocked: the encryption key changed or is missing", what)
        from extensions import db
        from models import JobStatus
        row = db.session.get(JobStatus, "secrets") or JobStatus(name="secrets")
        row.ran_at, row.ok = datetime.utcnow(), False
        row.detail = (f"Saved secrets ({what}) couldn't be unlocked. Restore instance/secrets.key (or INTEGRATION_ENC_KEY) "
                      "from a backup, or enter those settings again.")[:500]
        db.session.add(row)
        db.session.commit()
    except Exception:
        pass


def decrypt_config(blob, what="settings"):
    if not blob:
        return {}
    try:
        return json.loads(_fernet().decrypt(blob.encode()).decode())
    except InvalidToken:
        _alarm(what)
        raise


def rotate_all():
    """Re-encrypt every stored secret with the current key. Returns how many were rewritten. Safe to run every start."""
    from extensions import db
    from models import IntegrationConnection, OrgSettings, PlatformConfig
    f = _fernet()
    current = _keys()[0]
    n = 0
    targets = [(PlatformConfig, "data_encrypted"), (OrgSettings, "data_encrypted"), (IntegrationConnection, "config_encrypted")]
    try:
        from models import Gate
        targets.append((Gate, "config_encrypted"))
    except ImportError:
        pass
    try:  # door codes: re-encrypt and recompute the collision fingerprint under the current key
        from models import TenantDoorCode
        for row in TenantDoorCode.query.all():
            try:
                code = decrypt_config(row.code_encrypted, "door code").get("code")
            except Exception:
                continue
            if code:
                row.code_encrypted = encrypt_config({"code": code})
                row.code_fingerprint = secret_fingerprint(code)
    except Exception:
        db.session.rollback()
    for model, col in targets:
        for row in model.query.all():
            blob = getattr(row, col)
            if not blob:
                continue
            try:
                current.decrypt(blob.encode())
                continue                              # already under the current key
            except InvalidToken:
                pass
            try:
                setattr(row, col, f.rotate(blob.encode()).decode())
                n += 1
            except InvalidToken:
                _alarm(f"{model.__tablename__} #{getattr(row, 'id', '?')}")
    db.session.commit()
    return n
