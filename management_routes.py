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
from datetime import date, datetime, timedelta

import os
import uuid as _uuid

from flask import Blueprint, request, jsonify, abort, current_app
from flask_jwt_extended import jwt_required

from extensions import db
from models import (
    User, Property, Unit, Lease, RentInvoice, MaintenanceRequest, Notification,
)
from uploads import signed_url, is_internal
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_
from decorators import admin_required, get_current_user, org_scope, ensure_org, acting_org, ADMIN_ROLES
from money import money_round

# Mobile status slugs -> stored values
_STATUS_MAP = {"open": "Pending", "in_progress": "In Progress", "resolved": "Resolved", "cancelled": "Cancelled"}

# Everything a client may send for a status, folded to the four stored values.
_STATUS_ALIASES = {
    "open": "Pending", "new": "Pending", "pending": "Pending", "reopened": "Pending", "todo": "Pending",
    "in_progress": "In Progress", "in progress": "In Progress", "inprogress": "In Progress", "started": "In Progress",
    "assigned": "In Progress", "scheduled": "In Progress", "working": "In Progress",
    "resolved": "Resolved", "closed": "Resolved", "close": "Resolved", "complete": "Resolved", "completed": "Resolved",
    "done": "Resolved", "fixed": "Resolved",
    "cancelled": "Cancelled", "canceled": "Cancelled", "void": "Cancelled",
}
STORED_STATUSES = ("Pending", "In Progress", "Resolved", "Cancelled")


def _norm_status(value):
    """Map any accepted spelling/slug to a stored status, or None if it is not recognised."""
    s = str(value or "").strip()
    if s in STORED_STATUSES:
        return s
    return _STATUS_ALIASES.get(s.lower().replace("-", "_")) or _STATUS_ALIASES.get(s.lower())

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

    try:
        count = max(0, min(int(data.get("units", 1) or 0), 500))
        default_rent = float(data.get("monthly_rent") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "units must be a number and monthly_rent a number"}), 400
    if default_rent < 0:
        return jsonify({"error": "monthly_rent can't be negative"}), 400
    org = acting_org(user, data)
    prop = Property(
        name    = name,
        address = data.get("address", "").strip() or None,
        units   = count,
        org_id  = org,
    )
    db.session.add(prop)
    db.session.flush()
    for n in range(1, count + 1):            # units "1".."N", each starting at the default rent
        db.session.add(Unit(org_id=org, property_id=prop.id, unit_number=str(n), monthly_rent=default_rent))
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
    if _has_history(Property, prop.id):
        return jsonify({"error": "This property has leases, invoices, requests or building bills on record, so it can't be deleted. End its leases instead.",
                        "code": "HAS_HISTORY"}), 409
    try:
        Unit.query.filter_by(property_id=prop.id).delete()      # its (vacant, history-free) units go with it
        db.session.delete(prop)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "This property is still referenced by other records.", "code": "HAS_HISTORY"}), 409
    return jsonify({"msg": f"Property {pid} deleted"}), 200


def _has_history(model, obj_id):
    """True if leases/invoices/maintenance reference this property or tenant (financial records are never cascaded away)."""
    from models import Lease, RentInvoice, MaintenanceRequest, BuildingBill
    col = "property_id" if model is Property else "tenant_id"
    models = (Lease, RentInvoice, MaintenanceRequest) + ((BuildingBill,) if model is Property else ())
    return any(db.session.query(m.id).filter(getattr(m, col) == obj_id).first() is not None for m in models)


def _property_dict(p):
    units = Unit.query.filter_by(property_id=p.id).all()
    occupied = {l.unit_number for l in Lease.query.filter_by(property_id=p.id, is_active=True).all()}
    rents = [u.monthly_rent for u in units]
    return {
        "id":         p.id,
        "name":       p.name,
        "address":    p.address,
        "units":      len(units) if units else p.units,
        "occupied_units": len([u for u in units if u.unit_number in occupied]),
        "min_rent":   min(rents) if rents else None,
        "max_rent":   max(rents) if rents else None,
        "org_id":     p.org_id,
        "created_at": p.created_at.isoformat(),
    }


