"""Server-wide settings that the platform admin edits in the app instead of in the server's .env file.

get(KEY) returns the value saved in the app, else the .env value, else the default. Secrets (Stripe keys,
webhook secrets, the gate key) are stored encrypted and never sent back to the app: the app only sees
whether they are set and their last 4 characters.

Some things must stay in .env because the server needs them before it can open the database or decrypt
anything: SECRET_KEY, JWT_SECRET_KEY, DATABASE_URL, INTEGRATION_ENC_KEY, FLASK_ENV/FLASK_DEBUG.
"""
import os
import re
import time
from datetime import datetime

from flask import has_app_context

# key: (section, label, kind, extra) — kind: secret | text | int | number | url | emails | country | tz | yesno | folder
FIELDS = {
    # Payments (Stripe)
    "STRIPE_SECRET_KEY": ("payments", "Stripe secret key", "secret",
                          {"pattern": r"(sk|rk)_(live|test)_[A-Za-z0-9]{10,}", "hint": "starts with sk_live_ or sk_test_"}),
    "STRIPE_WEBHOOK_SECRET": ("payments", "Webhook signing secret (platform)", "secret",
                              {"pattern": r"whsec_[A-Za-z0-9]{10,}", "hint": "starts with whsec_"}),
    "STRIPE_CONNECT_WEBHOOK_SECRET": ("payments", "Webhook signing secret (Connect)", "secret",
                                      {"pattern": r"whsec_[A-Za-z0-9]{10,}", "hint": "starts with whsec_"}),
    "STRIPE_CONNECT_COUNTRY": ("payments", "Country for new landlord Stripe accounts", "country", {"default": "US"}),
    "PLATFORM_FEE_PERCENT": ("payments", "Your cut of each online rent payment (%) — default for every client", "number",
                             {"min": 0, "max": 20, "default": 0, "hint": "a client can have its own % or a free period on its client page"}),
    # Web address
    "BASE_URL": ("site", "Public web address of the app", "url",
                 {"hint": "e.g. https://app.estatecorehq.com — used in payment and password-reset links"}),
    # Rent rules
    "RENT_DUE_DAY": ("rent", "Rent due day of the month", "int", {"min": 1, "max": 28, "default": 1}),
    "LATE_FEE_GRACE_DAYS": ("rent", "Days after the due date before a late fee", "int", {"min": 0, "max": 30, "default": 0}),
    "LATE_FEE_PERCENT": ("rent", "Late fee (% of the bill)", "number", {"min": 0, "max": 50, "default": 5}),
    "LATE_FEE_MIN": ("rent", "Minimum late fee ($)", "number", {"min": 0, "max": 1000, "default": 25}),
    "GATE_GRACE_DAYS": ("rent", "Days overdue before an overdue tenant counts at gates", "int",
                        {"min": 0, "max": 90, "default": 5, "hint": "alerts you; refuses entry only at garage/amenity gates where you switched that on"}),
    # Gates & cameras
    "LPR_MIN_CONFIDENCE": ("devices", "Lowest plate-read confidence that may open a gate (%)", "number",
                           {"min": 50, "max": 100, "default": 70, "hint": "reads without a confidence never open anything"}),
    "CAMERA_TZ": ("devices", "Time zone for camera after-hours alerts", "tz", {"default": "America/New_York"}),
    "CAMERA_AFTER_HOURS_START": ("devices", "After-hours start (hour, 0-23)", "int", {"min": 0, "max": 23, "default": 22}),
    "CAMERA_AFTER_HOURS_END": ("devices", "After-hours end (hour, 0-23)", "int", {"min": 0, "max": 23, "default": 6}),
    # Logins
    "GOOGLE_CLIENT_ID": ("logins", "Google sign-in: OAuth client ID", "text",
                         {"pattern": r"[0-9]{6,}-[a-z0-9]+\.apps\.googleusercontent\.com",
                          "hint": "…apps.googleusercontent.com (empty = no Google button)"}),
    "PLATFORM_ADMIN_EMAILS": ("logins", "Platform admin logins (comma separated emails)", "emails",
                              {"hint": "these logins see every client"}),
    "ACCESS_TOKEN_MINUTES": ("logins", "Minutes before the app re-checks a login", "int", {"min": 5, "max": 240, "default": 30}),
    "REFRESH_TOKEN_DAYS": ("logins", "Days a login stays signed in", "int", {"min": 1, "max": 90, "default": 30}),
    "MAX_UPLOAD_MB": ("logins", "Largest upload allowed (MB)", "int", {"min": 1, "max": 50, "default": 10}),
    # Building bills inbox
    "BILLS_IMAP_HOST": ("bills", "Bills mailbox: IMAP server", "text",
                        {"pattern": r"[A-Za-z0-9][A-Za-z0-9.\-]{2,252}", "hint": "e.g. imap.gmail.com or outlook.office365.com"}),
    "BILLS_IMAP_PORT": ("bills", "Bills mailbox: IMAP port", "int", {"min": 1, "max": 65535, "default": 993}),
    "BILLS_IMAP_USER": ("bills", "Bills mailbox: login", "text",
                        {"pattern": r"[^\s]{3,200}", "hint": "the mailbox's login, usually its email address"}),
    "BILLS_IMAP_PASSWORD": ("bills", "Bills mailbox: password", "secret",
                            {"hint": "for Gmail or Microsoft 365 use an app password"}),
    "BILLS_IMAP_FOLDER": ("bills", "Bills mailbox: folder to read", "text",
                          {"pattern": r"[A-Za-z0-9 _./\-\[\]]{1,100}", "default": "INBOX"}),
    "BILLS_ADDRESS": ("bills", "Address bills are sent to", "text",
                      {"pattern": r"[^@\s+]+@[^@\s]+\.[^@\s]+",
                       "hint": "each building gets name+code@domain (the mailbox must accept + addresses; Gmail and Microsoft 365 do). Empty = the login"}),
    "BILLS_SPIKE_PERCENT": ("bills", "Flag a bill this much above normal (%)", "number",
                            {"min": 10, "max": 500, "default": 50, "hint": "compared with the last 3 bills, and the same month last year"}),
    "BILLS_REMIND_DAYS": ("bills", "Remind about unpaid bills this many days before they're due", "int",
                          {"min": 0, "max": 30, "default": 5}),
    # Client plans & self sign-up (billed on YOUR Stripe account)
    "SIGNUP_OPEN": ("plans", "Let new clients sign up on their own", "yesno",
                    {"default": "no", "hint": "shows 'Start a free trial' on the login page"}),
    "PLAN1_PRICE": ("plans", "Essentials plan ($ a month): rent, tenants, leases, maintenance, bills, reports", "number",
                    {"min": 0, "max": 10000, "default": 99}),
    "PLAN2_PRICE": ("plans", "Access plan ($ a month): Essentials + gates, plates and door access", "number",
                    {"min": 0, "max": 10000, "default": 149}),
    "PLAN3_PRICE": ("plans", "Complete plan ($ a month): Access + cameras and AI insights", "number",
                    {"min": 0, "max": 10000, "default": 199}),
    "PLAN_TRIAL_DAYS": ("plans", "Free trial (days)", "int", {"min": 0, "max": 90, "default": 30}),
    "PLAN_SETUP_FEE": ("plans", "One-time setup fee, due when the trial ends ($)", "number", {"min": 0, "max": 100000, "default": 995}),
    "PLAN_SETUP_FEE_YEARLY": ("plans", "Setup fee on a yearly plan ($)", "number", {"min": 0, "max": 100000, "default": 495}),
    "PLAN_GRACE_DAYS": ("plans", "Days a missed payment is allowed before the client's staff logins are paused", "int",
                        {"min": 0, "max": 90, "default": 30}),
    # Backups
    "BACKUP_PASSWORD": ("backup", "Backup password", "secret",
                        {"hint": "encrypts backups and lets them include the server file and keys. Write it down: a backup can't be opened without it"}),
    "BACKUP_OFFSITE_DIR": ("backup", "Off-site copy folder", "folder",
                           {"hint": "a folder that leaves this computer, e.g. your OneDrive/Google Drive folder or a NAS share (\\\\nas\\backups)"}),
    "BACKUP_KEEP_DAYS": ("backup", "Backups to keep on this computer", "int", {"min": 3, "max": 90, "default": 14}),
    # Monitoring
    "SENTRY_DSN": ("monitoring", "Sentry error-monitoring DSN", "secret",
                   {"pattern": r"https://[A-Za-z0-9]+@[A-Za-z0-9.\-]+(/[0-9]+)", "hint": "https://…@….ingest.sentry.io/123"}),
}
SECTIONS = [("payments", "Payments (Stripe)"), ("site", "Web address"), ("rent", "Rent rules"),
            ("devices", "Gates & cameras"), ("logins", "Sign-in, logins & uploads"), ("bills", "Building bills inbox"),
            ("plans", "Client plans & sign-up"), ("backup", "Backups"), ("monitoring", "Monitoring")]
