"""Billing anomaly detector (unsupervised IsolationForest).

Flags invoices whose amount, rent ratio, lateness or collected-vs-billed ratio is
unusual relative to the rest of the portfolio. It surfaces candidates to review,
it does not prove a loss. There is no ground truth, so no accuracy is claimed.
"""
from datetime import date

import numpy as np

from .core import load_model, save_model

NAME = "anomaly"
MIN_ROWS = 100
FEATURES = ["amount_due", "rent_ratio", "days_late", "collected_ratio"]


def _rows(db, invoices):
    from models import Lease, PaymentRecord
    today = date.today()
    out = []
    for inv in invoices:
        lease = db.query(Lease).filter_by(tenant_id=inv.tenant_id, property_id=inv.property_id).first()
        paid = sum(p.amount_paid or 0 for p in db.query(PaymentRecord).filter_by(invoice_id=inv.id).all()
                   if getattr(p, "status", None) in (None, "confirmed"))
        due = float(inv.amount_due or 0)
        rent = float(lease.monthly_rent) if lease and lease.monthly_rent else None
        late = max((today - inv.due_date).days, 0) if not inv.is_paid else 0
        out.append((inv, [due, (due / rent) if rent else 1.0, late, (paid / due) if due else 1.0]))
    return out


def train(db):
    from sklearn.ensemble import IsolationForest
    from models import RentInvoice
    rows = _rows(db, db.query(RentInvoice).all())
    if len(rows) < MIN_ROWS:
        return {"trained": False, "reason": f"not enough invoices ({len(rows)}, need {MIN_ROWS})"}
    X = np.array([f for _, f in rows], float)
    m = IsolationForest(n_estimators=200, contamination=0.03, random_state=0).fit(X)
    meta = save_model(NAME, m, {"n_samples": len(rows), "features": FEATURES,
                                "mean": X.mean(0).tolist(), "std": (X.std(0) + 1e-9).tolist(),
                                "note": "unsupervised; flags are review candidates"})
    return {"trained": True, **meta}


def detect(db, invoices, limit=20):
    model, meta = load_model(NAME)
    if model is None:
        return None
    rows = _rows(db, invoices)
    if not rows:
        return {"items": [], "method": "ml"}
    X = np.array([f for _, f in rows], float)
    pred = model.predict(X)
    score = model.score_samples(X)
    mean, std = np.array(meta["mean"]), np.array(meta["std"])
    items = []
    for (inv, f), p, s in zip(rows, pred, score):
        if p != -1:
            continue
        z = (np.array(f) - mean) / std
        k = int(np.argmax(np.abs(z)))
        items.append({"invoice_id": inv.id, "tenant_id": inv.tenant_id, "property_id": inv.property_id,
                      "amount_due": f[0], "anomaly_score": round(float(-s), 3),
                      "reason": f"Unusual {FEATURES[k].replace('_', ' ')} ({f[k]:.2f} vs typical {mean[k]:.2f})"})
    items.sort(key=lambda i: -i["anomaly_score"])
    return {"items": items[:limit], "flagged": len(items), "scanned": len(rows), "method": "ml",
            "trained_at": meta["trained_at"]}
