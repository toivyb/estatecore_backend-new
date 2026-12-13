"""
Maintenance Forecaster
-----------------------
Forecasts a property's maintenance load for the coming 30 days.

Uses:
  - Historical request rate (requests per 30 days over last 6 months)
  - Current open/in-progress requests
  - Seasonal spike patterns (summer A/C, winter heating)
  - Property size (units)

Output:
  {
    expected_requests: int,
    risk_level: str,       # Low / Moderate / High / Critical
    color: str,
    open_now: int,
    avg_monthly: float,
    recommendations: list[str]
  }
"""
from datetime import date, datetime, timedelta
from collections import defaultdict


def forecast_maintenance(property_id, db_session=None):
    if db_session is None:
        return {"expected_requests": 0, "risk_level": "Unknown", "color": "gray",
                "open_now": 0, "avg_monthly": 0.0, "recommendations": []}

    from models import MaintenanceRequest, Property

    today = date.today()
    prop = db_session.query(Property).get(property_id)
    units = prop.units if prop else 1

    # ── Historical rate (last 180 days) ───────────────────────────────────────
    since = today - timedelta(days=180)
    historical = (
        db_session.query(MaintenanceRequest)
        .filter(
            MaintenanceRequest.property_id == property_id,
            MaintenanceRequest.created_at >= datetime.combine(since, datetime.min.time()),
        )
        .all()
    )

    # Group by month
    monthly_counts = defaultdict(int)
    for req in historical:
        key = req.created_at.strftime("%Y-%m")
        monthly_counts[key] += 1

    avg_monthly = (sum(monthly_counts.values()) / 6) if monthly_counts else 0

    # ── Open requests now ─────────────────────────────────────────────────────
    open_now = (
        db_session.query(MaintenanceRequest)
        .filter(
            MaintenanceRequest.property_id == property_id,
            MaintenanceRequest.status.in_(["Pending", "In Progress"]),
        )
        .count()
    )

    # ── Seasonal multiplier ───────────────────────────────────────────────────
    month = today.month
    if month in (6, 7, 8):       # Summer — A/C, pest control
        seasonal = 1.3
    elif month in (12, 1, 2):    # Winter — heating, pipes
        seasonal = 1.25
    elif month in (3, 4):        # Spring — inspections
        seasonal = 1.1
    else:
        seasonal = 1.0

    # ── Forecast ──────────────────────────────────────────────────────────────
    base = max(avg_monthly * seasonal, open_now)
    # Scale by property size (1 unit baseline)
    size_factor = max(1, units / 10)
    expected = round(base * size_factor)

    recommendations = []

    if open_now > 5:
        recommendations.append(f"⚠️ {open_now} requests currently open — prioritise resolution")
    if avg_monthly > units * 0.5:
        recommendations.append("High request rate per unit — consider preventive inspection")
    if month in (11, 12):
        recommendations.append("Schedule heating system check before deep winter")
    if month in (5, 6):
        recommendations.append("Schedule A/C servicing and pest control before summer peak")
    if not recommendations:
        recommendations.append("Maintenance load looks normal — no action needed")

    # ── Risk level ────────────────────────────────────────────────────────────
    per_unit = expected / max(units, 1)
    if per_unit >= 1.5 or open_now >= 8:
        risk, color = "Critical", "red"
    elif per_unit >= 0.8 or open_now >= 4:
        risk, color = "High", "amber"
    elif per_unit >= 0.3:
        risk, color = "Moderate", "blue"
    else:
        risk, color = "Low", "green"

    ml = None
    try:
        from ai_modules.ml import maintenance_ml
        ml = maintenance_ml.predict(property_id, db_session)
    except Exception:
        ml = None
    if ml:
        expected = ml["expected_requests"]
        per_unit = expected / max(units, 1)
        if per_unit >= 1.5 or open_now >= 8:
            risk, color = "Critical", "red"
        elif per_unit >= 0.8 or open_now >= 4:
            risk, color = "High", "amber"
        elif per_unit >= 0.3:
            risk, color = "Moderate", "blue"
        else:
            risk, color = "Low", "green"

    return {
        **({k: ml[k] for k in ("method", "model_mae", "baseline_mae", "trained_on", "trained_at")} if ml else {}),
        "expected_requests": expected,
        "risk_level":        risk,
        "color":             color,
        "open_now":          open_now,
        "avg_monthly":       round(avg_monthly, 1),
        "seasonal_factor":   seasonal,
        "recommendations":   recommendations,
        **({} if ml else {"method": "rules"}),
    }
