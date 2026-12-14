"""Gates / access-control systems, each tied to one property."""
import hashlib
import ipaddress
import secrets
import socket
from datetime import datetime
from urllib.parse import urlparse

from flask import Blueprint, request, jsonify, abort
from flask_jwt_extended import jwt_required

from decorators import admin_required, get_current_user, org_scope
from extensions import db
from integrations.crypto import encrypt_config, decrypt_config
from models import Gate, GateCommand, Property, AccessLog

gates_bp = Blueprint("gates", __name__)
CONTROLLER_TYPES = {"manual", "http", "hartmann"}
COMMAND_TTL_SECONDS = 60      # a queued unlock older than this is dropped: a door must never open "late"


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def _new_key():
    return "gk_" + secrets.token_urlsafe(32)


def _check_url(url):
    """Controller URLs must be http(s) and must not point at this machine or cloud metadata.
    (On-site LAN addresses are allowed: that's where gate controllers live.)"""
    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        return "Controller URL must start with http:// or https://"
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
    except socket.gaierror:
        return "Can't resolve the controller address"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return "That controller address isn't allowed"
    return None


def gate_dict(g, **extra):
    prop = Property.query.get(g.property_id)
    cfg = decrypt_config(g.config_encrypted) if g.config_encrypted else {}
    return {"id": g.id, "property_id": g.property_id, "property_name": prop.name if prop else None,
            "name": g.name, "controller_type": g.controller_type, "auto_open": bool(g.auto_open),
            "unlock_url": cfg.get("url"), "panel": cfg.get("panel"), "door": cfg.get("door"),
            "pulse_seconds": cfg.get("pulse_seconds"), "key_prefix": g.key_prefix, "is_active": bool(g.is_active),
            "last_seen": g.last_seen.isoformat() + "Z" if g.last_seen else None,
            "kind": g.kind or "entrance", "deny_overdue": bool(g.deny_overdue),
            "deny_overdue_ack_at": g.deny_overdue_ack_at.isoformat() + "Z" if g.deny_overdue_ack_at else None, **extra}


GATE_KINDS = ("entrance", "garage", "amenity")
OVERDUE_WARNING = ("Refusing entry for unpaid rent is only allowed here for a garage or amenity gate, never a door or gate "
                   "residents need to get home: locking a residential tenant out for non-payment is illegal in New York "
                   "(and many other places). Only switch this on if your lease or parking/amenity agreement allows it. "
                   "Every switch and every refusal is logged. Have your own lawyer confirm this for your leases.")


def _config_from(data, old=None):
    cfg = dict(old or {})
    if "unlock_url" in data:
        cfg["url"] = (data.get("unlock_url") or "").strip()
    if "unlock_method" in data:
        cfg["method"] = "GET" if str(data["unlock_method"]).upper() == "GET" else "POST"
    if "panel" in data:
        cfg["panel"] = (str(data.get("panel") or "")).strip()[:80]
    if "door" in data:
        cfg["door"] = (str(data.get("door") or "")).strip()[:40]
    if "pulse_seconds" in data:
        try:
            cfg["pulse_seconds"] = max(1, min(int(data["pulse_seconds"]), 30))
        except (TypeError, ValueError):
            pass
    if "unlock_headers" in data and isinstance(data["unlock_headers"], dict):
        cfg["headers"] = {str(k)[:60]: str(v)[:500] for k, v in data["unlock_headers"].items()}
    return cfg


def open_gate(g, who, reason="manual unlock", log=True):
    """Send the unlock to the gate's controller (if it has one) and log the result. Returns (ok, message)."""
    cfg = decrypt_config(g.config_encrypted) if g.config_encrypted else {}
    ok, msg = True, "Recorded. This gate has no controller connected, so nothing physical opened."
    if g.controller_type == "hartmann":
        # The panel sits on the client's own network, so the cloud can't call it. Queue the unlock; the
        # on-site connector at this property collects it within seconds (see /gates/commands).
        db.session.add(GateCommand(gate_id=g.id, action="unlock", status="pending", requested_by=who[:120],
                                   created_at=datetime.utcnow()))
        msg = "Unlock sent to the on-site connector. It opens as soon as the connector picks it up."
        reason = reason + " (queued)"
    elif g.controller_type == "http":
        err = _check_url(cfg.get("url"))
        if err:
            ok, msg = False, err
        else:
            import requests
            try:
                r = requests.request(cfg.get("method", "POST"), cfg["url"], headers=cfg.get("headers") or {}, timeout=5,
                                     allow_redirects=False)
                ok = r.status_code < 400
                msg = "Gate opened" if ok else f"Controller answered {r.status_code}"
            except requests.RequestException as e:
                ok, msg = False, f"Couldn't reach the controller: {type(e).__name__}"
    if log:
        db.session.add(AccessLog(time=datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), user=who, door=g.name,
                                 status=reason if ok else f"{reason} FAILED", org_id=g.org_id, gate_id=g.id,
                                 property_id=g.property_id))
        db.session.commit()
    return ok, msg


