"""Run EstateCore side by side with the platform a client uses today (read-only, one-way mirror).

POST /integrations/import/rent-roll     one-file import of an exported rent roll (properties+tenants+leases)
POST /integrations/import/<entity>      CSV import of properties|tenants|leases|invoices|payments|maintenance
GET  /integrations/providers            API presets and what each needs
POST /integrations/connect              save an API connection (credentials are encrypted at rest)
GET  /integrations                      this organization's connections
POST /integrations/<id>/test            log in and fetch one page per resource (writes nothing)
POST /integrations/<id>/sync            sync now      DELETE /integrations/<id>
GET  /integrations/runs                 recent sync history
PUT  /integrations/mode                 {"mode": "shadow"|"primary"}
"""
import json
from datetime import datetime, timedelta

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required

from decorators import ADMIN_ROLES, get_current_user
from extensions import db
from integrations import core, csv_import
from integrations.crypto import decrypt_config, encrypt_config
from integrations.rest_adapter import PRESETS, RestAdapter
from models import IntegrationConnection, Organization, SyncRun

integrations_bp = Blueprint("integrations", __name__, url_prefix="/integrations")
MAX_CSV_BYTES = 5 * 1024 * 1024
# Where a file came from. A fixed list, so the same system is always the same source (a typo would otherwise
# create a second copy of every building and tenant).
SOURCES = ("csv", "appfolio", "rentmanager", "buildium", "yardi", "propertyware", "rentvine", "rentec", "doorloop", "other")


def _source():
    src = (request.form.get("source") or "csv").strip().lower()
    src = {"appfolio_reports": "appfolio", "rent manager": "rentmanager", "rent_manager": "rentmanager"}.get(src, src)
    return src if src in SOURCES else None


def _audit(action, org, **detail):
    from audit import audit
    audit(get_current_user(), action, "organization", org.id, org_id=org.id, **detail)


def _admin_org():
    user = get_current_user()
    # Integrations change org-wide data and billing, so only the organisation owner (or platform admin) may use them.
    if not user or user.role not in ("super_admin", "platform_admin"):
        return None, (jsonify({"error": "Only the account owner can manage integrations", "code": "OWNER_ONLY"}), 403)
    if user.role == "platform_admin":
        # the operator works inside one client at a time, named with client_id
        body = request.get_json(silent=True) if request.is_json else None
        cid = request.args.get("client_id") or request.form.get("client_id") or (body or {}).get("client_id")
        if not cid or not str(cid).isdigit():
            return None, (jsonify({"error": "Pick the client this is for", "code": "CLIENT_REQUIRED"}), 400)
        org = Organization.query.get(int(cid))
        if not org:
            return None, (jsonify({"error": "That client does not exist"}), 404)
        return org, None
    org = Organization.query.get(user.org_id) if user.org_id else None
    if not org:
        return None, (jsonify({"error": "Your account is not attached to an organization"}), 400)
    return org, None


def is_shadow(org_id):
    """True when another platform is the system of record for this organization."""
    org = Organization.query.get(org_id) if org_id else None
    return bool(org and org.operating_mode == "shadow")


def shadow_block(org_id, what="This action"):
    if is_shadow(org_id):
        return jsonify({"error": f"{what} is disabled: this organization is in shadow mode and its other "
                                 "platform remains the system of record.", "code": "SHADOW_MODE"}), 409
    return None


def _conn_dict(c):
    return {"id": c.id, "provider": c.provider, "label": c.label, "enabled": c.enabled, "sync_minutes": c.sync_minutes,
            "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
            "last_status": c.last_status, "last_error": c.last_error}


# ── CSV ───────────────────────────────────────────────────────────────────────
def _csv_bytes():
    f = request.files.get("file")
    if not f:
        return None, (jsonify({"error": "Attach the CSV as form field 'file'"}), 400)
    data = f.read(MAX_CSV_BYTES + 1)
    if len(data) > MAX_CSV_BYTES:
        return None, (jsonify({"error": "File too large (max 5 MB)"}), 413)
    return data, None


def _record_run(org, provider, source, ok, summary, conn=None):
    db.session.add(SyncRun(connection_id=conn.id if conn else None, org_id=org.id, provider=provider, source=source,
                           ok=ok, summary=json.dumps(summary)[:20000]))
    db.session.commit()


