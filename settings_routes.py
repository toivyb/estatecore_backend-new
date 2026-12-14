"""Settings screen API (super_admin only): email server, WhatsApp, and the Stripe connection status."""
import os
import re

import platform_config

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from decorators import ensure_org, get_current_user, require_roles
from mailer import _config as mail_config, send_mail_detail
from org_settings import check_public_host, get_settings, save_settings
from whatsapp import send_whatsapp, whatsapp_configured

settings_bp = Blueprint("settings", __name__)


def _reauth(user, d):
    """Where messages go and the keys that send them: changing them needs the login password again, and is logged."""
    if not user.check_password(d.get("password") or ""):
        return jsonify({"error": "Enter your own login password to change these settings", "code": "PASSWORD_REQUIRED"}), 403
    return None


def _view(org_id):
    s = get_settings(org_id)
    mc = mail_config(org_id)
    me = get_current_user()
    return {
        "shared_with_clients": bool(me and me.role == "platform_admin"),
        "email": {"smtp_host": s.get("smtp_host"), "smtp_port": s.get("smtp_port") or 587, "smtp_user": s.get("smtp_user"),
                  "mail_from": s.get("mail_from"), "has_password": bool(s.get("smtp_password")),
                  "active_source": mc["source"] if mc else None},
        "whatsapp": {"provider": s.get("whatsapp_provider"), "twilio_sid": s.get("twilio_sid"),
                     "whatsapp_from": s.get("whatsapp_from"), "meta_phone_id": s.get("meta_phone_id"),
                     "wa_template": s.get("wa_template"), "wa_template_lang": s.get("wa_template_lang"),
                     "twilio_content_sid": s.get("twilio_content_sid"),
                     "has_token": bool(s.get("whatsapp_token")), "configured": whatsapp_configured(org_id),
                     "own": bool(s.get("whatsapp_provider"))},
        "payments": {"platform_key_set": bool(platform_config.get("STRIPE_SECRET_KEY")),
                     "webhook_secret_set": bool(platform_config.get("STRIPE_WEBHOOK_SECRET")),
                     "connect_webhook_secret_set": bool(platform_config.get("STRIPE_CONNECT_WEBHOOK_SECRET")),
                     "webhook_urls": platform_config.view()["webhooks"],
                     "connect_webhook_events": ["checkout.session.completed", "checkout.session.async_payment_succeeded",
                                                "checkout.session.async_payment_failed", "account.updated", "charge.refunded",
                                                "charge.dispute.created", "charge.dispute.closed", "payment_intent.succeeded",
                                                "payment_intent.processing", "payment_intent.payment_failed",
                                                "mandate.updated", "payment_method.detached"]},
    }


@settings_bp.route("/settings", methods=["GET"])
@jwt_required()
@require_roles("super_admin", "platform_admin")
def get_all():
    return jsonify(_view(ensure_org(get_current_user(), personal=True)))


@settings_bp.route("/settings/email", methods=["PUT"])
@jwt_required()
@require_roles("super_admin", "platform_admin")
def put_email():
    user = get_current_user()
    d = request.get_json() or {}
    denied = _reauth(user, d)
    if denied:
        return denied
    org = ensure_org(user, personal=True)
    host = (d.get("smtp_host") or "").strip()
    err = check_public_host(host)
    if err:
        return jsonify({"error": err}), 400
    if "@" not in (d.get("mail_from") or ""):
        return jsonify({"error": "Enter the 'from' email address"}), 400
    try:
        port = int(d.get("smtp_port") or 587)
    except (TypeError, ValueError):
        return jsonify({"error": "Port must be a number"}), 400
    from audit import audit
    audit(user, "settings.email_changed", "organization", org, org_id=org, host=host,
          password_changed=bool(d.get("smtp_password")))
    save_settings(org, {"smtp_host": host, "smtp_port": port, "smtp_user": (d.get("smtp_user") or "").strip(),
                        "mail_from": d["mail_from"].strip(), "smtp_password": d.get("smtp_password")})
    return jsonify(_view(org))


@settings_bp.route("/settings/email/test", methods=["POST"])
@jwt_required()
@require_roles("super_admin", "platform_admin")
def test_email():
    user = get_current_user()
    org = ensure_org(user, personal=True)
    to = ((request.get_json() or {}).get("to") or user.email).strip()
    ok, msg = send_mail_detail(to, "EstateCore test email", "If you can read this, email is working.", org)
    return jsonify({"ok": ok, "message": msg if not ok else f"Test email sent to {to}"}), 200 if ok else 422


@settings_bp.route("/settings/whatsapp", methods=["PUT"])
@jwt_required()
@require_roles("super_admin", "platform_admin")
def put_whatsapp():
    user = get_current_user()
    d = request.get_json() or {}
    denied = _reauth(user, d)
    if denied:
        return denied
    org = ensure_org(user, personal=True)
    provider = d.get("provider")
    if provider not in ("twilio", "meta"):
        return jsonify({"error": "Choose Twilio or Meta (WhatsApp Cloud API)"}), 400
    need = {"twilio": ("twilio_sid", "whatsapp_from"), "meta": ("meta_phone_id",)}[provider]
    if any(not (d.get(k) or "").strip() for k in need):
        return jsonify({"error": "Fill in all the fields for that provider"}), 400
    tpl = (d.get("wa_template") or "").strip()
    if tpl and not re.fullmatch(r"[a-z0-9_]{1,512}", tpl):
        return jsonify({"error": "Template name: lowercase letters, numbers and _ only, as it appears in Meta"}), 400
    csid = (d.get("twilio_content_sid") or "").strip()
    if csid and not re.fullmatch(r"HX[0-9a-fA-F]{32}", csid):
        return jsonify({"error": "The Twilio Content SID starts with HX followed by 32 characters"}), 400
    from audit import audit
    audit(user, "settings.whatsapp_changed", "organization", org, org_id=org, provider=provider,
          token_changed=bool(d.get("token")))
    save_settings(org, {"whatsapp_provider": provider, "twilio_sid": (d.get("twilio_sid") or "").strip(),
                        "whatsapp_from": (d.get("whatsapp_from") or "").strip(),
                        "meta_phone_id": (d.get("meta_phone_id") or "").strip(), "whatsapp_token": d.get("token"),
                        "wa_template": tpl, "wa_template_lang": (d.get("wa_template_lang") or "").strip() or "en_US",
                        "twilio_content_sid": csid})
    return jsonify(_view(org))


@settings_bp.route("/settings/whatsapp/test", methods=["POST"])
@jwt_required()
@require_roles("super_admin", "platform_admin")
def test_whatsapp():
    org = ensure_org(get_current_user(), personal=True)
    to = ((request.get_json() or {}).get("to") or "").strip()
    ok, msg = send_whatsapp(org, to, "EstateCore test message: WhatsApp is working.")
    return jsonify({"ok": ok, "message": msg if not ok else f"Test message sent to {to}"}), 200 if ok else 422
