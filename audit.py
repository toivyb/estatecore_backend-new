"""Append-only audit trail for sensitive actions."""
import json

from flask import has_request_context, request

from extensions import db
from models import AuditEvent


def audit(user, action, entity=None, entity_id=None, org_id=None, **detail):
    """Add an audit row to the current transaction (the caller commits)."""
    ip = request.headers.get("X-Forwarded-For", request.remote_addr) if has_request_context() else None
    db.session.add(AuditEvent(org_id=org_id if org_id is not None else getattr(user, "org_id", None),
                              user_id=getattr(user, "id", None), action=action, entity=entity, entity_id=entity_id,
                              detail=json.dumps(detail, default=str)[:2000], ip=(ip or "")[:64]))
