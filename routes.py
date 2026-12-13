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
    expected = os.environ.get("GATE_API_KEY", "")
    supplied = request.headers.get("X-Gate-Key", "")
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
    kind, admin = caller

    from datetime import date, timedelta
    from models import Lease, RentInvoice
    data = request.get_json(silent=True) or {}
    plate = _norm_plate(data.get("plate"))
    now = datetime.utcnow()
    stamp = now.strftime("%Y-%m-%d %H:%M:%S")

    def finish(status, body, code=200, who=None, org=None):
        db.session.add(AccessLog(time=stamp, user=who or plate or "UNKNOWN", door="GATE", status=status,
                                 org_id=org if org is not None else (admin.org_id if admin else None)))
        db.session.commit()
        return jsonify(body), code

    if not plate:
        return finish("denied - no plate", {"access": "denied", "reason": "Plate missing"}, 400)

    q = User.query.filter(User.role == "tenant")
    if kind == "admin" and admin.role != "super_admin":
        q = q.filter(User.org_id == admin.org_id)
    matches = [u for u in q.all() if _norm_plate(u.plate) == plate]
    if not matches:
        return finish("denied - unknown plate", {"access": "denied", "reason": "Unknown plate"}, 404)
    if len(matches) > 1:
        return finish("denied - ambiguous plate", {"access": "denied", "reason": "Plate is registered more than once"}, 409)
    user = matches[0]

    if not Lease.query.filter_by(tenant_id=user.id, is_active=True).first():
        return finish("denied - no active lease", {"access": "denied", "reason": "No active lease"}, 200, user.name, user.org_id)

    grace = int(os.environ.get("GATE_GRACE_DAYS", "5"))
    cutoff = date.today() - timedelta(days=grace)
    overdue = RentInvoice.query.filter(RentInvoice.tenant_id == user.id, RentInvoice.is_paid.is_(False),
                                       RentInvoice.due_date < cutoff).count()
    if overdue:
        return finish("denied - unpaid rent", {"access": "denied", "reason": "Unpaid rent"}, 200, user.name, user.org_id)
    return finish("granted", {"access": "granted", "user_id": user.id}, 200, user.name, user.org_id)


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
    logs = org_scope(AccessLog.query, AccessLog, user).order_by(AccessLog.id.desc()).limit(50).all()
    return jsonify([{
        "id": l.id, "time": l.time, "user": l.user, "door": l.door, "status": l.status,
    } for l in logs])


# ---- Manual Relay Unlock ----
@api_bp.route("/relay/unlock", methods=["POST"])
@jwt_required()
def manual_unlock():
    from decorators import get_current_user, ADMIN_ROLES
    user = get_current_user()
    if not user or user.role not in ADMIN_ROLES:      # a tenant must never be able to open the gate
        return jsonify({"error": "Admin access required"}), 403
    # Replace with the real relay/HTTP call when hardware is connected.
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
