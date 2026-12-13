"""Rent-delay classifier: will the NEXT rent payment be late?

One training row per resolved invoice. Features use ONLY that tenant's earlier
invoices (no look-ahead). Label = paid after due date (or still unpaid well past due).
"""
from datetime import date, timedelta

import numpy as np

from .core import load_model, save_model

NAME = "rent_delay"
MIN_ROWS = 150
MIN_PER_CLASS = 15
GRACE_UNPAID_DAYS = 5
FEATURES = ["n_prior", "prior_late_rate", "prior_avg_days_late", "last_days_late",
            "late_streak", "amount_ratio", "month_sin", "month_cos"]


def _hist(prior, amount, due):
    """prior: list of dicts (chronological) with days_late, amount."""
    n = len(prior)
    late = [p["days_late"] > 0 for p in prior]
    streak = 0
    for l in reversed(late):
        if not l:
            break
        streak += 1
    mean_amt = np.mean([p["amount"] for p in prior]) if prior else amount
    m = due.month
    return [
        n,
        (sum(late) / n) if n else 0.0,
        float(np.mean([max(p["days_late"], 0) for p in prior])) if prior else 0.0,
        max(prior[-1]["days_late"], 0) if prior else 0,
        streak,
        (amount / mean_amt) if mean_amt else 1.0,
        np.sin(2 * np.pi * m / 12),
        np.cos(2 * np.pi * m / 12),
    ]


def _tenant_rows(db, tenant_id):
    from models import RentInvoice, PaymentRecord
    today = date.today()
    out = []
    invs = db.query(RentInvoice).filter_by(tenant_id=tenant_id).order_by(RentInvoice.due_date).all()
    for inv in invs:
        pays = [p for p in db.query(PaymentRecord).filter_by(invoice_id=inv.id).all()
                if (getattr(p, "status", None) in (None, "confirmed")) and p.payment_date]
        if pays:
            days_late = (min(p.payment_date for p in pays).date() - inv.due_date).days
            resolved = True
        elif inv.is_paid:
            continue  # paid but no payment record: unknowable timing
        else:
            days_late = (today - inv.due_date).days
            resolved = days_late > GRACE_UNPAID_DAYS
        out.append({"inv": inv, "due": inv.due_date, "amount": float(inv.amount_due or 0),
                    "days_late": days_late, "resolved": resolved})
    return out


def build_dataset(db):
    from models import User
    X, y, dates = [], [], []
    for (tid,) in db.query(User.id).filter(User.role == "tenant").all():
        rows = _tenant_rows(db, tid)
        for i, r in enumerate(rows):
            if not r["resolved"]:
                continue
            prior = [p for p in rows[:i] if p["resolved"]]
            X.append(_hist(prior, r["amount"], r["due"]))
            y.append(int(r["days_late"] > 0))
            dates.append(r["due"])
    return np.array(X, float), np.array(y, int), dates


def train(db):
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.metrics import roc_auc_score, accuracy_score

    X, y, dates = build_dataset(db)
    n = len(y)
    if n < MIN_ROWS or min(y.sum(), n - y.sum()) < MIN_PER_CLASS:
        return {"trained": False, "reason": f"not enough history ({n} resolved invoices, need {MIN_ROWS} "
                f"with at least {MIN_PER_CLASS} on-time and {MIN_PER_CLASS} late)"}
    order = np.argsort(np.array([d.toordinal() for d in dates]))
    X, y = X[order], y[order]
    cut = int(n * 0.8)
    Xtr, ytr, Xte, yte = X[:cut], y[:cut], X[cut:], y[cut:]
    mk = lambda: GradientBoostingClassifier(n_estimators=100, max_depth=2, learning_rate=0.1, random_state=0)
    m = mk().fit(Xtr, ytr)
    base_rate = float(ytr.mean())
    if len(set(yte)) < 2:
        return {"trained": False, "reason": "hold-out has a single class; need more history"}
    auc = float(roc_auc_score(yte, m.predict_proba(Xte)[:, 1]))
    acc = float(accuracy_score(yte, m.predict(Xte)))
    base_acc = float(max(yte.mean(), 1 - yte.mean()))
    if auc < 0.60:
        return {"trained": False, "reason": f"hold-out AUC {auc:.2f} is not better than chance; "
                "keeping rule-based scoring", "auc": auc}
    final = mk().fit(X, y)
    meta = save_model(NAME, final, {
        "n_samples": int(n), "late_rate": float(y.mean()), "features": FEATURES,
        "holdout_auc": round(auc, 3), "holdout_accuracy": round(acc, 3),
        "majority_baseline_accuracy": round(base_acc, 3),
        "importances": dict(zip(FEATURES, map(lambda v: round(float(v), 3), final.feature_importances_))),
    })
    return {"trained": True, **meta}


def predict(tenant_id, db):
    """Return dict or None if no model / no history."""
    model, meta = load_model(NAME)
    if model is None:
        return None
    rows = _tenant_rows(db, tenant_id)
    if not rows:
        return None
    prior = [r for r in rows if r["resolved"]]
    upcoming = next((r for r in reversed(rows) if not r["resolved"]), None)
    amount = upcoming["amount"] if upcoming else rows[-1]["amount"]
    due = upcoming["due"] if upcoming else date.today() + timedelta(days=30)
    feats = _hist(prior, amount, due)
    p = float(model.predict_proba(np.array([feats]))[0, 1])
    risk = int(round(p * 100))
    label, color = (("High Risk", "red") if risk >= 65 else ("Moderate", "amber") if risk >= 40
                    else ("Low Risk", "green"))
    d = dict(zip(FEATURES, feats))
    factors = []
    if d["prior_late_rate"] > 0.3:
        factors.append(f"Paid late {d['prior_late_rate']:.0%} of past invoices")
    if d["late_streak"] >= 2:
        factors.append(f"{int(d['late_streak'])} late payments in a row")
    if d["prior_avg_days_late"] >= 3:
        factors.append(f"Averages {d['prior_avg_days_late']:.0f} days late")
    return {"risk": risk, "label": label, "color": color, "factors": factors,
            "method": "ml", "model_auc": meta["holdout_auc"], "trained_on": meta["n_samples"],
            "trained_at": meta["trained_at"]}
