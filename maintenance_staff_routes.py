"""Repair staff by trade, and (re)assigning maintenance requests to them."""
from flask import Blueprint, jsonify, request, abort
from flask_jwt_extended import jwt_required

from decorators import admin_required, get_current_user, org_scope, ensure_org
from extensions import db
from maintenance_dispatch import TRADES, dispatch, _email_staff
from models import MaintenanceRequest, MaintenanceStaff, Lease, Property, User

staff_bp = Blueprint("maintenance_staff", __name__)


def _d(s):
    load = MaintenanceRequest.query.filter(MaintenanceRequest.assigned_staff_id == s.id,
                                           MaintenanceRequest.status.in_(["Pending", "In Progress"])).count()
    return {"id": s.id, "name": s.name, "email": s.email, "phone": s.phone, "trade": s.trade,
            "is_active": s.is_active, "open_jobs": load}


@staff_bp.route("/maintenance-staff", methods=["GET"])
@jwt_required()
@admin_required
def list_staff():
    rows = org_scope(MaintenanceStaff.query, MaintenanceStaff, get_current_user()).order_by(MaintenanceStaff.trade, MaintenanceStaff.name).all()
    return jsonify({"trades": TRADES, "staff": [_d(s) for s in rows]})


def _clean(data, s=None):
    name = (data.get("name", s.name if s else "") or "").strip()
    email = (data.get("email", s.email if s else "") or "").strip().lower()
    trade = (data.get("trade", s.trade if s else "general") or "general").strip().lower()
    if not name or "@" not in email or "." not in email.split("@")[-1]:
        return None, (jsonify({"error": "A name and a valid email are required"}), 400)
    if trade not in TRADES:
        return None, (jsonify({"error": f"trade must be one of {TRADES}"}), 400)
    return {"name": name, "email": email, "trade": trade, "phone": (data.get("phone", s.phone if s else "") or "").strip() or None}, None


@staff_bp.route("/maintenance-staff", methods=["POST"])
@jwt_required()
@admin_required
def add_staff():
    user = get_current_user()
    vals, err = _clean(request.get_json() or {})
    if err:
        return err
    s = MaintenanceStaff(org_id=ensure_org(user), is_active=True, **vals)
    db.session.add(s)
    db.session.commit()
    return jsonify(_d(s)), 201


@staff_bp.route("/maintenance-staff/<int:sid>", methods=["PUT", "PATCH"])
@jwt_required()
@admin_required
def edit_staff(sid):
    s = org_scope(MaintenanceStaff.query, MaintenanceStaff, get_current_user()).filter_by(id=sid).first_or_404()
    data = request.get_json() or {}
    vals, err = _clean(data, s)
    if err:
        return err
    for k, v in vals.items():
        setattr(s, k, v)
    if "is_active" in data:
        s.is_active = bool(data["is_active"])
    db.session.commit()
    return jsonify(_d(s))


@staff_bp.route("/maintenance-staff/<int:sid>", methods=["DELETE"])
@jwt_required()
@admin_required
def remove_staff(sid):
    s = org_scope(MaintenanceStaff.query, MaintenanceStaff, get_current_user()).filter_by(id=sid).first_or_404()
    if MaintenanceRequest.query.filter_by(assigned_staff_id=s.id).first():
        s.is_active = False                      # keep the history; just stop sending them new work
        db.session.commit()
        return jsonify({"msg": "Deactivated (they have past jobs)", "deactivated": True})
    db.session.delete(s)
    db.session.commit()
    return jsonify({"msg": "Removed"})


