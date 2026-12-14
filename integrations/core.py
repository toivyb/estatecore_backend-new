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
    def __init__(self, overwrite=False):
        self.data = {e: {"created": 0, "updated": 0, "skipped": 0} for e in ENTITY_ORDER}
        self.errors = []
        self.overwrite = overwrite        # shadow mode mirrors the other system; otherwise edits made here win
        self.kept = 0                     # values left as edited in EstateCore
        self.not_in_source = {}

    def err(self, entity, ext, msg):
        self.data[entity]["skipped"] += 1
        if len(self.errors) < 50:
            self.errors.append(f"{entity} {ext}: {msg}")

    def note(self, msg):
        if len(self.errors) < 50:
            self.errors.append(msg)

    def as_dict(self):
        out = {"entities": self.data, "errors": self.errors, "kept_local_edits": self.kept}
        if self.not_in_source:
            out["not_in_source"] = self.not_in_source
        return out


EMAIL_RE = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}")
MAX_MONEY = 1_000_000


def _v(x):
    if isinstance(x, (date, datetime)):
        return x.isoformat()[:10]
    if isinstance(x, float):
        return round(x, 2)
    if isinstance(x, str):
        return x.strip()
    return x


def _merge(obj, ref, values, st, created):
    """Apply imported values. A new row takes everything; when mirroring (shadow mode) the other system wins;
    otherwise a field changes only if nobody edited it here since the last import (or it's still empty)."""
    import json
    try:
        last = json.loads(ref.snapshot) if ref is not None and ref.snapshot else {}
    except ValueError:
        last = {}
    snap = {}
    for field, value in values.items():
        if value is None or (isinstance(value, str) and value.strip() == ""):
            continue
        snap[field] = _v(value)
        cur = getattr(obj, field)
        untouched = field in last and _v(cur) == last[field]
        if created or st.overwrite or cur in (None, "", 0) or untouched:
            setattr(obj, field, value)
        elif _v(cur) != _v(value):
            st.kept += 1
    return snap


def _save_snapshot(org_id, prov, entity, ext, snap):
    import json
    ref = _get(org_id, prov, entity, ext)
    if ref is not None:
        ref.snapshot = json.dumps(snap)


def _money_ok(v, low=0.0, high=MAX_MONEY):
    return v is not None and low <= v <= high


# ── upserts ──────────────────────────────────────────────────────────────────
def _upsert_property(org_id, prov, r, st):
    ext, name = r.get("ext_id"), (r.get("name") or "").strip()
    if not ext or not name:
        return st.err("properties", ext, "needs an id and a name")
    ref = _get(org_id, prov, "properties", ext)
    p = Property.query.filter_by(id=ref.local_id, org_id=org_id).first() if ref else None
    kind = "updated"
    if not p:
        # the same building already here (added by hand or from another system): link it instead of a duplicate
        p = Property.query.filter(Property.org_id == org_id, db.func.lower(Property.name) == name.lower()[:120]).first()
    if not p:
        p, kind = Property(org_id=org_id, name=name[:120]), "created"
        db.session.add(p)
    created = kind == "created"
    units = parse_money(r.get("units"))
    if units is not None and not (1 <= units <= 10000):
        st.note(f"properties {ext}: unit count {units} ignored")
        units = None
    snap = _merge(p, ref, {"name": name[:120], "address": (r.get("address") or "")[:255] or None,
                           "units": int(units) if units else (1 if created else None)}, st, created)
    db.session.flush()
    if not ref:
        _link(org_id, prov, "properties", ext, p.id)
    _save_snapshot(org_id, prov, "properties", ext, snap)
    st.data["properties"][kind] += 1


