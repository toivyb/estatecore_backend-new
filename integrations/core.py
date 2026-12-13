"""Normalized records -> EstateCore rows (idempotent upserts keyed by (org, provider, entity, external id))."""
import re
import secrets
from datetime import date, datetime

from extensions import db
from models import (ExternalRef, Lease, MaintenanceRequest, PaymentRecord, Property, RentInvoice, User)

ENTITY_ORDER = ["properties", "tenants", "leases", "invoices", "payments", "maintenance"]


# ── parsing helpers ──────────────────────────────────────────────────────────
def parse_money(v, default=None):
    if v is None or str(v).strip() == "":
        return default
    s = str(v).strip()
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = re.sub(r"[^0-9.]", "", s)
    if not s:
        return default
    n = float(s)
    return -n if neg else n


_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f")


def parse_date(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip().rstrip("Z")
    if not s:
        return None
    for f in _DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def parse_bool(v, default=None):
    if v is None or str(v).strip() == "":
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "y", "paid", "active", "current", "t")


# ── reference mapping ────────────────────────────────────────────────────────
def _get(org_id, provider, entity, ext_id):
    r = ExternalRef.query.filter_by(org_id=org_id, provider=provider, entity=entity, external_id=str(ext_id)).first()
    return r


def local_id(org_id, provider, entity, ext_id):
    r = _get(org_id, provider, entity, ext_id) if ext_id not in (None, "") else None
    return r.local_id if r else None


def _link(org_id, provider, entity, ext_id, lid):
    db.session.add(ExternalRef(org_id=org_id, provider=provider, entity=entity, external_id=str(ext_id), local_id=lid))


class Stats:
    def __init__(self):
        self.data = {e: {"created": 0, "updated": 0, "skipped": 0} for e in ENTITY_ORDER}
        self.errors = []

    def err(self, entity, ext, msg):
        self.data[entity]["skipped"] += 1
        if len(self.errors) < 50:
            self.errors.append(f"{entity} {ext}: {msg}")

    def as_dict(self):
        return {"entities": self.data, "errors": self.errors}


# ── upserts ──────────────────────────────────────────────────────────────────
def _upsert_property(org_id, prov, r, st):
    ext, name = r.get("ext_id"), (r.get("name") or "").strip()
    if not ext or not name:
        return st.err("properties", ext, "needs an id and a name")
    ref = _get(org_id, prov, "properties", ext)
    p = Property.query.filter_by(id=ref.local_id, org_id=org_id).first() if ref else None
    kind = "updated"
    if not p:
        p, kind = Property(org_id=org_id), "created"
        db.session.add(p)
    p.name, p.address = name[:120], (r.get("address") or "")[:255]
    p.units = int(parse_money(r.get("units"), 1) or 1)
    db.session.flush()
    if kind == "created" or not ref:
        if ref:
            ref.local_id = p.id
        else:
            _link(org_id, prov, "properties", ext, p.id)
    st.data["properties"][kind] += 1


def _upsert_tenant(org_id, prov, r, st):
    ext, name = r.get("ext_id"), (r.get("name") or "").strip()
    if not ext or not name:
        return st.err("tenants", ext, "needs an id and a name")
    ref = _get(org_id, prov, "tenants", ext)
    u = User.query.filter_by(id=ref.local_id, org_id=org_id, role="tenant").first() if ref else None
    kind = "updated"
    if not u:
        email = (r.get("email") or "").strip().lower()
        clash = bool(email) and User.query.filter_by(email=email).first()
        if not email or clash:      # never steal or collide with an existing account
            email = f"imported-{prov}-{org_id}-{ext}@imported.invalid".lower()
            if clash:
                st.errors.append(f"tenants {ext}: email already used by another account; imported without login email")
        u = User(email=email, role="tenant", org_id=org_id)    # no password: cannot log in until invited
        db.session.add(u)
        kind = "created"
    u.name = name[:120]
    if r.get("plate"):
        u.plate = str(r["plate"])[:32]
    db.session.flush()
    if not ref:
        _link(org_id, prov, "tenants", ext, u.id)
    st.data["tenants"][kind] += 1


def _upsert_lease(org_id, prov, r, st):
    ext = r.get("ext_id") or f"{r.get('tenant_ext_id')}:{r.get('property_ext_id')}:{r.get('unit') or ''}"
    tid = local_id(org_id, prov, "tenants", r.get("tenant_ext_id"))
    pid = local_id(org_id, prov, "properties", r.get("property_ext_id"))
    start = parse_date(r.get("start_date"))
    rent = parse_money(r.get("monthly_rent"))
    if not (tid and pid):
        return st.err("leases", ext, "unknown tenant or property (import those first)")
    if rent is None:
        return st.err("leases", ext, "monthly rent missing")
    ref = _get(org_id, prov, "leases", ext)
    lease = Lease.query.filter_by(id=ref.local_id, org_id=org_id).first() if ref else None
    kind = "updated"
    if not lease:
        lease, kind = Lease(org_id=org_id, start_date=start or date.today()), "created"
        db.session.add(lease)
    lease.tenant_id, lease.property_id, lease.unit_number = tid, pid, (str(r.get("unit") or "")[:32] or None)
    lease.monthly_rent, lease.deposit_amount = rent, parse_money(r.get("deposit"), 0.0)
    if start:
        lease.start_date = start
    lease.end_date = parse_date(r.get("end_date"))
    active = parse_bool(r.get("active"))
    lease.is_active = active if active is not None else (lease.end_date is None or lease.end_date >= date.today())
    db.session.flush()
    if not ref:
        _link(org_id, prov, "leases", ext, lease.id)
    st.data["leases"][kind] += 1


