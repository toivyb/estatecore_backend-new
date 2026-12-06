"""
EstateCore Backend package.

Provides create_app() used by run.py and wsgi.py.
All models and extensions live at the project root; this package
wires them together into a configured Flask application.
"""
from flask import Flask
from flask_jwt_extended import JWTManager

from extensions import db, migrate
from config import Config


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_class)

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    JWTManager(app)

    # Import all models so SQLAlchemy knows about them
    with app.app_context():
        import models  # noqa: F401

    # Register blueprints
    from auth import auth_bp
    app.register_blueprint(auth_bp)

    from routes import api_bp
    app.register_blueprint(api_bp)

    from lease_renewal_route import ai_bp
    app.register_blueprint(ai_bp)

    # Lease score route — now converted to a blueprint (see lease_score_route.py)
    from lease_score_route import lease_score_bp
    app.register_blueprint(lease_score_bp)

    # Audit module
    try:
        from estatecore_audit.routes import bp as audit_bp
        app.register_blueprint(audit_bp)
    except Exception as e:
        app.logger.warning(f"Audit module not loaded: {e}")

    # Start AI scheduler
    try:
        from scheduler import schedule_jobs
        schedule_jobs()
    except Exception as e:
        app.logger.warning(f"Scheduler not started: {e}")

    return app
