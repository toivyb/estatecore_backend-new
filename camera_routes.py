"""Camera event ingestion for on-site connectors, plus admin views.

Video never reaches this server. An on-site connector (see connector/) watches the client's
cameras / recorder, and pushes small events (kind, confidence, optional JPEG snapshot, optional
clip URL). The server classifies severity and notifies the org's admins.

Connector auth: header  X-Connector-Key: <key>  (sha256-hashed at rest, shown once at creation).
"""
import base64
import binascii
import hashlib
import os
import secrets
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request, abort, g
from flask_jwt_extended import jwt_required
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import Camera, CameraEvent, Connector, Notification, Property, User
from uploads import signed_url
from decorators import admin_required, get_current_user, org_scope, ADMIN_ROLES

camera_bp = Blueprint("camera", __name__, url_prefix="/camera")

VALID_KINDS = {"person", "vehicle", "motion", "intrusion", "package_left", "package_removed",
               "tamper", "offline", "online", "other"}
ZONE_TYPES = {"general", "package_area", "entrance", "perimeter"}
OFFLINE_AFTER = timedelta(minutes=10)
MAX_SNAPSHOT_BYTES = 1_500_000
def _after_hours_settings():
    """Time zone and after-hours window (Server settings in the app, else .env, else 22:00-06:00 New York)."""
    import platform_config as pc
    try:
        tz = ZoneInfo(pc.get("CAMERA_TZ") or "America/New_York")
    except Exception:
        tz = ZoneInfo("America/New_York")
    return tz, pc.get_int("CAMERA_AFTER_HOURS_START"), pc.get_int("CAMERA_AFTER_HOURS_END")


# ── severity rules (deterministic, documented; not ML) ───────────────────────
def is_after_hours(ts_utc):
    tz, start, end = _after_hours_settings()
    h = ts_utc.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz).hour
    return h >= start or h < end


def classify(kind, zone_type, occurred_at):
    """Return (severity, summary)."""
    after = is_after_hours(occurred_at)
    if kind in ("intrusion", "tamper"):
        return "high", f"{kind.title()} detected"
    if kind == "package_removed":
        return "high", "Package removed: possible theft, review the clip"
    if kind == "person":
        if after and zone_type in ("package_area", "entrance", "perimeter"):
            return "high", f"Person in {zone_type.replace('_', ' ')} after hours"
        if after:
            return "medium", "Person detected after hours"
        return "low", "Person detected"
    if kind == "vehicle":
        return ("medium", "Vehicle at perimeter after hours") if after and zone_type == "perimeter" else ("low", "Vehicle detected")
    if kind == "offline":
        return "medium", "Camera offline"
    return "low", kind.replace("_", " ").capitalize()


# ── connector auth ───────────────────────────────────────────────────────────
def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def connector_required(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*a, **kw):
        key = request.headers.get("X-Connector-Key", "")
        c = Connector.query.filter_by(key_hash=_hash(key), is_active=True).first() if key else None
        if not c:
            return jsonify({"error": "Invalid connector key"}), 401
        c.last_seen = datetime.utcnow()
        g.connector = c
        from plans import device_allowed
        if not device_allowed(c.org_id, "complete"):
            return jsonify({"error": "This client's plan doesn't include cameras", "code": "PLAN_UPGRADE"}), 403
        return fn(*a, **kw)
    return wrapper


def _camera_for(conn, external_id, name=None):
    cam = Camera.query.filter_by(property_id=conn.property_id, external_id=external_id).first()
    if not cam:
        cam = Camera(org_id=conn.org_id, property_id=conn.property_id, connector_id=conn.id,
                     external_id=external_id, name=(name or external_id)[:120])
        db.session.add(cam)
        db.session.flush()
    return cam


def _notify_admins(org_id, title, body):
    q = User.query.filter(User.role.in_(ADMIN_ROLES))
    q = q.filter(User.org_id == org_id) if org_id else q.filter(User.role == "platform_admin")
    for u in q.all():
        db.session.add(Notification(user_id=u.id, title=title, body=body, type="camera",
                                    is_read=False, created_at=datetime.utcnow()))


