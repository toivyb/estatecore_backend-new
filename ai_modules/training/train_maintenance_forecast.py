from extensions import db
from ai_modules.ml import maintenance_ml


def train_maintenance_model():
    """Train for real; returns a result dict (trained True/False + reason)."""
    return maintenance_ml.train(db.session)
