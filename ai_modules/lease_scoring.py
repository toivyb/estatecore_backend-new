"""
Lease Scoring — rates a tenant's reliability 0-100.

Factors (weighted):
  - Payment punctuality  40 pts  (% of invoices paid on time)
  - Outstanding balance  20 pts  (0 = full marks)
  - Maintenance volume   15 pts  (fewer requests = better)
  - Tenure               15 pts  (longer lease = more stable)
  - Open invoice age     10 pts  (oldest unpaid overdue days)

Score bands:
  85-100  → Excellent  (green)
  65-84   → Good       (blue)
  45-64   → Fair       (amber)
  0-44    → High Risk  (red)
"""
from datetime import date, datetime


def score_lease(tenant_id, db_session=None):
    """
    Returns a dict:
      { score: int, band: str, color: str, breakdown: dict }

    Pass db_session to use real data; omit for a simple dict-based call
    (legacy compat kept for existing callers).
    """
    if db_session is None:
        # Legacy stub path — kept for backward compat
        return {"score": 50, "band": "Fair", "color": "amber",
                "breakdown": {"note": "No DB session — pass db_session for real score"}}

    from models import RentInvoice, PaymentRecord, MaintenanceRequest, Lease

    today = date.today()

    # ── 1. Payment punctuality (40 pts) ──────────────────────────────────────
    invoices = db_session.query(RentInvoice).filter_by(tenant_id=tenant_id).all()
    total_inv = len(invoices)
    if total_inv == 0:
        punct_score = 20  # neutral, no history
    else:
        paid_on_time = 0
        for inv in invoices:
            if not inv.is_paid:
                continue
            # Payment is "on time" if it was recorded before or on the due date
            pr = (db_session.query(PaymentRecord)
                  .filter_by(invoice_id=inv.id)
                  .order_by(PaymentRecord.payment_date)
                  .first())
            if pr and pr.payment_date.date() <= inv.due_date:
                paid_on_time += 1
        paid_inv = sum(1 for i in invoices if i.is_paid)
        rate = paid_on_time / paid_inv if paid_inv else 0
        punct_score = round(rate * 40)

    # ── 2. Outstanding balance (20 pts) ───────────────────────────────────────
    unpaid_total = sum(i.amount_due for i in invoices if not i.is_paid)
    if unpaid_total == 0:
        balance_score = 20
    elif unpaid_total < 500:
        balance_score = 15
    elif unpaid_total < 1500:
        balance_score = 8
    else:
        balance_score = 0

    # ── 3. Maintenance volume (15 pts) ────────────────────────────────────────
    maint_count = (db_session.query(MaintenanceRequest)
                   .filter_by(tenant_id=tenant_id).count())
    if maint_count == 0:
        maint_score = 15
    elif maint_count <= 2:
        maint_score = 12
    elif maint_count <= 5:
        maint_score = 8
    else:
        maint_score = 3

    # ── 4. Tenure (15 pts) ────────────────────────────────────────────────────
    lease = (db_session.query(Lease)
             .filter_by(tenant_id=tenant_id, is_active=True)
             .first())
    if lease:
        months = (today - lease.start_date).days // 30
        if months >= 24:
            tenure_score = 15
        elif months >= 12:
            tenure_score = 12
        elif months >= 6:
            tenure_score = 8
        else:
            tenure_score = 4
    else:
        tenure_score = 0

    # ── 5. Overdue age (10 pts) ───────────────────────────────────────────────
    overdue = [i for i in invoices if not i.is_paid and i.due_date < today]
    if not overdue:
        age_score = 10
    else:
        oldest_days = max((today - i.due_date).days for i in overdue)
        if oldest_days <= 7:
            age_score = 8
        elif oldest_days <= 30:
            age_score = 4
        else:
            age_score = 0

    score = punct_score + balance_score + maint_score + tenure_score + age_score

    if score >= 85:
        band, color = "Excellent", "green"
    elif score >= 65:
        band, color = "Good", "blue"
    elif score >= 45:
        band, color = "Fair", "amber"
    else:
        band, color = "High Risk", "red"

    return {
        "score": score,
        "band":  band,
        "color": color,
        "breakdown": {
            "punctuality":   punct_score,
            "balance":       balance_score,
            "maintenance":   maint_score,
            "tenure":        tenure_score,
            "overdue_age":   age_score,
        },
    }
