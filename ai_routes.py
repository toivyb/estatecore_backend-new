"""
AI Insights API Routes
-----------------------
Exposes all 7 AI modules as REST endpoints.

GET  /ai/tenant/<id>/lease-score        — Tenant reliability score 0-100
GET  /ai/tenant/<id>/delay-risk         — Late payment prediction
GET  /ai/tenant/<id>/renewal            — Lease renewal recommendation
GET  /ai/property/<id>/health           — Asset health score
GET  /ai/property/<id>/maintenance      — 30-day maintenance forecast
GET  /ai/property/<id>/utility          — Utility cost forecast
GET  /ai/portfolio/leakage              — Revenue leakage scan (all properties)
GET  /ai/property/<id>/leakage          — Revenue leakage scan (one property)
GET  /ai/dashboard                      — All insights for the dashboard panel
"""
from flask import Blueprint, jsonify, request, abort
from flask_jwt_extended import jwt_required, get_jwt_identity
from extensions import db
from models import User, Lease

ai_bp = Blueprint("ai_insights", __name__)

ADMIN_ROLES = {"super_admin", "property_manager", "property_admin"}


def _check_access(allow_tenant_self=False, tenant_id=None):
    uid  = int(get_jwt_identity())
    user = User.query.get_or_404(uid)
    if user.role in ADMIN_ROLES:
        return user
    if allow_tenant_self and user.role == "tenant" and str(uid) == str(tenant_id):
        return user
    abort(403)


# ─── Tenant endpoints ────────────────────────────────────────────────────────

@ai_bp.route("/ai/tenant/<int:tid>/lease-score", methods=["GET"])
@jwt_required()
def tenant_lease_score(tid):
    _check_access(allow_tenant_self=True, tenant_id=tid)
    from ai_modules.lease_scoring import score_lease
    result = score_lease(tid, db.session)
    return jsonify({"tenant_id": tid, **result})


@ai_bp.route("/ai/tenant/<int:tid>/delay-risk", methods=["GET"])
@jwt_required()
def tenant_delay_risk(tid):
    _check_access(allow_tenant_self=True, tenant_id=tid)
    from ai_modules.rent_delay_predictor import predict_delay
    result = predict_delay(tid, db.session)
    return jsonify({"tenant_id": tid, **result})


@ai_bp.route("/ai/tenant/<int:tid>/renewal", methods=["GET"])
@jwt_required()
def tenant_renewal(tid):
    _check_access()
    # Get current rent from active lease
    lease = Lease.query.filter_by(tenant_id=tid, is_active=True).first()
    current_rent = lease.monthly_rent if lease else float(request.args.get("rent", 1000))
    market_rate  = request.args.get("market_rate", type=float)

    from ai_modules.smart_renewal import suggest_renewal
    result = suggest_renewal(tid, current_rent, db.session, market_rate)
    return jsonify({"tenant_id": tid, **result})


# ─── Property endpoints ───────────────────────────────────────────────────────

@ai_bp.route("/ai/property/<int:pid>/health", methods=["GET"])
@jwt_required()
def property_health(pid):
    _check_access()
    from ai_modules.asset_health_score import compute_health_score
    result = compute_health_score(pid, db.session)
    return jsonify({"property_id": pid, **result})


@ai_bp.route("/ai/property/<int:pid>/maintenance", methods=["GET"])
@jwt_required()
def property_maintenance_forecast(pid):
    _check_access()
    from ai_modules.maintenance_forecaster import forecast_maintenance
    result = forecast_maintenance(pid, db.session)
    return jsonify({"property_id": pid, **result})


@ai_bp.route("/ai/property/<int:pid>/utility", methods=["GET"])
@jwt_required()
def property_utility_forecast(pid):
    _check_access()
    from ai_modules.utility_forecast import forecast_utility
    result = forecast_utility(pid, db.session)
    return jsonify({"property_id": pid, **result})


@ai_bp.route("/ai/property/<int:pid>/leakage", methods=["GET"])
@jwt_required()
def property_leakage(pid):
    _check_access()
    from ai_modules.revenue_leakage import detect_leakage
    result = detect_leakage(pid, db.session)
    return jsonify({"property_id": pid, **result})


# ─── Portfolio endpoints ──────────────────────────────────────────────────────

@ai_bp.route("/ai/portfolio/leakage", methods=["GET"])
@jwt_required()
def portfolio_leakage():
    _check_access()
    from ai_modules.revenue_leakage import detect_leakage
    result = detect_leakage(property_id=None, db_session=db.session)
    return jsonify(result)


# ─── Dashboard summary ────────────────────────────────────────────────────────

@ai_bp.route("/ai/dashboard", methods=["GET"])
@jwt_required()
def ai_dashboard():
    """
    Returns a quick AI summary panel for the dashboard.
    Shows: top leakage, highest risk tenants, properties needing attention.
    """
    _check_access()

    from models import Property, User as UserModel, Lease as LeaseModel
    from ai_modules.revenue_leakage   import detect_leakage
    from ai_modules.rent_delay_predictor import predict_delay
    from ai_modules.asset_health_score  import compute_health_score

    # Portfolio leakage (top 3 items)
    leakage = detect_leakage(property_id=None, db_session=db.session)
    top_leakage = leakage["items"][:3]

    # Tenants at risk (top 5 by delay risk)
    tenants = UserModel.query.filter_by(role="tenant").limit(50).all()
    tenant_risks = []
    for t in tenants:
        risk = predict_delay(t.id, db.session)
        if risk["risk"] >= 45:
            tenant_risks.append({
                "tenant_id":   t.id,
                "name":        t.name,
                "risk":        risk["risk"],
                "label":       risk["label"],
                "color":       risk["color"],
            })
    tenant_risks.sort(key=lambda x: x["risk"], reverse=True)
    top_at_risk = tenant_risks[:5]

    # Properties needing attention (health score < 60)
    properties = Property.query.all()
    prop_alerts = []
    for p in properties:
        health = compute_health_score(p.id, db.session)
        if health["score"] < 60:
            prop_alerts.append({
                "property_id": p.id,
                "name":        p.name,
                "score":       health["score"],
                "grade":       health["grade"],
                "alerts":      health["alerts"][:2],
            })
    prop_alerts.sort(key=lambda x: x["score"])

    return jsonify({
        "leakage_summary":   leakage["summary"],
        "total_leakage":     leakage["total_leakage"],
        "top_leakage_items": top_leakage,
        "tenants_at_risk":   top_at_risk,
        "properties_at_risk": prop_alerts,
    })