@gates_bp.route("/gates", methods=["GET"])
@jwt_required()
@admin_required
def list_gates():
    q = org_scope(Gate.query, Gate, get_current_user())
    if request.args.get("property_id", type=int):
        q = q.filter_by(property_id=request.args.get("property_id", type=int))
    return jsonify([gate_dict(g) for g in q.order_by(Gate.name).all()])


@gates_bp.route("/gates", methods=["POST"])
@jwt_required()
@admin_required
def create_gate():
    """Body: {property_id, name, controller_type: manual|http, unlock_url?, unlock_method?, unlock_headers?, auto_open?}.
    The device key is returned ONCE — put it in the camera/reader as the X-Gate-Key header."""
    user = get_current_user()
    data = request.get_json() or {}
    prop = org_scope(Property.query, Property, user).filter_by(id=data.get("property_id")).first()
    if not prop:
        return jsonify({"error": "Choose the property this gate belongs to"}), 400
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    ctype = data.get("controller_type") or "manual"
    if ctype not in CONTROLLER_TYPES:
        return jsonify({"error": f"controller_type must be one of {sorted(CONTROLLER_TYPES)}"}), 400
    cfg = _config_from(data)
    if ctype == "hartmann" and not (cfg.get("panel") or cfg.get("door")):
        return jsonify({"error": "Enter the panel name and door number so the connector knows which door to open"}), 400
    if ctype == "http":
        err = _check_url(cfg.get("url"))
        if err:
            return jsonify({"error": err}), 400
    kind = data.get("kind") or "entrance"
    if kind not in GATE_KINDS:
        return jsonify({"error": "kind must be entrance, garage or amenity"}), 400
    key = _new_key()
    g = Gate(org_id=prop.org_id, property_id=prop.id, name=name[:120], controller_type=ctype, kind=kind, deny_overdue=False,
             config_encrypted=encrypt_config(cfg) if cfg else None, auto_open=bool(data.get("auto_open")),
             key_hash=hash_key(key), key_prefix=key[:8], is_active=True)
    db.session.add(g)
    db.session.commit()
    return jsonify(gate_dict(g, api_key=key, note="Store this key now; it cannot be shown again.")), 201


@gates_bp.route("/gates/<int:gid>", methods=["PATCH", "PUT"])
@jwt_required()
@admin_required
def update_gate(gid):
    user = get_current_user()
    g = org_scope(Gate.query, Gate, user).filter_by(id=gid).first() or abort(404)
    data = request.get_json() or {}
    if "name" in data:
        if not (data["name"] or "").strip():
            return jsonify({"error": "name can't be empty"}), 400
        g.name = data["name"].strip()[:120]
    if "property_id" in data and data["property_id"] != g.property_id:
        prop = org_scope(Property.query, Property, user).filter_by(id=data["property_id"]).first()
        if not prop:
            return jsonify({"error": "Property not found"}), 400
        g.property_id, g.org_id = prop.id, prop.org_id
    if "controller_type" in data:
        if data["controller_type"] not in CONTROLLER_TYPES:
            return jsonify({"error": f"controller_type must be one of {sorted(CONTROLLER_TYPES)}"}), 400
        g.controller_type = data["controller_type"]
    if any(k in data for k in ("unlock_url", "unlock_method", "unlock_headers")):
        cfg = _config_from(data, decrypt_config(g.config_encrypted) if g.config_encrypted else {})
        g.config_encrypted = encrypt_config(cfg)
    if g.controller_type == "http":
        err = _check_url((decrypt_config(g.config_encrypted) if g.config_encrypted else {}).get("url"))
        if err:
            db.session.rollback()
            return jsonify({"error": err}), 400
    if "auto_open" in data:
        g.auto_open = bool(data["auto_open"])
    from audit import audit
    if "kind" in data:
        if data["kind"] not in GATE_KINDS:
            db.session.rollback()
            return jsonify({"error": "kind must be entrance, garage or amenity"}), 400
        g.kind = data["kind"]
    if "deny_overdue" in data:
        want = bool(data["deny_overdue"])
        if want:
            if (g.kind or "entrance") not in ("garage", "amenity"):
                db.session.rollback()
                return jsonify({"error": "Only a garage or amenity gate can refuse tenants with overdue rent, never an entrance.",
                                "code": "OVERDUE_DENIAL_NOT_ALLOWED", "warning": OVERDUE_WARNING}), 400
            if data.get("confirm_agreement_allows") is not True:
                db.session.rollback()
                return jsonify({"error": "Confirm that your lease/agreement allows refusing access for unpaid rent.",
                                "code": "CONFIRMATION_REQUIRED", "warning": OVERDUE_WARNING}), 428
            g.deny_overdue, g.deny_overdue_ack_at, g.deny_overdue_ack_by = True, datetime.utcnow(), user.id
            audit(user, "gate.overdue_denial_on", "gate", g.id, kind=g.kind)
        elif g.deny_overdue:
            g.deny_overdue = False
            audit(user, "gate.overdue_denial_off", "gate", g.id)
    if (g.kind or "entrance") not in ("garage", "amenity") and g.deny_overdue:
        g.deny_overdue = False                       # an entrance can never keep refusal on
        audit(user, "gate.overdue_denial_off", "gate", g.id, why="gate is an entrance")
    if "is_active" in data:
        g.is_active = bool(data["is_active"])
    extra = {}
    if data.get("rotate_key"):
        key = _new_key()
        g.key_hash, g.key_prefix = hash_key(key), key[:8]
        extra = {"api_key": key, "note": "New key. The old one stopped working. Store this one now."}
    db.session.commit()
    return jsonify(gate_dict(g, **extra))