def _save_snapshot(conn, b64):
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        abort(400, description="snapshot_b64 is not valid base64")
    if len(raw) > MAX_SNAPSHOT_BYTES:
        abort(413, description="snapshot too large (max 1.5 MB)")
    if not raw.startswith(b"\xff\xd8\xff"):
        abort(400, description="snapshot must be a JPEG")
    from uploads import save_bytes, stored_path
    name = f"{uuid.uuid4().hex}.jpg"
    save_bytes(f"camera/{conn.org_id or 0}/{name}", raw)
    return stored_path("camera", str(conn.org_id or 0), name)


def _mark_online(cam, now):
    """Returns True if the camera just came back."""
    cam.last_seen = now
    if cam.is_offline:
        cam.is_offline = False
        return True
    return False


# ── connector endpoints ──────────────────────────────────────────────────────
@camera_bp.route("/events", methods=["POST"])
@connector_required
def ingest_event():
    """
    Body: { camera_id: "<external id>", camera_name?, kind, confidence?, occurred_at? (ISO UTC),
            snapshot_b64? (JPEG), clip_url?, event_id? (connector-side id for dedupe) }
    """
    if (request.content_length or 0) > 3_000_000:
        return jsonify({"error": "payload too large"}), 413
    conn = g.connector
    data = request.get_json(silent=True) or {}
    kind = data.get("kind")
    ext = data.get("camera_id")
    if kind not in VALID_KINDS:
        return jsonify({"error": f"kind must be one of {sorted(VALID_KINDS)}"}), 400
    if not ext:
        return jsonify({"error": "camera_id is required"}), 400
    now = datetime.utcnow()
    occurred = now
    if data.get("occurred_at"):
        try:
            parsed = datetime.fromisoformat(data["occurred_at"].replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
            occurred = parsed
        except ValueError:
            return jsonify({"error": "occurred_at must be ISO 8601"}), 400
        if occurred > now + timedelta(minutes=5):
            occurred = now
    conf = data.get("confidence")
    if conf is not None:
        try:
            conf = max(0.0, min(1.0, float(conf)))
        except (TypeError, ValueError):
            return jsonify({"error": "confidence must be a number 0-1"}), 400

    cam = _camera_for(conn, str(ext), data.get("camera_name"))
    if not cam.is_active:
        return jsonify({"status": "ignored", "reason": "camera disabled"}), 202
    came_back = _mark_online(cam, now)
    severity, summary = classify(kind, cam.zone_type or "general", occurred)

    dedupe = str(data["event_id"])[:120] if data.get("event_id") else None
    if dedupe and CameraEvent.query.filter_by(connector_id=conn.id, dedupe_key=dedupe).first():
        return jsonify({"status": "duplicate"}), 200

    ev = CameraEvent(org_id=conn.org_id, property_id=conn.property_id, camera_id=cam.id, connector_id=conn.id,
                     kind=kind, severity=severity, confidence=conf, summary=summary, occurred_at=occurred,
                     clip_url=(data.get("clip_url") or None), dedupe_key=dedupe)
    if data.get("snapshot_b64"):
        ev.snapshot_url = _save_snapshot(conn, data["snapshot_b64"])
    db.session.add(ev)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"status": "duplicate"}), 200
    if severity in ("high", "medium"):
        prop = Property.query.get(conn.property_id)
        _notify_admins(conn.org_id, f"[{severity.upper()}] {summary}",
                       f"{prop.name if prop else 'Property'} / {cam.name}" + (f" ({cam.location})" if cam.location else ""))
    if came_back:
        db.session.add(CameraEvent(org_id=conn.org_id, property_id=conn.property_id, camera_id=cam.id,
                                   connector_id=conn.id, kind="online", severity="low",
                                   summary="Camera back online", occurred_at=now))
    db.session.commit()
    return jsonify({"status": "stored", "id": ev.id, "severity": severity}), 201


