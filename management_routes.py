"""
Management CRUD Routes
-----------------------
Full REST API for the three resource types that mobile screens need.

Properties  — /properties
Tenants     — /tenants
Maintenance — /maintenance   (admin view + status updates)
Invoices    — /invoices      (admin create + list)

All routes require a valid JWT.  Write operations require an admin role.
Queries are automatically scoped to the caller's org_id (super_admin sees all).
"""
from datetime import datetime

from flask import Blueprint, request, jsonify, abort
from flask_jwt_extended import jwt_required

from extensions import db
from models import (
    User, Property, Lease, RentInvoice, MaintenanceRequest, Notification,
)
from decorators import admin_required, get_current_user, org_scope, ADMIN_ROLES

mgmt_bp = Blueprint("management", __name__)


# ═══════════════════════════════════════════════════════════════════
# PROPERTIES
# ═══════════════════════════════════════════════════════════════════

@mgmt_bp.route("/properties", methods=["GET"])
@jwt_required()
def list_properties():
    user = get_current_user()
    props = org_scope(Property.query, Property, user).order_by(Property.name).all()
    return jsonify([_property_dict(p) for p in props])


@mgmt_bp.route("/properties/<int:pid>", methods=["GET"])
@jwt_required()
def get_property(pid):
    user = get_current_user()
    prop = org_scope(Property.query, Property, user).filter_by(id=pid).first_or_404()
    # Include current occupancy info
    active_leases = Lease.query.filter_by(property_id=prop.id, is_active=True).count()
    return jsonify({**_property_dict(prop), "occupied_units": active_leases})


@mgmt_bp.route("/properties", methods=["POST"])
@jwt_required()
@admin_required
def create_property():
    user = get_current_user()
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400

    prop = Property(
        name    = name,
        address = data.get("address", "").strip() or None,
        units   = int(data.get("units", 1)),
        org_id  = user.org_id,
    )
    db.session.add(prop)
    db.session.commit()
    return jsonify(_property_dict(prop)), 201


@mgmt_bp.route("/properties/<int:pid>", methods=["PUT", "PATCH"])
@jwt_required()
@admin_required
def update_property(pid):
    user = get_current_user()
    prop = org_scope(Property.query, Property, user).filter_by(id=pid).first_or_404()
    data = request.get_json() or {}

    if "name" in data:
        prop.name = data["name"].strip()
    if "address" in data:
        prop.address = data["address"].strip() or None
    if "units" in data:
        prop.units = int(data["units"])

    db.session.commit()
    return jsonify(_property_dict(prop))


@mgmt_bp.route("/properties/<int:pid>", methods=["DELETE"])
@jwt_required()
@admin_required
def delete_property(pid):
    user = get_current_user()
    prop = org_scope(Property.query, Property, user).filter_by(id=pid).first_or_404()
    db.session.delete(prop)
    db.session.commit()
    return jsonify({"msg": f"Property {pid} deleted"}), 200


def _property_dict(p):
    return {
        "id":         p.id,
        "name":       p.name,
        "address":    p.address,
        "units":      p.units,
        "org_id":     p.org_id,
        "created_at": p.created_at.isoformat(),
    }


# ═══════════════════════════════════════════════════════════════════
# TENANTS
# ═══════════════════════════════════════════════════════════════════

@mgmt_bp.route("/tenants", methods=["GET"])
@jwt_required()
@admin_required
def list_tenants():
    user = get_current_user()
    tenants = org_scope(
        User.query.filter_by(role="tenant"),
        User,
        user,
    ).order_by(User.name).all()
    return jsonify([_tenant_dict(t) for t in tenants])


@mgmt_bp.route("/tenants/<int:tid>", methods=["GET"])
@jwt_required()
@admin_required
def get_tenant(tid):
    user = get_current_user()
    tenant = org_scope(
        User.query.filter_by(role="tenant"),
        User,
        user,
    ).filter_by(id=tid).first_or_404()

    lease = Lease.query.filter_by(tenant_id=tenant.id, is_active=True).first()
    unpaid = RentInvoice.query.filter_by(tenant_id=tenant.id, is_paid=False).count()
    open_maint = MaintenanceRequest.query.filter(
        MaintenanceRequest.tenant_id == tenant.id,
        MaintenanceRequest.status.in_(["Pending", "In Progress"]),
    ).count()

    return jsonify({
        **_tenant_dict(tenant),
        "active_lease": {
            "id":           lease.id,
            "unit":         lease.unit_number,
            "property_id":  lease.property_id,
            "monthly_rent": lease.monthly_rent,
            "start_date":   lease.start_date.isoformat(),
            "end_date":     lease.end_date.isoformat() if lease.end_date else None,
        } if lease else None,
        "unpaid_invoices":   unpaid,
        "open_maintenance":  open_maint,
    })