def _upsert_tenant(org_id, prov, r, st):
    ext, name = r.get("ext_id"), (r.get("name") or "").strip()
    if not ext or not name:
        return st.err("tenants", ext, "needs an id and a name")
    raw_email = str(r.get("email") or "").strip().lower()
    email = raw_email if EMAIL_RE.fullmatch(raw_email or "-") else ""
    if raw_email and not email:
        st.note(f"tenants {ext}: '{raw_email[:60]}' isn't an email address, left out")
    ref = _get(org_id, prov, "tenants", ext)
    u = User.query.filter_by(id=ref.local_id, org_id=org_id, role="tenant").first() if ref else None
    kind = "updated"
    if not u and email:
        same = User.query.filter(db.func.lower(User.email) == email).first()
        if same and same.org_id == org_id and same.role == "tenant":
            u = same                     # already here (by hand or another system): link, don't duplicate
    if not u:
        clash = bool(email) and User.query.filter(db.func.lower(User.email) == email).first()
        if not email or clash:      # never steal or collide with an existing account
            if clash:
                st.note(f"tenants {ext}: email already used by another account; imported without login email")
            email = f"imported-{prov}-{org_id}-{ext}@imported.invalid".lower()
        u = User(email=email, role="tenant", org_id=org_id, name=name[:120])    # no password: cannot log in until invited
        db.session.add(u)
        kind = "created"
    else:
        # a better email from the other system replaces a placeholder (or anything, when mirroring), if it's free
        if email and email != (u.email or "").lower() and (u.email.endswith("@imported.invalid") or st.overwrite):
            if not User.query.filter(db.func.lower(User.email) == email, User.id != u.id).first():
                u.email = email
            else:
                st.note(f"tenants {ext}: new email {email} belongs to another account; not changed")
    created = kind == "created"
    phone = re.sub(r"[^0-9+()\- .x]", "", str(r.get("phone") or ""))[:40].strip()
    snap = _merge(u, ref, {"name": name[:120], "phone": phone if sum(c.isdigit() for c in phone) >= 7 else None,
                           "plate": str(r["plate"])[:32] if r.get("plate") else None}, st, created)
    db.session.flush()
    if not ref:
        _link(org_id, prov, "tenants", ext, u.id)
    _save_snapshot(org_id, prov, "tenants", ext, snap)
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
    deposit = parse_money(r.get("deposit"), 0.0)
    if not _money_ok(rent) or not _money_ok(deposit):
        return st.err("leases", ext, f"rent {rent} / deposit {deposit} out of range")
    ref = _get(org_id, prov, "leases", ext)
    lease = Lease.query.filter_by(id=ref.local_id, org_id=org_id).first() if ref else None
    kind = "updated"
    if not lease:
        lease, kind = Lease(org_id=org_id, start_date=start or date.today()), "created"
        db.session.add(lease)
    end = parse_date(r.get("end_date"))
    unit = str(r.get("unit") or "")[:32] or None
    if lease.signed_doc_path:
        # A signed lease is the legal record: the other system can't change its terms. Say so if they differ.
        theirs = {"monthly_rent": rent, "deposit_amount": deposit, "unit_number": unit, "end_date": end,
                  "start_date": start or lease.start_date, "property_id": pid, "tenant_id": tid}
        differ = [k for k, v in theirs.items() if v is not None and getattr(lease, k) != v]
        if differ:
            st.note(f"leases {ext}: signed lease here differs from the other system ({', '.join(differ)}); signed terms kept")
        snap = None
    else:
        snap = _merge(lease, ref, {"tenant_id": tid, "property_id": pid, "unit_number": unit, "monthly_rent": rent,
                                   "deposit_amount": deposit, "start_date": start, "end_date": end}, st, kind == "created")
    active = parse_bool(r.get("active"))
    lease.is_active = active if active is not None else (lease.end_date is None or lease.end_date >= date.today())
    db.session.flush()
    if not ref:
        _link(org_id, prov, "leases", ext, lease.id)
    if snap is not None:
        _save_snapshot(org_id, prov, "leases", ext, snap)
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
    if not _money_ok(amount):
        return st.err("invoices", ext, f"amount {amount} out of range")
    ref = _get(org_id, prov, "invoices", ext)
    inv = RentInvoice.query.filter_by(id=ref.local_id, org_id=org_id).first() if ref else None
    kind = "updated"
    if not inv:
        inv, kind = RentInvoice(org_id=org_id), "created"
        db.session.add(inv)
    online = inv.id and PaymentRecord.query.filter(PaymentRecord.invoice_id == inv.id,
                                                   PaymentRecord.method.like("stripe%")).first()
    inv.tenant_id, inv.property_id, inv.amount_due, inv.due_date = tid, pid, amount, due
    if online:
        # Money taken online through EstateCore (incl. bank debits still clearing) decides whether it's paid,
        # never the other system's flag.
        from payments.stripe_routes import refresh_paid
        db.session.flush()
        refresh_paid(inv)
    else:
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
    if not _money_ok(amount, -MAX_MONEY) or amount == 0:
        return st.err("payments", ext, f"amount {amount} out of range")
    inv_id = local_id(org_id, prov, "invoices", r.get("invoice_ext_id"))
    ref = _get(org_id, prov, "payments", ext)
    pay = PaymentRecord.query.get(ref.local_id) if ref else None
    if pay and (pay.method or "").startswith("stripe"):
        return st.err("payments", ext, "an online payment taken in EstateCore isn't changed by an import")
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


def apply_records(org_id, provider, records, dry_run=False, full=False):
    """records: {entity: [normalized dict, ...]}. One bad row never aborts the batch.
    full=True (a whole sync from another system): also report what's here but no longer there (nothing is deleted)."""
    from models import Organization
    org = db.session.get(Organization, org_id)
    st = Stats(overwrite=bool(org and org.operating_mode == "shadow"))
    for entity in ENTITY_ORDER:
        for r in records.get(entity, []) or []:
            try:
                with db.session.begin_nested():
                    _UPSERT[entity](org_id, provider, r, st)
            except Exception as e:      # noqa: BLE001  (row-level isolation is the point)
                st.err(entity, r.get("ext_id"), f"{type(e).__name__}: {e}")
    if full:
        for entity in ("properties", "tenants", "leases"):
            if entity not in records:
                continue
            seen = {str(r.get("ext_id")) for r in records.get(entity) or [] if r.get("ext_id") is not None}
            gone = [x.external_id for x in ExternalRef.query.filter_by(org_id=org_id, provider=provider, entity=entity).all()
                    if x.external_id not in seen]
            if gone:
                st.not_in_source[entity] = {"count": len(gone), "ids": gone[:10]}
    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()
    return st.as_dict()