@camera_bp.route("/heartbeat", methods=["POST"])
@connector_required
def heartbeat():
    """Body: { cameras: [ {camera_id, name?, online: bool} ] }. Keeps offline detection accurate."""
    conn = g.connector
    now = datetime.utcnow()
    count = 0
    for item in (request.get_json(silent=True) or {}).get("cameras", [])[:500]:
        if not item.get("camera_id"):
            continue
        cam = _camera_for(conn, str(item["camera_id"]), item.get("name"))
        if item.get("online", True):
            if _mark_online(cam, now):
                db.session.add(CameraEvent(org_id=conn.org_id, property_id=conn.property_id, camera_id=cam.id,
                                           connector_id=conn.id, kind="online", severity="low",
                                           summary="Camera back online", occurred_at=now))
        count += 1
    db.session.commit()
    return jsonify({"status": "ok", "cameras": count})


def sweep_offline(now=None):
    """Flag cameras silent for OFFLINE_AFTER (run every few minutes by the scheduler)."""
    now = now or datetime.utcnow()
    cutoff = now - OFFLINE_AFTER
    flagged = 0
    for cam in Camera.query.filter(Camera.is_active == True, Camera.is_offline == False,  # noqa: E712
                                   Camera.last_seen != None, Camera.last_seen < cutoff).all():  # noqa: E711
        cam.is_offline = True
        sev, summary = classify("offline", cam.zone_type or "general", now)
        db.session.add(CameraEvent(org_id=cam.org_id, property_id=cam.property_id, camera_id=cam.id,
                                   connector_id=cam.connector_id, kind="offline", severity=sev,
                                   summary=summary, occurred_at=now))
        _notify_admins(cam.org_id, "[MEDIUM] Camera offline", f"{cam.name} has not reported since {cam.last_seen:%H:%M} UTC")
        flagged += 1
    db.session.commit()
    return flagged


# ── admin endpoints ──────────────────────────────────────────────────────────
def d_event(e):
    return {"id": e.id, "property_id": e.property_id, "camera_id": e.camera_id, "kind": e.kind,
            "severity": e.severity, "confidence": e.confidence, "summary": e.summary,
            "snapshot_url": signed_url(e.snapshot_url), "clip_url": e.clip_url, "status": e.status,
            "occurred_at": e.occurred_at.isoformat() + "Z"}


@camera_bp.route("/events", methods=["GET"])
@jwt_required()
@admin_required
def list_events():
    q = org_scope(CameraEvent.query, CameraEvent, get_current_user())
    for field in ("severity", "status", "kind"):
        if request.args.get(field):
            q = q.filter(getattr(CameraEvent, field) == request.args[field])
    if request.args.get("property_id"):
        q = q.filter_by(property_id=request.args.get("property_id", type=int))
    limit = min(request.args.get("limit", 100, type=int), 500)
    return jsonify([d_event(e) for e in q.order_by(CameraEvent.occurred_at.desc()).limit(limit).all()])


@camera_bp.route("/events/<int:eid>", methods=["PATCH"])
@jwt_required()
@admin_required
def review_event(eid):
    user = get_current_user()
    e = org_scope(CameraEvent.query, CameraEvent, user).filter_by(id=eid).first() or abort(404)
    status = (request.get_json() or {}).get("status")
    if status not in ("acknowledged", "dismissed", "new"):
        return jsonify({"error": "status must be acknowledged, dismissed or new"}), 400
    e.status, e.reviewed_by = status, user.id
    db.session.commit()
    return jsonify(d_event(e))


@camera_bp.route("/summary", methods=["GET"])
@jwt_required()
@admin_required
def summary():
    user = get_current_user()
    since = datetime.utcnow() - timedelta(hours=24)
    events = org_scope(CameraEvent.query, CameraEvent, user).filter(CameraEvent.occurred_at >= since).all()
    cams = org_scope(Camera.query, Camera, user).filter_by(is_active=True).all()
    return jsonify({
        "last_24h": {"total": len(events),
                     "high": sum(e.severity == "high" for e in events),
                     "medium": sum(e.severity == "medium" for e in events),
                     "unreviewed_high": sum(e.severity == "high" and e.status == "new" for e in events)},
        "cameras": {"total": len(cams), "offline": sum(c.is_offline for c in cams)},
    })


