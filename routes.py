"""Main API blueprint for gate access and related routes."""
import os
from flask import Blueprint, request, jsonify
from extensions import db
from models import User, RentRecord, AccessLog
from flask_jwt_extended import jwt_required, get_jwt_identity
from datetime import datetime

api_bp = Blueprint("api", __name__)


# ---- Access Check (gate hardware or an admin) ----
def _norm_plate(p):
    return "".join(ch for ch in str(p or "").upper() if ch.isalnum())


def _gate_caller():
    """('hardware', None) with a valid GATE_API_KEY header, ('admin', user) with an admin JWT, else None.
    Fails closed: with no GATE_API_KEY configured, hardware callers are always refused."""
    import hmac
    from flask_jwt_extended import verify_jwt_in_request
    from decorators import get_current_user, ADMIN_ROLES
    expected = __import__("platform_config").get("GATE_API_KEY") or ""
    supplied = request.headers.get("X-Gate-Key", "")
    if supplied.startswith("gk_"):                       # a specific gate's own key: acts for that gate/property only
        from gates_routes import hash_key
        from models import Gate
        gate = Gate.query.filter_by(key_hash=hash_key(supplied), is_active=True).first()
        if gate:
            gate.last_seen = datetime.utcnow()
            return "gate", gate
    if expected and supplied and hmac.compare_digest(expected.encode(), supplied.encode()):
        return "hardware", None
    try:
        verify_jwt_in_request(optional=True)
        user = get_current_user()
    except Exception:
        user = None
    if user and user.role in ADMIN_ROLES:
        return "admin", user
    return None


@api_bp.route("/access/check", methods=["POST"])
def access_check():
    """Decide gate access for a plate.

    Granted only when the plate belongs to exactly one tenant with an active lease and NO invoice is
    overdue beyond GATE_GRACE_DAYS (default 5). Decided from that tenant's invoices (by id, not by name).
    Hardware callers authenticate with X-Gate-Key; admins (JWT) are limited to their own organization.
    """
    caller = _gate_caller()
    if not caller:
        return jsonify({"access": "denied", "reason": "Unauthorized"}), 401
    kind, who_obj = caller
    admin = who_obj if kind == "admin" else None
    gate = who_obj if kind == "gate" else None

    from access_logic import process_plate
    data = request.get_json(silent=True) or {}
    body, code = process_plate(data.get("plate"), gate=gate, admin=admin)
    return jsonify(body), code


# ---- Simulate Access Log (admin, own org; for testing dashboards) ----
@api_bp.route("/access-logs/simulate", methods=["POST"])
@jwt_required()
def simulate_log():
    from decorators import get_current_user, ADMIN_ROLES
    user = get_current_user()
    if not user or user.role not in ADMIN_ROLES:
        return jsonify({"error": "Admin access required"}), 403
    data = request.get_json() or {}
    db.session.add(AccessLog(
        time=data.get("time", datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")),
        user=str(data.get("user", "SimUser"))[:120], door=str(data.get("door", "SimDoor"))[:64],
        status=str(data.get("status", "SimStatus"))[:64], org_id=user.org_id))
    db.session.commit()
    return jsonify({"msg": "Log simulated"})


# ---- View Access Logs (own organization only) ----
@api_bp.route("/access-logs", methods=["GET"])
@jwt_required()
def access_logs():
    from decorators import get_current_user, ADMIN_ROLES, org_scope
    user = get_current_user()
    if not user or user.role not in ADMIN_ROLES:
        return jsonify({"error": "Admin access required"}), 403
    q = org_scope(AccessLog.query, AccessLog, user)
    if request.args.get("property_id", type=int):
        q = q.filter_by(property_id=request.args.get("property_id", type=int))
    logs = q.order_by(AccessLog.id.desc()).limit(50).all()
    return jsonify([{
        "id": l.id, "time": l.time, "user": l.user, "door": l.door, "status": l.status,
        "gate_id": l.gate_id, "property_id": l.property_id,
    } for l in logs])


# ---- Manual Relay Unlock ----
@api_bp.route("/relay/unlock", methods=["POST"])
@jwt_required()
def manual_unlock():
    from decorators import get_current_user, ADMIN_ROLES
    user = get_current_user()
    if not user or user.role not in ADMIN_ROLES:      # a tenant must never be able to open the gate
        return jsonify({"error": "Admin access required"}), 403
    gid = (request.get_json(silent=True) or {}).get("gate_id")
    if gid:                                            # a configured gate: really send the unlock
        from gates_routes import open_gate
        from models import Gate
        from decorators import org_scope
        g = org_scope(Gate.query, Gate, user).filter_by(id=gid).first()
        if not g or not g.is_active:
            return jsonify({"error": "Gate not found or switched off"}), 404
        ok, msg = open_gate(g, user.email)
        return jsonify({"ok": ok, "msg": msg}), (200 if ok else 502)
    db.session.add(AccessLog(time=datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), user=user.email,
                             door="GATE", status="manual unlock", org_id=user.org_id))
    db.session.commit()
    return jsonify({"msg": "Relay unlock triggered"}), 200


# ---- Current User (alias to /auth/me for backward compat) ----
@api_bp.route("/me", methods=["GET"])
@jwt_required()
def me():
    user_id = get_jwt_identity()
    user = User.query.get(int(user_id))
    if not user:
        return jsonify({"msg": "User not found"}), 404
    return jsonify({
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
    })