@gates_bp.route("/gates/<int:gid>", methods=["DELETE"])
@jwt_required()
@admin_required
def delete_gate(gid):
    g = org_scope(Gate.query, Gate, get_current_user()).filter_by(id=gid).first() or abort(404)
    if AccessLog.query.filter_by(gate_id=g.id).first():
        g.is_active = False            # keep the access history; just switch the gate off
        db.session.commit()
        return jsonify({"msg": "Gate has history, so it was switched off instead of deleted"})
    db.session.delete(g)
    db.session.commit()
    return jsonify({"msg": "Gate deleted"})


@gates_bp.route("/gates/<int:gid>/unlock", methods=["POST"])
@jwt_required()
@admin_required
def unlock_gate(gid):
    user = get_current_user()
    g = org_scope(Gate.query, Gate, user).filter_by(id=gid).first() or abort(404)
    if not g.is_active:
        return jsonify({"error": "This gate is switched off"}), 409
    ok, msg = open_gate(g, user.email)
    return jsonify({"ok": ok, "msg": msg}), (200 if ok else 502)


# ── On-site connector side (authenticated with the gate's own device key) ─────────────────────────
def _gate_from_key():
    supplied = request.headers.get("X-Gate-Key", "")
    if not supplied.startswith("gk_"):
        return None
    g = Gate.query.filter_by(key_hash=hash_key(supplied), is_active=True).first()
    if g:
        from plans import device_allowed
        if not device_allowed(g.org_id, "access"):
            return None                  # the client's plan no longer includes gates: the key stops working
        g.last_seen = datetime.utcnow()
    return g


@gates_bp.route("/gates/commands", methods=["GET"])
def poll_commands():
    """Connector polls (every second or two). Returns this gate's fresh pending commands and marks them sent.
    Commands older than COMMAND_TTL_SECONDS are expired instead of delivered."""
    from datetime import timedelta
    g = _gate_from_key()
    if not g:
        return jsonify({"error": "Unauthorized"}), 401
    cutoff = datetime.utcnow() - timedelta(seconds=COMMAND_TTL_SECONDS)
    out = []
    for c in GateCommand.query.filter_by(gate_id=g.id, status="pending").order_by(GateCommand.id).all():
        if c.created_at < cutoff:
            c.status, c.updated_at, c.message = "expired", datetime.utcnow(), "Not collected in time"
            continue
        c.status, c.updated_at = "sent", datetime.utcnow()
        cfg = decrypt_config(g.config_encrypted) if g.config_encrypted else {}
        out.append({"id": c.id, "action": c.action, "panel": cfg.get("panel"), "door": cfg.get("door"),
                    "pulse_seconds": cfg.get("pulse_seconds") or 3})
    db.session.commit()
    return jsonify({"gate": g.name, "commands": out})


@gates_bp.route("/gates/commands/<int:cid>/ack", methods=["POST"])
def ack_command(cid):
    """Connector reports the outcome: {ok: true|false, message?}. Failures are written to the access log."""
    g = _gate_from_key()
    if not g:
        return jsonify({"error": "Unauthorized"}), 401
    c = GateCommand.query.filter_by(id=cid, gate_id=g.id).first() or abort(404)
    data = request.get_json(silent=True) or {}
    ok = bool(data.get("ok"))
    c.status, c.updated_at, c.message = ("done" if ok else "failed"), datetime.utcnow(), str(data.get("message") or "")[:300]
    if not ok:
        db.session.add(AccessLog(time=datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), user=c.requested_by or "?", door=g.name,
                                 status="unlock FAILED at panel", org_id=g.org_id, gate_id=g.id, property_id=g.property_id))
    db.session.commit()
    return jsonify({"msg": "Recorded"})