@mgmt_bp.route("/properties/<int:pid>/financials", methods=["GET"])
@jwt_required()
@admin_required
def property_financials(pid):
    """
    GET /properties/<id>/financials?from=YYYY-MM-DD&to=YYYY-MM-DD
    Returns collected, outstanding, and expenses (expenses always 0 — no expense model yet).
    """
    user = get_current_user()
    prop = org_scope(Property.query, Property, user).filter_by(id=pid).first_or_404()

    from datetime import date
    from_s = request.args.get("from")
    to_s   = request.args.get("to")

    inv_q = RentInvoice.query.filter_by(property_id=pid)
    if from_s:
        try:
            inv_q = inv_q.filter(RentInvoice.due_date >= date.fromisoformat(from_s))
        except ValueError:
            pass
    if to_s:
        try:
            inv_q = inv_q.filter(RentInvoice.due_date <= date.fromisoformat(to_s))
        except ValueError:
            pass

    from models import PaymentRecord
    from rent_status import confirmed_condition, outstanding_total
    outstanding = outstanding_total(inv_q.filter_by(is_paid=False).all())          # balance after part-payments, with late fees
    collected = db.session.query(
        db.func.coalesce(db.func.sum(PaymentRecord.amount_paid), 0.0)
    ).filter(PaymentRecord.invoice_id.in_(inv_q.with_entities(RentInvoice.id)), confirmed_condition()).scalar()

    return jsonify({
        "property_id": pid,
        "collected":   float(collected),
        "outstanding": float(outstanding),
        "expenses":    0.0,   # no expense tracking model yet
    })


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

    new_plate = (data.get("plate") or "").strip()
    if new_plate and _plate_taken(acting_org(user, data), new_plate):
        return jsonify({"error": "Another tenant already has that plate", "code": "PLATE_TAKEN"}), 409
    tenant = User(
        name   = name,
        email  = email,
        role   = "tenant",
        plate  = data.get("plate", "").strip() or None,
        phone  = (data.get("phone") or "").strip()[:40] or None,
        org_id = acting_org(user, data),
    )
    tenant.set_password(password)
    db.session.add(tenant)
    db.session.flush()
    unit_id = data.get("unit_id")
    if unit_id:                                   # affiliate the tenant with a unit right away
        from units_routes import assign_unit
        unit = org_scope(Unit.query, Unit, user).filter_by(id=unit_id).first()
        if not unit:
            db.session.rollback()
            return jsonify({"error": "Unit not found"}), 404
        err = assign_unit(unit, tenant, user, data)
        if err:
            db.session.rollback()
            return err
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
        new_plate = (data["plate"] or "").strip()
        if new_plate and _plate_taken(tenant.org_id, new_plate, except_id=tenant.id):
            return jsonify({"error": "Another tenant already has that plate", "code": "PLATE_TAKEN"}), 409
        tenant.plate = new_plate or None
    if "email" in data:
        new_email = data["email"].strip().lower()
        conflict = User.query.filter(User.email == new_email, User.id != tid).first()
        if conflict:
            return jsonify({"error": "Email already in use"}), 409
        tenant.email = new_email
    if "phone" in data:
        tenant.phone = (data["phone"] or "").strip()[:40] or None
    if "password" in data and data["password"]:
        tenant.set_password(data["password"])
        tenant.token_version = (tenant.token_version or 0) + 1      # a new password signs the tenant out everywhere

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
    if _has_history(User, tenant.id):
        return jsonify({"error": "This tenant has leases, invoices or requests on record, so they can't be deleted. End their lease instead.",
                        "code": "HAS_HISTORY"}), 409
    try:
        db.session.delete(tenant)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "This tenant is still referenced by other records.", "code": "HAS_HISTORY"}), 409
    return jsonify({"msg": f"Tenant {tid} deleted"}), 200


def _plate_taken(org, plate, except_id=None):
    """True if another tenant in this org already uses this plate (compared ignoring spaces/dashes/case)."""
    from access_logic import norm_plate
    want = norm_plate(plate)
    if not want:
        return False
    q = User.query.filter(User.role == "tenant", User.plate.isnot(None))
    if org is not None:
        q = q.filter(User.org_id == org)
    return any(norm_plate(u.plate) == want and u.id != except_id for u in q.all())