SERVER_ONLY = ["SECRET_KEY", "JWT_SECRET_KEY", "DATABASE_URL", "INTEGRATION_ENC_KEY", "FLASK_ENV", "FLASK_DEBUG"]

_cache = {"at": 0.0, "data": None}
_applied = {"sentry": None, "stripe": None}
_TTL = 15.0


def _load():
    """Saved values (decrypted), cached for a few seconds. {} when unavailable (no app/table yet, bad key)."""
    if not has_app_context():
        return {}
    from flask import current_app
    owner = id(current_app._get_current_object())          # one cache per app (tests create many)
    now = time.monotonic()
    if _cache["data"] is not None and _cache.get("owner") == owner and now - _cache["at"] < _TTL:
        return _cache["data"]
    data = {}
    try:
        from models import PlatformConfig
        from integrations.crypto import decrypt_config
        row = PlatformConfig.query.get(1)
        if row and row.data_encrypted:
            data = decrypt_config(row.data_encrypted)
    except Exception:          # table missing before the migration, or the encryption key changed
        from extensions import db
        try:
            db.session.rollback()
        except Exception:
            pass
        data = {}
    _cache.update(at=now, data=data, owner=owner)
    return data


def clear_cache():
    _cache.update(at=0.0, data=None)


def source(key):
    if _load().get(key) not in (None, ""):
        return "app"
    if os.environ.get(key, "") != "":
        return "server"
    return "default"