@staff_bp.route("/maintenance/<int:rid>/assign", methods=["POST"])
@jwt_required()
@admin_required
def assign_request(rid):
    """{staff_id} hands it to that person (and emails them); {} or {"staff_id": null} re-runs automatic assignment."""
    user = get_current_user()
    req = MaintenanceRequest.query.filter(MaintenanceRequest.id == rid).first_or_404()
    prop = Property.query.get(req.property_id) if req.property_id else None
    org = req.org_id or (prop.org_id if prop else None)
    if user.role != "platform_admin" and (not user.org_id or org != user.org_id):
        abort(404)
    data = request.get_json() or {}
    if org is None:
        return jsonify({"error": "This building isn't part of a client yet"}), 400
    if data.get("category"):
        req.category = data["category"] if data["category"] in TRADES else req.category
    if data.get("staff_id"):
        s = MaintenanceStaff.query.filter_by(id=data["staff_id"], org_id=org, is_active=True).first()
        if not s:
            abort(404)
        from datetime import datetime
        req.assigned_staff_id, req.assigned_at = s.id, datetime.utcnow()
        tenant = User.query.get(req.tenant_id) if req.tenant_id else None
        lease = Lease.query.filter_by(tenant_id=req.tenant_id, property_id=req.property_id, is_active=True).first() if tenant and prop else None
        req.category = req.category or s.trade
        emailed = _email_staff(s, req, tenant, prop, req.unit_number or (lease.unit_number if lease else None))
        out = {"category": req.category, "assigned_to": s.name, "emailed": emailed}
    else:
        out = dispatch(req, org)
    db.session.commit()
    return jsonify(out)


# ── A maintenance person's own view: only jobs assigned to them ──────────────
def _me_staff():
    from decorators import get_current_user
    user = get_current_user()
    staff = MaintenanceStaff.query.filter_by(user_id=user.id, is_active=True).first()
    if user.role != "maintenance" or not staff:
        abort(403)
    return staff


def _job(r):
    tenant = User.query.get(r.tenant_id) if r.tenant_id else None
    prop = Property.query.get(r.property_id) if r.property_id else None
    reporter = User.query.get(r.reporter_id) if r.reporter_id else None
    lease = Lease.query.filter_by(tenant_id=r.tenant_id, property_id=r.property_id, is_active=True).first() if tenant and prop else None
    return {"id": r.id, "title": r.title, "description": r.description, "category": r.category, "status": r.status,
            "property": prop.name if prop else None, "address": prop.address if prop else None,
            "unit": r.unit_number or (lease.unit_number if lease else None), "location": r.location,
            "reporter_type": r.reporter_type or ("tenant" if tenant else "management"),
            "reporter_name": reporter.name if reporter else None,
            "tenant_name": tenant.name if tenant else None,
            "tenant_phone": tenant.phone if tenant else None, "created_at": r.created_at.isoformat()}


@staff_bp.route("/staff/me/jobs", methods=["GET"])
@jwt_required()
def my_jobs():
    staff = _me_staff()
    q = MaintenanceRequest.query.filter_by(assigned_staff_id=staff.id)
    if request.args.get("status") != "all":
        q = q.filter(MaintenanceRequest.status.in_(["Pending", "In Progress"]))
    return jsonify([_job(r) for r in q.order_by(MaintenanceRequest.created_at.desc()).limit(200).all()])


@staff_bp.route("/staff/me/jobs/<int:rid>", methods=["PATCH"])
@jwt_required()
def my_job_update(rid):
    staff = _me_staff()
    r = MaintenanceRequest.query.filter_by(id=rid, assigned_staff_id=staff.id).first_or_404()
    status = {"in_progress": "In Progress", "resolved": "Resolved", "open": "Pending"}.get((request.get_json() or {}).get("status"))
    if not status:
        return jsonify({"error": "status must be open, in_progress or resolved"}), 400
    r.status = status
    from models import Notification
    from datetime import datetime
    notify_id = r.tenant_id or r.reporter_id
    if notify_id:
        db.session.add(Notification(user_id=notify_id, title="Maintenance update", type="maintenance", is_read=False,
                                    body=f"Your request '{r.title}' is now {status.lower()}.", created_at=datetime.utcnow()))
    db.session.commit()
    return jsonify(_job(r))
