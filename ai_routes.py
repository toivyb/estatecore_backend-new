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
from money import money_round

ai_bp = Blueprint("ai_insights", __name__)

ADMIN_ROLES = {"platform_admin", "super_admin", "property_manager", "property_admin"}


def _check_access(allow_tenant_self=False, tenant_id=None):
    uid  = int(get_jwt_identity())
    user = User.query.get_or_404(uid)
    if user.role in ADMIN_ROLES:
        return user
    if allow_tenant_self and user.role == "tenant" and str(uid) == str(tenant_id):
        return user
    abort(403)


def _same_org(user, org_id):
    if user.role == "platform_admin":
        return True
    return bool(user.org_id) and user.org_id == org_id


def _scope_tenant(user, tid):
    t = User.query.get_or_404(tid)
    if user.role == "tenant":
        return t
    if not _same_org(user, t.org_id):
        abort(404)
    return t


def _scope_property(user, pid):
    from models import Property
    p = Property.query.get_or_404(pid)
    if not _same_org(user, p.org_id):
        abort(404)
    from decorators import visible_property_ids
    if user.role != "platform_admin" and p.id not in visible_property_ids(user):
        abort(404)
    return p


def _org_properties(user):
    from models import Property
    if user.role == "platform_admin":
        return Property.query.all()
    from decorators import visible_property_ids
    ids = visible_property_ids(user)
    return Property.query.filter(Property.id.in_(ids)).all() if ids else []


def _org_tenants(user, limit=None):
    q = User.query.filter_by(role="tenant")
    if user.role != "platform_admin":
        if not user.org_id:
            return []
        q = q.filter_by(org_id=user.org_id)
    return q.limit(limit).all() if limit else q.all()


def _leakage_for(user):
    from ai_modules.revenue_leakage import detect_leakage
    if user.role == "platform_admin":
        return detect_leakage(property_id=None, db_session=db.session)
    items = []
    for p in _org_properties(user):
        items.extend(detect_leakage(p.id, db.session)["items"])
    items.sort(key=lambda x: x["amount"], reverse=True)
    total = money_round(sum(i["amount"] for i in items))
    summary = ("No revenue leakage detected" if total == 0 else
               f"Minor leakage detected: ${total:,.2f}" if total < 1000 else
               f"Significant leakage: ${total:,.2f}" if total < 5000 else
               f"Critical leakage: ${total:,.2f}")
    return {"total_leakage": total, "items": items, "summary": summary}


# ─── Tenant endpoints ────────────────────────────────────────────────────────

@ai_bp.route("/ai/tenant/<int:tid>/lease-score", methods=["GET"])
@jwt_required()
def tenant_lease_score(tid):
    _u = _check_access(allow_tenant_self=True, tenant_id=tid)
    _scope_tenant(_u, tid)
    from ai_modules.lease_scoring import score_lease
    result = score_lease(tid, db.session)
    return jsonify({"tenant_id": tid, **result})


@ai_bp.route("/ai/tenant/<int:tid>/delay-risk", methods=["GET"])
@jwt_required()
def tenant_delay_risk(tid):
    _u = _check_access(allow_tenant_self=True, tenant_id=tid)
    _scope_tenant(_u, tid)
    from ai_modules.rent_delay_predictor import predict_delay
    result = predict_delay(tid, db.session)
    return jsonify({"tenant_id": tid, **result})


@ai_bp.route("/ai/tenant/<int:tid>/renewal", methods=["GET"])
@jwt_required()
def tenant_renewal(tid):
    _scope_tenant(_check_access(), tid)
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
    _scope_property(_check_access(), pid)
    from ai_modules.asset_health_score import compute_health_score
    result = compute_health_score(pid, db.session)
    return jsonify({"property_id": pid, **result})


@ai_bp.route("/ai/property/<int:pid>/maintenance", methods=["GET"])
@jwt_required()
def property_maintenance_forecast(pid):
    _scope_property(_check_access(), pid)
    from ai_modules.maintenance_forecaster import forecast_maintenance
    result = forecast_maintenance(pid, db.session)
    return jsonify({"property_id": pid, **result})


@ai_bp.route("/ai/property/<int:pid>/utility", methods=["GET"])
@jwt_required()
def property_utility_forecast(pid):
    _scope_property(_check_access(), pid)
    from ai_modules.utility_forecast import forecast_utility
    result = forecast_utility(pid, db.session)
    return jsonify({"property_id": pid, **result})


@ai_bp.route("/ai/property/<int:pid>/leakage", methods=["GET"])
@jwt_required()
def property_leakage(pid):
    _scope_property(_check_access(), pid)
    from ai_modules.revenue_leakage import detect_leakage
    result = detect_leakage(pid, db.session)
    return jsonify({"property_id": pid, **result})


# ─── Portfolio endpoints ──────────────────────────────────────────────────────

@ai_bp.route("/ai/portfolio/leakage", methods=["GET"])
@jwt_required()
def portfolio_leakage():
    return jsonify(_leakage_for(_check_access()))


@ai_bp.route("/ai/portfolio/anomalies", methods=["GET"])
@jwt_required()
def portfolio_anomalies():
    """Unsupervised billing anomaly scan (IsolationForest). Review candidates, not proof of loss."""
    user = _check_access()
    from models import RentInvoice
    from decorators import org_scope
    from ai_modules.ml import anomaly_ml
    invoices = org_scope(RentInvoice.query, RentInvoice, user).all()
    result = anomaly_ml.detect(db.session, invoices)
    if result is None:
        return jsonify({"method": "none", "items": [],
                        "message": "Anomaly model not trained yet (needs 100+ invoices)."})
    return jsonify(result)


# ─── Model management ─────────────────────────────────────────────────────────

@ai_bp.route("/ai/models", methods=["GET"])
@jwt_required()
def ml_models_status():
    """What is actually machine-learned vs rule-based, with hold-out metrics."""
    _check_access()
    from ai_modules.ml.core import status
    return jsonify({"models": status(),
                    "rule_based_only": ["lease_score", "asset_health", "utility_forecast", "renewal"]})


@ai_bp.route("/ai/models/train", methods=["POST"])
@jwt_required()
def ml_models_train():
    """Train now (super_admin only). Models are saved only if they beat a baseline on hold-out."""
    user = _check_access()
    if user.role != "platform_admin":
        abort(403)
    from ai_modules.ml import rent_delay_ml, maintenance_ml, anomaly_ml
    return jsonify({
        "rent_delay":  rent_delay_ml.train(db.session),
        "maintenance": maintenance_ml.train(db.session),
        "anomaly":     anomaly_ml.train(db.session),
    })


# ─── Dashboard summary ────────────────────────────────────────────────────────

@ai_bp.route("/ai/dashboard", methods=["GET"])
@jwt_required()
def ai_dashboard():
    """
    Returns a quick AI summary panel for the dashboard.
    Shows: top leakage, highest risk tenants, properties needing attention.
    """
    _u = _check_access()

    from models import Property, User as UserModel, Lease as LeaseModel
    from ai_modules.rent_delay_predictor import predict_delay
    from ai_modules.asset_health_score  import compute_health_score

    # Portfolio leakage (top 3 items)
    leakage = _leakage_for(_u)
    top_leakage = leakage["items"][:3]

    # Tenants at risk (top 5 by delay risk)
    tenants = _org_tenants(_u, limit=50)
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
    properties = _org_properties(_u)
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
