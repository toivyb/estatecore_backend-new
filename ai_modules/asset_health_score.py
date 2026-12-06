"""
Asset Health Score
-------------------
Scores a property's overall health 0-100.

Pillars:
  Financial health    35 pts  — collection rate, outstanding debt
  Maintenance burden  30 pts  — open issues, resolution speed
  Occupancy           20 pts  — % units occupied
  Tenant quality      15 pts  — avg lease score of tenants

Output:
  { score: int, grade: str, color: str, pillars: dict, alerts: list[str] }
"""
from datetime import date, datetime, timedelta


def compute_health_score(property_id, db_session=None):
    if db_session is None:
        return {"score": 50, "grade": "C", "color": "amber", "pillars": {}, "alerts": []}

    from models import RentInvoice, PaymentRecord, MaintenanceRequest, Property, User, Lease
    from ai_modules.lease_scoring import score_lease

    today = date.today()
    prop  = db_session.query(Property).get(property_id)
    total_units = prop.units if prop else 1
    alerts = []

    # ── 1. Financial health (35 pts) ─────────────────────────────────────────
    invoices = db_session.query(RentInvoice).filter_by(property_id=property_id).all()
    if not invoices:
        fin_score = 17  # neutral
    else:
        paid    = sum(1 for i in invoices if i.is_paid)
        collect = paid / len(invoices)
        outstanding = sum(i.amount_due for i in invoices if not i.is_paid)
        expected    = sum(i.amount_due for i in invoices)
        leakage     = (outstanding / expected) if expected else 0

        fin_score = round(collect * 25) + round((1 - leakage) * 10)
        fin_score = max(0, min(35, fin_score))

        if collect < 0.7:
            alerts.append(f"⚠️ Only {collect*100:.0f}% of rent collected")
        if outstanding > 5000:
            alerts.append(f"⚠️ ${outstanding:,.0f} outstanding balance")

    # ── 2. Maintenance burden (30 pts) ───────────────────────────────────────
    all_requests = db_session.query(MaintenanceRequest).filter_by(property_id=property_id).all()
    open_reqs    = [r for r in all_requests if r.status in ("Pending", "In Progress")]

    # Avg resolution time for resolved requests (days)
    resolved = [r for r in all_requests if r.status == "Resolved"]
    if resolved:
        avg_days = sum(
            ((r.created_at + timedelta(days=7)) - r.created_at).days  # placeholder — no resolved_at field
            for r in resolved
        ) / len(resolved)
        # Use count-based proxy for now (resolved quickly = good)
        resolution_score = min(10, round(len(resolved) / max(len(all_requests), 1) * 10))
    else:
        resolution_score = 5

    open_ratio = len(open_reqs) / max(total_units, 1)
    if open_ratio >= 1.0:
        maint_score = 0
        alerts.append(f"🚨 {len(open_reqs)} open maintenance requests")
    elif open_ratio >= 0.5:
        maint_score = 10
        alerts.append(f"⚠️ {len(open_reqs)} open requests")
    elif open_ratio >= 0.2:
        maint_score = 17
    else:
        maint_score = 20

    maint_score += resolution_score
    maint_score  = max(0, min(30, maint_score))

    # ── 3. Occupancy (20 pts) ─────────────────────────────────────────────────
    active_leases = db_session.query(Lease).filter_by(
        property_id=property_id, is_active=True
    ).count()
    occupancy_rate = active_leases / max(total_units, 1)
    occ_score = round(occupancy_rate * 20)
    occ_score = max(0, min(20, occ_score))

    if occupancy_rate < 0.7:
        alerts.append(f"📉 Occupancy at {occupancy_rate*100:.0f}%")

    # ── 4. Tenant quality (15 pts) ────────────────────────────────────────────
    tenant_ids = [
        row[0] for row in
        db_session.query(Lease.tenant_id)
        .filter_by(property_id=property_id, is_active=True)
        .all()
    ]
    if tenant_ids:
        scores = [score_lease(tid, db_session)["score"] for tid in tenant_ids]
        avg_tenant = sum(scores) / len(scores)
        tenant_score = round(avg_tenant / 100 * 15)
    else:
        tenant_score = 7  # neutral

    total = fin_score + maint_score + occ_score + tenant_score
    total = max(0, min(100, total))

    if total >= 85:
        grade, color = "A", "green"
    elif total >= 70:
        grade, color = "B", "blue"
    elif total >= 55:
        grade, color = "C", "amber"
    elif total >= 40:
        grade, color = "D", "orange"
    else:
        grade, color = "F", "red"

    return {
        "score": total,
        "grade": grade,
        "color": color,
        "pillars": {
            "financial":    fin_score,
            "maintenance":  maint_score,
            "occupancy":    occ_score,
            "tenant_quality": tenant_score,
        },
        "alerts": alerts,
    }