def _tenant_dict(t):
    lease = Lease.query.filter_by(tenant_id=t.id, is_active=True).first()
    pending = None if lease else Lease.query.filter_by(tenant_id=t.id, status="pending_signature").first()
    lease_status = "active" if lease else ("awaiting_signature" if pending else None)
    lease = lease or pending
    prop = Property.query.get(lease.property_id) if lease else None
    return {
        "lease_status":  lease_status,
        "lease_id":      lease.id if lease else None,
        "property_id":   lease.property_id if lease else None,
        "property_name": prop.name if prop else None,
        "unit_number":   lease.unit_number if lease else None,
        "monthly_rent":  float(lease.monthly_rent) if lease else None,
        "id":         t.id,
        "name":       t.name,
        "email":      t.email,
        "plate":      t.plate,
        "phone":      t.phone,
        "role":       t.role,
        **__import__("rent_status").tenant_rent_summary(t.id),
        "org_id":     t.org_id,
        "created_at": t.created_at.isoformat(),
    }


@mgmt_bp.route("/tenants/<int:tid>/payments", methods=["POST"])
@jwt_required()
@admin_required
def tenant_record_payment(tid):
    """
    POST /tenants/<id>/payments   Body: { "amount": 600, "method": "cash", "invoice_id": N (opt) }
    Records an offline payment against the given invoice, or the tenant's oldest unpaid one.
    """
    from models import RentInvoice
    from payments.stripe_routes import apply_offline_payment
    user = get_current_user()
    tenant_row = org_scope(User.query.filter_by(role="tenant"), User, user).filter_by(id=tid).first_or_404()
    from integrations_routes import shadow_block
    blocked = shadow_block(tenant_row.org_id, "Recording payments")
    if blocked:
        return blocked
    data = request.get_json() or {}
    try:
        amount = money_round(data.get("amount", data.get("amount_paid")))
    except (TypeError, ValueError):
        return jsonify({"error": "amount must be a number"}), 400
    if amount <= 0:
        return jsonify({"error": "amount must be greater than zero"}), 400
    method = str(data.get("method") or "cash")
    if method not in ("cash", "bank_transfer", "cheque", "check"):
        return jsonify({"error": "method must be cash, bank_transfer or cheque"}), 400

    from payments.stripe_routes import remaining_due, pending_debits, ach_pending_response
    from audit import audit
    from models import AuditEvent, PaymentRecord
    import json as _json
    force = data.get("force") is True          # staff confirmed they want to record it although a bank debit is clearing
    key = str(data.get("request_key") or "").strip()[:60] or None
    if key:
        prev = PaymentRecord.query.filter_by(request_key=key).first()
        if prev:                               # the same tap arriving twice (slow network, double click): recorded once
            return jsonify({"message": "Payment already recorded", "duplicate": True, "payment_id": prev.id,
                            "invoice_id": prev.invoice_id, "applied": [], "still_owed": None}), 200
    if data.get("again") is not True:
        since = datetime.utcnow() - timedelta(seconds=90)
        for ev in AuditEvent.query.filter(AuditEvent.action == "payment.recorded", AuditEvent.entity == "tenant",
                                          AuditEvent.entity_id == tid, AuditEvent.created_at >= since).all():
            try:
                d = _json.loads(ev.detail or "{}")
            except ValueError:
                continue
            if abs(float(d.get("amount") or 0) - amount) < 0.005 and d.get("method") == method:
                return jsonify({"error": f"${amount:,.2f} ({method}) was recorded for this tenant a moment ago. Record it again?",
                                "code": "DUPLICATE_PAYMENT"}), 409

    q = org_scope(RentInvoice.query, RentInvoice, user).filter_by(tenant_id=tid, is_paid=False) \
        .filter(or_(RentInvoice.kind.is_(None), RentInvoice.kind != "credit"))
    chosen = None
    if data.get("invoice_id"):
        chosen = q.filter_by(id=data["invoice_id"]).first()
        if not chosen:
            return jsonify({"error": "That invoice was not found or is already paid"}), 404
        pend_total, _ = pending_debits(chosen)
        if pend_total > 0 and not force:
            return ach_pending_response(chosen, pend_total)

    # Plan first, then record: nothing is saved if the payment has to be refused. The chosen bill (if any) first,
    # then the other open bills oldest first, each only up to what is still owed; anything left is credit.
    plan, left, held = [], amount, 0.0
    order = ([chosen] if chosen else []) + [i for i in q.order_by(RentInvoice.due_date.asc(), RentInvoice.id.asc()).all()
                                            if not chosen or i.id != chosen.id]
    for inv in order:
        if left <= 0.004:
            break
        pend_total, _ = pending_debits(inv)       # money already on its way from the bank isn't owed twice
        held += pend_total
        part = money_round(min(remaining_due(inv) - (0 if force else pend_total), left))
        if part <= 0:
            continue
        plan.append((inv, part))
        left = money_round(left - part)
    if left > 0.004 and held > 0 and not force:
        return jsonify({"error": f"${held:,.2f} of what this tenant owes is a bank payment that is still clearing. Record at most "
                                 f"${amount - left:,.2f} now, or wait for it to settle.", "code": "ACH_PENDING", "pending_amount": held}), 409
    from models import Lease
    lease = (Lease.query.filter(Lease.tenant_id == tid, Lease.status.in_(["active", "pending_signature"]))
             .order_by(Lease.id.desc()).first())
    if left > 0.004 and not lease and not plan:
        return jsonify({"error": "This tenant has no lease yet. Assign them to a unit first, then record the payment."}), 400
    applied, last, n = [], None, 0
    try:
        for inv, part in plan:
            n += 1
            last, _ = apply_offline_payment(inv, part, method, commit=False, request_key=(key if n == 1 else f"{key}#{n}") if key else None)
            applied.append({"invoice_id": inv.id, "description": inv.description or "Rent", "amount": part})
        if left > 0.004:
            # Paid ahead (or before anything is billed): kept as the tenant's credit, used up by the next bills.
            prop_id = lease.property_id if lease else plan[-1][0].property_id
            extra = RentInvoice(tenant_id=tid, property_id=prop_id, amount_due=left, due_date=date.today(),
                                org_id=(lease.org_id if lease else None) or tenant_row.org_id, kind="credit",
                                description="Credit (paid ahead)", lease_id=lease.id if lease else None)
            db.session.add(extra)
            db.session.flush()
            n += 1
            last, _ = apply_offline_payment(extra, left, method, commit=False,
                                            request_key=(key if n == 1 else f"{key}#{n}") if key else None)
            applied.append({"invoice_id": extra.id, "description": extra.description, "amount": left})
        audit(user, "payment.recorded", "tenant", tid, org_id=tenant_row.org_id, amount=amount, method=method,
              applied=applied, during_ach=held if (held > 0 and force) else None)
        db.session.commit()                    # all parts of the payment, or none
    except Exception:
        db.session.rollback()
        raise
    still = money_round(sum(remaining_due(i) for i in q.all()))
    first = RentInvoice.query.get(applied[0]["invoice_id"])
    return jsonify({"message": "Payment recorded", "payment_id": last.id, "invoice_id": applied[0]["invoice_id"],
                    "invoice_paid": bool(first and first.is_paid), "credit": money_round(left) if left > 0.004 else 0,
                    "applied": applied, "still_owed": still, "remaining": still,
                    "total_paid": money_round(amount)}), 201


