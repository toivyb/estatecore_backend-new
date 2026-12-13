from extensions import db
from ai_modules.ml import rent_delay_ml


def train_rent_delay_model():
    """Train for real; returns a result dict (trained True/False + reason)."""
    return rent_delay_ml.train(db.session)
