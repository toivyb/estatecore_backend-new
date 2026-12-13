"""SMTP mailer. Settings saved in the app (per organisation, else the platform operator's) win; otherwise environment variables
SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, MAIL_FROM. Unconfigured => nothing is sent."""
import os
import smtplib
from email.message import EmailMessage

from flask import current_app


def _config(org_id=None):
    from org_settings import mail_settings
    s, source = mail_settings(org_id)           # the organisation's own settings, else the platform operator's
    if source:
        return {"host": s["smtp_host"], "port": int(s.get("smtp_port") or 587), "user": s.get("smtp_user"),
                "password": s.get("smtp_password") or "", "from": s["mail_from"], "source": source}
    if os.environ.get("SMTP_HOST") and os.environ.get("MAIL_FROM"):
        return {"host": os.environ["SMTP_HOST"], "port": int(os.environ.get("SMTP_PORT", "587")),
                "user": os.environ.get("SMTP_USER"), "password": os.environ.get("SMTP_PASSWORD", ""),
                "from": os.environ["MAIL_FROM"], "source": "server"}
    return None


def mail_configured(org_id=None):
    return _config(org_id) is not None


def send_mail_detail(to, subject, body, org_id=None):
    """Returns (ok, message)."""
    c = _config(org_id)
    if not c:
        current_app.logger.warning("Mail not configured: not sending %r to %s", subject, to)
        return False, "Email is not set up yet"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = c["from"], to, subject
    msg.set_content(body)
    try:
        cls = smtplib.SMTP_SSL if c["port"] == 465 else smtplib.SMTP
        with cls(c["host"], c["port"], timeout=15) as s:
            if c["port"] != 465:
                s.starttls()
            if c["user"]:
                s.login(c["user"], c["password"])
            s.send_message(msg)
        return True, "Sent"
    except smtplib.SMTPAuthenticationError:
        return False, "The mail server rejected the username or password"
    except Exception as e:
        current_app.logger.exception("Sending mail to %s failed", to)
        return False, f"Couldn't send: {type(e).__name__}"


def send_mail(to, subject, body, org_id=None):
    return send_mail_detail(to, subject, body, org_id)[0]