@mgmt_bp.route("/tenants/<int:tid>/payments", methods=["GET"])
@jwt_required()
@admin_required
def tenant_payment_history(tid):
    """
    GET /tenants/<id>/payments
    Returns the payment history for a specific tenant (admin view).
    """
    from models import PaymentRecord
    user = get_current_user()
    # Confirm tenant is in this admin's org
    org_scope(
        User.query.filter_by(role="tenant"),
        User,
        user,
    ).filter_by(id=tid).first_or_404()

    pays = (
        PaymentRecord.query
        .filter_by(tenant_id=tid)
        .order_by(PaymentRecord.payment_date.desc())
        .limit(100)
        .all()
    )
    return jsonify([{
        "id":           p.id,
        "invoice_id":   p.invoice_id,
        "amount_paid":  p.amount_paid,
        "method":       p.method,
        "payment_date": p.payment_date.isoformat(),
    } for p in pays])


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

    # Scope to org: requests at a visible property, plus this org's headquarters/common-area
    # requests that have no property. Non-super-admin with no org_id sees nothing.
    if user.role != "platform_admin":
        if not user.org_id:
            return jsonify([])
        from decorators import visible_property_ids
        prop_ids = visible_property_ids(user)
        q = q.filter(or_(MaintenanceRequest.property_id.in_(prop_ids),
                         (MaintenanceRequest.property_id.is_(None)) & (MaintenanceRequest.org_id == user.org_id)))

    # Optional filters.
    status_f = request.args.get("status")
    prop_f   = request.args.get("property_id")
    if status_f and status_f != "all":
        mapped = _norm_status(status_f)
        if not mapped:
            return jsonify({"error": f"status must be one of {sorted(STORED_STATUSES)} (or open/in_progress/resolved/closed)"}), 400
        q = q.filter(MaintenanceRequest.status == mapped)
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


