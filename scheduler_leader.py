"""Pick ONE process to run background jobs (rent bills, late fees, autopay, bill reminders, plan checks).

Two guards:
1. A file lock in the app's own instance folder (not %TEMP%, which differs between a Windows service and a
   logged-in user): only one process on this machine takes it. gunicorn workers lose the race and skip jobs.
2. A lease row in the database, renewed every minute: only one machine at a time runs jobs against the same
   database, even if RUN_SCHEDULER=1 is set on two hosts. A leader that stops renewing (crashed, PC off) is
   replaced after LEASE_SECONDS.

RUN_SCHEDULER=0 turns jobs off on this host. Jobs are also idempotent (unique constraints), so an overlap can
never bill or fine twice.
"""
import os
import socket
import uuid
from datetime import datetime, timedelta

_lock_fd = None
_started = set()                 # app ids whose scheduler already started in this process
LEASE_SECONDS = 300
NODE = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


def _lock_path():
    if os.environ.get("SCHEDULER_LOCK_FILE"):
        return os.environ["SCHEDULER_LOCK_FILE"]
    here = os.path.dirname(os.path.abspath(__file__))
    folder = os.path.join(here, "instance")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "scheduler.lock")


def _file_lock():
    global _lock_fd
    if _lock_fd is not None:        # this process already won the election
        return True
    fd = None
    try:
        fd = os.open(_lock_path(), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:          # Windows: lock one byte of the file instead
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        _lock_fd = fd
        return True
    except OSError:                  # another process already holds the lock
        if fd is not None:
            os.close(fd)
        return False


def is_scheduler_leader():
    flag = os.environ.get("RUN_SCHEDULER", "").strip()
    if flag == "0":
        return False
    return _file_lock() or flag == "1"


def claim_once():
    """True only the first time in this process: calling create_app twice never starts a second set of jobs."""
    if _started:
        return False
    _started.add(True)
    return True


def guarded(app, name, fn, daily=False):
    """Wrap a job: it runs only while this process holds the database lease, and daily jobs record the day they ran
    (so a start-up catch-up can tell whether today's run was missed while the PC was off)."""
    def run():
        from extensions import db
        from models import JobStatus
        with app.app_context():
            if not holds_db_lease():
                return
            try:
                fn()
            finally:
                if daily:
                    try:
                        row = db.session.get(JobStatus, f"job:{name}") or JobStatus(name=f"job:{name}")
                        row.ran_at, row.ok, row.detail = datetime.utcnow(), True, datetime.now().strftime("%Y-%m-%d")
                        db.session.add(row)
                        db.session.commit()
                    except Exception:
                        db.session.rollback()
    return run


def ran_today(app, name):
    from extensions import db
    from models import JobStatus
    with app.app_context():
        try:
            row = db.session.get(JobStatus, f"job:{name}")
            return bool(row and row.detail == datetime.now().strftime("%Y-%m-%d"))
        except Exception:
            db.session.rollback()
            return False


def holds_db_lease():
    """Take or renew the database lease. Call inside an app context, at the start of each job."""
    from extensions import db
    from models import JobStatus
    now = datetime.utcnow()
    try:
        row = db.session.get(JobStatus, "scheduler_leader")
        if row is None:
            db.session.add(JobStatus(name="scheduler_leader", ran_at=now, ok=True, detail=NODE))
            db.session.commit()
            return True
        if row.detail == NODE or not row.ran_at or now - row.ran_at > timedelta(seconds=LEASE_SECONDS):
            # take over only if nobody renewed it in the meantime (compare-and-set on the old value)
            res = db.session.execute(
                db.update(JobStatus).where(JobStatus.name == "scheduler_leader", JobStatus.detail == row.detail,
                                           JobStatus.ran_at == row.ran_at).values(ran_at=now, detail=NODE, ok=True))
            db.session.commit()
            return res.rowcount == 1
        return False
    except Exception:
        db.session.rollback()
        return True                  # no table yet (before the first migration): the file lock still applies
