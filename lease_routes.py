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

import os
import secrets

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


SIGNED_FIELDS = ("monthly_rent", "deposit_amount", "unit_number", "end_date", "start_date", "property_id", "tenant_id")


def signed_terms_snapshot(lease):
    import json
    return json.dumps({"tenant_id": lease.tenant_id, "property_id": lease.property_id, "unit_number": lease.unit_number,
                       "monthly_rent": float(lease.monthly_rent or 0), "deposit_amount": float(lease.deposit_amount or 0),
                       "start_date": lease.start_date.isoformat() if lease.start_date else None,
                       "end_date": lease.end_date.isoformat() if lease.end_date else None,
                       "signed_at": lease.signed_at.isoformat() if lease.signed_at else None,
                       "document_sha256": lease.signed_doc_sha256}, sort_keys=True)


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
        "status":       lease.status or ("active" if lease.is_active else "ended"),
        "signed":       bool(lease.signed_doc_path),
        "signed_at":    lease.signed_at.isoformat() if lease.signed_at else None,
        "terms_locked": bool(lease.signed_doc_path),
        "signed_terms": __import__("json").loads(lease.signed_terms) if lease.signed_terms else None,
        "notes":        lease.notes,
        "created_at":   lease.created_at.isoformat(),
    }


@lease_bp.route("/leases", methods=["GET"])
@jwt_required()
def list_leases():
    user = _check_admin()
    active_only = request.args.get("active", "true").lower() == "true"
    q = org_scope(Lease.query, Lease, user)
    if request.args.get("status"):
        q = q.filter_by(status=request.args["status"])
    elif active_only:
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
    if unit and Lease.query.filter_by(property_id=unit.property_id, unit_number=unit.unit_number)\
            .filter(Lease.status.in_(["active", "pending_signature"]), Lease.tenant_id != data["tenant_id"]).first():
        return jsonify({"error": "That unit is already occupied or reserved", "code": "UNIT_OCCUPIED"}), 409

    # Verify tenant + property belong to same org
    tenant = User.query.get(data["tenant_id"])
    prop   = Property.query.get(data["property_id"])
    from decorators import visible_property_ids
    if user.role != "platform_admin" and data["property_id"] not in visible_property_ids(user):
        return jsonify({"error": "Property not in your organisation"}), 403
    if user.role != "platform_admin":
        if not tenant or tenant.org_id != user.org_id:
            return jsonify({"error": "Tenant not in your organisation"}), 403
        if not prop or prop.org_id != user.org_id:
            return jsonify({"error": "Property not in your organisation"}), 403

    try:     # security deposit: one month's rent unless given (0 = no deposit)
        deposit = float(data["monthly_rent"] if data.get("deposit_amount") in (None, "") else data["deposit_amount"])
        float(data["monthly_rent"])
    except (TypeError, ValueError):
        return jsonify({"error": "monthly_rent and deposit_amount must be numbers"}), 400
    if deposit < 0:
        return jsonify({"error": "The deposit can't be negative"}), 400
    from billing import add_move_in_charges, cancel_move_in_charges
    for stale in Lease.query.filter_by(tenant_id=data["tenant_id"], status="pending_signature").all():
        stale.status, stale.is_active = "cancelled", False
        cancel_move_in_charges(stale)
    # The tenant's existing lease keeps running until this one is signed (see POST /leases/<id>/document).
    lease = Lease(
        tenant_id      = data["tenant_id"],
        property_id    = data["property_id"],
        unit_number    = data.get("unit_number"),
        monthly_rent   = data["monthly_rent"],
        deposit_amount = deposit,
        start_date     = date.fromisoformat(data["start_date"]),
        end_date       = date.fromisoformat(data["end_date"]) if data.get("end_date") else None,
        is_active      = False,
        status         = "pending_signature",
        notes          = data.get("notes"),
        org_id         = ensure_org(user),
    )
    db.session.add(lease)

    # Welcome notification to tenant
    notif = Notification(
        user_id    = data["tenant_id"],
        title      = "Lease ready for signature",
        body       = (
            f"A new lease has been prepared for you starting "
            f"{data['start_date']}. Monthly rent: ${float(data['monthly_rent']):.2f}. "
            f"Your move-in starts once the signed lease is on file."
        ),
        type       = "info",
        is_read    = False,
        created_at = datetime.utcnow(),
    )
    db.session.add(notif)
    from units_routes import _wants_move_in
    if _wants_move_in(data):
        add_move_in_charges(lease)          # deposit + first month's rent, due at signing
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

    # Terms that were signed can't change: an amendment is a new lease that gets signed again.
    if lease.signed_doc_path:
        def _differs(k):
            cur = getattr(lease, k)
            new = data[k]
            if k in ("end_date", "start_date"):
                return (cur.isoformat() if cur else None) != (new or None)
            if k in ("monthly_rent", "deposit_amount"):
                try:
                    return round(float(cur or 0), 2) != round(float(new or 0), 2)
                except (TypeError, ValueError):
                    return True
            return str(cur or "") != str(new or "")
        changed = [k for k in SIGNED_FIELDS if k in data and _differs(k)]
        if changed:
            from audit import audit
            audit(user, "lease.signed_terms_change_refused", "lease", lease.id, fields=changed)
            db.session.commit()
            return jsonify({"error": "These terms were signed, so they can't be changed. To change rent, deposit, unit or dates, "
                                     "create a new lease with the new terms and upload it signed (it replaces this one).",
                            "code": "SIGNED_TERMS_LOCKED", "fields": changed}), 409
    before = {k: str(getattr(lease, k)) for k in ("monthly_rent", "deposit_amount", "unit_number", "end_date")}
    if "monthly_rent"   in data: lease.monthly_rent   = data["monthly_rent"]
    if "deposit_amount" in data: lease.deposit_amount = data["deposit_amount"]
    if lease.status == "pending_signature" and ("monthly_rent" in data or "deposit_amount" in data):
        from billing import sync_move_in_charges
        sync_move_in_charges(lease)
    if "unit_number"    in data: lease.unit_number    = data["unit_number"]
    if "end_date"       in data:
        lease.end_date = date.fromisoformat(data["end_date"]) if data["end_date"] else None
    if "notes"          in data: lease.notes          = data["notes"]
    if "is_active" in data:
        if data["is_active"] and not lease.is_active:
            # Reactivating (even a lease that was ended or cancelled) needs the signed lease on file, a real tenant
            # move-in, and a unit nobody else holds. A cancelled/never-signed lease can never be switched on this way.
            if lease.status in ("pending_signature", "cancelled") or not lease.signed_doc_path or not lease.signed_doc_sha256:
                return jsonify({"error": "Upload the signed lease to activate it", "code": "SIGNED_LEASE_REQUIRED"}), 409
            clash = Lease.query.filter(Lease.property_id == lease.property_id, Lease.unit_number == lease.unit_number,
                                       Lease.id != lease.id, Lease.status.in_(["active", "pending_signature"])).first() \
                if lease.unit_number else None
            if clash:
                return jsonify({"error": "Another lease holds that unit", "code": "UNIT_RESERVED"}), 409
            activate_lease(lease, user)
            from audit import audit
            audit(user, "lease.reactivate", "lease", lease.id)
        elif not data["is_active"] and lease.is_active:
            lease.is_active, lease.status = False, "ended"
            from door_codes import revoke_for_lease
            revoke_for_lease(lease, user, "lease ended")   # moved out: the door code stops working everywhere

    after = {k: str(getattr(lease, k)) for k in before}
    if after != before:
        from audit import audit
        audit(user, "lease.terms_changed", "lease", lease.id, before=before, after=after)
    db.session.commit()
    return jsonify(_serialize(lease))


