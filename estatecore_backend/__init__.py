"""
EstateCore Backend — Application Factory

Wires together all extensions, blueprints, middleware, and monitoring.
"""
import os
import logging

from flask import Flask, jsonify
from flask_jwt_extended import JWTManager
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from extensions import db, migrate
from config import Config

logger = logging.getLogger(__name__)


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_class)

    # ── Error Monitoring (Sentry) ──────────────────────────────────────────────
    _init_sentry(app)

    # ── Logging ───────────────────────────────────────────────────────────────
    _configure_logging(app)

    # ── Core Extensions ───────────────────────────────────────────────────────
    db.init_app(app)
    migrate.init_app(app, db)
    jwt = JWTManager(app)

    @jwt.token_in_blocklist_loader
    def _is_revoked(_header, payload):
        from models import RevokedToken
        return RevokedToken.query.filter_by(jti=payload["jti"]).first() is not None

    @jwt.token_verification_loader
    def _scope_check(_header, payload):
        """Report-download tokens work only for the one /reports/* path they were minted for."""
        from flask import request
        from models import User
        user = User.query.get(int(payload["sub"])) if str(payload.get("sub", "")).isdigit() else None
        # a deactivated login, a changed password/role, or a token from before that change is rejected outright
        scoped = payload.get("scope") == "report"
        if not user or user.is_active is False:
            return False
        if not scoped and (int(payload.get("tv", 0)) != (user.token_version or 0)
                           or (payload.get("role") is not None and payload["role"] != user.role)):
            return False
        if scoped:
            return request.path == payload.get("path")
        return "dl" not in request.args or request.method == "POST"   # ?dl= must carry a scoped token

    @jwt.token_verification_failed_loader
    def _verification_failed(_header, _payload):
        return jsonify({"error": "token_not_valid_here", "code": "TOKEN_SCOPE"}), 401

    @jwt.expired_token_loader
    def _expired(_header, _payload):
        return jsonify({"error": "token_expired", "code": "TOKEN_EXPIRED"}), 401

    @jwt.revoked_token_loader
    def _revoked(_header, _payload):
        return jsonify({"error": "token_revoked", "code": "TOKEN_REVOKED"}), 401

    # ── CORS ──────────────────────────────────────────────────────────────────
    CORS(
        app,
        origins=app.config.get("CORS_ORIGINS", ["*"]),
        supports_credentials=True,
        allow_headers=["Content-Type", "Authorization", "X-Project-ID"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )

    # ── Rate Limiting ─────────────────────────────────────────────────────────
    redis_url = os.environ.get("REDIS_URL")
    storage_uri = redis_url if redis_url else "memory://"
    if not redis_url and os.environ.get("FLASK_ENV") == "production" and os.environ.get("ALLOW_MEMORY_RATE_LIMITS") != "1":
        raise RuntimeError("REDIS_URL is required in production: in-memory rate limits are per worker and "
                           "multiply the real limit. (Set ALLOW_MEMORY_RATE_LIMITS=1 to accept that on a single worker.)")
    limiter = Limiter(
        app=app,
        key_func=lambda: __import__("client_ip").client_ip() or get_remote_address(),   # real caller behind the app server
        default_limits=["200 per hour", "50 per minute"],
        storage_uri=storage_uri,
    )
    app.extensions["limiter"] = limiter

    # ── Import models so SQLAlchemy registers them ─────────────────────────────
    with app.app_context():
        import models  # noqa: F401

    # ── Blueprints ────────────────────────────────────────────────────────────
    _register_blueprints(app)

    # Strict throttle on credential endpoints (decorating inside the route did nothing).
    for endpoint in ("auth.login", "auth.google_login"):
        view = app.view_functions.get(endpoint)
        if view:
            app.view_functions[endpoint] = limiter.limit("10 per minute")(view)
    if app.view_functions.get("plans.signup"):                      # new accounts: a few per hour from one address
        app.view_functions["plans.signup"] = limiter.limit("5 per hour;20 per day")(app.view_functions["plans.signup"])

    # ── Health check (no auth — used by Render + load balancers) ──────────────
    @app.route("/health")
    def health():
        try:
            db.session.execute(db.text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False
        status = 200 if db_ok else 503
        return jsonify({"status": "ok" if db_ok else "degraded", "db": db_ok}), status

    # ── Root info ─────────────────────────────────────────────────────────────
    @app.route("/")
    def root():
        return jsonify({"service": "EstateCore API", "version": "1.0.0", "status": "running"})

    # ── Global error handlers ─────────────────────────────────────────────────
    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(405)
    def method_not_allowed(e):
        return jsonify({"error": "Method not allowed"}), 405

    @app.errorhandler(429)
    def rate_limited(e):
        return jsonify({"error": "Too many requests — slow down and try again shortly"}), 429

    @app.errorhandler(500)
    def internal_error(e):
        logger.exception("Unhandled 500 error")
        return jsonify({"error": "Internal server error"}), 500

    # Uploaded files are served only through signed, expiring URLs (see uploads.py)
    from uploads import uploads_bp
    app.register_blueprint(uploads_bp)

    if not app.config.get("TESTING"):
        with app.app_context():
            from bootstrap_roles import heal_platform_admins
            heal_platform_admins()

    return app


# ── Helpers ───────────────────────────────────────────────────────────────────

def _init_sentry(app):
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        app.logger.info("Sentry DSN not set — error monitoring disabled")
        return
    try:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
        sentry_sdk.init(
            dsn=dsn,
            integrations=[FlaskIntegration(), SqlalchemyIntegration()],
            traces_sample_rate=0.2,          # 20% of requests traced for performance
            profiles_sample_rate=0.1,
            environment=os.environ.get("FLASK_ENV", "production"),
        )
        app.logger.info("Sentry initialised ✅")
    except Exception as e:
        app.logger.warning(f"Sentry init failed: {e}")


def _configure_logging(app):
    level = getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    app.logger.setLevel(level)


def _register_blueprints(app):
    from auth import auth_bp
    app.register_blueprint(auth_bp)

    from routes import api_bp
    app.register_blueprint(api_bp)

    from lease_renewal_route import ai_bp
    app.register_blueprint(ai_bp)

    from lease_score_route import lease_score_bp
    app.register_blueprint(lease_score_bp)

    # Stripe webhook + payment routes
    try:
        from payments.stripe_routes import payments_bp
        app.register_blueprint(payments_bp)
    except Exception as e:
        app.logger.warning(f"Stripe routes not loaded: {e}")

    # Audit module
    try:
        from estatecore_audit.routes import bp as audit_bp
        app.register_blueprint(audit_bp)
    except Exception as e:
        app.logger.warning(f"Audit module not loaded: {e}")

    # ── NEW FEATURES ─────────────────────────────────────────────────────────

    # Notifications + Bulk Messaging
    from notifications_routes import notif_bp
    app.register_blueprint(notif_bp)

    # Tenant Self-Service Portal
    from tenant_portal_routes import portal_bp
    app.register_blueprint(portal_bp)

    # Lease Management
    from lease_routes import lease_bp
    app.register_blueprint(lease_bp)

    # Financial Reports (CSV / PDF)
    from reports_routes import reports_bp
    app.register_blueprint(reports_bp)

    # AI Insights (lease score, delay risk, health, maintenance, utility, leakage, renewal)
    from ai_routes import ai_bp as ai_insights_bp
    app.register_blueprint(ai_insights_bp)

    # Management CRUD: Properties, Tenants, Maintenance, Invoices
    from management_routes import mgmt_bp
    app.register_blueprint(mgmt_bp)
    from units_routes import units_bp
    app.register_blueprint(units_bp)
    from gates_routes import gates_bp
    app.register_blueprint(gates_bp)
    from plates_routes import plates_bp
    app.register_blueprint(plates_bp)

    # HOA module and camera event ingestion
    from hoa_routes import hoa_bp
    from maintenance_staff_routes import staff_bp
    from users_routes import users_bp
    app.register_blueprint(users_bp)
    from clients_routes import clients_bp
    app.register_blueprint(clients_bp)
    from platform_routes import platform_bp
    app.register_blueprint(platform_bp)
    from bills_routes import bills_bp
    app.register_blueprint(bills_bp)
    from plans import plans_bp, check_request as _plan_check
    app.register_blueprint(plans_bp)
    app.before_request(_plan_check)          # paused clients' staff, and features their plan doesn't include

    # Server settings saved in the app (Stripe key, token lifetimes, Sentry) take effect without a restart.
    @app.before_request
    def _apply_platform_settings():
        import platform_config
        platform_config.apply_runtime(app)
    from settings_routes import settings_bp
    from autopay_routes import autopay_bp
    from audit_routes import audit_bp
    app.register_blueprint(audit_bp)
    app.register_blueprint(autopay_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(staff_bp)
    app.register_blueprint(hoa_bp)
    from camera_routes import camera_bp
    app.register_blueprint(camera_bp)

    from integrations_routes import integrations_bp
    app.register_blueprint(integrations_bp)

    # Dashboard metrics (mobile dashboard screen)
    from dashboard_routes import dashboard_bp
    app.register_blueprint(dashboard_bp)

    # Background jobs run in ONE process per host (see scheduler_leader.py)
    from scheduler_leader import is_scheduler_leader
    leader = is_scheduler_leader()

    # Schedule late-fee engine daily at 1am
    try:
        if not leader:
            raise RuntimeError("not the scheduler leader")
        if app.config.get("TESTING"):
            raise RuntimeError("testing")
        from apscheduler.schedulers.background import BackgroundScheduler
        from late_fees import apply_late_fees
        scheduler = BackgroundScheduler()
        scheduler.add_job(
            func=lambda: apply_late_fees(app),
            trigger="cron",
            hour=1, minute=0,
            id="late_fees_daily",
            replace_existing=True,
        )
        from billing import run_scheduled as _invoice_job
        scheduler.add_job(func=lambda: _invoice_job(app), trigger="cron", hour=0, minute=30,
                          id="monthly_invoices_daily", replace_existing=True)   # idempotent; runs before late fees
        from datetime import datetime as _dt, timedelta as _td
        scheduler.add_job(func=lambda: _invoice_job(app), trigger="date", run_date=_dt.now() + _td(minutes=2),
                          id="monthly_invoices_catchup", replace_existing=True)  # the PC may have been off at 00:30
        def _autopay_job():
            with app.app_context():
                try:
                    import platform_config
                    platform_config.apply_stripe()        # the key may have been changed in the app
                    from autopay_routes import run_autopay
                    app.logger.info("Autopay run: %s", run_autopay())
                except Exception:
                    db.session.rollback()
                    app.logger.exception("Autopay run failed")
        scheduler.add_job(func=_autopay_job, trigger="cron", hour=9, minute=0, id="autopay_daily", replace_existing=True)
        import bills as _bills
        scheduler.add_job(func=lambda: _bills.run_inbox_job(app), trigger="interval", minutes=5, id="bills_inbox",
                          replace_existing=True, max_instances=1, coalesce=True)
        scheduler.add_job(func=lambda: _bills.run_reminder_job(app), trigger="cron", hour=8, minute=10, id="bill_reminders",
                          replace_existing=True)
        import plans as _plans
        scheduler.add_job(func=lambda: _plans.run_daily(app), trigger="cron", hour=7, minute=20, id="plans_daily",
                          replace_existing=True)
        if not scheduler.running:
            scheduler.start()
        app.logger.info("Late-fee scheduler started ✅")
    except Exception as e:
        app.logger.info(f"Late-fee scheduler not started in this process: {e}")

    # AI scheduler
    if leader and os.environ.get("FLASK_ENV") != "development":
        try:
            from scheduler import schedule_jobs
            schedule_jobs(app)
        except Exception as e:
            app.logger.warning(f"Scheduler not started: {e}")

    app.logger.info("All blueprints registered ✅")
