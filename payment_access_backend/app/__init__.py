"""
Application factory for the payment-based access control backend.
"""
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate

from .config import Config

# Extensions defined here — this sub-app has its OWN db instance
db = SQLAlchemy()
migrate = Migrate()


def create_app() -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    migrate.init_app(app, db)

    from .routes import main as main_bp
    app.register_blueprint(main_bp)

    return app