@mgmt_bp.route("/maintenance", methods=["POST"])
@jwt_required()
@admin_required
def create_maintenance():
    """
    Management/headquarters can create a request directly — no tenant or lease needed.
    Body: { "title": str, "description": str, "category": str (opt), "status": str (opt),
            "property_id": int (opt), "unit_id": int (opt), "unit_number": str (opt),
            "location": str (opt, common area / headquarters), "tenant_id": int (opt) }
    With no property it is a headquarters/common-area request for the caller's org.
    """
    user = get_current_user()
    data = request.get_json() or {}

    title    = str(data.get("title") or "").strip()
    desc     = str(data.get("description") or "").strip()
    location = str(data.get("location") or "").strip()[:255] or None
    if not title:
        return jsonify({"error": "title is required"}), 400
    status_raw = _norm_status(data.get("status", "open"))
    if not status_raw:
        return jsonify({"error": f"status must be one of {sorted(STORED_STATUSES)}"}), 400

    def _opt_id(key):
        v = data.get(key)
        if v in (None, ""):
            return None
        try:
            return int(v)
        except (TypeError, ValueError):
            abort(400, description=f"{key} must be a number")

    prop_id, tid, unit_id = _opt_id("property_id"), _opt_id("tenant_id"), _opt_id("unit_id")
    prop = tenant = unit = None
    if prop_id:
        prop = org_scope(Property.query, Property, user).filter_by(id=prop_id).first()
        if not prop:
            abort(404)
    if tid:
        tenant = org_scope(User.query, User, user).filter_by(id=tid, role="tenant").first()
        if not tenant:
            return jsonify({"error": "tenant not found"}), 404
        if prop is None:                       # tenant given, building not: use their active lease's building if any
            lease = Lease.query.filter_by(tenant_id=tid, is_active=True).first()
            if lease:
                prop = org_scope(Property.query, Property, user).filter_by(id=lease.property_id).first()
                prop_id = prop.id if prop else None
    if unit_id:
        if not prop:
            return jsonify({"error": "Pick the property before picking a unit"}), 400
        unit = Unit.query.filter_by(id=unit_id, property_id=prop.id).first()
        if not unit:
            return jsonify({"error": "unit not found in that property"}), 404
    unit_number = unit.unit_number if unit else (str(data.get("unit_number") or "").strip()[:32] or None)
    org_id = prop.org_id if prop else acting_org(user, data)
    req = MaintenanceRequest(
        tenant_id   = tid,
        property_id = prop_id,
        org_id      = org_id,
        reporter_id = user.id,
        reporter_type = "management",
        unit_id     = unit.id if unit else None,
        unit_number = unit_number,
        location    = location,
        title       = title[:255],
        description = desc,
        status      = status_raw,
        photo_url   = None if is_internal(data.get("photo_url")) else data.get("photo_url"),
        created_at  = datetime.utcnow(),
        category    = data.get("category"),
    )
    db.session.add(req)
    db.session.flush()
    from maintenance_dispatch import dispatch
    sent = dispatch(req, org_id)
    db.session.commit()
    return jsonify({**_maint_dict(req), "dispatch": sent}), 201


