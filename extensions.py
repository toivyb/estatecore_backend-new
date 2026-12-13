"""Single source of truth for Flask extensions.

All modules import db and migrate from here — never from db.py.
"""
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate

db = SQLAlchemy()
migrate = Migrate()


# SQLite (tests / local dev): make pysqlite honour SAVEPOINT and ROLLBACK properly, otherwise
# begin_nested() and dry-run rollbacks silently commit. (Documented SQLAlchemy recipe; PostgreSQL needs nothing.)
from sqlalchemy import event as _event
from sqlalchemy.engine import Engine as _Engine


@_event.listens_for(_Engine, "connect")
def _sqlite_connect(dbapi_connection, _record):
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        dbapi_connection.isolation_level = None


@_event.listens_for(_Engine, "begin")
def _sqlite_begin(conn):
    if conn.dialect.name == "sqlite":
        conn.exec_driver_sql("BEGIN")