@camera_bp.route("/cameras", methods=["GET"])
@jwt_required()
@admin_required
def list_cameras():
    q = org_scope(Camera.query, Camera, get_current_user())
    return jsonify([{"id": c.id, "property_id": c.property_id, "external_id": c.external_id, "name": c.name,
                     "location": c.location, "zone_type": c.zone_type, "is_active": c.is_active,
                     "is_offline": c.is_offline,
                     "last_seen": c.last_seen.isoformat() + "Z" if c.last_seen else None} for c in q.all()])


@camera_bp.route("/cameras", methods=["POST"])
@jwt_required()
@admin_required
def add_camera():
    """Add a camera to a property. Body: {property_id, name, location?, zone_type?}.
    (Cameras reported by an on-site connector appear on their own; this is for adding/labelling one by hand.)"""
    user = get_current_user()
    data = request.get_json() or {}
    prop = org_scope(Property.query, Property, user).filter_by(id=data.get("property_id")).first()
    if not prop:
        return jsonify({"error": "Choose a property for this camera"}), 400
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    zone = data.get("zone_type") or "general"
    if zone not in ZONE_TYPES:
        return jsonify({"error": f"zone_type must be one of {sorted(ZONE_TYPES)}"}), 400
    ext = (data.get("external_id") or "").strip() or "manual-" + secrets.token_hex(4)
    if Camera.query.filter_by(property_id=prop.id, external_id=ext).first():
        return jsonify({"error": "A camera with that id already exists on this property"}), 409
    c = Camera(org_id=prop.org_id, property_id=prop.id, external_id=ext[:120], name=name[:120],
               location=(data.get("location") or "")[:200] or None, zone_type=zone, is_active=True)
    db.session.add(c)
    db.session.commit()
    return jsonify({"id": c.id, "property_id": c.property_id, "name": c.name, "location": c.location,
                    "zone_type": c.zone_type, "external_id": c.external_id}), 201


@camera_bp.route("/cameras/<int:cid>", methods=["DELETE"])
@jwt_required()
@admin_required
def delete_camera(cid):
    """Removes the camera. Past events stay (they reference the property, not the camera row)."""
    c = org_scope(Camera.query, Camera, get_current_user()).filter_by(id=cid).first() or abort(404)
    if CameraEvent.query.filter_by(camera_id=c.id).first():
        c.is_active = False                    # it has recorded events: switch off, keep the history intact
        db.session.commit()
        return jsonify({"msg": "Camera has recorded events, so it was switched off instead of deleted"})
    db.session.delete(c)
    db.session.commit()
    return jsonify({"msg": "Camera deleted"})


@camera_bp.route("/cameras/<int:cid>", methods=["PATCH"])
@jwt_required()
@admin_required
def update_camera(cid):
    c = org_scope(Camera.query, Camera, get_current_user()).filter_by(id=cid).first() or abort(404)
    data = request.get_json() or {}
    if "zone_type" in data:
        if data["zone_type"] not in ZONE_TYPES:
            return jsonify({"error": f"zone_type must be one of {sorted(ZONE_TYPES)}"}), 400
        c.zone_type = data["zone_type"]
    for f in ("name", "location"):
        if f in data:
            setattr(c, f, (data[f] or "")[:200])
    if "is_active" in data:
        c.is_active = bool(data["is_active"])
    db.session.commit()
    return jsonify({"msg": "Updated"})


@camera_bp.route("/connectors", methods=["GET"])
@jwt_required()
@admin_required
def list_connectors():
    q = org_scope(Connector.query, Connector, get_current_user())
    return jsonify([{"id": c.id, "name": c.name, "property_id": c.property_id, "key_prefix": c.key_prefix,
                     "is_active": c.is_active,
                     "last_seen": c.last_seen.isoformat() + "Z" if c.last_seen else None} for c in q.all()])


@camera_bp.route("/connectors", methods=["POST"])
@jwt_required()
@admin_required
def create_connector():
    """Returns the API key ONCE; only its hash is stored."""
    user = get_current_user()
    data = request.get_json() or {}
    prop = org_scope(Property.query, Property, user).filter_by(id=data.get("property_id")).first() or abort(404)
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    key = "ec_" + secrets.token_urlsafe(32)
    c = Connector(org_id=prop.org_id, property_id=prop.id, name=name, key_hash=_hash(key), key_prefix=key[:8])
    db.session.add(c)
    db.session.commit()
    out = {"id": c.id, "api_key": key, "note": "Store this key now; it cannot be shown again."}
    if data.get("package"):
        out["package_url"] = _stash_package(_build_package(key, name))
    return jsonify(out), 201


