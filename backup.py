"""Backups: the database, uploaded files (leases, bills, photos), the server file (.env) and the secrets key.

Every night (and on demand from Server settings):
1. A consistent copy of the database is taken (SQLite's online backup; pg_dump for Postgres when installed).
2. Everything goes into one .ecbak file. With a backup password set (Server settings) the file is encrypted
   (AES-256-GCM, key from the password with scrypt) and also contains .env and the secrets key; without one it is
   not encrypted and leaves those two out (so no secrets ever sit unencrypted in a backup).
3. The file is checked by restoring it to a temporary folder: decrypt, unzip, database integrity check, row counts
   and file checksums compared with what was backed up. Only a backup that passes counts.
4. It is copied to the off-site folder (e.g. a OneDrive / Google Drive folder or a NAS share) and old backups are
   pruned in both places.

scripts/restore_backup.py restores a backup (to a folder to look at, or over the live data with --apply).
"""
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import zipfile
from datetime import datetime

MAGIC = b"ECBAK1\n"
CHUNK = 1024 * 1024
NAME_RE = re.compile(r"^estatecore-backup-\d{8}-\d{6}\.ecbak$")
ROOT = os.path.dirname(os.path.abspath(__file__))


# ── encryption (streaming AES-GCM, so large upload folders never sit in memory) ──

