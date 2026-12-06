"""
Gunicorn production configuration for EstateCore.

Tune workers/threads based on your server:
  workers = (2 × CPU cores) + 1   e.g. 2-core → 5 workers
"""
import multiprocessing
import os

# ── Binding ───────────────────────────────────────────────────────────────────
bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"

# ── Workers ───────────────────────────────────────────────────────────────────
workers = int(os.environ.get("WEB_CONCURRENCY", multiprocessing.cpu_count() * 2 + 1))
worker_class = "sync"
threads = 2
worker_connections = 1000

# ── Timeouts ─────────────────────────────────────────────────────────────────
timeout = 120          # AI endpoints can be slow — give them room
keepalive = 5
graceful_timeout = 30

# ── Logging ───────────────────────────────────────────────────────────────────
accesslog = "-"        # stdout → captured by Render / systemd
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info")
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)sµs'

# ── Process naming ────────────────────────────────────────────────────────────
proc_name = "estatecore"

# ── Reload on code change (dev only) ─────────────────────────────────────────
reload = os.environ.get("FLASK_ENV", "production") == "development"