# ── ready-to-install connector package ───────────────────────────────────────
# The key exists only at the moment of creation (only its hash is stored), so the zip is built then and held in
# memory for 5 minutes behind a random one-use address: the admin downloads it once, and nothing keeps the key.
_PACKAGES = {}


def _stash_package(blob):
    now = datetime.utcnow()
    for t in [t for t, (_, exp) in _PACKAGES.items() if exp < now]:
        _PACKAGES.pop(t, None)
    token = secrets.token_urlsafe(32)
    _PACKAGES[token] = (blob, now + timedelta(minutes=5))
    return "/camera/connectors/package/" + token


def _build_package(key, name):
    import io
    import json
    import zipfile
    from platform_config import base_url
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "connector")
    cfg = {"server_url": base_url(), "connector_key": key, "heartbeat_cameras": [],
           "sources": [{"type": "webhook", "port": 8099, "token": secrets.token_urlsafe(12)}]}
    run = ("@echo off\r\ncd /d \"%~dp0\"\r\n"
           "python estate_connector.py config.json >> connector.log 2>&1\r\n")
    install = (
        "@echo off\r\n"
        "rem Double-click on the PC at this location: installs and starts the EstateCore connector.\r\n"
        "cd /d \"%~dp0\"\r\n"
        "where python >nul 2>nul || (echo Python 3 is not installed. Install it from python.org ^(tick 'Add to PATH'^), then run this again. & pause & exit /b 1)\r\n"
        "python -m pip install --quiet --disable-pip-version-check requests\r\n"
        "schtasks /Delete /TN \"EstateCore Connector\" /F >nul 2>nul\r\n"
        "schtasks /Create /TN \"EstateCore Connector\" /SC ONLOGON /F /TR \"\\\"%~dp0run-connector.bat\\\"\"\r\n"
        "if errorlevel 1 (echo Could not set it to start at sign-in. Right-click install.bat and choose Run as administrator. & pause & exit /b 1)\r\n"
        "schtasks /End /TN \"EstateCore Connector\" >nul 2>nul\r\n"
        "schtasks /Run /TN \"EstateCore Connector\"\r\n"
        "if errorlevel 1 (echo Could not start it. & pause & exit /b 1)\r\n"
        "echo The connector is running and will start again whenever this PC signs in.\r\n"
        "echo Log: %~dp0connector.log\r\n"
        "pause\r\n")
    readme = (
        "EstateCore on-site connector - %s\r\n\r\n"
        "1. Double-click install.bat on the PC at this location (it needs Python 3).\r\n"
        "2. Open config.json in Notepad to add your cameras under \"sources\" (see config.example.json).\r\n"
        "   Then run install.bat again to restart it.\r\n"
        "3. Keep this folder private: config.json holds this connector's key. If it leaks, revoke the connector in the app.\r\n"
        % name)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(here, "estate_connector.py"), "estate_connector.py")
        z.write(os.path.join(here, "config.example.json"), "config.example.json")
        z.writestr("config.json", json.dumps(cfg, indent=2))
        z.writestr("install.bat", install)
        z.writestr("run-connector.bat", run)
        z.writestr("README.txt", readme)
    return buf.getvalue()


@camera_bp.route("/connectors/package/<token>", methods=["GET"])
def download_package(token):
    from flask import Response
    blob, exp = _PACKAGES.pop(token, (None, None))          # one use
    if blob is None or exp < datetime.utcnow():
        abort(404)
    return Response(blob, mimetype="application/zip",
                    headers={"Content-Disposition": "attachment; filename=estatecore-connector.zip", "Cache-Control": "no-store"})


@camera_bp.route("/connectors/<int:cid>", methods=["DELETE"])
@jwt_required()
@admin_required
def revoke_connector(cid):
    c = org_scope(Connector.query, Connector, get_current_user()).filter_by(id=cid).first() or abort(404)
    c.is_active = False
    db.session.commit()
    return jsonify({"msg": "Connector revoked"})