@mgmt_bp.route("/maintenance/<int:rid>", methods=["PUT", "PATCH"])
@jwt_required()
@admin_required
def update_maintenance(rid):
    """
    Update any field of a maintenance request.
    Body: { "title": str, "description": str, "status": str, "photo_url": str }
    """
    req  = _maint_scoped(rid)
    data = request.get_json() or {}

    if "title" in data:
        req.title = data["title"].strip()
    if "description" in data:
        req.description = data["description"].strip()
    if "photo_url" in data and not is_internal(data["photo_url"]):
        req.photo_url = data["photo_url"]
    if data.get("category") in __import__("maintenance_dispatch").TRADES:
        req.category = data["category"]
    if "status" in data:
        mapped = _norm_status(data["status"])
        if not mapped:
            return jsonify({"error": f"status must be one of {sorted(STORED_STATUSES)}"}), 400
        req.status = mapped

    db.session.commit()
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
    status = _norm_status(data.get("status"))        # slugs, 'closed', 'done', 'canceled'... all accepted
    if not status:
        return jsonify({"error": f"status must be one of {sorted(STORED_STATUSES)}"}), 400

    req.status = status
    db.session.commit()

    # Notify the tenant, or the management reporter when there is no tenant
    note = data.get("note") or data.get("notes") or ""
    body = f"Your maintenance request '{req.title}' status changed to {status}."
    if note:
        body += f" Note: {note}"
    notify_id = req.tenant_id or req.reporter_id
    if not notify_id:
        return jsonify(_maint_dict(req))
    notif = Notification(
        user_id    = notify_id,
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
    if user.role != "platform_admin":
        if req.property_id:
            from decorators import require_property_access
            require_property_access(user, req.property_id)   # org + a manager's property limits; org-less admins see nothing
        elif not user.org_id or req.org_id != user.org_id:
            abort(404)                                        # headquarters request of another org
    return req


def _status_slug(status):
    """Stored value -> mobile slug ('Pending' -> 'open', 'In Progress' -> 'in_progress')."""
    for slug, stored in _STATUS_MAP.items():
        if (status or "").strip().lower() == stored.lower():
            return slug
    return (status or "").lower().replace(" ", "_")


def _maint_dict(r):
    # Unit: the one management picked, else the active lease for this tenant+property
    lease = Lease.query.filter_by(
        tenant_id=r.tenant_id, property_id=r.property_id, is_active=True
    ).first() if r.tenant_id and r.property_id else None
    prop = Property.query.get(r.property_id) if r.property_id else None
    tenant = User.query.get(r.tenant_id) if r.tenant_id else None
    reporter = User.query.get(r.reporter_id) if r.reporter_id else None
    reporter_type = r.reporter_type or ("tenant" if r.tenant_id else "management")
    return {
        "id":          r.id,
        "tenant_id":   r.tenant_id,
        "tenant_name": tenant.name if tenant else None,
        "property_id": r.property_id,
        "property_name": prop.name if prop else None,
        "org_id":      r.org_id,
        "reporter_id": r.reporter_id,
        "reporter_type": reporter_type,
        "reporter_name": reporter.name if reporter else ("Management" if reporter_type == "management" else None),
        "unit_id":     r.unit_id,
        "location":    r.location,
        "title":       r.title,
        "description": r.description,
        "status":      _status_slug(r.status),   # mobile expects 'open'/'in_progress'/'resolved'
        "status_raw":  r.status,                 # human-readable for display
        "unit":        r.unit_number or (lease.unit_number if lease else None),
        "category":    r.category,
        "assigned_staff_id": r.assigned_staff_id,
        "assigned_to": r.assigned_staff.name if r.assigned_staff else None,
        "assigned_trade": r.assigned_staff.trade if r.assigned_staff else None,
        "photo_url":   signed_url(r.photo_url),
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


@mgmt_bp.route("/invoices/generate", methods=["POST"])
@jwt_required()
@admin_required
def generate_invoices():
    """POST /invoices/generate {month?: "YYYY-MM"}  Bill every active lease in your organisation for that month."""
    user = get_current_user()
    from billing import generate_monthly_invoices
    from integrations_routes import shadow_block
    org = ensure_org(user)
    blocked = shadow_block(org, "Creating invoices")
    if blocked:
        return blocked
    month = None
    raw = (request.get_json(silent=True) or {}).get("month")
    if raw:
        try:
            month = datetime.strptime(raw, "%Y-%m").date()
        except ValueError:
            return jsonify({"error": "month must be YYYY-MM"}), 400
    return jsonify(generate_monthly_invoices(month=month, org_id=org))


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
    from decorators import same_org
    if not tenant or tenant.role != "tenant" or not same_org(user, tenant.org_id):
        return jsonify({"error": "Tenant not found in your organisation"}), 404

    prop = org_scope(Property.query, Property, user).filter_by(id=property_id).first()
    if not prop:
        return jsonify({"error": "Property not found in your organisation"}), 404

    from integrations_routes import shadow_block
    blocked = shadow_block(tenant.org_id, "Creating invoices")
    if blocked:
        return blocked

    inv = RentInvoice(
        tenant_id   = tenant_id,
        property_id = property_id,
        amount_due  = float(amount_due),
        due_date    = due_date,
        org_id      = tenant.org_id or ensure_org(user),
    )
    db.session.add(inv)
    db.session.flush()
    from billing import apply_credit
    apply_credit(inv)                       # money the tenant paid ahead goes to this bill
    db.session.commit()
    return jsonify(_invoice_dict(inv)), 201


@mgmt_bp.route("/invoices/<int:iid>", methods=["PATCH"])
@jwt_required()
@admin_required
def mark_invoice_paid(iid):
    """Admin override to mark an invoice paid (e.g. after bank transfer confirmed)."""
    user = get_current_user()
    inv  = org_scope(RentInvoice.query, RentInvoice, user).filter_by(id=iid).first_or_404()
    from payments.stripe_routes import ach_pending_response, pending_debits
    held, _ = pending_debits(inv)
    if held > 0:
        return ach_pending_response(inv, held)          # the bank's answer decides, not a manual override
    from audit import audit
    audit(user, "invoice.marked_paid_by_hand", "rent_invoice", inv.id, org_id=inv.org_id, amount_due=inv.amount_due)
    inv.is_paid = True
    db.session.commit()
    return jsonify(_invoice_dict(inv))


def _invoice_dict(i):
    from rent_status import invoice_state
    return {
        **invoice_state(i),
        "id":          i.id,
        "tenant_id":   i.tenant_id,
        "property_id": i.property_id,
        "amount_due":  i.amount_due,
        "due_date":    i.due_date.isoformat(),
        "is_paid":     i.is_paid,
        "org_id":      i.org_id,
        "created_at":  i.created_at.isoformat(),
    }


# ═══════════════════════════════════════════════════════════════════
# PAYMENT CLAIMS (admin confirm / reject)
# ═══════════════════════════════════════════════════════════════════

@mgmt_bp.route("/payments/pending", methods=["GET"])
@jwt_required()
@admin_required
def list_pending_payments():
    """
    GET /payments/pending
    List all cash/bank payment claims awaiting admin confirmation.
    """
    from models import PaymentRecord
    user = get_current_user()

    q = PaymentRecord.query.filter_by(status="pending")
    if user.role != "platform_admin":
        if not user.org_id:
            return jsonify([])
        # Scope via invoice → property → org
        org_inv_ids = [
            i.id for i in org_scope(RentInvoice.query, RentInvoice, user).all()
        ]
        q = q.filter(PaymentRecord.invoice_id.in_(org_inv_ids))

    pays = q.order_by(PaymentRecord.payment_date.desc()).all()
    return jsonify([{
        "id":           p.id,
        "tenant_id":    p.tenant_id,
        "invoice_id":   p.invoice_id,
        "amount_paid":  p.amount_paid,
        "method":       p.method,
        "payment_date": p.payment_date.isoformat(),
        "status":       p.status,
        # bank debits started online settle by themselves (the bank tells Stripe); they can't be confirmed by hand
        "automatic":    (p.method or "").startswith("stripe"),
    } for p in pays])


@mgmt_bp.route("/payments/<int:pid>/confirm", methods=["POST"])
@jwt_required()
@admin_required
def confirm_payment(pid):
    """
    POST /payments/<id>/confirm
    Admin confirms a pending cash/bank claim — marks invoice as paid.
    Body: { "action": "confirm" | "reject", "note": str (opt) }
    """
    from models import PaymentRecord
    user = get_current_user()
    pay  = PaymentRecord.query.get_or_404(pid)

    if pay.status != "pending":
        return jsonify({"error": f"Payment is already '{pay.status}'"}), 400
    if (pay.method or "").startswith("stripe"):
        # Only the bank's answer (via Stripe) may settle an online bank debit: a hand-confirmed debit that later
        # bounces would stay "collected" forever.
        return jsonify({"error": "This is an online bank payment that is still clearing. It confirms itself when the bank "
                                 "settles it (or fails by itself if it bounces).", "code": "BANK_DEBIT_SETTLES_ITSELF"}), 409

    # Org scope via the invoice. Deny by default: no invoice in the caller's scope (or no org at all) = not found.
    if user.role != "platform_admin":
        if not pay.invoice_id or not org_scope(RentInvoice.query, RentInvoice, user).filter_by(id=pay.invoice_id).first():
            abort(404)

    data   = request.get_json() or {}
    action = data.get("action", "confirm").lower()

    if action not in ("confirm", "reject"):
        return jsonify({"error": "action must be 'confirm' or 'reject'"}), 400

    pay.status = "confirmed" if action == "confirm" else "rejected"
    from audit import audit
    audit(user, f"payment.{'confirmed' if action == 'confirm' else 'rejected'}", "payment_record", pay.id,
          org_id=(RentInvoice.query.get(pay.invoice_id).org_id if pay.invoice_id else None), amount=pay.amount_paid)

    if action == "confirm" and pay.invoice_id:
        inv = RentInvoice.query.get(pay.invoice_id)
        if inv:
            from payments.stripe_routes import confirmed_paid
            db.session.flush()
            inv.is_paid = confirmed_paid(inv) + 0.005 >= float(inv.amount_due)   # a part-payment leaves it open

    # Notify tenant
    tenant_id = pay.tenant_id
    note = data.get("note", "")
    if action == "confirm":
        title = "Payment Confirmed"
        body  = f"Your ${pay.amount_paid:.2f} payment for invoice #{pay.invoice_id} has been confirmed."
    else:
        title = "Payment Rejected"
        body  = f"Your ${pay.amount_paid:.2f} payment claim for invoice #{pay.invoice_id} was rejected."
        if note:
            body += f" Reason: {note}"

    notif = Notification(
        user_id    = tenant_id,
        title      = title,
        body       = body,
        type       = "payment",
        is_read    = False,
        created_at = datetime.utcnow(),
    )
    db.session.add(notif)
    db.session.commit()

    return jsonify({"msg": f"Payment {action}ed", "payment_id": pid, "status": pay.status})


# ---------------------------------------------------------------------------
# Maintenance photo upload
# ---------------------------------------------------------------------------

_ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic"}


@mgmt_bp.route("/maintenance/<int:rid>/photos", methods=["POST"])
@jwt_required()
@admin_required
def upload_maintenance_photo(rid):
    """
    POST /maintenance/<id>/photos
    Multipart upload: field name 'photo'.
    Returns { "photo_url": "<url>" } and updates MaintenanceRequest.photo_url.

    Storage: saves to UPLOAD_FOLDER (env var, default ./uploads/maintenance).
    For cloud deployments set UPLOAD_FOLDER to a mounted volume path, or swap
    this handler to upload directly to S3/GCS and return a signed URL.
    """
    req = _maint_scoped(rid)   # org + property limits; headquarters requests scoped by org

    if "photo" not in request.files:
        return jsonify({"error": "No 'photo' file in request"}), 400

    file = request.files["photo"]
    if not file.filename:
        return jsonify({"error": "Empty filename"}), 400

    from uploads import sniff_image, save_bytes, stored_path, max_upload_bytes
    MAX_UPLOAD_BYTES = max_upload_bytes()
    data = file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return jsonify({"error": f"Photo too large (max {MAX_UPLOAD_BYTES // 1024 // 1024} MB)"}), 413
    ext = sniff_image(data)             # trust the bytes, not the filename
    if not ext:
        return jsonify({"error": "File is not a valid JPEG, PNG, GIF or WebP image"}), 400

    filename = f"{rid}_{_uuid.uuid4().hex}{ext}"
    save_bytes(f"maintenance/{filename}", data)

    req.photo_url = stored_path("maintenance", filename)
    db.session.commit()

    from uploads import signed_url
    return jsonify({"photo_url": signed_url(req.photo_url), "maintenance_id": rid}), 201
