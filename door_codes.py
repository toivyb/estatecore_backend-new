"""Tenant door codes: the tenant picks their own 4-digit code; EstateCore owns it end to end.

Flow (same idea as SpaceCore's guest codes, adapted to leases):
  tenant/admin sets a code -> row saved (encrypted + HMAC fingerprint, collision-checked per property)
  -> an upsert command queues for the on-site connector at that property
  -> connector creates/updates the EC-<id> user in Protector.Net with that PIN on every Hartmann door
     of the property, with StartedOn/ExpiresOn = the lease window (the panel enforces it)
  -> lease ends / tenant moves out / login deactivated -> revoke command queues, connector deletes the
     panel user, so the code stops working everywhere. Revokes retry until acked; they never expire.

The code is never returned by the API, emailed, put in a notification or written to any log/audit row.
It leaves the server only in the connector command payload, over HTTPS, to that property's connector.
One property = one Protector.Net partition (the connector is configured with one partition); the
collision scope is therefore the property. A PIN already held by a non-EstateCore panel user surfaces
as status "conflict" and the tenant is asked to choose another.
"""
import hashlib
import re
from datetime import date, datetime, time, timedelta

from flask import Blueprint, abort, jsonify, request
from flask_jwt_extended import jwt_required
from sqlalchemy.exc import IntegrityError

from audit import audit
from decorators import ADMIN_ROLES, get_current_user, org_scope, visible_property_ids
from extensions import db
from integrations.crypto import decrypt_config, encrypt_config, secret_fingerprint
from models import (AuditEvent, Connector, DoorCodeCommand, Gate, Lease, Notification, Property,
                    TenantDoorCode, User)

door_codes_bp = Blueprint("door_codes", __name__)

LIVE = ("pending", "active", "revoking")
MAX_CHANGES_PER_DAY = 5          # per tenant, counted from the audit trail (works without Redis)
COMMAND_LEASE_SECONDS = 300      # a sent command with no ack is offered again after this
MAX_BACKOFF_MINUTES = 30
TRIVIAL = {"0000", "1111", "2222", "3333", "4444", "5555", "6666", "7777", "8888", "9999",
           "1234", "4321", "1212", "2121", "1122", "2211", "2580", "0852"}


def validate_code(code):
    """Return an error string, or None. Exactly 4 digits, tenant-chosen, not guessable at a glance."""
    code = str(code or "")
    if not re.fullmatch(r"\d{4}", code):
        return "Your door code must be exactly 4 digits"
    if code[0] == "0":
        # Hartmann stores the PIN as a number, so 0123 and 123 are the same credential on the panel.
        return "Your door code can't start with 0"
    if code in TRIVIAL or len(set(code)) == 1:
        return "That code is too easy to guess — choose another"
    return None


def _lease_window(lease):
    start = datetime.combine(lease.start_date, time.min) if lease.start_date else datetime.utcnow()
    # End of the last lease day; month-to-month has no panel expiry, revocation on move-out removes it.
    end = datetime.combine(lease.end_date, time.max) if lease.end_date else None
    return start, end


def _queue(row, action):
    """Queue (or refresh) the connector command for this code. One open command per code+action."""
    open_cmd = (DoorCodeCommand.query.filter_by(door_code_id=row.id, action=action)
                .filter(DoorCodeCommand.status.in_(("pending", "sent"))).first())
    if open_cmd:
        open_cmd.status, open_cmd.next_attempt_at = "pending", None
        return open_cmd
    cmd = DoorCodeCommand(org_id=row.org_id, property_id=row.property_id, door_code_id=row.id,
                          action=action, status="pending")
    db.session.add(cmd)
    return cmd


def set_code(lease, code, actor):
    """Create or change the live code for a lease. Returns (row, error, http_status). Caller commits."""
    err = validate_code(code)
    if err:
        return None, err, 400
    if lease.status != "active" or not lease.is_active:
        return None, "A door code needs an active lease (signed and moved in)", 409
    fingerprint = secret_fingerprint(code)
    clash = (TenantDoorCode.query.filter_by(property_id=lease.property_id, code_fingerprint=fingerprint)
             .filter(TenantDoorCode.status.in_(LIVE), TenantDoorCode.lease_id != lease.id).first())
    if clash:
        return None, "That code is already in use in this building — choose another", 409
    start, end = _lease_window(lease)
    row = (TenantDoorCode.query.filter_by(lease_id=lease.id)
           .filter(TenantDoorCode.status.in_(LIVE)).first())
    changed = row is not None
    if row is None:
        row = TenantDoorCode(org_id=lease.org_id, property_id=lease.property_id, tenant_id=lease.tenant_id,
                             lease_id=lease.id, code_encrypted="", code_fingerprint=fingerprint)
        db.session.add(row)
        db.session.flush()
    row.code_encrypted = encrypt_config({"code": code})
    row.code_fingerprint = fingerprint
    row.status = "pending"
    row.valid_from, row.valid_until = start, end
    row.last_error = None
    row.updated_at = datetime.utcnow()
    _queue(row, "upsert")
    audit(actor, "door_code.changed" if changed else "door_code.set", "tenant_door_code", row.id,
          property_id=row.property_id, tenant_id=row.tenant_id, lease_id=lease.id)   # never the code itself
    return row, None, 200


