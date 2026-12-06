"""Single source of truth for Flask extensions.

All modules import db and migrate from here — never from db.py.
"""
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate

db = SQLAlchemy()
migrate = Migrate()
