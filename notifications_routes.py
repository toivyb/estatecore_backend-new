"""
Notifications & Bulk Messaging Routes
--------------------------------------
GET  /notifications              — tenant/admin: list own notifications
POST /notifications/<id>/read    — mark one read
POST /notifications/read-all     — mark all read
DELETE /notifications/<id>       — delete one

POST /messages/broadcast         — admin: send message to all tenants (or by property)
GET  /messages                   — admin: list past broadcasts
"""
from datetime import datetime

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

from extensions import db
from models import Notification, BroadcastMessage, User, Property

notif_bp = Blueprint("notifications", __name__)


# ─────────────────────────── NOTIFICATIONS ──────────────────────────────────

@notif_bp.route("/notifications", methods=["GET"])
@jwt_required()
def list_notifications():
    uid = int(get_jwt_identity())
    notifs = (
        Notification.query
        .filter_by(user_id=uid)
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    return jsonify([{
        "id": n.id,
        "title": n.title,
        "body": n.body,
        "type": n.type,
        "is_read": n.is_read,
        "created_at": n.created_at.isoformat(),
    } for n in notifs])


@notif_bp.route("/notifications/<int:nid>/read", methods=["POST"])
@jwt_required()
def mark_read(nid):
    uid = int(get_jwt_identity())
    n = Notification.query.filter_by(id=nid, user_id=uid).first_or_404()
    n.is_read = True
    db.session.commit()
    return jsonify({"msg": "marked read"})


@notif_bp.route("/notifications/read-all", methods=["POST"])
@jwt_required()
def mark_all_read():
    uid = int(get_jwt_identity())
    Notification.query.filter_by(user_id=uid, is_read=False).update({"is_read": True})
    db.session.commit()
    return jsonify({"msg": "all marked read"})


@notif_bp.route("/notifications/<int:nid>", methods=["DELETE"])
@jwt_required()
def delete_notification(nid):
    uid = int(get_jwt_identity())
    n = Notification.query.filter_by(id=nid, user_id=uid).first_or_404()
    db.session.delete(n)
    db.session.commit()
    return jsonify({"msg": "deleted"})


# ─────────────────────────── BROADCAST MESSAGES ─────────────────────────────

ADMIN_ROLES = {"platform_admin", "super_admin", "property_manager", "property_admin"}

def _require_admin():
    uid = int(get_jwt_identity())
    user = User.query.get_or_404(uid)
    if user.role not in ADMIN_ROLES:
        from flask import abort
        abort(403)
    return user


@notif_bp.route("/messages/broadcast", methods=["POST"])
@jwt_required()
def broadcast():
    """
    Body (JSON):
      title       string  required
      body        string  required
      property_id int     optional — if set, only tenants of that property
      type        string  optional — default "announcement"
    """
    sender = _require_admin()
    data = request.get_json() or {}

    title   = data.get("title", "").strip()
    body    = data.get("body",  "").strip()
    prop_id = data.get("property_id")
    mtype   = data.get("type", "announcement")

    if not title or not body:
        return jsonify({"error": "title and body required"}), 400

    # Recipients are limited to tenants this sender may see: their organisation and, for a manager limited to
    # certain properties, only tenants living in those properties.
    from decorators import org_scope, visible_property_ids
    from models import Lease
    q = org_scope(User.query.filter_by(role="tenant"), User, sender)
    if prop_id:
        try:
            prop_id = int(prop_id)
        except (TypeError, ValueError):
            return jsonify({"error": "property_id must be a number"}), 400
        if sender.role != "platform_admin" and prop_id not in visible_property_ids(sender):
            return jsonify({"error": "Property not found"}), 404
        in_prop = db.session.query(Lease.tenant_id).filter(Lease.property_id == prop_id,
                                                           Lease.status.in_(["active", "pending_signature"]))
        q = q.filter(User.id.in_(in_prop))
    elif sender.role in ("property_manager", "property_admin") and getattr(sender, "all_properties", True) is False:
        pass            # org_scope already limited a restricted manager to their properties' tenants

    tenants = q.all()

    now = datetime.utcnow()
    notifs = []
    for t in tenants:
        notifs.append(Notification(
            user_id=t.id,
            title=title,
            body=body,
            type=mtype,
            is_read=False,
            created_at=now,
        ))
    db.session.bulk_save_objects(notifs)

    # Log the broadcast
    bm = BroadcastMessage(
        sender_id=sender.id,
        title=title,
        body=body,
        type=mtype,
        property_id=prop_id,
        recipient_count=len(tenants),
        sent_at=now,
    )
    db.session.add(bm)
    from audit import audit
    audit(sender, "broadcast.send", "broadcast", None, recipients=len(tenants), property_id=prop_id)
    db.session.commit()

    return jsonify({
        "msg": f"Broadcast sent to {len(tenants)} tenant(s)",
        "broadcast_id": bm.id,
    }), 201


@notif_bp.route("/messages", methods=["GET"])
@jwt_required()
def list_broadcasts():
    me = _require_admin()
    q = BroadcastMessage.query
    if me.role != "platform_admin":
        same_org = db.session.query(User.id).filter(User.org_id == me.org_id) if me.org_id else None
        if same_org is None:
            return jsonify([])
        q = q.filter(BroadcastMessage.sender_id.in_(same_org))
        if getattr(me, "all_properties", True) is False and me.role != "super_admin":
            q = q.filter(BroadcastMessage.sender_id == me.id)       # a limited manager sees only their own messages
    msgs = q.order_by(BroadcastMessage.sent_at.desc()).limit(50).all()
    return jsonify([{
        "id": m.id,
        "title": m.title,
        "body": m.body,
        "type": m.type,
        "property_id": m.property_id,
        "recipient_count": m.recipient_count,
        "sent_at": m.sent_at.isoformat(),
    } for m in msgs])
