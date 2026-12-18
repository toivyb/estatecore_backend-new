"""Sorting maintenance issues by trade and getting them to the right repair person.

When a request comes in (tenant or admin), we work out its trade from the category (or from the words in
the title/description), hand it to the active staff member of that trade with the fewest open jobs, and
email them. No match for that trade -> try 'general'; still none -> the org's admins are told to add one.
Email only goes out when SMTP is configured (see mailer.py); the response says whether it did.
"""
import re
from datetime import datetime

TRADES = ["plumbing", "electrical", "hvac", "appliance", "locksmith", "pest", "roofing", "painting", "landscaping", "general"]

_KEYWORDS = [
    ("plumbing",    r"leak|pipe|faucet|toilet|drain|clog|sink|shower|water heater|sewage|flood|plumb|burst|no hot water"),
    ("electrical",  r"outlet|breaker|wiring|power out|no power|spark|socket|light(s)? (is|are)? ?(out|flicker)|electric|switch"),
    ("hvac",        r"heat(er|ing)?\b|\bac\b|a/c|air condition|furnace|thermostat|cooling|hvac|vent|no heat"),
    ("appliance",   r"fridge|refrigerator|oven|stove|dishwasher|washer|dryer|microwave|freezer|disposal|appliance"),
    ("locksmith",   r"\block|\bkey|door (won'?t|will not|is stuck)|deadbolt|locked out|doorknob"),
    ("pest",        r"roach|mice|mouse|rat\b|rats\b|ants?\b|bed ?bug|pest|termite|bug|rodent"),
    ("roofing",     r"roof|ceiling leak|shingle|gutter"),
    ("painting",    r"paint|wall (crack|stain|hole)|drywall"),
    ("landscaping", r"lawn|tree|grass|hedge|garden|landscap|sprinkler"),
]


def detect_category(title, description=""):
    text = f"{title or ''} {description or ''}".lower()
    for trade, pattern in _KEYWORDS:
        if re.search(pattern, text):
            return trade
    return "general"


def normalize_category(value, title="", description=""):
    v = (value or "").strip().lower()
    return v if v in TRADES else detect_category(title, description)


def _covers(staff, property_id):
    """Staff with a login limited to certain properties only get jobs at those properties."""
    if property_id is None or not staff.user_id:
        return True
    from models import User
    from decorators import allowed_property_ids
    u = User.query.get(staff.user_id)
    allowed = allowed_property_ids(u) if u else None
    return allowed is None or property_id in allowed


def pick_staff(org_id, category, property_id=None):
    """Active staff of this trade (then 'general') with the fewest unfinished jobs; None if nobody fits."""
    from models import MaintenanceRequest, MaintenanceStaff
    if org_id is None:
        return None            # filter_by(org_id=None) would match every staff row that has no organization
    for trade in (category, "general"):
        pool = [x for x in MaintenanceStaff.query.filter_by(org_id=org_id, trade=trade, is_active=True).all() if _covers(x, property_id)]
        if pool:
            def load(s):
                return MaintenanceRequest.query.filter(MaintenanceRequest.assigned_staff_id == s.id,
                                                       MaintenanceRequest.status.in_(["Pending", "In Progress"])).count()
            return min(pool, key=lambda s: (load(s), s.id))
    return None


def _where(req, prop, unit):
    bits = []
    if prop:
        bits.append(prop.name + (f", {prop.address}" if prop.address else ""))
    if unit:
        bits.append(f"unit {unit}")
    if getattr(req, "location", None):
        bits.append(req.location)
    return ", ".join(bits) or "Headquarters / common area"


def _email_staff(staff, req, tenant, prop, unit):
    from mailer import send_mail
    reporter = tenant
    if reporter is None and getattr(req, "reporter_id", None):
        from models import User
        reporter = User.query.get(req.reporter_id)
    who = "Resident" if tenant else "Reported by management"
    body = (f"Hi {staff.name},\n\nA new {req.category} issue needs attention.\n\n"
            f"Issue: {req.title}\n{(req.description or '').strip()}\n\n"
            f"Where: {_where(req, prop, unit)}\n"
            f"{who}: {reporter.name if reporter else ''}{(' (' + reporter.email + ')') if reporter and reporter.email else ''}\n"
            f"Request #: {req.id}\n\nPlease contact the property manager once you have scheduled it.\n")
    sent = send_mail(staff.email, f"[EstateCore] New {req.category} issue: {req.title}", body, org_id=staff.org_id)
    if staff.phone:
        from whatsapp import send_whatsapp, whatsapp_configured
        if whatsapp_configured(staff.org_id):
            wa = (f"New {req.category} issue #{req.id}: {req.title}. {_where(req, prop, unit)}."
                  f" {'Resident: ' + tenant.name if tenant else 'Reported by management'}.")
            sent = send_whatsapp(staff.org_id, staff.phone, wa)[0] or sent
    return sent


def _notify_admins(org_id, req, text):
    from extensions import db
    from models import Notification, User
    from decorators import ADMIN_ROLES
    for a in User.query.filter(User.org_id == org_id, User.role.in_(list(ADMIN_ROLES))).all():
        db.session.add(Notification(user_id=a.id, title="Maintenance issue", body=text, type="maintenance",
                                    is_read=False, created_at=datetime.utcnow()))


def dispatch(req, org_id):
    """Assign req to the right person and email them. Caller commits. Returns a summary dict."""
    from models import Lease, Property, User
    if org_id is None:
        return {"category": req.category, "assigned_to": None, "emailed": False}
    tenant = User.query.get(req.tenant_id) if req.tenant_id else None
    prop = Property.query.get(req.property_id) if req.property_id else None
    lease = Lease.query.filter_by(tenant_id=req.tenant_id, property_id=req.property_id, is_active=True).first() if tenant and prop else None
    req.category = normalize_category(req.category, req.title, req.description)
    staff = pick_staff(org_id, req.category, req.property_id)
    if not staff:
        _notify_admins(org_id, req, f"New {req.category} issue '{req.title}' has nobody to go to. Add a {req.category} person under Maintenance > Staff.")
        return {"category": req.category, "assigned_to": None, "emailed": False}
    req.assigned_staff_id, req.assigned_at = staff.id, datetime.utcnow()
    emailed = _email_staff(staff, req, tenant, prop, getattr(req, 'unit_number', None) or (lease.unit_number if lease else None))
    _notify_admins(org_id, req, f"'{req.title}' sent to {staff.name} ({staff.trade}).{'' if emailed else ' Email is not set up, so they were not emailed.'}")
    return {"category": req.category, "assigned_to": staff.name, "emailed": emailed}
