"""Units: the rentable spaces inside a property, each with its own rent, and who lives in them."""
from datetime import date, datetime

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required
from sqlalchemy.exc import IntegrityError

from decorators import admin_required, get_current_user, org_scope, ensure_org
from extensions import db
from models import Property, Unit, Lease, User, Notification

units_bp = Blueprint("units", __name__)


def _active_lease(unit):
    return Lease.query.filter_by(property_id=unit.property_id, unit_number=unit.unit_number, is_active=True).first()


def _pending_lease(unit):
    """A lease that reserves the unit but is not signed yet."""
    return Lease.query.filter_by(property_id=unit.property_id, unit_number=unit.unit_number, status="pending_signature").first()


def unit_dict(u, lease=None, pending=None):
    lease = lease if lease is not None else _active_lease(u)
    if pending is None and lease is None:
        pending = _pending_lease(u)
    tenant = User.query.get(lease.tenant_id) if lease else (User.query.get(pending.tenant_id) if pending else None)
    return {
        "reserved": pending is not None, "pending_lease_id": pending.id if pending else None,
        "id": u.id, "property_id": u.property_id, "unit_number": u.unit_number,
        "monthly_rent": float(u.monthly_rent or 0), "bedrooms": u.bedrooms, "bathrooms": u.bathrooms, "sqft": u.sqft,
        "occupied": lease is not None,
        "tenant_id": tenant.id if tenant else None, "tenant_name": tenant.name if tenant else None,
        "lease_id": lease.id if lease else (pending.id if pending else None),
        "lease_rent": float(lease.monthly_rent) if lease else None,
    }


def _sync_count(prop):
    prop.units = Unit.query.filter_by(property_id=prop.id).count()


def _num(data, key, cast, allow_none=True):
    v = data.get(key)
    if v in (None, ""):
        return None
    return cast(v)


def assign_unit(unit, tenant, user, data):
    """Put *tenant* in *unit* (new lease at the unit's rent unless overridden).

    Returns None on success (caller commits) or a (response, status) error.
    """
    if _active_lease(unit):
        return jsonify({"error": "That unit is already occupied. Move the current tenant out first.", "code": "UNIT_OCCUPIED"}), 409
    held = _pending_lease(unit)
    if held and held.tenant_id != tenant.id:
        return jsonify({"error": "That unit is reserved for a tenant who hasn't returned a signed lease yet.", "code": "UNIT_RESERVED"}), 409
    try:
        rent = float(data.get("monthly_rent") if data.get("monthly_rent") not in (None, "") else unit.monthly_rent)
        start = date.fromisoformat(data["start_date"]) if data.get("start_date") else date.today()
        # Security deposit: one month's rent unless given (0 = no deposit).
        deposit = float(rent if data.get("deposit_amount") in (None, "") else data["deposit_amount"])
    except (TypeError, ValueError):
        return jsonify({"error": "monthly_rent must be a number and start_date YYYY-MM-DD"}), 400
    if rent <= 0:
        return jsonify({"error": "Set a monthly rent on the unit (or pass monthly_rent) before assigning a tenant."}), 400
    if deposit < 0:
        return jsonify({"error": "The deposit can't be negative"}), 400
    from billing import add_move_in_charges, cancel_move_in_charges
    for stale in Lease.query.filter_by(tenant_id=tenant.id, status="pending_signature").all():
        stale.status, stale.is_active = "cancelled", False        # one pending lease per tenant
        cancel_move_in_charges(stale)
    # The tenant's current lease (if any) keeps running until the NEW lease is signed.
    lease = Lease(tenant_id=tenant.id, property_id=unit.property_id, unit_number=unit.unit_number,
                  monthly_rent=rent, deposit_amount=deposit, start_date=start, is_active=False,
                  status="pending_signature", org_id=unit.org_id or ensure_org(user))
    db.session.add(lease)
    db.session.add(Notification(user_id=tenant.id, title="Lease ready for signature", type="info", is_read=False,
                                body=f"Unit {unit.unit_number} is reserved for you at ${rent:.2f}/month. Move-in starts once your signed lease is on file.",
                                created_at=datetime.utcnow()))
    if _wants_move_in(data):
        add_move_in_charges(lease)          # deposit + first month's rent, due at signing
    return None


def _wants_move_in(data):
    """Charge deposit + first month at signing unless told not to (e.g. a tenant who already lives there)."""
    v = data.get("move_in_charges", True)
    return not (v is False or str(v).lower() in ("false", "0", "no"))


@units_bp.route("/properties/<int:pid>/units", methods=["GET"])
@jwt_required()
@admin_required
def list_units(pid):
    user = get_current_user()
    org_scope(Property.query, Property, user).filter_by(id=pid).first_or_404()
    units = Unit.query.filter_by(property_id=pid).all()
    units.sort(key=lambda u: (0, int(u.unit_number)) if u.unit_number.isdigit() else (1, u.unit_number))
    leases = {l.unit_number: l for l in Lease.query.filter_by(property_id=pid, is_active=True).all()}
    pend = {l.unit_number: l for l in Lease.query.filter_by(property_id=pid, status="pending_signature").all()}
    return jsonify([unit_dict(u, leases.get(u.unit_number), pend.get(u.unit_number)) for u in units])


