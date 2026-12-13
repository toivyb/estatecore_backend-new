"""Per-organisation settings (email server, WhatsApp). Secrets are encrypted and never returned by the API."""
import ipaddress
import socket

from extensions import db
from integrations.crypto import decrypt_config, encrypt_config
from models import OrgSettings

SECRET_KEYS = {"smtp_password", "whatsapp_token"}


def get_settings(org_id):
    if not org_id:
        return {}
    row = OrgSettings.query.filter_by(org_id=org_id).first()
    return decrypt_config(row.data_encrypted) if row and row.data_encrypted else {}


def platform_org_id():
    """The organisation whose settings the platform operator saved: used for clients without their own."""
    from models import User
    u = (User.query.filter(User.role == "platform_admin", User.org_id.isnot(None))
         .order_by(User.id).first())
    return u.org_id if u else None


def mail_settings(org_id):
    """(settings, source) for email: the organisation's own, else the operator's."""
    s = get_settings(org_id)
    if s.get("smtp_host") and s.get("mail_from"):
        return s, "app"
    pid = platform_org_id()
    if pid and pid != org_id:
        p = get_settings(pid)
        if p.get("smtp_host") and p.get("mail_from"):
            return p, "platform"
    return {}, None


def save_settings(org_id, updates):
    from datetime import datetime
    row = OrgSettings.query.filter_by(org_id=org_id).first()
    if not row:
        row = OrgSettings(org_id=org_id)
        db.session.add(row)
    cur = decrypt_config(row.data_encrypted) if row.data_encrypted else {}
    for k, v in updates.items():
        if k in SECRET_KEYS and v in (None, ""):
            continue                       # blank secret = keep the saved one
        cur[k] = v
    row.data_encrypted = encrypt_config(cur)
    row.updated_at = datetime.utcnow()
    db.session.commit()
    return cur


def check_public_host(host):
    """Refuse mail servers that point at this machine or cloud metadata."""
    if not host:
        return "Enter the mail server address"
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return "Can't resolve that mail server"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return "That mail server address isn't allowed"
    return None
