"""Minimal SMTP mailer. Configure with SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, MAIL_FROM.
Works with Postmark, SES, SendGrid, Mailgun, Gmail SMTP, etc. Unconfigured => returns False (nothing sent)."""
import os
import smtplib
from email.message import EmailMessage

from flask import current_app


def mail_configured():
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("MAIL_FROM"))


def send_mail(to, subject, body):
    if not mail_configured():
        current_app.logger.warning("Mail not configured (SMTP_HOST/MAIL_FROM): not sending %r to %s", subject, to)
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.environ["MAIL_FROM"], to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=15) as s:
            s.starttls()
            if os.environ.get("SMTP_USER"):
                s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
            s.send_message(msg)
        return True
    except Exception:
        current_app.logger.exception("Sending mail to %s failed", to)
        return False