@units_bp.route("/properties/<int:pid>/units", methods=["POST"])
@jwt_required()
@admin_required
def add_units(pid):
    """One unit {unit_number, monthly_rent, bedrooms?, bathrooms?, sqft?} or several {count, monthly_rent}."""
    user = get_current_user()
    prop = org_scope(Property.query, Property, user).filter_by(id=pid).first_or_404()
    data = request.get_json() or {}
    try:
        rent = float(data.get("monthly_rent") or 0)
        count = int(data["count"]) if data.get("count") else 0
        beds, baths, sqft = _num(data, "bedrooms", int), _num(data, "bathrooms", float), _num(data, "sqft", int)
    except (TypeError, ValueError):
        return jsonify({"error": "monthly_rent, count, bedrooms, bathrooms and sqft must be numbers"}), 400
    if rent < 0 or count < 0 or count > 500:
        return jsonify({"error": "monthly_rent can't be negative; count must be 0-500"}), 400

    existing = {u.unit_number for u in Unit.query.filter_by(property_id=pid).all()}
    new_numbers = []
    if count:
        nums = [int(n) for n in existing if n.isdigit()]
        start = (max(nums) if nums else 0) + 1
        new_numbers = [str(n) for n in range(start, start + count)]
    else:
        number = (data.get("unit_number") or "").strip()
        if not number:
            return jsonify({"error": "unit_number is required"}), 400
        if number in existing:
            return jsonify({"error": f"Unit {number} already exists in this property", "code": "DUPLICATE_UNIT"}), 409
        new_numbers = [number[:32]]

    org = prop.org_id or ensure_org(user)
    made = [Unit(org_id=org, property_id=pid, unit_number=n, monthly_rent=rent,
                 bedrooms=beds, bathrooms=baths, sqft=sqft) for n in new_numbers]
    db.session.add_all(made)
    db.session.flush()
    _sync_count(prop)
    db.session.commit()
    return jsonify([unit_dict(u, None) for u in made]), 201


@units_bp.route("/units/<int:uid>", methods=["PUT", "PATCH"])
@jwt_required()
@admin_required
def update_unit(uid):
    """Change number/rent/details. Add apply_to_lease=true to also change the current tenant's rent
    (existing invoices are never altered)."""
    user = get_current_user()
    u = org_scope(Unit.query, Unit, user).filter_by(id=uid).first_or_404()
    data = request.get_json() or {}
    lease = _active_lease(u)
    try:
        if "monthly_rent" in data:
            rent = float(data["monthly_rent"])
            if rent < 0:
                return jsonify({"error": "monthly_rent can't be negative"}), 400
            if lease and data.get("apply_to_lease"):
                if lease.signed_doc_path:
                    return jsonify({"error": "The current tenant signed their lease at the old rent, so it can't change mid-lease. "
                                             "The new rent applies to the next lease for this unit.", "code": "SIGNED_TERMS_LOCKED"}), 409
                lease.monthly_rent = rent
            u.monthly_rent = rent
        for key, cast in (("bedrooms", int), ("bathrooms", float), ("sqft", int)):
            if key in data:
                setattr(u, key, _num(data, key, cast))
    except (TypeError, ValueError):
        return jsonify({"error": "Rent and details must be numbers"}), 400
    if "unit_number" in data:
        number = (data["unit_number"] or "").strip()[:32]
        if not number:
            return jsonify({"error": "unit_number can't be empty"}), 400
        if number != u.unit_number:
            if lease:
                return jsonify({"error": "Move the tenant out before renaming an occupied unit.", "code": "UNIT_OCCUPIED"}), 409
            if Unit.query.filter_by(property_id=u.property_id, unit_number=number).first():
                return jsonify({"error": f"Unit {number} already exists in this property", "code": "DUPLICATE_UNIT"}), 409
            u.unit_number = number
    db.session.commit()
    return jsonify(unit_dict(u))


@units_bp.route("/units/<int:uid>", methods=["DELETE"])
@jwt_required()
@admin_required
def delete_unit(uid):
    user = get_current_user()
    u = org_scope(Unit.query, Unit, user).filter_by(id=uid).first_or_404()
    if _active_lease(u) or _pending_lease(u):
        return jsonify({"error": "This unit has a tenant (or a reservation). Move them out first.", "code": "UNIT_OCCUPIED"}), 409
    prop = Property.query.get(u.property_id)
    db.session.delete(u)
    db.session.flush()
    if prop:
        _sync_count(prop)
    db.session.commit()
    return jsonify({"msg": f"Unit {uid} deleted"})


@units_bp.route("/units/<int:uid>/assign", methods=["POST"])
@jwt_required()
@admin_required
def assign(uid):
    """Body: {tenant_id, start_date?, monthly_rent? (defaults to the unit's rent), deposit_amount?}"""
    user = get_current_user()
    u = org_scope(Unit.query, Unit, user).filter_by(id=uid).first_or_404()
    data = request.get_json() or {}
    tenant = org_scope(User.query.filter_by(role="tenant"), User, user).filter_by(id=data.get("tenant_id")).first()
    if not tenant:
        return jsonify({"error": "Tenant not found"}), 404
    err = assign_unit(u, tenant, user, data)
    if err:
        db.session.rollback()
        return err
    db.session.commit()
    return jsonify(unit_dict(u)), 201


@units_bp.route("/units/<int:uid>/unassign", methods=["POST"])
@jwt_required()
@admin_required
def unassign(uid):
    """Move the current tenant out: ends their lease today (history and invoices stay)."""
    user = get_current_user()
    u = org_scope(Unit.query, Unit, user).filter_by(id=uid).first_or_404()
    lease = _active_lease(u)
    if not lease:
        held = _pending_lease(u)
        if held:                                   # cancel a reservation that was never signed
            held.status, held.is_active = "cancelled", False
            from billing import cancel_move_in_charges
            cancel_move_in_charges(held)
            db.session.commit()
            return jsonify(unit_dict(u, None, None))
        return jsonify({"error": "This unit is already vacant"}), 409
    lease.is_active = False
    lease.status = "ended"
    lease.end_date = date.today()
    db.session.commit()
    return jsonify(unit_dict(u, None))
