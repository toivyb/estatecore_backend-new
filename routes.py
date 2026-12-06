"""Main API blueprint for gate access and related routes."""
from flask import Blueprint, request, jsonify
from extensions import db
from models import User, RentRecord, AccessLog
from flask_jwt_extended import jwt_required, get_jwt_identity
from datetime import datetime

api_bp = Blueprint("api", __name__)


# ---- Access Check (no auth required — called by gate hardware) ----
@api_bp.route("/access/check", methods=["POST"])
def access_check():
    data = request.get_json() or {}
    plate = data.get("plate")

    now = datetime.utcnow()
    timestamp = now.strftime("%Y-%m-%d %H:%M:%S")

    if not plate:
        log = AccessLog(time=timestamp, user="UNKNOWN", door="GATE", status="denied - no plate")
        db.session.add(log)
        db.session.commit()
        return jsonify({"access": "denied", "reason": "Plate missing"}), 400

    user = User.query.filter_by(plate=plate).first()
    if not user:
        log = AccessLog(time=timestamp, user=plate, door="GATE", status="denied - unknown plate")
        db.session.add(log)
        db.session.commit()
        return jsonify({"access": "denied", "reason": "Unknown plate"}), 404

    rent = RentRecord.query.filter_by(name=user.name, status="Paid").first()

    if rent:
        log = AccessLog(time=timestamp, user=user.name, door="GATE", status="granted")
        db.session.add(log)
        db.session.commit()
        return jsonify({"access": "granted", "user_id": user.id})
    else:
        log = AccessLog(time=timestamp, user=user.name, door="GATE", status="denied - unpaid rent")
        db.session.add(log)
        db.session.commit()
        return jsonify({"access": "denied", "reason": "Unpaid rent"})


# ---- Simulate Access Log ----
@api_bp.route("/access-logs/simulate", methods=["POST"])
@jwt_required()
def simulate_log():
    data = request.get_json() or {}
    log = AccessLog(
        time=data.get("time", datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")),
        user=data.get("user", "SimUser"),
        door=data.get("door", "SimDoor"),
        status=data.get("status", "SimStatus"),
    )
    db.session.add(log)
    db.session.commit()
    return jsonify({"msg": "Log simulated"})


# ---- View Access Logs ----
@api_bp.route("/access-logs", methods=["GET"])
@jwt_required()
def access_logs():
    logs = AccessLog.query.order_by(AccessLog.id.desc()).limit(50).all()
    return jsonify([{
        "id": l.id,
        "time": l.time,
        "user": l.user,
        "door": l.door,
        "status": l.status,
    } for l in logs])


# ---- Manual Relay Unlock ----
@api_bp.route("/relay/unlock", methods=["POST"])
@jwt_required()
def manual_unlock():
    # Replace with real relay/HTTP call when hardware is connected
    print("Manual unlock triggered.")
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
