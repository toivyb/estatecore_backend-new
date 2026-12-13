"""Shared helpers for the real (scikit-learn) models.

Models are saved with joblib under ML_MODEL_DIR (default ./ml_models, add it to
your persistent volume in production). Each model ships with a metadata dict:
trained_at, n_samples, metrics, baseline metrics.

Honesty rules enforced here and in each trainer:
  * Never train below a minimum sample size.
  * Only save a model if it beats a trivial baseline on a time-ordered hold-out.
  * Callers always fall back to the rule-based scorer when no model is saved.
"""
import os
from datetime import datetime

import joblib

MODEL_DIR = os.environ.get(
    "ML_MODEL_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "ml_models"),
)
_cache = {}


def _path(name):
    return os.path.join(MODEL_DIR, f"{name}.joblib")


def save_model(name, model, meta):
    os.makedirs(MODEL_DIR, exist_ok=True)
    meta = dict(meta, trained_at=datetime.utcnow().isoformat(timespec="seconds") + "Z")
    tmp = _path(name) + ".tmp"
    joblib.dump({"model": model, "meta": meta}, tmp)
    os.replace(tmp, _path(name))
    _cache.pop(name, None)
    return meta


def load_model(name):
    """Return (model, meta) or (None, None). Reloads if the file changed."""
    p = _path(name)
    if not os.path.exists(p):
        return None, None
    mtime = os.path.getmtime(p)
    hit = _cache.get(name)
    if hit and hit[0] == mtime:
        return hit[1], hit[2]
    blob = joblib.load(p)
    _cache[name] = (mtime, blob["model"], blob["meta"])
    return blob["model"], blob["meta"]


def status():
    """Summary of every model for GET /ai/models."""
    out = {}
    for name in ("rent_delay", "maintenance", "anomaly"):
        _, meta = load_model(name)
        out[name] = meta or {"trained": False}
    return out
