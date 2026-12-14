"""Server settings screen (platform admin only): Stripe keys, web address, rent rules, gate key...
Changing anything needs the admin's password again. Secrets are never sent back, only "set" + last 4."""
from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

import platform_config
from audit import audit
from decorators import get_current_user, require_roles
from extensions import db

platform_bp = Blueprint("platform", __name__)


@platform_bp.route("/platform/settings", methods=["GET"])
@jwt_required()
@require_roles("platform_admin")
def get_platform_settings():
    return jsonify(platform_config.view())


@platform_bp.route("/platform/settings", methods=["PUT", "PATCH"])
@jwt_required()
@require_roles("platform_admin")
def put_platform_settings():
    me = get_current_user()
    d = request.get_json() or {}
    if not me.check_password(d.get("password") or ""):
        return jsonify({"error": "Enter your own login password to change server settings", "code": "PASSWORD_REQUIRED"}), 403
    changed, err = platform_config.save(d.get("values") or {}, d.get("clear") or [], user=me)
    if err:
        return jsonify({"error": err}), 400
    if changed:
        from flask import current_app
        platform_config.apply_runtime(current_app)
    return jsonify({**platform_config.view(), "changed": changed})


@platform_bp.route("/platform/settings/test-stripe", methods=["POST"])
@jwt_required()
@require_roles("platform_admin")
def test_stripe():
    import stripe
    platform_config.apply_stripe()
    if not stripe.api_key:
        return jsonify({"ok": False, "message": "No Stripe secret key is saved yet"}), 422
    try:
        acct = stripe.Account.retrieve()
        name = ((acct.get("settings") or {}).get("dashboard") or {}).get("display_name") or acct.get("email") or acct.get("id")
        mode = "LIVE" if stripe.api_key.split("_")[1] == "live" else "TEST"
        return jsonify({"ok": True, "message": f"Stripe key works ({mode} mode): {name}"})
    except stripe.AuthenticationError:
        return jsonify({"ok": False, "message": "Stripe rejected that key"}), 422
    except stripe.StripeError as e:
        return jsonify({"ok": False, "message": f"Stripe answered: {type(e).__name__}"}), 502
    except Exception as e:
        return jsonify({"ok": False, "message": f"Couldn't reach Stripe ({type(e).__name__})"}), 502


@platform_bp.route("/platform/settings/test-bills-inbox", methods=["POST"])
@jwt_required()
@require_roles("platform_admin")
def test_bills_inbox():
    import bills
    ok, message = bills.test_inbox()
    return jsonify({"ok": ok, "message": message}), (200 if ok else 422)


_backup_running = {"on": False}


@platform_bp.route("/platform/backups", methods=["GET"])
@jwt_required()
@require_roles("platform_admin")
def backups_status():
    import backup
    from extensions import db
    from models import JobStatus
    row = db.session.get(JobStatus, "backup")
    cfg = backup.settings()
    return jsonify({"running": _backup_running["on"], "last_run": row.ran_at.isoformat() + "Z" if row and row.ran_at else None,
                    "last_ok": row.ok if row else None, "last_detail": row.detail if row else None,
                    "encrypted": bool(cfg["password"]), "offsite": cfg["offsite"] or None, "folder": cfg["folder"],
                    "files": backup.list_backups()[:30]})


@platform_bp.route("/platform/backups/run", methods=["POST"])
@jwt_required()
@require_roles("platform_admin")
def backups_run():
    """Back up now (in the background; the status shows when it's done)."""
    import threading
    import backup
    from flask import current_app
    if _backup_running["on"]:
        return jsonify({"ok": True, "message": "A backup is already running."}), 202
    app = current_app._get_current_object()
    _backup_running["on"] = True

    def work():
        try:
            backup.run_job(app)
        finally:
            _backup_running["on"] = False
    threading.Thread(target=work, daemon=True).start()
    return jsonify({"ok": True, "message": "Backing up now. This page shows the result when it's done."}), 202
