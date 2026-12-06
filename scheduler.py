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


def safe_train(model_name, fn):
    """Run a training function only if the model is enabled, and log the run."""
    try:
        log = TrainingLog.query.filter_by(model_name=model_name).first()
        if log and not log.is_enabled:
            print(f"⏭️  Skipping {model_name} (disabled in TrainingLog)")
            return
        fn()
        if not log:
            log = TrainingLog(model_name=model_name)
        log.last_trained = datetime.utcnow()
        db.session.add(log)
        db.session.commit()
        print(f"✅ {model_name} retrained successfully.")
    except Exception as e:
        print(f"❌ {model_name} training failed: {e}")


def schedule_jobs():
    scheduler = BackgroundScheduler()

    scheduler.add_job(lambda: safe_train("Lease Model", train_lease_model), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Rent Delay Model", train_rent_delay_model), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Maintenance Model", train_maintenance_model), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Utility Model", train_utility_model), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Revenue Model", train_revenue_model), "interval", days=30)
    scheduler.add_job(lambda: safe_train("Asset Health Model", train_asset_health_model), "interval", days=30)

    scheduler.start()
    print("🧠 AI scheduler started — models retrain every 30 days.")
