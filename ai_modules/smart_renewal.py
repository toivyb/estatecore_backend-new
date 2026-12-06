"""
Smart Renewal Advisor
----------------------
Recommends whether to renew a lease and at what rent.

Decision factors:
  - Tenant lease score         (from lease_scoring)
  - Payment punctuality        (always paid on time?)
  - Maintenance request volume (low = keep them)
  - Market rate estimate       (configurable per property)
  - Lease duration             (long-term = loyalty discount)
  - Outstanding balance        (must be cleared before renewal)

Output:
  {
    recommendation: str,   # "Renew", "Renew with increase", "Review before renewing", "Do not renew"
    suggested_rent: float,
    change_pct: float,
    rationale: list[str],
    color: str,
  }
"""
from datetime import date, timedelta


MARKET_RATE_INCREASE = 0.04   # 4% annual market increase as default


def suggest_renewal(tenant_id, current_rent, db_session=None, market_rate=None):
    if db_session is None:
        return {
            "recommendation": "Unknown",
            "suggested_rent": current_rent,
            "change_pct":     0,
            "rationale":      ["No DB session"],
            "color":          "gray",
        }

    from models import RentInvoice, PaymentRecord, MaintenanceRequest, Lease
    from ai_modules.lease_scoring import score_lease
    from ai_modules.rent_delay_predictor import predict_delay

    today     = date.today()
    rationale = []

    # Get scores
    ls  = score_lease(tenant_id, db_session)
    rd  = predict_delay(tenant_id, db_session)
    tenant_score = ls["score"]
    delay_risk   = rd["risk"]

    # Lease info
    lease = (db_session.query(Lease)
             .filter_by(tenant_id=tenant_id, is_active=True)
             .first())
    months_tenure = 0
    if lease:
        months_tenure = max((today - lease.start_date).days // 30, 0)

    # Outstanding balance
    outstanding = sum(
        i.amount_due for i in
        db_session.query(RentInvoice)
        .filter_by(tenant_id=tenant_id, is_paid=False)
        .all()
    )

    # Maintenance count
    maint_count = (db_session.query(MaintenanceRequest)
                   .filter_by(tenant_id=tenant_id).count())

    # ── Recommendation logic ───────────────────────────────────────────────────

    if outstanding > current_rent:
        recommendation = "Do not renew"
        rationale.append(f"Outstanding balance ${outstanding:.0f} exceeds one month's rent")
        suggested_rent = current_rent
        change_pct     = 0
        color          = "red"

    elif tenant_score >= 80 and delay_risk < 30:
        # Excellent tenant — retain, minimal increase
        increase = MARKET_RATE_INCREASE * 0.5   # loyalty discount
        suggested_rent = round(current_rent * (1 + increase), -1)  # round to nearest $10
        change_pct     = round(increase * 100, 1)
        recommendation = "Renew"
        rationale.append(f"Excellent tenant score ({tenant_score}/100)")
        rationale.append(f"Loyal tenant ({months_tenure} months) — loyalty rate applied")
        color = "green"

    elif tenant_score >= 65 and delay_risk < 50:
        # Good tenant — standard market increase
        increase = MARKET_RATE_INCREASE
        if months_tenure >= 24:
            increase *= 0.75
            rationale.append("Long-term tenant — reduced increase applied")
        suggested_rent = round(current_rent * (1 + increase), -1)
        change_pct     = round(increase * 100, 1)
        recommendation = "Renew with increase"
        rationale.append(f"Good tenant score ({tenant_score}/100)")
        color = "blue"

    elif tenant_score >= 45:
        # Fair tenant — neutral increase but flag for review
        increase = MARKET_RATE_INCREASE * 1.5
        suggested_rent = round(current_rent * (1 + increase), -1)
        change_pct     = round(increase * 100, 1)
        recommendation = "Review before renewing"
        rationale.append(f"Fair tenant score ({tenant_score}/100) — verify payment intention")
        if delay_risk >= 50:
            rationale.append(f"Moderate-high late payment risk ({delay_risk}%)")
        color = "amber"

    else:
        # Poor tenant
        recommendation = "Do not renew"
        rationale.append(f"Low tenant score ({tenant_score}/100)")
        if delay_risk >= 70:
            rationale.append(f"High late payment risk ({delay_risk}%)")
        if maint_count > 8:
            rationale.append(f"Excessive maintenance requests ({maint_count})")
        suggested_rent = current_rent
        change_pct     = 0
        color = "red"

    # Additional context
    if market_rate and suggested_rent > market_rate * 1.1:
        rationale.append(f"⚠️ Suggested rent ${suggested_rent:.0f} exceeds market rate ${market_rate:.0f}")
    if outstanding > 0 and recommendation != "Do not renew":
        rationale.append(f"Note: ${outstanding:.0f} balance must be cleared before renewal")

    return {
        "recommendation": recommendation,
        "suggested_rent": float(suggested_rent),
        "current_rent":   float(current_rent),
        "change_pct":     change_pct,
        "rationale":      rationale,
        "color":          color,
        "tenant_score":   tenant_score,
        "delay_risk":     delay_risk,
    }
