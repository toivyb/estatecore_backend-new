"""Read-only audit trail for the account owner: who did what, when, from where."""
import json

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from decorators import get_current_user, require_roles
from models import AuditEvent, User

audit_bp = Blueprint("audit", __name__)

LABELS = {
    "user.create": "Created a team login", "user.deactivate": "Deactivated a login",
    "lease.document_filed": "Filed a signed lease", "lease.reactivate": "Reactivated a lease",
    "org.mode_change": "Changed shadow/primary mode", "autopay.enable": "Tenant turned on autopay",
    "autopay.disable": "Tenant turned off autopay", "autopay.revoked_by_bank": "Autopay stopped by the bank",
    "broadcast.send": "Sent a broadcast",
}


@audit_bp.route("/audit", methods=["GET"])
@jwt_required()
@require_roles("super_admin", "platform_admin")
def list_audit():
    me = get_current_user()
    q = AuditEvent.query
    if me.role != "platform_admin":
        if not me.org_id:
            return jsonify([])
        q = q.filter(AuditEvent.org_id == me.org_id)
    action = request.args.get("action")
    if action:
        q = q.filter(AuditEvent.action == action)
    try:
        limit = min(max(int(request.args.get("limit", 100)), 1), 500)
    except ValueError:
        limit = 100
    rows = q.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit).all()
    names = {u.id: u.name for u in User.query.filter(User.id.in_({r.user_id for r in rows if r.user_id})).all()}
    out = []
    for r in rows:
        try:
            detail = json.loads(r.detail or "{}")
        except ValueError:
            detail = {}
        out.append({"id": r.id, "action": r.action, "label": LABELS.get(r.action, r.action), "by": names.get(r.user_id, "System"),
                    "entity": r.entity, "entity_id": r.entity_id, "detail": detail, "ip": r.ip,
                    "at": r.created_at.isoformat() if r.created_at else None})
    return jsonify(out)