def get(key, default=None):
    v = _load().get(key)
    if v not in (None, ""):
        return v
    v = os.environ.get(key)
    if v not in (None, ""):
        return v
    if default is not None:
        return default
    return (FIELDS.get(key, (None, None, None, {}))[3]).get("default")


def get_int(key, default=None):
    try:
        return int(float(get(key, default)))
    except (TypeError, ValueError):
        return int((FIELDS[key][3]).get("default") if default is None else default)


def get_float(key, default=None):
    try:
        return float(get(key, default))
    except (TypeError, ValueError):
        return float((FIELDS[key][3]).get("default") if default is None else default)


def get_yes(key):
    return str(get(key) or "").strip().lower() in ("yes", "y", "true", "1", "on")


def base_url():
    return str(get("APP_URL") or get("BASE_URL") or "http://localhost:3000").rstrip("/")


def apply_stripe():
    """Point the Stripe library at the key saved in the app (cheap; called before each request and job).
    With nothing saved in the app the key from .env (set when the server started) is left as it is."""
    import stripe
    saved = _load().get("STRIPE_SECRET_KEY") or ""
    if saved:
        stripe.api_key = saved
        _applied["stripe"] = saved
    elif _applied.get("stripe"):                     # removed in the app: back to the server file's key
        stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")
        _applied["stripe"] = None


def apply_runtime(app):
    """Make saved settings take effect in this process without a restart (called before each request)."""
    from datetime import timedelta
    apply_stripe()
    saved = _load()
    done = app.extensions.setdefault("platform_config_applied", {})
    # Only what was saved in the app overrides the start-up configuration (which already read .env).
    for key, conf, unit in (("ACCESS_TOKEN_MINUTES", "JWT_ACCESS_TOKEN_EXPIRES", "minutes"),
                            ("REFRESH_TOKEN_DAYS", "JWT_REFRESH_TOKEN_EXPIRES", "days")):
        if saved.get(key):
            app.config[conf] = timedelta(**{unit: get_int(key)})
            done[key] = True
        elif done.get(key):                          # removed in the app: back to the server file / default
            app.config[conf] = timedelta(**{unit: int(os.environ.get(key) or FIELDS[key][3]["default"])})
            done[key] = False
    dsn = get("SENTRY_DSN") or ""
    if dsn and dsn != _applied["sentry"] and not app.config.get("TESTING"):
        _applied["sentry"] = dsn
        try:
            import sentry_sdk
            from sentry_sdk.integrations.flask import FlaskIntegration
            sentry_sdk.init(dsn=dsn, integrations=[FlaskIntegration()], traces_sample_rate=0.2,
                            environment=os.environ.get("FLASK_ENV", "production"))
        except Exception:
            app.logger.warning("Sentry could not start with the saved DSN")


def _mask(v):
    v = str(v or "")
    return ("•" * 6 + v[-4:]) if len(v) > 8 else ("•" * len(v))


def view():
    """What the app may see: plain values for ordinary settings, only 'set' + last 4 for secrets."""
    out = []
    for sec, title in SECTIONS:
        items = []
        for key, (s, label, kind, extra) in FIELDS.items():
            if s != sec:
                continue
            v = get(key)
            item = {"key": key, "label": label, "kind": kind, "source": source(key),
                    "hint": extra.get("hint"), "restart": bool(extra.get("restart")),
                    "min": extra.get("min"), "max": extra.get("max"), "default": extra.get("default")}
            if kind == "secret":
                item.update(set=bool(v), masked=_mask(v) if v else None)
            else:
                item.update(value=v if v is not None else "")
            items.append(item)
        out.append({"id": sec, "title": title, "fields": items})
    problem = None
    try:
        from extensions import db
        from models import JobStatus
        row = db.session.get(JobStatus, "secrets")
        problem = row.detail if row and row.ok is False else None
    except Exception:
        pass
    return {"sections": out, "server_only": SERVER_ONLY, "public_url": base_url(), "secrets_problem": problem,
            "webhooks": {"platform": f"{base_url()}/api/payments/webhook",
                         "connect": f"{base_url()}/api/payments/connect/webhook"}}