@lease_bp.route("/leases/<int:lid>", methods=["DELETE"])
@jwt_required()
def deactivate_lease(lid):
    user  = _check_admin()
    lease = org_scope(Lease.query, Lease, user).filter_by(id=lid).first_or_404()
    was_pending = lease.status == "pending_signature"
    lease.is_active = False
    lease.status = "cancelled" if was_pending else "ended"
    from door_codes import revoke_for_lease
    revoke_for_lease(lease, user, "lease cancelled" if was_pending else "lease ended (move-out)")
    if was_pending:
        from billing import cancel_move_in_charges
        cancel_move_in_charges(lease)
    db.session.commit()
    return jsonify({"msg": "Lease cancelled" if was_pending else "Lease ended"})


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


# ── Signed lease document ─────────────────────────────────────────────────────
def activate_lease(lease, user):
    """The signed lease is on file: the tenant moves in (their previous lease, if any, ends today)."""
    for other in Lease.query.filter_by(tenant_id=lease.tenant_id, is_active=True).filter(Lease.id != lease.id).all():
        other.is_active, other.status = False, "ended"
        other.end_date = other.end_date or max(date.today(), lease.start_date)
        from door_codes import revoke_for_lease
        revoke_for_lease(other, user, "replaced by a new lease")
    lease.is_active, lease.status = True, "active"
    from billing import move_in_due_now
    move_in_due_now(lease)                 # deposit + first month still owed are due on the day it is signed
    db.session.add(Notification(user_id=lease.tenant_id, title="Welcome home", type="info", is_read=False,
                                body=f"Your signed lease is on file. Unit {lease.unit_number or ''} is yours from {lease.start_date.isoformat()}.",
                                created_at=datetime.utcnow()))