def revoke_code(row, actor, reason):
    """Mark a code revoking and queue its removal from the panel. Caller commits. Idempotent."""
    if row.status == "revoked":
        return row
    row.status = "revoking"
    row.revoke_reason = (reason or "revoked")[:80]
    row.updated_at = datetime.utcnow()
    # A queued upsert for a code that is now being revoked must not resurrect it on the panel.
    (DoorCodeCommand.query.filter_by(door_code_id=row.id, action="upsert")
     .filter(DoorCodeCommand.status.in_(("pending", "sent")))
     .update({"status": "failed", "message": "Superseded by revoke", "updated_at": datetime.utcnow()},
             synchronize_session=False))
    _queue(row, "revoke")
    audit(actor, "door_code.revoke_queued", "tenant_door_code", row.id,
          property_id=row.property_id, tenant_id=row.tenant_id, lease_id=row.lease_id, reason=row.revoke_reason)
    return row


def revoke_for_lease(lease, actor, reason="lease ended"):
    rows = (TenantDoorCode.query.filter_by(lease_id=lease.id)
            .filter(TenantDoorCode.status.in_(LIVE + ("conflict",))).all())
    for row in rows:
        if row.status == "conflict":       # never reached the panel; nothing to remove there
            row.status, row.revoked_at = "revoked", datetime.utcnow()
        else:
            revoke_code(row, actor, reason)
    return rows


def revoke_for_tenant(tenant_id, actor, reason="tenant deactivated"):
    rows = (TenantDoorCode.query.filter_by(tenant_id=tenant_id)
            .filter(TenantDoorCode.status.in_(LIVE + ("conflict",))).all())
    for row in rows:
        if row.status == "conflict":
            row.status, row.revoked_at = "revoked", datetime.utcnow()
        else:
            revoke_code(row, actor, reason)
    return rows


def reconcile(app=None):
    """Daily safety net: any live code whose lease is no longer active (ended, past its end date, or the
    tenant login was deactivated) gets revoked, even if the move-out path that should have done it was
    missed. Also re-queues revokes that have been failing so an admin notice goes out once a day."""
    ctx = app.app_context() if app is not None else _NullCtx()
    with ctx:
        today = date.today()
        rows = TenantDoorCode.query.filter(TenantDoorCode.status.in_(LIVE)).all()
        n = 0
        for row in rows:
            lease = Lease.query.get(row.lease_id)
            tenant = User.query.get(row.tenant_id)
            why = None
            if not lease or lease.status != "active" or not lease.is_active:
                why = "lease no longer active"
            elif lease.end_date and lease.end_date < today:
                why = "lease end date passed"
            elif tenant is not None and tenant.is_active is False:
                why = "tenant deactivated"
            if why and row.status != "revoking":
                revoke_code(row, None, why)
                n += 1
            elif row.status == "revoking":
                _queue(row, "revoke")      # make sure a revoke is actually waiting for the connector
        db.session.commit()
        return {"revoked": n, "checked": len(rows)}


class _NullCtx:
    def __enter__(self):
        return None

    def __exit__(self, *a):
        return False


def _public(row):
    prop = Property.query.get(row.property_id)
    return {"id": row.id, "property_id": row.property_id, "property_name": prop.name if prop else None,
            "tenant_id": row.tenant_id, "lease_id": row.lease_id, "status": row.status,
            "valid_from": row.valid_from.isoformat() + "Z" if row.valid_from else None,
            "valid_until": row.valid_until.isoformat() + "Z" if row.valid_until else None,
            "last_synced_at": row.last_synced_at.isoformat() + "Z" if row.last_synced_at else None,
            "last_error": row.last_error, "revoke_reason": row.revoke_reason}
    # Deliberately no code, no fingerprint, no panel user id.


def _changes_today(tenant_id):
    since = datetime.utcnow() - timedelta(days=1)
    return (AuditEvent.query.filter(AuditEvent.action.in_(("door_code.set", "door_code.changed")),
                                    AuditEvent.created_at >= since)
            .filter(AuditEvent.detail.like(f'%"tenant_id": {tenant_id}%')).count())


