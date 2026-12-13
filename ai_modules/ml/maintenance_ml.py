"""Maintenance-volume forecaster: requests expected per property next month.

Monthly request counts per property -> lag/rolling/seasonal features ->
HistGradientBoosting with a Poisson loss (counts). Saved only if it beats the
naive 'same as the last 3 months' baseline on a time-ordered hold-out.
"""
from datetime import date

import numpy as np

from .core import load_model, save_model

NAME = "maintenance"
MIN_ROWS = 120
FEATURES = ["lag1", "lag2", "lag3", "roll3", "roll6", "units", "month_sin", "month_cos"]


def _month_idx(d):
    return d.year * 12 + d.month - 1


def _series(db, prop):
    """(first_idx, counts list through last COMPLETE month) or None."""
    from models import MaintenanceRequest
    reqs = db.query(MaintenanceRequest.created_at).filter(MaintenanceRequest.property_id == prop.id).all()
    if not reqs:
        return None
    first = min(r[0] for r in reqs)
    if getattr(prop, "created_at", None):
        first = min(first, prop.created_at)
    start, end = _month_idx(first), _month_idx(date.today())  # current month excluded
    if end - start < 4:
        return None
    counts = [0] * (end - start)
    for (c,) in reqs:
        i = _month_idx(c) - start
        if 0 <= i < len(counts):
            counts[i] += 1
    return start, counts


def _feats(hist, units, target_month):
    h = hist[-6:]
    pad = lambda k: hist[-k] if len(hist) >= k else 0
    return [pad(1), pad(2), pad(3), float(np.mean(hist[-3:])), float(np.mean(h)), units,
            np.sin(2 * np.pi * target_month / 12), np.cos(2 * np.pi * target_month / 12)]


def build_dataset(db):
    from models import Property
    X, y, t = [], [], []
    for prop in db.query(Property).all():
        s = _series(db, prop)
        if not s:
            continue
        start, counts = s
        for i in range(3, len(counts)):
            month = (start + i) % 12 + 1
            X.append(_feats(counts[:i], prop.units or 1, month))
            y.append(counts[i])
            t.append(start + i)
    return np.array(X, float), np.array(y, float), np.array(t)


def train(db):
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.metrics import mean_absolute_error

    X, y, t = build_dataset(db)
    n = len(y)
    if n < MIN_ROWS:
        return {"trained": False, "reason": f"not enough history ({n} property-months, need {MIN_ROWS})"}
    o = np.argsort(t, kind="stable")
    X, y = X[o], y[o]
    cut = int(n * 0.8)
    mk = lambda: HistGradientBoostingRegressor(loss="poisson", max_iter=150, max_depth=3,
                                               learning_rate=0.05, random_state=0)
    m = mk().fit(X[:cut], y[:cut])
    mae = float(mean_absolute_error(y[cut:], m.predict(X[cut:])))
    base = float(mean_absolute_error(y[cut:], X[cut:, FEATURES.index("roll3")]))
    if mae >= base:
        return {"trained": False, "reason": f"hold-out MAE {mae:.2f} does not beat the naive baseline "
                f"{base:.2f}; keeping rule-based forecast", "mae": mae, "baseline_mae": base}
    final = mk().fit(X, y)
    meta = save_model(NAME, final, {"n_samples": int(n), "features": FEATURES,
                                    "holdout_mae": round(mae, 3), "baseline_mae": round(base, 3)})
    return {"trained": True, **meta}


def predict(property_id, db):
    model, meta = load_model(NAME)
    if model is None:
        return None
    from models import Property
    prop = db.query(Property).get(property_id)
    s = _series(db, prop) if prop else None
    if not s:
        return None
    _, counts = s
    nxt = date.today().month  # forecasting the current month / next 30 days
    exp = float(model.predict(np.array([_feats(counts, prop.units or 1, nxt)]))[0])
    return {"expected_requests": int(round(exp)), "expected_raw": round(exp, 2), "method": "ml",
            "model_mae": meta["holdout_mae"], "baseline_mae": meta["baseline_mae"],
            "trained_on": meta["n_samples"], "trained_at": meta["trained_at"]}
