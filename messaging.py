"""Send one message to many people: in the app (always), by email and by WhatsApp when those are set up.

Email and WhatsApp use each recipient's own organisation settings (Settings screen), falling back to the
server's SMTP_* variables for email. Nothing here pretends: the result says how many actually went out on
each channel and why the rest didn't.
"""
import smtplib
from collections import defaultdict
from datetime import datetime
from email.message import EmailMessage

from flask import current_app

from extensions import db
from models import Notification


def _send_emails(org_id, people, subject, body):
    """One SMTP connection per organisation. Returns (ids of people emailed, problem or None)."""
    from mailer import _config
    c = _config(org_id)
    if not c:
        return [], "Email isn't set up yet (Settings → Email)"
    sent = []
    try:
        cls = smtplib.SMTP_SSL if c["port"] == 465 else smtplib.SMTP
        with cls(c["host"], c["port"], timeout=15) as s:
            if c["port"] != 465:
                s.starttls()
            if c["user"]:
                s.login(c["user"], c["password"])
            for u in people:
                msg = EmailMessage()
                msg["From"], msg["To"], msg["Subject"] = c["from"], u.email, subject
                msg.set_content(body)
                try:
                    s.send_message(msg)
                    sent.append(u.id)
                except smtplib.SMTPRecipientsRefused:
                    continue                      # one bad address shouldn't stop the rest
        return sent, None
    except smtplib.SMTPAuthenticationError:
        return sent, "The mail server rejected the email username or password (Settings → Email)"
    except Exception as e:
        current_app.logger.exception("Sending announcement emails failed")
        return sent, f"Email couldn't be sent ({type(e).__name__})"


def deliver(users, title, body, kind="announcement", sender_name=None, email=True, whatsapp=True):
    """Create in-app notifications for *users*, COMMIT (with anything else the caller added), then send
    email/WhatsApp copies. Committing first means the app copy is saved even if a mail server hangs, and the
    database isn't held locked while we wait on outside services.

    Returns {"in_app": n, "email": n, "whatsapp": n, "unreached": n, "problems": [...]} where unreached
    counts people who got it only in the app because no email/WhatsApp could reach them.
    """
    now = datetime.utcnow()
    for u in users:
        db.session.add(Notification(user_id=u.id, title=title, body=body, type=kind, is_read=False, created_at=now))
    db.session.commit()
    out = {"in_app": len(users), "email": 0, "whatsapp": 0, "unreached": 0, "problems": []}
    reached = set()
    text = f"{title}\n\n{body}" + (f"\n\n— {sender_name}" if sender_name else "")

    by_org = defaultdict(list)
    for u in users:
        by_org[u.org_id].append(u)
    if email:
        for org_id, people in by_org.items():
            with_mail = [u for u in people if u.email and "@" in u.email]
            if not with_mail:
                continue
            ids, problem = _send_emails(org_id, with_mail, title, text)
            out["email"] += len(ids)
            reached.update(ids)
            if problem and problem not in out["problems"]:
                out["problems"].append(problem)
    if whatsapp:
        from whatsapp import send_whatsapp, whatsapp_configured
        for org_id, people in by_org.items():
            with_phone = [u for u in people if u.phone]
            if not with_phone or not whatsapp_configured(org_id):
                continue
            for u in with_phone:
                ok, msg = send_whatsapp(org_id, u.phone, text)
                if ok:
                    out["whatsapp"] += 1
                    reached.add(u.id)
                elif msg not in out["problems"] and len(out["problems"]) < 5:
                    out["problems"].append(f"WhatsApp: {msg}")
    out["unreached"] = len([u for u in users if u.id not in reached])
    return out


def summary_line(n, out):
    """Plain words for the person who pressed Send."""
    if n == 0:
        return "Nobody received it: there are no tenants in that group."
    parts = [f"Sent to {n} tenant{'s' if n != 1 else ''} in the app"]
    if out["email"]:
        parts.append(f"{out['email']} by email")
    if out["whatsapp"]:
        parts.append(f"{out['whatsapp']} by WhatsApp")
    line = ", ".join(parts) + "."
    if out["unreached"]:
        line += f" {out['unreached']} will only see it when they open the app."
    if out["problems"]:
        line += " " + " ".join(p.rstrip(".") + "." for p in out["problems"])
    return line