def _lease_for(user, data):
    """The lease a code is being set for: a tenant's own active lease, or one an admin picks."""
    if user.role in ADMIN_ROLES:
        lease = org_scope(Lease.query, Lease, user).filter_by(id=data.get("lease_id")).first()
        if lease and lease.property_id not in visible_property_ids(user):
            return None
        return lease
    q = Lease.query.filter_by(tenant_id=user.id, status="active", is_active=True)
    if data.get("lease_id"):
        q = q.filter_by(id=data["lease_id"])
    return q.order_by(Lease.id.desc()).first()


@door_codes_bp.route("/door-codes", methods=["GET"])
@jwt_required()
def list_door_codes():
    user = get_current_user()
    if user.role in ADMIN_ROLES:
        q = org_scope(TenantDoorCode.query, TenantDoorCode, user)
        if request.args.get("property_id", type=int):
            q = q.filter_by(property_id=request.args.get("property_id", type=int))
        if request.args.get("lease_id", type=int):
            q = q.filter_by(lease_id=request.args.get("lease_id", type=int))
        if request.args.get("tenant_id", type=int):
            q = q.filter_by(tenant_id=request.args.get("tenant_id", type=int))
    else:
        q = TenantDoorCode.query.filter_by(tenant_id=user.id)
    rows = q.order_by(TenantDoorCode.id.desc()).all()
    return jsonify([_public(r) for r in rows])


@door_codes_bp.route("/door-codes", methods=["POST"])
@jwt_required()
def create_or_change_door_code():
    """{code, lease_id?, password?} — tenant chooses/changes their own code; admin sets one for a lease.
    A tenant changing an existing code must re-enter their account password."""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    lease = _lease_for(user, data)
    if not lease:
        return jsonify({"error": "No active lease found for a door code"}), 404
    existing = (TenantDoorCode.query.filter_by(lease_id=lease.id)
                .filter(TenantDoorCode.status.in_(LIVE)).first())
    if user.role not in ADMIN_ROLES and existing and existing.status != "revoking":
        if not user.check_password(str(data.get("password") or "")):
            return jsonify({"error": "Enter your account password to change your door code",
                            "code": "PASSWORD_REQUIRED"}), 403
    if _changes_today(lease.tenant_id) >= MAX_CHANGES_PER_DAY:
        return jsonify({"error": "Too many door-code changes today — try again tomorrow"}), 429
    try:
        row, err, status = set_code(lease, data.get("code"), user)
        if err:
            db.session.rollback()
            return jsonify({"error": err}), status
        db.session.commit()
    except IntegrityError:            # two people grabbed the same code at the same moment
        db.session.rollback()
        return jsonify({"error": "That code is already in use in this building — choose another"}), 409
    return jsonify({**_public(row), "msg": "Code saved. It works once the building connector confirms it "
                                           "(usually under a minute)."}), 201


@door_codes_bp.route("/door-codes/<int:cid>", methods=["DELETE"])
@jwt_required()
def delete_door_code(cid):
    user = get_current_user()
    row = TenantDoorCode.query.get(cid) or abort(404)
    if user.role in ADMIN_ROLES:
        if row.property_id not in visible_property_ids(user):
            abort(404)
    elif row.tenant_id != user.id:
        abort(404)
    revoke_code(row, user, "removed by " + ("admin" if user.role in ADMIN_ROLES else "tenant"))
    db.session.commit()
    return jsonify({**_public(row), "msg": "Code removal sent to the building connector."})


# ── On-site connector side (the property's connector key, same key as camera events) ───────────────
def _connector_from_key():
    supplied = request.headers.get("X-Connector-Key", "")
    if not supplied:
        return None
    key_hash = hashlib.sha256(supplied.encode()).hexdigest()
    c = Connector.query.filter_by(key_hash=key_hash, is_active=True).first()
    if c:
        from plans import device_allowed
        if not device_allowed(c.org_id, "access"):
            return None
        c.last_seen = datetime.utcnow()
    return c


def _hartmann_doors(property_id):
    doors = []
    for g in Gate.query.filter_by(property_id=property_id, controller_type="hartmann", is_active=True).all():
        cfg = decrypt_config(g.config_encrypted) if g.config_encrypted else {}
        door = cfg.get("door")
        if door is not None and str(door).isdigit():
            doors.append({"gate_id": g.id, "gate_name": g.name, "door_id": int(door), "panel": cfg.get("panel")})
    return doors


