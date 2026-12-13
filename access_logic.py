"""One place that decides who gets in and triggers the door.

Used by the camera/LPR endpoints (/access/check, /lpr/read) and by the admin test button, so the app
and the hardware can never disagree.

Order: blocklist -> tenant (unique plate, lease at this property, rent not overdue) -> guest/vendor allow list.
"""
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from extensions import db
from models import (User, Lease, RentInvoice, AccessLog, PlateEntry, PlateRead, Notification)


REFUSE_OVERDUE_KINDS = ("garage", "amenity")


def refuses_overdue(gate):
    return bool(getattr(gate, "deny_overdue", False)) and getattr(gate, "kind", "entrance") in REFUSE_OVERDUE_KINDS \
        and getattr(gate, "deny_overdue_ack_at", None) is not None


def norm_plate(p):
    return "".join(ch for ch in str(p or "").upper() if ch.isalnum())


@dataclass
class Decision:
    status: str
    body: dict
    code: int = 200
    who: str = None
    org: int = None
    granted: bool = False
    blocked: object = None
    reason: str = ""
    overdue: object = None          # the tenant whose rent is overdue (alert only, unless the gate refuses them)


def _scope(q, model, gate, admin):
    """Limit a query to the gate's property, else the admin's organisation (super admins and the legacy
    global hardware key see everything, as before)."""
    if gate is not None:
        return q.filter(model.property_id == gate.property_id) if hasattr(model, "property_id") else q
    if admin is not None:
        return q if admin.role == "platform_admin" else q.filter(model.org_id == admin.org_id)
    return q.filter(False)          # no gate and no admin: nothing (there is no global hardware key)


def _active(entry):
    return entry.valid_until is None or entry.valid_until >= datetime.utcnow()


def decide(plate, gate=None, admin=None):
    plate = norm_plate(plate)
    if not plate:
        return Decision("denied - no plate", {"access": "denied", "reason": "Plate missing"}, 400, reason="Plate missing")

    # 1. blocklist wins over everything
    for e in _scope(PlateEntry.query.filter_by(plate=plate, kind="block"), PlateEntry, gate, admin).all():
        if _active(e):
            return Decision("denied - blocked plate", {"access": "denied", "reason": "Blocked plate"}, 200,
                            who=e.label or plate, org=e.org_id, blocked=e, reason="Blocked plate")

    # 2. tenants
    q = User.query.filter(User.role == "tenant")
    if gate is not None:
        q = q.filter(User.org_id == gate.org_id)
    elif admin is not None and admin.role != "platform_admin":
        q = q.filter(User.org_id == admin.org_id)
    elif admin is None:
        q = q.filter(False)
    matches = [u for u in q.all() if norm_plate(u.plate) == plate]
    if len(matches) > 1:
        return Decision("denied - ambiguous plate", {"access": "denied", "reason": "Plate is registered more than once"}, 409,
                        reason="Ambiguous plate")
    if matches:
        user = matches[0]
        lease_q = Lease.query.filter_by(tenant_id=user.id, is_active=True)
        if gate is not None:
            lease_q = lease_q.filter_by(property_id=gate.property_id)
        if not lease_q.first():
            return Decision("denied - no active lease", {"access": "denied", "reason": "No active lease"}, 200,
                            who=user.name, org=user.org_id, reason="No active lease")
        grace = __import__("platform_config").get_int("GATE_GRACE_DAYS")
        cutoff = date.today() - timedelta(days=grace)
        if RentInvoice.query.filter(RentInvoice.tenant_id == user.id, RentInvoice.is_paid.is_(False),
                                    RentInvoice.due_date < cutoff).count():
            # Overdue rent: by default the landlord is alerted and it is logged, but the tenant gets in. Only a garage or
            # amenity gate where the landlord switched refusal on (confirming their lease allows it) turns them away.
            # Never a residential entrance: locking someone out of their home for non-payment is illegal in New York.
            if gate is not None and refuses_overdue(gate):
                return Decision("denied - unpaid rent", {"access": "denied", "reason": "Unpaid rent"}, 200,
                                who=user.name, org=user.org_id, reason="Unpaid rent (gate refuses overdue tenants)", overdue=user)
            return Decision("granted", {"access": "granted", "user_id": user.id, "note": "Rent overdue: landlord alerted"}, 200,
                            who=user.name, org=user.org_id, granted=True, reason="Tenant (rent overdue: alert only)", overdue=user)
        return Decision("granted", {"access": "granted", "user_id": user.id}, 200, who=user.name, org=user.org_id,
                        granted=True, reason="Tenant")

    # 3. guests / vendors added for this property
    for e in _scope(PlateEntry.query.filter_by(plate=plate, kind="allow"), PlateEntry, gate, admin).all():
        if _active(e):
            return Decision("granted", {"access": "granted", "guest": e.label or "Guest"}, 200,
                            who=e.label or plate, org=e.org_id, granted=True, reason="Allowed plate")

    return Decision("denied - unknown plate", {"access": "denied", "reason": "Unknown plate"}, 404, reason="Unknown plate")


