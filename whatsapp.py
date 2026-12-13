"""WhatsApp messages via Twilio or the Meta Cloud API, using the organisation's saved settings.
Note: Meta only allows free-text messages inside 24h of the person's last message; otherwise an approved template is needed."""
import re

import requests

from org_settings import get_settings


def whatsapp_configured(org_id):
    s = get_settings(org_id)
    p = s.get("whatsapp_provider")
    if p == "twilio":
        return bool(s.get("twilio_sid") and s.get("whatsapp_token") and s.get("whatsapp_from"))
    if p == "meta":
        return bool(s.get("meta_phone_id") and s.get("whatsapp_token"))
    return False


def _digits(n):
    return re.sub(r"\D", "", n or "")


def send_whatsapp(org_id, to, text):
    """Returns (ok, message)."""
    if not whatsapp_configured(org_id):
        return False, "WhatsApp is not set up yet"
    if len(_digits(to)) < 8:
        return False, "That phone number looks wrong (use the country code)"
    s = get_settings(org_id)
    try:
        if s["whatsapp_provider"] == "twilio":
            r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{s['twilio_sid']}/Messages.json",
                              auth=(s["twilio_sid"], s["whatsapp_token"]), timeout=10,
                              data={"From": "whatsapp:+" + _digits(s["whatsapp_from"]), "To": "whatsapp:+" + _digits(to), "Body": text})
        else:
            r = requests.post(f"https://graph.facebook.com/v19.0/{s['meta_phone_id']}/messages", timeout=10,
                              headers={"Authorization": f"Bearer {s['whatsapp_token']}"},
                              json={"messaging_product": "whatsapp", "to": _digits(to), "type": "text", "text": {"body": text}})
        if r.status_code < 300:
            return True, "Sent"
        return False, f"WhatsApp provider answered {r.status_code}"
    except requests.RequestException as e:
        return False, f"Couldn't reach WhatsApp: {type(e).__name__}"