@door_codes_bp.route("/door-codes/commands", methods=["GET"])
def poll_door_code_commands():
    """Connector polls for this property's code commands. The PIN is included only here, only for an
    upsert, only to this property's connector. Sent-but-unacked commands are offered again."""
    c = _connector_from_key()
    if not c:
        return jsonify({"error": "Unauthorized"}), 401
    now = datetime.utcnow()
    stale = now - timedelta(seconds=COMMAND_LEASE_SECONDS)
    cmds = (DoorCodeCommand.query.filter_by(property_id=c.property_id)
            .filter(DoorCodeCommand.status.in_(("pending", "sent")))
            .filter((DoorCodeCommand.next_attempt_at.is_(None)) | (DoorCodeCommand.next_attempt_at <= now))
            .order_by(DoorCodeCommand.id).all())
    out = []
    for cmd in cmds:
        if cmd.status == "sent" and cmd.sent_at and cmd.sent_at > stale:
            continue                       # another poll just took it; wait for its ack
        row = TenantDoorCode.query.get(cmd.door_code_id)
        if not row:
            cmd.status, cmd.message = "failed", "Code row gone"
            continue
        if cmd.action == "upsert" and row.status not in ("pending", "active"):
            cmd.status, cmd.message = "failed", "Superseded"
            continue
        cmd.status, cmd.sent_at, cmd.attempts = "sent", now, (cmd.attempts or 0) + 1
        cmd.updated_at = now
        item = {"id": cmd.id, "action": cmd.action, "label": row.panel_label,
                "external_user_id": row.external_user_id, "doors": _hartmann_doors(c.property_id),
                "tenant_name": (User.query.get(row.tenant_id).name if User.query.get(row.tenant_id) else "Tenant"),
                "valid_from": row.valid_from.isoformat() + "Z" if row.valid_from else None,
                "valid_until": row.valid_until.isoformat() + "Z" if row.valid_until else None}
        if cmd.action == "upsert":
            item["code"] = decrypt_config(row.code_encrypted, "door code").get("code")
        out.append(item)
    db.session.commit()
    return jsonify({"property_id": c.property_id, "commands": out})


@door_codes_bp.route("/door-codes/commands/<int:cid>/ack", methods=["POST"])
def ack_door_code_command(cid):
    """{ok, external_user_id?, error?, pin_conflict?} — failures retry with backoff; a PIN the panel
    already holds for someone else marks the code conflict and asks the tenant to choose another."""
    c = _connector_from_key()
    if not c:
        return jsonify({"error": "Unauthorized"}), 401
    cmd = DoorCodeCommand.query.filter_by(id=cid, property_id=c.property_id).first() or abort(404)
    row = TenantDoorCode.query.get(cmd.door_code_id)
    data = request.get_json(silent=True) or {}
    now = datetime.utcnow()
    if data.get("ok"):
        cmd.status, cmd.message, cmd.updated_at = "done", None, now
        if row:
            if cmd.action == "upsert" and row.status in ("pending", "active"):
                row.status, row.last_synced_at, row.last_error = "active", now, None
                if data.get("external_user_id"):
                    row.external_user_id = str(data["external_user_id"])[:40]
            elif cmd.action == "revoke" and row.status == "revoking":
                row.status, row.revoked_at, row.last_error = "revoked", now, None
            row.updated_at = now
            audit(None, f"door_code.{cmd.action}_confirmed", "tenant_door_code", row.id,
                  org_id=row.org_id, property_id=row.property_id, tenant_id=row.tenant_id)
    elif data.get("pin_conflict") and cmd.action == "upsert" and row:
        cmd.status, cmd.message, cmd.updated_at = "failed", "PIN already used on the panel", now
        row.status, row.last_error, row.updated_at = "conflict", "That code is already used in this building", now
        db.session.add(Notification(user_id=row.tenant_id, title="Choose a different door code", type="info",
                                    body="The code you chose is already in use in your building. "
                                         "Please pick a different 4-digit code in the app.",
                                    created_at=now))
        audit(None, "door_code.conflict", "tenant_door_code", row.id, org_id=row.org_id,
              property_id=row.property_id, tenant_id=row.tenant_id)
    else:
        # Transient (panel offline, connector hiccup): keep retrying, slower each time. Never give up on
        # a revoke; after many attempts tell the admins the code may still work at the door.
        backoff = min(MAX_BACKOFF_MINUTES, 2 ** min(cmd.attempts or 1, 5))
        cmd.status, cmd.next_attempt_at, cmd.updated_at = "pending", now + timedelta(minutes=backoff), now
        cmd.message = str(data.get("error") or "Connector reported failure")[:300]
        if row:
            row.last_error, row.updated_at = cmd.message, now
        if cmd.attempts in (5, 20, 50):
            for admin in User.query.filter_by(org_id=c.org_id).filter(
                    User.role.in_(tuple(ADMIN_ROLES)), User.is_active.isnot(False)).all():
                db.session.add(Notification(
                    user_id=admin.id, title="Door code not reaching the panel", type="info",
                    body=f"A tenant door-code {cmd.action} at property #{c.property_id} has failed "
                         f"{cmd.attempts} times. Check the on-site connector and Protector.Net.",
                    created_at=now))
    db.session.commit()
    return jsonify({"msg": "Recorded"})