def _check(key, raw):
    """Return (clean value, error). An empty value means 'use the server file / default again'."""
    _, label, kind, extra = FIELDS[key]
    v = str(raw).strip()
    if v == "":
        return "", None
    if kind == "secret":
        if extra.get("pattern") and not re.fullmatch(extra["pattern"], v):
            return None, f"{label}: that doesn't look right ({extra.get('hint')})"
        return v, None
    if extra.get("pattern") and kind == "text" and not re.fullmatch(extra["pattern"], v):
        return None, f"{label}: that doesn't look right ({extra.get('hint')})"
    if kind in ("int", "number"):
        try:
            n = float(v)
        except ValueError:
            return None, f"{label} must be a number"
        if kind == "int" and n != int(n):
            return None, f"{label} must be a whole number"
        if (extra.get("min") is not None and n < extra["min"]) or (extra.get("max") is not None and n > extra["max"]):
            return None, f"{label} must be between {extra.get('min')} and {extra.get('max')}"
        return str(int(n)) if kind == "int" else str(n), None
    if kind == "url":
        v = v.rstrip("/")
        if not re.fullmatch(r"https://[A-Za-z0-9.\-]+(:[0-9]{2,5})?", v) and not re.fullmatch(r"http://(localhost|127\.0\.0\.1)(:[0-9]{2,5})?", v):
            return None, f"{label} must look like https://app.example.com (no path)"
        return v, None
    if kind == "country":
        if not re.fullmatch(r"[A-Za-z]{2}", v):
            return None, f"{label}: use the 2-letter country code, e.g. US"
        return v.upper(), None
    if kind == "folder":
        root = os.path.dirname(os.path.abspath(__file__))
        if not os.path.isabs(v) or not os.path.isdir(v):
            return None, f"{label}: that folder doesn't exist on the server ({v})"
        real = os.path.realpath(v)
        if real == root or real.startswith(root + os.sep):
            return None, f"{label}: choose a folder outside the app's own folder"
        return v, None
    if kind == "yesno":
        low = v.lower()
        if low in ("yes", "y", "true", "1", "on"):
            return "yes", None
        if low in ("no", "n", "false", "0", "off"):
            return "no", None
        return None, f"{label}: answer yes or no"
    if kind == "tz":
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(v)
        except Exception:
            return None, f"{label}: unknown time zone (e.g. America/New_York)"
        return v, None
    if kind == "emails":
        emails = [e.strip().lower() for e in v.split(",") if e.strip()]
        bad = [e for e in emails if not re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+", e)]
        if bad:
            return None, f"{label}: not an email address: {bad[0]}"
        return ",".join(emails), None
    return v[:500], None


def save(updates, clear=(), user=None):
    """Validate and store. A blank secret keeps the saved one; keys listed in `clear` are removed (the
    server file / default applies again). Returns (changed keys, error)."""
    from extensions import db
    from integrations.crypto import decrypt_config, encrypt_config
    from models import PlatformConfig
    row = PlatformConfig.query.get(1)
    cur = decrypt_config(row.data_encrypted) if row and row.data_encrypted else {}
    changed = []
    for key, raw in (updates or {}).items():
        if key not in FIELDS:
            return [], f"Unknown setting: {key}"
        if raw is None:
            continue
        clean, err = _check(key, raw)
        if err:
            return [], err
        if clean == "":
            if FIELDS[key][2] == "secret":
                continue                       # blank secret = keep what is saved
            if key in cur:
                cur.pop(key)
                changed.append(key)
            continue
        if cur.get(key) != clean:
            cur[key] = clean
            changed.append(key)
    for key in clear or ():
        if key in FIELDS and key in cur:
            cur.pop(key)
            changed.append(key)
    if not changed:
        return [], None
    if not row:
        row = PlatformConfig(id=1)
        db.session.add(row)
    row.data_encrypted = encrypt_config(cur)
    row.updated_at = datetime.utcnow()
    row.updated_by = getattr(user, "id", None)
    if user is not None:
        from audit import audit
        audit(user, "platform.settings_changed", "platform_config", 1, keys=changed)      # names only, never values;
    db.session.commit()                                                                  # saved in the same commit as the change
    clear_cache()
    apply_stripe()
    if "PLATFORM_ADMIN_EMAILS" in changed:
        from bootstrap_roles import heal_platform_admins
        heal_platform_admins()
    return changed, None