def _notify_blocked(d, plate, gate):
    org = d.org or (gate.org_id if gate else None)
    if org is None:
        return
    from decorators import ADMIN_ROLES
    where = gate.name if gate else "a gate"
    for admin in User.query.filter(User.org_id == org, User.role.in_(list(ADMIN_ROLES))).all():
        db.session.add(Notification(user_id=admin.id, title="Blocked plate seen", type="alert", is_read=False,
                                    body=f"Blocked plate {plate} ({d.who}) was read at {where}.", created_at=datetime.utcnow()))


def min_confidence():
    return __import__("platform_config").get_float("LPR_MIN_CONFIDENCE")


def _notify_overdue(d, gate):
    """Tell the landlord (once a day per tenant) that a tenant with overdue rent came through a gate."""
    from decorators import ADMIN_ROLES
    t = d.overdue
    title = f"Overdue tenant at gate: {t.name}"
    since = datetime.utcnow() - timedelta(hours=20)
    where = gate.name if gate else "a gate"
    for admin in User.query.filter(User.org_id == t.org_id, User.role.in_(list(ADMIN_ROLES))).all():
        if Notification.query.filter(Notification.user_id == admin.id, Notification.title == title,
                                     Notification.created_at >= since).first():
            continue
        what = "was refused (this gate refuses overdue tenants)" if not d.granted else "was let in"
        db.session.add(Notification(user_id=admin.id, title=title, type="alert", is_read=False, created_at=datetime.utcnow(),
                                    body=f"{t.name} has overdue rent and {what} at {where}."))


def process_plate(plate, gate=None, admin=None, *, confidence=None, camera=None, image_url=None, record_read=False):
    """Decide, trigger the door if allowed, log everything. Returns (body, http_code).
    A hardware read (gate set) without a confidence, or below the minimum, never opens anything."""
    plate_n = norm_plate(plate)
    if gate is not None and plate_n and (confidence is None or confidence < min_confidence()):
        why = "No confidence score" if confidence is None else "Low confidence read"
        d = Decision("denied - " + why.lower(), {"access": "denied", "reason": why, "opened": False}, 200,
                     org=gate.org_id, reason=why)
    else:
        d = decide(plate, gate, admin)
    body, code = dict(d.body), d.code
    opened = None

    if d.granted and gate is not None and gate.auto_open and gate.controller_type in ("http", "hartmann"):
        window = int(os.environ.get("GATE_DEBOUNCE_SECONDS", "15"))
        recent = PlateRead.query.filter(PlateRead.gate_id == gate.id, PlateRead.plate == plate_n, PlateRead.opened.is_(True),
                                        PlateRead.read_at >= datetime.utcnow() - timedelta(seconds=window)).first()
        if recent:                       # same car seen again moments later: don't pulse the door twice
            opened = False
            body["controller"] = "Already opened a moment ago"
        else:
            from gates_routes import open_gate
            opened, body["controller"] = open_gate(gate, d.who or plate_n, "granted - opened", log=False)
        body["opened"] = opened

    org = d.org if d.org is not None else (gate.org_id if gate else (admin.org_id if admin else None))
    db.session.add(AccessLog(time=datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), user=d.who or plate_n or "UNKNOWN",
                             door=gate.name if gate else "GATE", status=d.status, org_id=org,
                             gate_id=gate.id if gate else None, property_id=gate.property_id if gate else None))
    if record_read or gate is not None:
        db.session.add(PlateRead(org_id=org, property_id=gate.property_id if gate else None, gate_id=gate.id if gate else None,
                                 plate=plate_n or "?", confidence=confidence, camera=(camera or "")[:120] or None,
                                 image_url=(image_url or "")[:500] or None, decision="granted" if d.granted else "denied",
                                 reason=d.reason, opened=opened))
    if d.blocked is not None:
        _notify_blocked(d, plate_n, gate)
    if d.overdue is not None:
        _notify_overdue(d, gate)
    db.session.commit()
    return body, code