def _key(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def encrypt_file(src, dst, password):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, base = os.urandom(16), os.urandom(8)
    aes = AESGCM(_key(password, salt))
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        fo.write(MAGIC + salt + base)
        n = 0
        chunk = fi.read(CHUNK)
        while True:
            nxt = fi.read(CHUNK)
            last = not nxt
            nonce = base + struct.pack(">I", n)
            ct = aes.encrypt(nonce, chunk, b"last" if last else b"more")   # the last chunk is marked: no cut-off file passes
            fo.write(struct.pack(">I", len(ct)) + ct)
            n += 1
            if last:
                break
            chunk = nxt


def decrypt_file(src, dst, password):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        if fi.read(len(MAGIC)) != MAGIC:
            raise ValueError("Not an encrypted EstateCore backup")
        salt, base = fi.read(16), fi.read(8)
        aes = AESGCM(_key(password, salt))
        n, ended = 0, False
        while True:
            head = fi.read(4)
            if not head:
                break
            ct = fi.read(struct.unpack(">I", head)[0])
            nonce = base + struct.pack(">I", n)
            try:
                fo.write(aes.decrypt(nonce, ct, b"last"))
                ended = True
                break
            except Exception:
                fo.write(aes.decrypt(nonce, ct, b"more"))     # raises if the password is wrong or the file was changed
            n += 1
        if not ended:
            raise ValueError("The backup file is incomplete")


def is_encrypted(path):
    with open(path, "rb") as f:
        return f.read(len(MAGIC)) == MAGIC


# ── what goes in ─────────────────────────────────────────────────────────────

def _db_path():
    from extensions import db
    url = db.engine.url
    return url, (url.database if url.get_backend_name() == "sqlite" else None)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def _row_counts(sqlite_file):
    con = sqlite3.connect(sqlite_file)
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {n: con.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
    finally:
        con.close()


def settings():
    import platform_config as pc
    return {"password": pc.get("BACKUP_PASSWORD") or "", "offsite": (pc.get("BACKUP_OFFSITE_DIR") or "").strip(),
            "keep": pc.get_int("BACKUP_KEEP_DAYS"), "folder": os.environ.get("BACKUP_DIR") or os.path.join(ROOT, "backups")}


def make_backup():
    """Create, verify and copy one backup. Returns a summary dict (also saved as the 'backup' job status)."""
    from uploads import upload_root
    cfg = settings()
    os.makedirs(cfg["folder"], exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"estatecore-backup-{stamp}.ecbak"
    work = tempfile.mkdtemp(prefix="ecbak-")
    manifest = {"made_at": datetime.now().isoformat(timespec="seconds"), "files": {}, "rows": {}, "notes": []}
    try:
        zpath = os.path.join(work, "backup.zip")
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            url, sqlite_file = _db_path()
            if sqlite_file:
                copy = os.path.join(work, "database.sqlite")
                src = sqlite3.connect(sqlite_file)
                try:
                    out = sqlite3.connect(copy)
                    try:
                        src.backup(out)
                    finally:
                        out.close()
                finally:
                    src.close()
                manifest["rows"] = _row_counts(copy)
                manifest["files"]["database.sqlite"] = _sha(copy)
                z.write(copy, "database.sqlite")
            else:
                exe = shutil.which("pg_dump")
                if not exe:
                    raise RuntimeError("The database is PostgreSQL and pg_dump isn't installed, so it can't be backed up here.")
                dump = os.path.join(work, "database.dump")
                subprocess.run([exe, "--format=custom", f"--file={dump}", url.render_as_string(hide_password=False)],
                               check=True, timeout=3600, capture_output=True)
                manifest["files"]["database.dump"] = _sha(dump)
                z.write(dump, "database.dump")
            up = upload_root()
            if os.environ.get("S3_BUCKET"):
                manifest["notes"].append("Uploads are in cloud storage (S3), not in this backup.")
            elif os.path.isdir(up):
                for base, _, files in os.walk(up):
                    for fn in files:
                        full = os.path.join(base, fn)
                        rel = "uploads/" + os.path.relpath(full, up).replace(os.sep, "/")
                        manifest["files"][rel] = _sha(full)
                        z.write(full, rel)
            if cfg["password"]:
                from integrations.crypto import key_path
                for src, arc in ((os.path.join(ROOT, ".env"), "server/.env"), (key_path(), "server/secrets.key")):
                    if os.path.isfile(src):
                        manifest["files"][arc] = _sha(src)
                        z.write(src, arc)
            else:
                manifest["notes"].append("No backup password is set, so the server file (.env) and the secrets key are not "
                                         "included and this file is not encrypted.")
            z.writestr("manifest.json", json.dumps(manifest, indent=1))
        final_tmp = os.path.join(work, name)
        if cfg["password"]:
            encrypt_file(zpath, final_tmp, cfg["password"])
        else:
            shutil.copyfile(zpath, final_tmp)
        check = verify(final_tmp, cfg["password"])               # restore test before it counts
        dst = os.path.join(cfg["folder"], name)
        shutil.move(final_tmp, dst)
        result = {"ok": True, "file": dst, "bytes": os.path.getsize(dst), "encrypted": bool(cfg["password"]),
                  "files": len(manifest["files"]), "rows": sum(manifest["rows"].values()), "verified": check,
                  "notes": manifest["notes"]}
        _prune(cfg["folder"], cfg["keep"])
        if cfg["offsite"]:
            try:
                if not os.path.isdir(cfg["offsite"]):
                    raise RuntimeError(f"The off-site folder {cfg['offsite']} isn't there (is the drive connected?)")
                shutil.copyfile(dst, os.path.join(cfg["offsite"], name + ".part"))
                os.replace(os.path.join(cfg["offsite"], name + ".part"), os.path.join(cfg["offsite"], name))
                _prune(cfg["offsite"], max(cfg["keep"], 30))
                result["offsite"] = os.path.join(cfg["offsite"], name)
            except Exception as e:
                result["ok"] = False
                result["offsite_error"] = str(e)[:200]
        else:
            result["notes"].append("No off-site folder is set: the backup is only on this computer.")
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def verify(path, password=""):
    """Restore the backup into a temporary folder and check it. Raises if anything is wrong."""
    work = tempfile.mkdtemp(prefix="ecverify-")
    try:
        out = extract(path, work, password)
        with open(os.path.join(out, "manifest.json")) as f:
            manifest = json.load(f)
        for rel, sha in manifest["files"].items():
            p = os.path.join(out, *rel.split("/"))
            if not os.path.isfile(p) or _sha(p) != sha:
                raise RuntimeError(f"{rel} doesn't match what was backed up")
        if "database.sqlite" in manifest["files"]:
            con = sqlite3.connect(os.path.join(out, "database.sqlite"))
            try:
                if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("The database copy failed its integrity check")
            finally:
                con.close()
            if _row_counts(os.path.join(out, "database.sqlite")) != manifest["rows"]:
                raise RuntimeError("The database copy doesn't have the same rows")
        return {"files_checked": len(manifest["files"]), "database": "ok"}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def extract(path, folder, password=""):
    """Decrypt (if needed) and unzip a backup into folder/contents. Returns that path."""
    os.makedirs(folder, exist_ok=True)
    z = os.path.join(folder, "backup.zip")
    if is_encrypted(path):
        if not password:
            raise ValueError("This backup is encrypted: the backup password is needed")
        decrypt_file(path, z, password)
    else:
        shutil.copyfile(path, z)
    out = os.path.join(folder, "contents")
    with zipfile.ZipFile(z) as zf:
        for m in zf.namelist():
            target = os.path.realpath(os.path.join(out, m))
            if not target.startswith(os.path.realpath(out) + os.sep):
                raise ValueError("The backup contains a bad file name")
        zf.extractall(out)
    os.remove(z)
    return out


def _prune(folder, keep):
    files = sorted(f for f in os.listdir(folder) if NAME_RE.match(f))
    for f in files[:-keep] if keep and len(files) > keep else []:
        try:
            os.remove(os.path.join(folder, f))
        except OSError:
            pass


def list_backups():
    cfg = settings()
    if not os.path.isdir(cfg["folder"]):
        return []
    return [{"name": f, "bytes": os.path.getsize(os.path.join(cfg["folder"], f))}
            for f in sorted((f for f in os.listdir(cfg["folder"]) if NAME_RE.match(f)), reverse=True)]


def run_job(app):
    """Nightly job: back up and record the outcome; tell the platform admin if it failed."""
    from extensions import db
    from models import JobStatus, Notification, User
    with app.app_context():
        try:
            r = make_backup()
            ok, detail = r["ok"], (f"Backed up and checked ({r['bytes'] // 1024 // 1024} MB, {r['files']} files)"
                                   + (", copied off-site" if r.get("offsite") else "")
                                   + (f". Off-site copy failed: {r['offsite_error']}" if r.get("offsite_error") else "")
                                   + ("".join(" " + n for n in r["notes"])))
        except Exception as e:
            db.session.rollback()
            app.logger.exception("Backup failed")
            ok, detail = False, f"Backup failed: {type(e).__name__}: {str(e)[:200]}"
        row = db.session.get(JobStatus, "backup") or JobStatus(name="backup")
        row.ran_at, row.ok, row.detail = datetime.utcnow(), ok, detail[:500]
        db.session.add(row)
        if not ok:
            for u in User.query.filter_by(role="platform_admin").all():
                db.session.add(Notification(user_id=u.id, title="Backup problem", body=detail[:500], type="system",
                                            is_read=False, created_at=datetime.utcnow()))
        db.session.commit()
        return ok, detail
