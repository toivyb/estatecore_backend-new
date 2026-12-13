"""APScheduler background jobs for auto-retraining AI models every 30 days."""
from apscheduler.schedulers.background import BackgroundScheduler
from extensions import db
from models import TrainingLog
from datetime import datetime

# AI training modules (correct paths: ai_modules/training/)
from ai_modules.training.train_lease_model import train_lease_model
from ai_modules.training.train_rent_delay import train_rent_delay_model
from ai_modules.training.train_maintenance_forecast import train_maintenance_model
from ai_modules.training.train_utility_forecast import train_utility_model
from ai_modules.training.train_revenue_leakage import train_revenue_model
from ai_modules.training.train_asset_health_score import train_asset_health_model


def safe_train(model_name, fn, app=None):
    """Run a training function (inside an app context) only if enabled; log the real outcome."""
    from contextlib import nullcontext
    with (app.app_context() if app is not None else nullcontext()):
        try:
            log = TrainingLog.query.filter_by(model_name=model_name).first()
            if log and not log.is_enabled:
                print(f"Skipping {model_name} (disabled in TrainingLog)")
                return None
            result = fn()
            if not log:
                log = TrainingLog(model_name=model_name)
            if isinstance(result, dict) and result.get("trained"):
                log.last_trained = datetime.utcnow()
                print(f"{model_name} trained: {result}")
            else:
                print(f"{model_name} NOT trained: {(result or {}).get('reason', result)}")
            db.session.add(log)
            db.session.commit()
            return result
        except Exception as e:
            db.session.rollback()
            print(f"{model_name} training failed: {e}")
            return {"trained": False, "reason": str(e)}


def schedule_jobs(app=None):
    scheduler = BackgroundScheduler()

    scheduler.add_job(lambda: safe_train("Lease Model", train_lease_model, app), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Rent Delay Model", train_rent_delay_model, app), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Maintenance Model", train_maintenance_model, app), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Utility Model", train_utility_model, app), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Revenue Model", train_revenue_model, app), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Asset Health Model", train_asset_health_model, app), "interval", days=30)

    def _offline_sweep():
        from camera_routes import sweep_offline
        with app.app_context():
            try:
                sweep_offline()
            except Exception as e:
                db.session.rollback()
                print(f"camera offline sweep failed: {e}")

    if app is not None:
        scheduler.add_job(_offline_sweep, "interval", minutes=5)
        from integrations_routes import sync_due_connections
        scheduler.add_job(lambda: sync_due_connections(app), "interval", minutes=15)   # each connection has its own interval

    scheduler.start()
    print("ML scheduler started: models retrain every 30 days (only saved if they beat a baseline).")
