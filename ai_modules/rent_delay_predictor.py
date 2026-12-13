"""
Rent Delay Predictor
--------------------
Predicts whether a tenant's NEXT payment is likely to be late.

Risk factors (each adds to a risk score 0-100):
  - Late payment history       (0-40)
  - Current outstanding debt   (0-20)
  - Days since last payment    (0-20)
  - Consecutive missed months  (0-20)

Output:
  { risk: int, label: str, color: str, factors: list[str] }
"""
from datetime import date, datetime, timedelta


def predict_delay(tenant_id, db_session=None):
    if db_session is None:
        return {"risk": 50, "label": "Unknown", "color": "gray",
                "factors": ["No DB session"]}

    from models import RentInvoice, PaymentRecord

    try:
        from ai_modules.ml import rent_delay_ml
        ml = rent_delay_ml.predict(tenant_id, db_session)
        if ml:
            return ml
    except Exception:
        pass  # fall back to rules

    today = date.today()
    invoices = db_session.query(RentInvoice).filter_by(tenant_id=tenant_id).all()

    if not invoices:
        return {"risk": 20, "label": "No History", "color": "gray", "factors": []}

    factors = []
    risk = 0

    # ── 1. Late payment rate ──────────────────────────────────────────────────
    paid_invoices = [i for i in invoices if i.is_paid]
    late_count = 0
    for inv in paid_invoices:
        pr = (db_session.query(PaymentRecord)
              .filter_by(invoice_id=inv.id)
              .order_by(PaymentRecord.payment_date)
              .first())
        if pr and pr.payment_date.date() > inv.due_date:
            late_count += 1

    if paid_invoices:
        late_rate = late_count / len(paid_invoices)
        late_risk = round(late_rate * 40)
        risk += late_risk
        if late_rate > 0.5:
            factors.append(f"Paid late {late_count}/{len(paid_invoices)} times")
        elif late_rate > 0.2:
            factors.append(f"Occasional late payments ({late_count})")

    # ── 2. Current outstanding balance ────────────────────────────────────────
    unpaid = [i for i in invoices if not i.is_paid]
    outstanding = sum(i.amount_due for i in unpaid)
    if outstanding > 2000:
        risk += 20
        factors.append(f"${outstanding:.0f} outstanding balance")
    elif outstanding > 500:
        risk += 10
        factors.append(f"${outstanding:.0f} unpaid")
    elif outstanding > 0:
        risk += 5

    # ── 3. Days since last payment ────────────────────────────────────────────
    last_pr = (db_session.query(PaymentRecord)
               .filter_by(tenant_id=tenant_id)
               .order_by(PaymentRecord.payment_date.desc())
               .first())
    if last_pr:
        days_since = (today - last_pr.payment_date.date()).days
        if days_since > 60:
            risk += 20
            factors.append(f"No payment in {days_since} days")
        elif days_since > 35:
            risk += 10
            factors.append(f"Last payment {days_since} days ago")
    else:
        risk += 15
        factors.append("No payments ever recorded")

    # ── 4. Consecutive overdue months ────────────────────────────────────────
    overdue_sorted = sorted(
        [i for i in invoices if not i.is_paid and i.due_date < today],
        key=lambda i: i.due_date,
        reverse=True,
    )
    consecutive = 0
    if overdue_sorted:
        last_due = overdue_sorted[0].due_date
        for inv in overdue_sorted:
            if (last_due - inv.due_date).days <= 35:
                consecutive += 1
                last_due = inv.due_date
            else:
                break
        if consecutive >= 3:
            risk += 20
            factors.append(f"{consecutive} consecutive months overdue")
        elif consecutive >= 2:
            risk += 12
            factors.append(f"{consecutive} overdue months")

    risk = min(risk, 100)

    if risk >= 70:
        label, color = "High Risk", "red"
    elif risk >= 45:
        label, color = "Moderate Risk", "amber"
    elif risk >= 20:
        label, color = "Low Risk", "blue"
    else:
        label, color = "Very Likely On Time", "green"

    return {"risk": risk, "label": label, "color": color, "factors": factors, "method": "rules"}
