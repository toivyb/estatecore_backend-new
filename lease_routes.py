"""
Lease Management Routes (Admin)
---------------------------------
GET  /leases                   — list all leases
POST /leases                   — create a lease
GET  /leases/<id>              — lease detail
PATCH /leases/<id>             — update lease
DELETE /leases/<id>            — deactivate lease
GET  /leases/expiring          — leases expiring in next 30 days (renewal alerts)
"""
from datetime import date, datetime, timedelta

from flask import Blueprint, request, jsonify, abort
from flask_jwt_extended import jwt_required

from extensions import db
from models import Lease, User, Property, Notification
from decorators import get_current_user, org_scope, ensure_org, ADMIN_ROLES

lease_bp = Blueprint("leases", __name__)


def _check_admin():
    user = get_current_user()
    if user.role not in ADMIN_ROLES:
        abort(403)
    return user


def _serialize(lease):
    tenant = User.query.get(lease.tenant_id)
    prop   = Property.query.get(lease.property_id)
    return {
        "id":           lease.id,
        "tenant_id":    lease.tenant_id,
        "tenant_name":  tenant.name  if tenant else None,
        "tenant_email": tenant.email if tenant else None,
        "property_id":  lease.property_id,
        "property":     prop.name    if prop   else None,
        "unit":         lease.unit_number,
        "monthly_rent": lease.monthly_rent,
        "deposit":      lease.deposit_amount,
        "start_date":   lease.start_date.isoformat(),
        "end_date":     lease.end_date.isoformat() if lease.end_date else None,
        "is_active":    lease.is_active,
        "notes":        lease.notes,
        "created_at":   lease.created_at.isoformat(),
    }


@lease_bp.route("/leases", methods=["GET"])
@jwt_required()
def list_leases():
    user = _check_admin()
    active_only = request.args.get("active", "true").lower() == "true"
    q = org_scope(Lease.query, Lease, user)
    if active_only:
        q = q.filter_by(is_active=True)
    leases = q.order_by(Lease.end_date.asc().nullslast()).all()
    return jsonify([_serialize(l) for l in leases])


@lease_bp.route("/leases", methods=["POST"])
@jwt_required()
def create_lease():
    user = _check_admin()
    data = request.get_json() or {}

    from models import Unit
    unit = None
    if data.get("property_id") and data.get("unit_number"):
        unit = Unit.query.filter_by(property_id=data["property_id"], unit_number=str(data["unit_number"])).first()
        if unit and "monthly_rent" not in data:
            data["monthly_rent"] = unit.monthly_rent          # price comes from the unit unless overridden
    required = ["tenant_id", "property_id", "monthly_rent", "start_date"]
    for f in required:
        if f not in data:
            return jsonify({"error": f"{f} required"}), 400
    if unit and Lease.query.filter_by(property_id=unit.property_id, unit_number=unit.unit_number, is_active=True)\
            .filter(Lease.tenant_id != data["tenant_id"]).first():
        return jsonify({"error": "That unit is already occupied", "code": "UNIT_OCCUPIED"}), 409

    # Verify tenant + property belong to same org
    tenant = User.query.get(data["tenant_id"])
    prop   = Property.query.get(data["property_id"])
    if user.role != "super_admin":
        if not tenant or tenant.org_id != user.org_id:
            return jsonify({"error": "Tenant not in your organisation"}), 403
        if not prop or prop.org_id != user.org_id:
            return jsonify({"error": "Property not in your organisation"}), 403

    # Deactivate any existing active lease for this tenant
    old = Lease.query.filter_by(tenant_id=data["tenant_id"], is_active=True).first()
    if old:
        old.is_active = False

    lease = Lease(
        tenant_id      = data["tenant_id"],
        property_id    = data["property_id"],
        unit_number    = data.get("unit_number"),
        monthly_rent   = data["monthly_rent"],
        deposit_amount = data.get("deposit_amount", 0.0),
        start_date     = date.fromisoformat(data["start_date"]),
        end_date       = date.fromisoformat(data["end_date"]) if data.get("end_date") else None,
        is_active      = True,
        notes          = data.get("notes"),
        org_id         = ensure_org(user),
    )
    db.session.add(lease)

    # Welcome notification to tenant
    notif = Notification(
        user_id    = data["tenant_id"],
        title      = "Lease Created",
        body       = (
            f"A new lease has been set up for you starting "
            f"{data['start_date']}. Monthly rent: ${data['monthly_rent']:.2f}."
        ),
        type       = "info",
        is_read    = False,
        created_at = datetime.utcnow(),
    )
    db.session.add(notif)
    db.session.commit()

    return jsonify(_serialize(lease)), 201


@lease_bp.route("/leases/<int:lid>", methods=["GET"])
@jwt_required()
def get_lease(lid):
    user  = _check_admin()
    lease = org_scope(Lease.query, Lease, user).filter_by(id=lid).first_or_404()
    return jsonify(_serialize(lease))


@lease_bp.route("/leases/<int:lid>", methods=["PATCH"])
@jwt_required()
def update_lease(lid):
    user  = _check_admin()
    lease = org_scope(Lease.query, Lease, user).filter_by(id=lid).first_or_404()
    data  = request.get_json() or {}

    if "monthly_rent"   in data: lease.monthly_rent   = data["monthly_rent"]
    if "deposit_amount" in data: lease.deposit_amount = data["deposit_amount"]
    if "unit_number"    in data: lease.unit_number    = data["unit_number"]
    if "end_date"       in data:
        lease.end_date = date.fromisoformat(data["end_date"]) if data["end_date"] else None
    if "notes"          in data: lease.notes          = data["notes"]
    if "is_active"      in data: lease.is_active      = bool(data["is_active"])

    db.session.commit()
    return jsonify(_serialize(lease))


@lease_bp.route("/leases/<int:lid>", methods=["DELETE"])
@jwt_required()
def deactivate_lease(lid):
    user  = _check_admin()
    lease = org_scope(Lease.query, Lease, user).filter_by(id=lid).first_or_404()
    lease.is_active = False
    db.session.commit()
    return jsonify({"msg": "Lease deactivated"})


@lease_bp.route("/leases/expiring", methods=["GET"])
@jwt_required()
def expiring_leases():
    """Return leases expiring within the next 30 days (renewal alert)."""
    user   = _check_admin()
    days   = int(request.args.get("days", 30))
    today  = date.today()
    cutoff = today + timedelta(days=days)

    leases = org_scope(Lease.query, Lease, user).filter(
        Lease.is_active == True,   # noqa: E712
        Lease.end_date  != None,   # noqa: E711
        Lease.end_date  >= today,
        Lease.end_date  <= cutoff,
    ).order_by(Lease.end_date.asc()).all()

    return jsonify([_serialize(l) for l in leases])
