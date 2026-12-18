"""Team logins: property managers, property admins and maintenance staff — each limited to chosen properties.

Only a super_admin can create or change these logins (a manager can never grant themselves more).
Nobody is ever hard-deleted: deactivating blocks login and keeps history.
"""
from flask import Blueprint, abort, jsonify, request
from flask_jwt_extended import jwt_required

from decorators import ensure_org, get_current_user, org_scope, require_roles
from extensions import db
from maintenance_dispatch import TRADES
from models import MaintenanceStaff, Property, User, UserProperty

users_bp = Blueprint("users", __name__)
TEAM_ROLES = ("property_manager", "property_admin", "maintenance")


def _super():
    return require_roles("super_admin", "platform_admin")


def _d(u):
    props = [r.property_id for r in UserProperty.query.filter_by(user_id=u.id).all()]
    staff = MaintenanceStaff.query.filter_by(user_id=u.id).first()
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "phone": u.phone,
            "is_active": u.is_active is not False, "all_properties": u.all_properties is not False,
            "property_ids": props, "trade": staff.trade if staff else None}


def _team_query(user):
    return org_scope(User.query.filter(User.role.in_(TEAM_ROLES)), User, user)


def _set_props(u, ids, org_id):
    UserProperty.query.filter_by(user_id=u.id).delete()
    valid = {p.id for p in Property.query.filter(Property.org_id == org_id, Property.id.in_(ids or [-1])).all()}
    for pid in valid:
        db.session.add(UserProperty(user_id=u.id, property_id=pid))
    return valid


@users_bp.route("/users", methods=["GET"])
@jwt_required()
@_super()
def list_users():
    me = get_current_user()
    props = Property.query.filter_by(org_id=me.org_id).all() if me.org_id else []
    return jsonify({"users": [_d(u) for u in _team_query(me).order_by(User.name).all()],
                    "properties": [{"id": p.id, "name": p.name} for p in props], "trades": TRADES})


@users_bp.route("/users", methods=["POST"])
@jwt_required()
@_super()
def create_user():
    me = get_current_user()
    data = request.get_json() or {}
    name, email = (data.get("name") or "").strip(), (data.get("email") or "").strip().lower()
    role, password = data.get("role"), data.get("password") or ""
    if role not in TEAM_ROLES:
        return jsonify({"error": f"role must be one of {list(TEAM_ROLES)}"}), 400
    if not name or "@" not in email:
        return jsonify({"error": "A name and a valid email are required"}), 400
    if len(password) < 12:
        return jsonify({"error": "Password must be at least 12 characters"}), 400
    if User.query.filter(db.func.lower(User.email) == email).first():
        return jsonify({"error": "That email already has a login", "code": "EMAIL_TAKEN"}), 409
    trade = (data.get("trade") or "general").lower()
    if role == "maintenance" and trade not in TRADES:
        return jsonify({"error": f"trade must be one of {TRADES}"}), 400
    org = ensure_org(me)
    ids = data.get("property_ids") or []
    all_props = bool(data.get("all_properties", not ids))
    if not all_props and not ids:
        return jsonify({"error": "Choose at least one property, or give access to all properties"}), 400
    u = User(name=name, email=email, role=role, org_id=org, phone=(data.get("phone") or "").strip() or None,
             is_active=True, all_properties=all_props)
    u.set_password(password)
    db.session.add(u)
    db.session.flush()
    if not all_props:
        _set_props(u, ids, org)
    if role == "maintenance":
        db.session.add(MaintenanceStaff(org_id=org, name=name, email=email, phone=u.phone, trade=trade, user_id=u.id, is_active=True))
    from audit import audit
    audit(me, "user.create", "user", u.id, role=role, all_properties=all_props)
    db.session.commit()
    return jsonify(_d(u)), 201


@users_bp.route("/users/<int:uid>", methods=["PUT", "PATCH"])
@jwt_required()
@_super()
def update_user(uid):
    me = get_current_user()
    u = _team_query(me).filter(User.id == uid).first_or_404()
    data = request.get_json() or {}
    if "name" in data and data["name"].strip():
        u.name = data["name"].strip()
    if "phone" in data:
        u.phone = (data["phone"] or "").strip() or None
    if "role" in data and data["role"] != u.role:
        if data["role"] not in TEAM_ROLES:
            return jsonify({"error": f"role must be one of {list(TEAM_ROLES)}"}), 400
        if "maintenance" in (u.role, data["role"]):
            return jsonify({"error": "Create a new login to switch between maintenance and manager"}), 400
        u.role = data["role"]
        u.token_version = (u.token_version or 0) + 1
    if data.get("password"):
        if len(data["password"]) < 12:
            return jsonify({"error": "Password must be at least 12 characters"}), 400
        u.set_password(data["password"])
        u.token_version = (u.token_version or 0) + 1
    if "is_active" in data:
        if u.is_active is not False and not data["is_active"]:
            u.token_version = (u.token_version or 0) + 1
        u.is_active = bool(data["is_active"])
    if "all_properties" in data or "property_ids" in data:
        all_props = bool(data.get("all_properties", u.all_properties is not False))
        ids = data.get("property_ids") or []
        if not all_props and not ids:
            return jsonify({"error": "Choose at least one property, or give access to all properties"}), 400
        u.all_properties = all_props
        _set_props(u, [] if all_props else ids, u.org_id)
    staff = MaintenanceStaff.query.filter_by(user_id=u.id).first()
    if staff:
        staff.name, staff.phone, staff.is_active = u.name, u.phone, u.is_active is not False
        if data.get("trade") in TRADES:
            staff.trade = data["trade"]
    db.session.commit()
    return jsonify(_d(u))


@users_bp.route("/users/<int:uid>", methods=["DELETE"])
@jwt_required()
@_super()
def deactivate_user(uid):
    me = get_current_user()
    u = _team_query(me).filter(User.id == uid).first_or_404()
    u.is_active = False
    u.token_version = (u.token_version or 0) + 1
    from audit import audit
    audit(me, "user.deactivate", "user", u.id)
    staff = MaintenanceStaff.query.filter_by(user_id=u.id).first()
    if staff:
        staff.is_active = False
    from door_codes import revoke_for_tenant
    revoke_for_tenant(u.id, me, "login deactivated")   # their door code stops working everywhere too
    db.session.commit()
    return jsonify({"msg": "Login deactivated", **_d(u)})