@lease_bp.route("/leases/<int:lid>/document", methods=["POST"])
@jwt_required()
def upload_lease_document(lid):
    """multipart/form-data with `file` (PDF, or a photo/scan of the signed pages). Activates a pending lease."""
    from uploads import max_upload_bytes, save_bytes, sniff_document, stored_path
    MAX_UPLOAD_BYTES = max_upload_bytes()
    user = _check_admin()
    lease = org_scope(Lease.query, Lease, user).filter_by(id=lid).first_or_404()
    if lease.status in ("ended", "cancelled"):
        return jsonify({"error": "That lease is no longer in force", "code": "LEASE_CLOSED"}), 409
    if lease.signed_doc_path:
        # The signed document is the legal record: it can't be swapped once filed. Changes go through a new lease.
        return jsonify({"error": "A signed lease is already on file and can't be replaced. End this lease and create a new one for an amendment.",
                        "code": "DOC_LOCKED"}), 409
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "Attach the signed lease as a file"}), 400
    data = f.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return jsonify({"error": "File is too large"}), 413
    ext = sniff_document(data)
    if not ext:
        return jsonify({"error": "The signed lease must be a PDF or an image (JPG/PNG)"}), 400
    rel = f"leases/{lease.id}_{secrets.token_hex(6)}{ext}"
    save_bytes(rel, data)
    import hashlib
    lease.signed_doc_path = stored_path("leases", rel.split("/", 1)[1])
    lease.signed_doc_sha256 = hashlib.sha256(data).hexdigest()
    lease.signed_at, lease.signed_by = datetime.utcnow(), user.id
    from audit import audit
    audit(user, "lease.document_filed", "lease", lease.id, sha256=lease.signed_doc_sha256, bytes=len(data))
    lease.signed_terms = signed_terms_snapshot(lease)    # the terms as signed, kept with the document's fingerprint
    if lease.status == "pending_signature":
        activate_lease(lease, user)
    db.session.commit()
    return jsonify(_serialize(lease)), 201


@lease_bp.route("/leases/<int:lid>/document", methods=["GET"])
@jwt_required()
def get_lease_document(lid):
    from uploads import signed_url
    user = _check_admin()
    lease = org_scope(Lease.query, Lease, user).filter_by(id=lid).first_or_404()
    if not lease.signed_doc_path:
        return jsonify({"error": "No signed lease on file yet"}), 404
    return jsonify({"url": signed_url(lease.signed_doc_path), "signed_at": lease.signed_at.isoformat() if lease.signed_at else None,
                    "sha256": lease.signed_doc_sha256, "locked": True})