@mgmt_bp.route("/tenants", methods=["POST"])
@jwt_required()
@admin_required
def create_tenant():
    """
    Create a tenant user account.
    Body: { name, email, password, plate (opt) }
    """
    user = get_current_user()
    data = request.get_json() or {}

    name     = (data.get("name") or "").strip()
    email    = (data.get("email") or "").strip().lower()
    password = data.get("password", "")

    if not name or not email or not password:
        return jsonify({"error": "name, email and password are required"}), 400

    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Email already registered"}), 409

    tenant = User(
        name   = name,
        email  = email,
        role   = "tenant",
        plate  = data.get("plate", "").strip() or None,
        org_id = user.org_id,
    )
    tenant.set_password(password)
    db.session.add(tenant)
    db.session.commit()
    return jsonify(_tenant_dict(tenant)), 201


@mgmt_bp.route("/tenants/<int:tid>", methods=["PUT", "PATCH"])
@jwt_required()
@admin_required
def update_tenant(tid):
    user = get_current_user()
    tenant = org_scope(
        User.query.filter_by(role="tenant"),
        User,
        user,
    ).filter_by(id=tid).first_or_404()

    data = request.get_json() or {}
    if "name" in data:
        tenant.name = data["name"].strip()
    if "plate" in data:
        tenant.plate = data["plate"].strip() or None
    if "email" in data:
        new_email = data["email"].strip().lower()
        conflict = User.query.filter(User.email == new_email, User.id != tid).first()
        if conflict:
            return jsonify({"error": "Email already in use"}), 409
        tenant.email = new_email
    if "password" in data and data["password"]:
        tenant.set_password(data["password"])

    db.session.commit()
    return jsonify(_tenant_dict(tenant))


@mgmt_bp.route("/tenants/<int:tid>", methods=["DELETE"])
@jwt_required()
@admin_required
def delete_tenant(tid):
    user = get_current_user()
    tenant = org_scope(
        User.query.filter_by(role="tenant"),
        User,
        user,
    ).filter_by(id=tid).first_or_404()
    db.session.delete(tenant)
    db.session.commit()
    return jsonify({"msg": f"Tenant {tid} deleted"}), 200


def _tenant_dict(t):
    return {
        "id":         t.id,
        "name":       t.name,
        "email":      t.email,
        "plate":      t.plate,
        "role":       t.role,
        "org_id":     t.org_id,
        "created_at": t.created_at.isoformat(),
    }


# ═══════════════════════════════════════════════════════════════════
# MAINTENANCE (admin view)
# ═══════════════════════════════════════════════════════════════════

@mgmt_bp.route("/maintenance", methods=["GET"])
@jwt_required()
@admin_required
def list_maintenance():
    """
    List all maintenance requests across the org.
    Query params: status=Pending|In Progress|Resolved  property_id=N
    """
    user   = get_current_user()
    q      = MaintenanceRequest.query

    # Scope to org via property.  Non-super-admin with no org_id sees nothing.
    if user.role != "super_admin":
        if not user.org_id:
            return jsonify([])
        prop_ids = [
            p.id for p in Property.query.filter_by(org_id=user.org_id).all()
        ]
        q = q.filter(MaintenanceRequest.property_id.in_(prop_ids))

    # Optional filters
    status_f = request.args.get("status")
    prop_f   = request.args.get("property_id")
    if status_f:
        q = q.filter(MaintenanceRequest.status == status_f)
    if prop_f:
        q = q.filter(MaintenanceRequest.property_id == int(prop_f))

    reqs = q.order_by(MaintenanceRequest.created_at.desc()).limit(200).all()
    return jsonify([_maint_dict(r) for r in reqs])


@mgmt_bp.route("/maintenance/<int:rid>", methods=["GET"])
@jwt_required()
@admin_required
def get_maintenance(rid):
    req = _maint_scoped(rid)
    return jsonify(_maint_dict(req))


@mgmt_bp.route("/maintenance/<int:rid>/status", methods=["PATCH"])
@jwt_required()
@admin_required
def update_maintenance_status(rid):
    """
    Body: { "status": "In Progress" | "Resolved" | "Pending", "note": str (opt) }
    """
    req    = _maint_scoped(rid)
    data   = request.get_json() or {}
    status = data.get("status", "").strip()

    allowed = {"Pending", "In Progress", "Resolved", "Cancelled"}
    if status not in allowed:
        return jsonify({"error": f"status must be one of {sorted(allowed)}"}), 400

    req.status = status
    db.session.commit()

    # Notify the tenant
    note = data.get("note", "")
    body = f"Your maintenance request '{req.title}' status changed to {status}."
    if note:
        body += f" Note: {note}"
    notif = Notification(
        user_id    = req.tenant_id,
        title      = f"Maintenance Update — {status}",
        body       = body,
        type       = "maintenance",
        is_read    = False,
        created_at = datetime.utcnow(),
    )
    db.session.add(notif)
    db.session.commit()

    return jsonify(_maint_dict(req))