@integrations_bp.route("/import/rent-roll", methods=["POST"])
@jwt_required()
def import_rent_roll():
    org, err = _admin_org()
    if err:
        return err
    data, err = _csv_bytes()
    if err:
        return err
    provider = _source()
    if not provider:
        return jsonify({"error": f"source must be one of {', '.join(SOURCES)}"}), 400
    dry = request.form.get("dry_run", "").lower() in ("1", "true", "yes")
    try:
        records, report = csv_import.parse_rent_roll(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    result = core.apply_records(org.id, provider, records, dry_run=dry)
    if not dry:
        _audit("import.rent_roll", org, source=provider, entities=result["entities"])
        _record_run(org, provider, "csv", True, result)
    return jsonify({"dry_run": dry, "mapping": report, **result})


@integrations_bp.route("/import/<entity>", methods=["POST"])
@jwt_required()
def import_entity(entity):
    org, err = _admin_org()
    if err:
        return err
    if entity not in csv_import.FIELDS:
        return jsonify({"error": f"entity must be one of {sorted(csv_import.FIELDS)}"}), 404
    data, err = _csv_bytes()
    if err:
        return err
    provider = _source()
    if not provider:
        return jsonify({"error": f"source must be one of {', '.join(SOURCES)}"}), 400
    dry = request.form.get("dry_run", "").lower() in ("1", "true", "yes")
    try:
        explicit = json.loads(request.form.get("column_map") or "null")
        records, report = csv_import.parse(entity, data, explicit)
    except (ValueError, TypeError) as e:
        return jsonify({"error": str(e)}), 400
    records = csv_import.derive_ids(entity, records)
    result = core.apply_records(org.id, provider, {entity: records}, dry_run=dry)
    if not dry:
        _audit(f"import.{entity}", org, source=provider, entities=result["entities"])
        _record_run(org, provider, "csv", True, result)
    return jsonify({"dry_run": dry, "mapping": report, **result})


# ── API connections ───────────────────────────────────────────────────────────
@integrations_bp.route("/providers", methods=["GET"])
@jwt_required()
def providers():
    org, err = _admin_org()
    if err:
        return err
    return jsonify({k: {"help": v["help"], "required": v["required"], "resources": sorted(v["resources"])}
                    for k, v in PRESETS.items()} | {"csv": {"help": "Export from any platform and upload (see /integrations/import/*).",
                                                            "required": [], "resources": sorted(csv_import.FIELDS)}})


@integrations_bp.route("/connect", methods=["POST"])
@jwt_required()
def connect():
    org, err = _admin_org()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    provider = data.get("provider")
    if provider not in PRESETS:
        return jsonify({"error": f"provider must be one of {sorted(PRESETS)}"}), 400
    cfg = data.get("config") or {}
    missing = [k for k in PRESETS[provider]["required"] if not cfg.get(k)]
    if missing:
        return jsonify({"error": f"config is missing: {', '.join(missing)}"}), 400
    try:
        RestAdapter(provider, cfg)           # validates https and shape before storing anything
    except (ValueError, KeyError) as e:
        return jsonify({"error": str(e)}), 400
    conn = IntegrationConnection(org_id=org.id, provider=provider, label=(data.get("label") or provider)[:120],
                                 config_encrypted=encrypt_config(cfg), sync_minutes=max(int(data.get("sync_minutes") or 60), 15))
    db.session.add(conn)
    db.session.flush()
    _audit("import.connection_added", org, provider=provider, connection=conn.id)
    db.session.commit()
    return jsonify(_conn_dict(conn)), 201


def _own(cid, org):
    return IntegrationConnection.query.filter_by(id=cid, org_id=org.id).first_or_404()


@integrations_bp.route("", methods=["GET"])
@jwt_required()
def list_connections():
    org, err = _admin_org()
    if err:
        return err
    return jsonify({"mode": org.operating_mode or "primary",
                    "connections": [_conn_dict(c) for c in IntegrationConnection.query.filter_by(org_id=org.id).all()]})


@integrations_bp.route("/<int:cid>", methods=["DELETE"])
@jwt_required()
def delete_connection(cid):
    org, err = _admin_org()
    if err:
        return err
    conn = _own(cid, org)
    _audit("import.connection_removed", org, provider=conn.provider, connection=conn.id)
    db.session.delete(conn)     # mirrored data stays; only the live link is removed
    db.session.commit()
    return jsonify({"msg": "Connection removed. Data already mirrored was kept."})


@integrations_bp.route("/<int:cid>/test", methods=["POST"])
@jwt_required()
def test_connection(cid):
    org, err = _admin_org()
    if err:
        return err
    conn = _own(cid, org)
    try:
        ad = RestAdapter(conn.provider, decrypt_config(conn.config_encrypted))
        records = ad.fetch_all()
    except Exception as e:      # noqa: BLE001
        return jsonify({"ok": False, "error": _safe_err(e)}), 200
    # what a dry run would do, so nothing is written until it looks right
    preview = core.apply_records(org.id, conn.provider, records, dry_run=True, full=True)
    return jsonify({"ok": True, "counts": {k: len(v) for k, v in records.items()}, "sample": {k: v[:2] for k, v in records.items()},
                    "check": getattr(ad, "seen", {}), "would_do": preview})


def _safe_err(e):
    return f"{type(e).__name__}: {str(e)[:300]}"


def sync_connection(conn):
    """Fetch from the other platform and mirror it. Used by the endpoint and the scheduler."""
    org = Organization.query.get(conn.org_id)
    try:
        records = RestAdapter(conn.provider, decrypt_config(conn.config_encrypted)).fetch_all()
        result = core.apply_records(conn.org_id, conn.provider, records, full=True)
        from audit import audit
        audit(None, "import.synced", "integration_connection", conn.id, org_id=conn.org_id, entities=result["entities"])
        conn.last_status, conn.last_error = "ok", None
        _record_run(org, conn.provider, "api", True, result, conn)
    except Exception as e:      # noqa: BLE001
        db.session.rollback()
        conn = IntegrationConnection.query.get(conn.id)
        conn.last_status, conn.last_error = "error", _safe_err(e)[:500]
        result = {"error": conn.last_error}
        _record_run(org, conn.provider, "api", False, result, conn)
    conn.last_sync_at = datetime.utcnow()
    db.session.commit()
    return result


@integrations_bp.route("/<int:cid>/sync", methods=["POST"])
@jwt_required()
def sync_now(cid):
    org, err = _admin_org()
    if err:
        return err
    conn = _own(cid, org)
    result = sync_connection(conn)
    return jsonify({"ok": conn.last_status == "ok", **result}), 200 if conn.last_status == "ok" else 502


@integrations_bp.route("/runs", methods=["GET"])
@jwt_required()
def runs():
    org, err = _admin_org()
    if err:
        return err
    rows = SyncRun.query.filter_by(org_id=org.id).order_by(SyncRun.id.desc()).limit(30).all()
    return jsonify([{"id": r.id, "provider": r.provider, "source": r.source, "ok": r.ok,
                     "started_at": r.started_at.isoformat(), "summary": json.loads(r.summary or "{}")} for r in rows])


@integrations_bp.route("/mode", methods=["PUT"])
@jwt_required()
def set_mode():
    org, err = _admin_org()
    if err:
        return err
    mode = (request.get_json(silent=True) or {}).get("mode")
    if mode not in ("shadow", "primary"):
        return jsonify({"error": "mode must be 'shadow' or 'primary'"}), 400
    from audit import audit
    audit(get_current_user(), "org.mode_change", "organization", org.id, org_id=org.id, old=org.operating_mode or "primary", new=mode)
    org.operating_mode = mode
    db.session.commit()
    return jsonify({"mode": mode})


def sync_due_connections(app):
    """Scheduler entry point: sync every enabled connection whose interval has elapsed."""
    with app.app_context():
        now = datetime.utcnow()
        for conn in IntegrationConnection.query.filter_by(enabled=True).all():
            if conn.last_sync_at and conn.last_sync_at + timedelta(minutes=conn.sync_minutes or 60) > now:
                continue
            try:
                sync_connection(conn)
            except Exception:       # noqa: BLE001
                db.session.rollback()
                current_app.logger.exception("Integration sync %s failed", conn.id)
