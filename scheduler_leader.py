"""Pick ONE process per host to run background jobs.

gunicorn starts several workers and each would start its own scheduler (N copies of every job).
The first process to take an exclusive file lock becomes the leader; the others skip scheduling.
Set RUN_SCHEDULER=0 on web-only hosts to disable jobs entirely, or RUN_SCHEDULER=1 to force them on
(e.g. a dedicated worker). Across several hosts, run jobs on one host only. Late fees are additionally
protected by a database unique constraint, so a duplicate can never double-charge.
"""
import os
import tempfile

_lock_fd = None


def is_scheduler_leader():
    global _lock_fd
    flag = os.environ.get("RUN_SCHEDULER", "").strip()
    if flag == "0":
        return False
    if flag == "1":
        return True
    if _lock_fd is not None:        # this process already won the election
        return True
    try:
        import fcntl
        path = os.environ.get("SCHEDULER_LOCK_FILE") or os.path.join(tempfile.gettempdir(), "estatecore-scheduler.lock")
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _lock_fd = fd
        return True
    except (ImportError, OSError):   # lock held by another worker (or no fcntl, e.g. Windows)
        return False
