"""Restore an EstateCore backup.

  python scripts/restore_backup.py latest --to C:\\restore-check     look inside: unpacks it into that folder
  python scripts/restore_backup.py latest --apply                   put it back over the live data (stop the app first)
  python scripts/restore_backup.py <file.ecbak> --apply --server-files
        also puts back .env and the secrets key (for a new or rebuilt computer)

The backup password is read from BACKUP_PASSWORD or asked for. Before anything is replaced the backup is checked,
and the current database / files are kept next to the originals as *.before-restore-<time>.
"""
import argparse
import getpass
import os
import shutil
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["RUN_SCHEDULER"] = "0"          # never start background jobs from this script


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("backup", help="a .ecbak file, or 'latest'")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--to", help="unpack into this folder to look at it")
    g.add_argument("--apply", action="store_true", help="replace the live database and files with the backup")
    ap.add_argument("--server-files", action="store_true", help="with --apply: also restore .env and the secrets key")
    a = ap.parse_args()

    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"))
    import backup as B
    path = a.backup
    if path == "latest":
        folder = os.environ.get("BACKUP_DIR") or os.path.join(ROOT, "backups")
        names = sorted(f for f in os.listdir(folder) if B.NAME_RE.match(f)) if os.path.isdir(folder) else []
        if not names:
            raise SystemExit(f"No backups in {folder}")
        path = os.path.join(folder, names[-1])
    pw = ""
    if B.is_encrypted(path):
        pw = os.environ.get("BACKUP_PASSWORD") or getpass.getpass("Backup password: ")
    print(f"Checking {path} ...")
    print(B.verify(path, pw))

    if a.to:
        os.makedirs(a.to, exist_ok=True)
        out = B.extract(path, a.to, pw)
        print(f"Unpacked into {out}")
        return

    from estatecore_backend import create_app
    app = create_app()
    with app.app_context():
        from extensions import db
        url = db.engine.url
        if url.get_backend_name() != "sqlite":
            raise SystemExit("This database is PostgreSQL: restore database.dump with pg_restore (unpack with --to first).")
        live_db = url.database
        db.engine.dispose()
    from uploads import upload_root
    import tempfile
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    work = tempfile.mkdtemp(prefix="ecrestore-")
    try:
        out = B.extract(path, work, pw)
        if os.path.isfile(live_db):
            shutil.copyfile(live_db, f"{live_db}.before-restore-{stamp}")
        shutil.copyfile(os.path.join(out, "database.sqlite"), live_db)
        print(f"Database restored to {live_db}")
        up_src = os.path.join(out, "uploads")
        if os.path.isdir(up_src):
            up = upload_root()
            if os.path.isdir(up):
                shutil.copytree(up, f"{up}.before-restore-{stamp}")
            shutil.copytree(up_src, up, dirs_exist_ok=True)
            print(f"Uploaded files restored to {up}")
        if a.server_files:
            from integrations.crypto import key_path
            for arc, dst in (("server/.env", os.path.join(ROOT, ".env")), ("server/secrets.key", key_path())):
                src = os.path.join(out, *arc.split("/"))
                if os.path.isfile(src):
                    if os.path.isfile(dst):
                        shutil.copyfile(dst, f"{dst}.before-restore-{stamp}")
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copyfile(src, dst)
                    print(f"Restored {dst}")
        print("Done. Start the app again.")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
