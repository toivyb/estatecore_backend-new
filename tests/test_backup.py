"""Backups: made, encrypted, checked by restoring, copied off-site, pruned; a damaged or cut-off file is refused."""
import os

import pytest


@pytest.fixture()
def file_app(tmp_path, monkeypatch):
    from estatecore_backend import create_app
    from tests.conftest import TestConfig
    from flask_migrate import upgrade

    class C(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'live.db'}"
    monkeypatch.setenv("UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("SECRETS_KEY_FILE", str(tmp_path / "secrets.key"))
    os.makedirs(tmp_path / "uploads" / "bills" / "1")
    (tmp_path / "uploads" / "bills" / "1" / "a.pdf").write_bytes(b"%PDF-1.4 bill")
    app = create_app(C)
    with app.app_context():
        upgrade(directory=os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations"))
        from extensions import db
        import models as M
        db.session.add(M.Property(name="Elm", org_id=None)); db.session.commit()
        from integrations.crypto import key_path
        open(key_path(), "wb").write(__import__("cryptography.fernet", fromlist=["Fernet"]).Fernet.generate_key())
        yield app


def test_backup_is_made_checked_and_copied_off_site(file_app, tmp_path, monkeypatch):
    import backup
    off = tmp_path / "onedrive"
    off.mkdir()
    monkeypatch.setenv("BACKUP_PASSWORD", "correct horse battery")
    monkeypatch.setenv("BACKUP_OFFSITE_DIR", str(off))
    with file_app.app_context():
        r = backup.make_backup()
    assert r["ok"] and r["encrypted"] and r["verified"]["database"] == "ok" and r["offsite"]
    assert os.path.isfile(r["file"]) and os.listdir(off) == [os.path.basename(r["file"])]
    assert backup.is_encrypted(r["file"])
    with open(r["file"], "rb") as f:
        assert b"Elm" not in f.read() and True                 # nothing readable without the password
    with pytest.raises(Exception):
        backup.verify(r["file"], "wrong password")
    out = backup.extract(r["file"], str(tmp_path / "look"), "correct horse battery")
    assert os.path.isfile(os.path.join(out, "uploads", "bills", "1", "a.pdf"))
    assert os.path.isfile(os.path.join(out, "server", "secrets.key"))          # keys only go into encrypted backups
    # a cut-off copy is refused
    cut = str(tmp_path / "cut.ecbak")
    data = open(r["file"], "rb").read()
    open(cut, "wb").write(data[: len(data) - 40])
    with pytest.raises(Exception):
        backup.verify(cut, "correct horse battery")


def test_without_a_password_secrets_stay_out_and_old_backups_are_pruned(file_app, tmp_path, monkeypatch):
    import backup
    monkeypatch.delenv("BACKUP_PASSWORD", raising=False)
    monkeypatch.setenv("BACKUP_KEEP_DAYS", "3")
    folder = tmp_path / "backups"
    folder.mkdir()
    for i in range(5):
        (folder / f"estatecore-backup-2026010{i}-000000.ecbak").write_bytes(b"old")
    with file_app.app_context():
        r = backup.make_backup()
    assert r["ok"] and not r["encrypted"] and any("password" in n for n in r["notes"])
    out = backup.extract(r["file"], str(tmp_path / "look2"))
    assert not os.path.exists(os.path.join(out, "server"))
    assert len([f for f in os.listdir(folder) if f.endswith(".ecbak")]) == 3


def test_backup_job_records_and_alerts_on_failure(file_app, tmp_path, monkeypatch):
    import backup
    from extensions import db
    import models as M
    monkeypatch.setenv("BACKUP_OFFSITE_DIR", str(tmp_path / "missing-drive"))
    with file_app.app_context():
        root = M.User(name="Op", email="op@x.test", role="platform_admin"); db.session.add(root); db.session.commit()
        ok, detail = backup.run_job(file_app)
        assert ok is False and "isn't there" in detail
        assert db.session.get(M.JobStatus, "backup").ok is False
        assert M.Notification.query.filter_by(user_id=root.id, title="Backup problem").count() == 1


def test_restore_script_applies_a_backup(file_app, tmp_path, monkeypatch):
    import subprocess
    import sys
    import backup
    monkeypatch.setenv("BACKUP_PASSWORD", "pw-123456")
    with file_app.app_context():
        r = backup.make_backup()
    look = tmp_path / "unpacked"
    env = {**os.environ, "BACKUP_PASSWORD": "pw-123456"}
    res = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts", "restore_backup.py"),
                          r["file"], "--to", str(look)], capture_output=True, text=True, env=env, timeout=120)
    assert res.returncode == 0, res.stderr[-800:]
    assert (look / "contents" / "database.sqlite").exists()
