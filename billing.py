"""Monthly rent invoicing.

Every active lease gets one invoice per month, due on RENT_DUE_DAY (default 1st, capped at 28).
Running it repeatedly is safe: a tenant/property pair never gets two invoices in the same month.
A lease that starts after this month's due date waits for next month (no proration), so a
mid-month move-in is never born late. Organisations in shadow mode are skipped: their other
platform does the billing.
"""
import os
from calendar import monthrange
from datetime import date, datetime, timedelta

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import Lease, RentInvoice, Notification, PaymentRecord
from money import money_round

MOVE_IN_KINDS = ("deposit", "first_month")
LATE_BILL_DAYS = 5          # a bill created after its due date is due this many days later


def due_date_for(month_start):
    import platform_config
    day = max(1, min(platform_config.get_int("RENT_DUE_DAY"), 28))
    return date(month_start.year, month_start.month, day)


def generate_monthly_invoices(month=None, org_id=None, tenant_id=None):
    """Create this month's invoices. Returns {"created": n, "skipped_existing": n, "skipped_other": n}."""
    from integrations_routes import is_shadow
    today = date.today()
    month = (month or today).replace(day=1)
    due = due_date_for(month)
    last = date(month.year, month.month, monthrange(month.year, month.month)[1])

    q = Lease.query.filter_by(is_active=True)
    if org_id is not None:
        q = q.filter_by(org_id=org_id)
    if tenant_id is not None:
        q = q.filter_by(tenant_id=tenant_id)
    out = {"created": 0, "skipped_existing": 0, "skipped_other": 0}
    for lease in q.all():
        if (lease.org_id and is_shadow(lease.org_id)) or not lease.monthly_rent or lease.monthly_rent <= 0:
            out["skipped_other"] += 1
            continue
        if lease.start_date > due or (lease.end_date and lease.end_date < month):
            out["skipped_other"] += 1
            continue
        if lease.start_date.replace(day=1) == month and \
                RentInvoice.query.filter_by(lease_id=lease.id, kind="first_month").first():
            out["skipped_existing"] += 1          # the first month's rent was charged at signing
            continue
        exists = RentInvoice.query.filter(
            RentInvoice.tenant_id == lease.tenant_id, RentInvoice.property_id == lease.property_id,
            RentInvoice.due_date >= month, RentInvoice.due_date <= last,
            or_(RentInvoice.kind.is_(None), RentInvoice.kind == "rent")).first()
        if exists:
            out["skipped_existing"] += 1
            continue
        if month < today.replace(day=1) and lease.created_at and lease.created_at.date() > last:
            out["skipped_other"] += 1             # a lease added later is never back-billed for earlier months
            continue
        # Billed after the due date (e.g. the server was off): give the tenant a few days instead of a bill
        # that is late, and fined, the moment it appears. Not capped at month end: a bill made on the 30th is
        # still due 5 days later, not the next morning.
        bill_due = due if today <= due else today + timedelta(days=LATE_BILL_DAYS)
        try:
            with db.session.begin_nested():       # the database refuses a second bill for this lease + month
                inv = RentInvoice(tenant_id=lease.tenant_id, property_id=lease.property_id,
                                  amount_due=float(lease.monthly_rent), due_date=bill_due, is_paid=False,
                                  org_id=lease.org_id, kind="rent", lease_id=lease.id, period=f"{month:%Y-%m}",
                                  description=f"Rent {month:%B %Y}")
                db.session.add(inv)
                db.session.flush()
                apply_credit(inv)
        except IntegrityError:                     # another run billed it at the same moment
            out["skipped_existing"] += 1
            continue
        db.session.add(Notification(user_id=lease.tenant_id, title="Rent invoice", type="info", is_read=False,
                                    body=f"Your rent of ${lease.monthly_rent:.2f} is due {bill_due.isoformat()}.",
                                    created_at=datetime.utcnow()))
        out["created"] += 1
    db.session.commit()
    return out


# ── Move-in charges: security deposit + first month's rent, due at signing ───────────────────────────────
def add_move_in_charges(lease):
    """Bill the security deposit and the first month's rent for a new lease, due at signing (today).

    The first month's rent covers the month the lease starts, so the monthly run skips that month for this lease.
    Safe to call twice (one of each per lease). Organisations in shadow mode are skipped. Returns how many were made.
    """
    from integrations_routes import is_shadow
    if lease.org_id and is_shadow(lease.org_id):
        return 0
    db.session.flush()
    today = date.today()
    made = []
    for kind, amount, label in (("deposit", lease.deposit_amount, "Security deposit"),
                                ("first_month", lease.monthly_rent, f"First month's rent ({lease.start_date:%B %Y})")):
        try:
            amount = money_round(amount or 0)
        except (TypeError, ValueError):
            amount = 0
        if amount <= 0 or RentInvoice.query.filter_by(lease_id=lease.id, kind=kind).first():
            continue
        try:
            with db.session.begin_nested():
                inv = RentInvoice(tenant_id=lease.tenant_id, property_id=lease.property_id, amount_due=amount,
                                  due_date=today, is_paid=False, org_id=lease.org_id, kind=kind, period="move-in",
                                  description=label, lease_id=lease.id)
                db.session.add(inv)
                db.session.flush()
                apply_credit(inv)
        except IntegrityError:
            continue
        made.append(f"{label} ${amount:,.2f}")
    if made:
        db.session.add(Notification(user_id=lease.tenant_id, title="Due at signing", type="payment", is_read=False,
                                    body="Due when you sign your lease: " + "; ".join(made) + ".",
                                    created_at=datetime.utcnow()))
    return len(made)


