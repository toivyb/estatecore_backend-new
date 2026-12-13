from extensions import db
from ai_modules.ml import anomaly_ml


def train_revenue_model():
    """Train for real; returns a result dict (trained True/False + reason)."""
    return anomaly_ml.train(db.session)