def _upsert_invoice(org_id, prov, r, st):
    ext = r.get("ext_id")
    tid = local_id(org_id, prov, "tenants", r.get("tenant_ext_id"))
    pid = local_id(org_id, prov, "properties", r.get("property_ext_id"))
    if tid and not pid:   # fall back to the tenant's own lease property
        l = Lease.query.filter_by(tenant_id=tid, org_id=org_id).order_by(Lease.is_active.desc()).first()
        pid = l.property_id if l else None
    amount, due = parse_money(r.get("amount")), parse_date(r.get("due_date"))
    if not ext or not tid or not pid or amount is None or not due:
        return st.err("invoices", ext, "needs id, known tenant, property (or a lease), amount and due date")
    ref = _get(org_id, prov, "invoices", ext)
    inv = RentInvoice.query.filter_by(id=ref.local_id, org_id=org_id).first() if ref else None
    kind = "updated"
    if not inv:
        inv, kind = RentInvoice(org_id=org_id), "created"
        db.session.add(inv)
    inv.tenant_id, inv.property_id, inv.amount_due, inv.due_date = tid, pid, amount, due
    inv.is_paid = bool(parse_bool(r.get("paid"), False))
    db.session.flush()
    if not ref:
        _link(org_id, prov, "invoices", ext, inv.id)
    st.data["invoices"][kind] += 1


def _upsert_payment(org_id, prov, r, st):
    ext = r.get("ext_id")
    tid = local_id(org_id, prov, "tenants", r.get("tenant_ext_id"))
    amount = parse_money(r.get("amount"))
    when = parse_date(r.get("date"))
    if not ext or not tid or amount is None:
        return st.err("payments", ext, "needs id, known tenant and amount")
    inv_id = local_id(org_id, prov, "invoices", r.get("invoice_ext_id"))
    ref = _get(org_id, prov, "payments", ext)
    pay = PaymentRecord.query.get(ref.local_id) if ref else None
    kind = "updated"
    if not pay:
        pay, kind = PaymentRecord(), "created"
        db.session.add(pay)
    pay.tenant_id, pay.invoice_id, pay.amount_paid = tid, inv_id, amount
    pay.payment_date = datetime.combine(when, datetime.min.time()) if when else datetime.utcnow()
    pay.method, pay.status = (r.get("method") or prov)[:50], "confirmed"
    db.session.flush()
    if not ref:
        _link(org_id, prov, "payments", ext, pay.id)
    st.data["payments"][kind] += 1


_MAINT_STATUS = {"open": "Pending", "new": "Pending", "pending": "Pending", "in progress": "In Progress", "inprogress": "In Progress",
                 "assigned": "In Progress", "scheduled": "In Progress", "completed": "Resolved", "complete": "Resolved",
                 "closed": "Resolved", "resolved": "Resolved", "done": "Resolved", "canceled": "Cancelled", "cancelled": "Cancelled"}


def _upsert_maintenance(org_id, prov, r, st):
    ext = r.get("ext_id")
    tid = local_id(org_id, prov, "tenants", r.get("tenant_ext_id"))
    pid = local_id(org_id, prov, "properties", r.get("property_ext_id"))
    if tid and not pid:
        l = Lease.query.filter_by(tenant_id=tid, org_id=org_id).first()
        pid = l.property_id if l else None
    title = (r.get("title") or r.get("description") or "").strip()
    if not ext or not tid or not pid or not title:
        return st.err("maintenance", ext, "needs id, known tenant, property and a title")
    ref = _get(org_id, prov, "maintenance", ext)
    m = MaintenanceRequest.query.get(ref.local_id) if ref else None
    kind = "updated"
    if not m:
        m, kind = MaintenanceRequest(), "created"
        db.session.add(m)
    m.tenant_id, m.property_id, m.title = tid, pid, title[:255]
    m.description = r.get("description") or ""
    m.status = _MAINT_STATUS.get(str(r.get("status") or "").strip().lower(), "Pending")
    db.session.flush()
    if not ref:
        _link(org_id, prov, "maintenance", ext, m.id)
    st.data["maintenance"][kind] += 1


_UPSERT = {"properties": _upsert_property, "tenants": _upsert_tenant, "leases": _upsert_lease,
           "invoices": _upsert_invoice, "payments": _upsert_payment, "maintenance": _upsert_maintenance}


def apply_records(org_id, provider, records, dry_run=False):
    """records: {entity: [normalized dict, ...]}. One bad row never aborts the batch."""
    st = Stats()
    for entity in ENTITY_ORDER:
        for r in records.get(entity, []) or []:
            try:
                with db.session.begin_nested():
                    _UPSERT[entity](org_id, provider, r, st)
            except Exception as e:      # noqa: BLE001  (row-level isolation is the point)
                st.err(entity, r.get("ext_id"), f"{type(e).__name__}: {e}")
    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()
    return st.as_dict()