def _maint_scoped(rid):
    """Return MaintenanceRequest owned by caller's org, or 404."""
    user = get_current_user()
    req  = MaintenanceRequest.query.get_or_404(rid)
    if user.role != "super_admin":
        if not user.org_id:
            abort(404)  # unassigned admin cannot access any maintenance request
        prop = Property.query.get(req.property_id)
        if not prop or prop.org_id != user.org_id:
            abort(404)
    return req


def _maint_dict(r):
    return {
        "id":          r.id,
        "tenant_id":   r.tenant_id,
        "property_id": r.property_id,
        "title":       r.title,
        "description": r.description,
        "status":      r.status,
        "photo_url":   r.photo_url,
        "created_at":  r.created_at.isoformat(),
    }


# ═══════════════════════════════════════════════════════════════════
# INVOICES (admin create + list)
# ═══════════════════════════════════════════════════════════════════

@mgmt_bp.route("/invoices", methods=["GET"])
@jwt_required()
@admin_required
def list_invoices():
    """
    List invoices scoped to the caller's org.
    Query params: tenant_id=N  paid=true|false  property_id=N
    """
    user = get_current_user()
    q    = org_scope(RentInvoice.query, RentInvoice, user)

    tenant_f   = request.args.get("tenant_id")
    paid_f     = request.args.get("paid")
    property_f = request.args.get("property_id")

    if tenant_f:
        q = q.filter(RentInvoice.tenant_id == int(tenant_f))
    if paid_f is not None:
        q = q.filter(RentInvoice.is_paid == (paid_f.lower() == "true"))
    if property_f:
        q = q.filter(RentInvoice.property_id == int(property_f))

    invs = q.order_by(RentInvoice.due_date.desc()).limit(200).all()
    return jsonify([_invoice_dict(i) for i in invs])


@mgmt_bp.route("/invoices", methods=["POST"])
@jwt_required()
@admin_required
def create_invoice():
    """
    Body: { tenant_id, property_id, amount_due, due_date (YYYY-MM-DD) }
    """
    user = get_current_user()
    data = request.get_json() or {}

    tenant_id   = data.get("tenant_id")
    property_id = data.get("property_id")
    amount_due  = data.get("amount_due")
    due_date_s  = data.get("due_date")

    if not all([tenant_id, property_id, amount_due, due_date_s]):
        return jsonify({"error": "tenant_id, property_id, amount_due, due_date required"}), 400

    try:
        due_date = datetime.strptime(due_date_s, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"error": "due_date must be YYYY-MM-DD"}), 400

    # Verify tenant belongs to same org
    tenant = User.query.get(tenant_id)
    if not tenant or (user.role != "super_admin" and tenant.org_id != user.org_id):
        return jsonify({"error": "Tenant not found in your organisation"}), 404

    prop = Property.query.get(property_id)
    if not prop or (user.role != "super_admin" and prop.org_id != user.org_id):
        return jsonify({"error": "Property not found in your organisation"}), 404

    inv = RentInvoice(
        tenant_id   = tenant_id,
        property_id = property_id,
        amount_due  = float(amount_due),
        due_date    = due_date,
        org_id      = user.org_id,
    )
    db.session.add(inv)
    db.session.commit()
    return jsonify(_invoice_dict(inv)), 201


@mgmt_bp.route("/invoices/<int:iid>", methods=["PATCH"])
@jwt_required()
@admin_required
def mark_invoice_paid(iid):
    """Admin override to mark an invoice paid (e.g. after bank transfer confirmed)."""
    user = get_current_user()
    inv  = org_scope(RentInvoice.query, RentInvoice, user).filter_by(id=iid).first_or_404()
    inv.is_paid = True
    db.session.commit()
    return jsonify(_invoice_dict(inv))


def _invoice_dict(i):
    return {
        "id":          i.id,
        "tenant_id":   i.tenant_id,
        "property_id": i.property_id,
        "amount_due":  i.amount_due,
        "due_date":    i.due_date.isoformat(),
        "is_paid":     i.is_paid,
        "org_id":      i.org_id,
        "created_at":  i.created_at.isoformat(),
    }
