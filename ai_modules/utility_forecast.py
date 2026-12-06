"""
Utility Forecast
-----------------
Forecasts expected utility cost for the next billing cycle.

Factors:
  - Season / month               (summer A/C, winter heating spikes)
  - Property size (units)        (scales linearly)
  - Historical maintenance issues (HVAC, plumbing = higher utility risk)
  - Occupancy rate               (more tenants = more consumption)

Output:
  {
    forecast_amount:  float,   # $ estimate for next month
    baseline_per_unit: float,
    multiplier:       float,
    risk_level:       str,     # Normal / Elevated / High
    breakdown:        dict,
    tips:             list[str]
  }
"""
from datetime import date, datetime, timedelta


# Monthly baseline cost per unit ($) — adjust to your market
BASELINE_PER_UNIT = {
    1:  85,   # Jan
    2:  80,
    3:  70,
    4:  65,
    5:  70,
    6:  90,   # Summer A/C
    7:  100,
    8:  100,
    9:  85,
    10: 70,
    11: 80,
    12: 90,   # Winter heating
}


def forecast_utility(property_id, db_session=None):
    if db_session is None:
        return {"forecast_amount": 0, "risk_level": "Unknown",
                "baseline_per_unit": 0, "multiplier": 1.0, "breakdown": {}, "tips": []}

    from models import Property, Lease, MaintenanceRequest

    today  = date.today()
    prop   = db_session.query(Property).get(property_id)
    if not prop:
        return {"forecast_amount": 0, "risk_level": "Unknown", "breakdown": {}, "tips": []}

    units = max(prop.units, 1)
    month = today.month

    # ── Base cost ─────────────────────────────────────────────────────────────
    baseline = BASELINE_PER_UNIT.get(month, 80)

    # ── Occupancy multiplier ──────────────────────────────────────────────────
    active_leases = db_session.query(Lease).filter_by(
        property_id=property_id, is_active=True
    ).count()
    occupancy_rate = active_leases / units
    # Full occupancy = full baseline; vacancy reduces consumption slightly
    occ_factor = 0.6 + (occupancy_rate * 0.4)  # 60-100% of baseline

    # ── Maintenance risk factor ───────────────────────────────────────────────
    # Recent HVAC/plumbing issues inflate utility costs
    since = today - timedelta(days=60)
    hvac_keywords = ["hvac", "heat", "air condition", "ac", "furnace",
                     "boiler", "water heater", "plumbing", "leak", "pipe"]
    recent_issues = db_session.query(MaintenanceRequest).filter(
        MaintenanceRequest.property_id == property_id,
        MaintenanceRequest.created_at  >= datetime.combine(since, datetime.min.time()),
        MaintenanceRequest.status.in_(["Pending", "In Progress"]),
    ).all()

    hvac_count = sum(
        1 for r in recent_issues
        if any(kw in (r.title or "").lower() or kw in (r.description or "").lower()
               for kw in hvac_keywords)
    )

    maint_factor = 1.0
    if hvac_count >= 3:
        maint_factor = 1.3
    elif hvac_count >= 1:
        maint_factor = 1.15

    # ── Seasonal spike ────────────────────────────────────────────────────────
    if month in (7, 8, 1, 2):
        seasonal_note = "Peak season" if month in (7, 8) else "Winter peak"
    else:
        seasonal_note = None

    # ── Forecast ──────────────────────────────────────────────────────────────
    total_multiplier = occ_factor * maint_factor
    forecast = round(baseline * units * total_multiplier, 2)

    tips = []
    if hvac_count > 0:
        tips.append(f"🔧 {hvac_count} open HVAC/plumbing issue(s) may increase costs")
    if month in (6, 7, 8):
        tips.append("☀️ Summer — ensure A/C units are serviced to avoid overuse")
    if month in (12, 1, 2):
        tips.append("❄️ Winter — check insulation and heating efficiency")
    if occupancy_rate < 0.6:
        tips.append("Low occupancy — consider shutting off utilities in vacant units")
    if not tips:
        tips.append("✅ No utility concerns this cycle")

    # ── Risk level ────────────────────────────────────────────────────────────
    if total_multiplier >= 1.25:
        risk = "High"
    elif total_multiplier >= 1.1:
        risk = "Elevated"
    else:
        risk = "Normal"

    return {
        "forecast_amount":   forecast,
        "baseline_per_unit": baseline,
        "multiplier":        round(total_multiplier, 2),
        "risk_level":        risk,
        "breakdown": {
            "units":           units,
            "occupancy_rate":  round(occupancy_rate, 2),
            "occ_factor":      round(occ_factor, 2),
            "hvac_issues":     hvac_count,
            "maint_factor":    maint_factor,
            "seasonal_note":   seasonal_note or "Normal",
        },
        "tips": tips,
    }
