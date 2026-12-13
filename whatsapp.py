"""WhatsApp messages via Twilio or the Meta Cloud API, using the organisation's saved settings
(or the platform operator's, for a client that hasn't set up its own).

WhatsApp only allows free text inside 24 hours of the person's last message to you. Anything else (an
announcement, a rent reminder) must use a message template approved by Meta. When a template is saved in
Settings it is used for every message: Meta template name + language, or a Twilio Content SID. The template
must have exactly one variable ({{1}}) in its body; the whole message goes into it.
"""
import json
import re

import requests

from org_settings import get_settings, platform_org_id


def _own_ready(s):
    p = s.get("whatsapp_provider")
    if p == "twilio":
        return bool(s.get("twilio_sid") and s.get("whatsapp_token") and s.get("whatsapp_from"))
    if p == "meta":
        return bool(s.get("meta_phone_id") and s.get("whatsapp_token"))
    return False


def wa_settings(org_id):
    """The settings to send with: the organisation's own, else the platform operator's (or {})."""
    s = get_settings(org_id)
    if _own_ready(s):
        return s
    pid = platform_org_id()
    if pid and pid != org_id:
        p = get_settings(pid)
        if _own_ready(p):
            return p
    return {}


def whatsapp_configured(org_id):
    return _own_ready(wa_settings(org_id))


def _digits(n):
    return re.sub(r"\D", "", n or "")


def _template_text(text):
    """Template variables can't hold new lines, tabs or long runs of spaces, and are capped in length."""
    t = re.sub(r"\s*\n+\s*", " · ", text or "").replace("\t", " ")
    return re.sub(r" {2,}", " ", t).strip()[:1000]


def send_whatsapp(org_id, to, text):
    """Returns (ok, message)."""
    s = wa_settings(org_id)
    if not s:
        return False, "WhatsApp is not set up yet"
    if len(_digits(to)) < 8:
        return False, "That phone number looks wrong (use the country code)"
    try:
        if s["whatsapp_provider"] == "twilio":
            data = {"From": "whatsapp:+" + _digits(s["whatsapp_from"]), "To": "whatsapp:+" + _digits(to)}
            if s.get("twilio_content_sid"):
                data["ContentSid"] = s["twilio_content_sid"]
                data["ContentVariables"] = json.dumps({"1": _template_text(text)})
            else:
                data["Body"] = text
            r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{s['twilio_sid']}/Messages.json",
                              auth=(s["twilio_sid"], s["whatsapp_token"]), timeout=10, data=data)
        else:
            if s.get("wa_template"):
                body = {"messaging_product": "whatsapp", "to": _digits(to), "type": "template",
                        "template": {"name": s["wa_template"], "language": {"code": s.get("wa_template_lang") or "en_US"},
                                     "components": [{"type": "body", "parameters": [{"type": "text", "text": _template_text(text)}]}]}}
            else:
                body = {"messaging_product": "whatsapp", "to": _digits(to), "type": "text", "text": {"body": text}}
            r = requests.post(f"https://graph.facebook.com/v19.0/{s['meta_phone_id']}/messages", timeout=10,
                              headers={"Authorization": f"Bearer {s['whatsapp_token']}"}, json=body)
        if r.status_code < 300:
            return True, "Sent"
        hint = ""
        try:
            err = r.json()
            code = (err.get("error") or {}).get("code") or err.get("code")
            if code in (131047, 63016, 470):
                hint = " (outside the 24-hour window: save an approved template in Settings → WhatsApp)"
        except ValueError:
            pass
        return False, f"WhatsApp provider answered {r.status_code}{hint}"
    except requests.RequestException as e:
        return False, f"Couldn't reach WhatsApp: {type(e).__name__}"