def _untouched_move_in(lease):
    """Unpaid move-in charges of this lease that have no payment against them yet."""
    out = []
    for inv in RentInvoice.query.filter(RentInvoice.lease_id == lease.id, RentInvoice.kind.in_(MOVE_IN_KINDS),
                                        RentInvoice.is_paid.is_(False)).all():
        if not PaymentRecord.query.filter_by(invoice_id=inv.id).first():
            out.append(inv)
    return out


def cancel_move_in_charges(lease):
    """The lease was never signed: drop its move-in charges that nobody has paid anything on."""
    for inv in _untouched_move_in(lease):
        db.session.delete(inv)


def sync_move_in_charges(lease):
    """Deposit or rent changed before anything was paid: keep the move-in charges in step."""
    want = {"deposit": lease.deposit_amount, "first_month": lease.monthly_rent}
    for inv in _untouched_move_in(lease):
        amount = money_round(want.get(inv.kind) or 0)
        if amount <= 0:
            db.session.delete(inv)
        else:
            inv.amount_due = amount


def move_in_due_now(lease):
    """The lease was just signed: whatever is still owed of the move-in charges is due today."""
    today = date.today()
    for inv in RentInvoice.query.filter(RentInvoice.lease_id == lease.id, RentInvoice.kind.in_(MOVE_IN_KINDS),
                                        RentInvoice.is_paid.is_(False)).all():
        inv.due_date = today


def apply_credit(invoice):
    """Use the tenant's credit (money paid ahead) on a new bill. The credit line shrinks by what moves and the bill
    gets a matching 'credit' payment, so totals collected don't change. Returns the amount used."""
    from payments.stripe_routes import refresh_paid, remaining_due
    if (invoice.kind or "") == "credit" or not invoice.tenant_id:
        return 0.0
    used = 0.0
    need = remaining_due(invoice)
    for c in RentInvoice.query.filter(RentInvoice.tenant_id == invoice.tenant_id, RentInvoice.kind == "credit",
                                      RentInvoice.amount_due > 0, RentInvoice.org_id == invoice.org_id) \
            .order_by(RentInvoice.id).all():
        if need <= 0.004:
            break
        take = money_round(min(float(c.amount_due), need))
        if take <= 0:
            continue
        c.amount_due = money_round(float(c.amount_due) - take)
        db.session.add(PaymentRecord(tenant_id=c.tenant_id, invoice_id=c.id, amount_paid=-take, method="credit", status="confirmed"))
        db.session.add(PaymentRecord(tenant_id=c.tenant_id, invoice_id=invoice.id, amount_paid=take, method="credit", status="confirmed"))
        need = money_round(need - take)
        used = money_round(used + take)
    if used:
        db.session.flush()
        refresh_paid(invoice)
    return used


def _months_to_bill(today):
    """This month, plus any month missed since the last run (the PC was off over a month end), at most 3 back.
    The very first run bills only the current month: an install never back-bills history."""
    from models import JobStatus
    cur = today.replace(day=1)
    row = db.session.get(JobStatus, "invoices_monthly")
    months = [cur]
    if row and row.detail and len(row.detail) == 7:
        try:
            y, m = map(int, row.detail.split("-"))
            last = date(y, m, 1)
        except ValueError:
            return months
        probe = cur
        for _ in range(3):
            prev = (probe - timedelta(days=1)).replace(day=1)
            if prev <= last:
                break
            months.insert(0, prev)
            probe = prev
    return months


def run_scheduled(app):
    with app.app_context():
        try:
            from models import JobStatus
            today = date.today()
            for month in _months_to_bill(today):
                generate_monthly_invoices(month=month)
            row = db.session.get(JobStatus, "invoices_monthly") or JobStatus(name="invoices_monthly")
            row.ran_at, row.ok, row.detail = datetime.utcnow(), True, f"{today:%Y-%m}"
            db.session.add(row)
            db.session.commit()
        except Exception as e:           # never let a job crash the scheduler
            db.session.rollback()
            print(f"invoice generation failed: {e}")
