"""One place that decides how an invoice should be described: paid / partial / late / due soon / upcoming.

An invoice is LATE the day after its due date while any balance is left, even if part of it was paid
(then days_late and paid_so_far both show, so a part-paid late invoice is never mistaken for paid).
"""
from datetime import date
from money import money_round

DUE_SOON_DAYS = 7


def invoice_state(inv, today=None):
    from models import LateFeeCharge
    from payments.stripe_routes import confirmed_paid
    today = today or date.today()
    fees = money_round(sum(f.amount for f in LateFeeCharge.query.filter_by(invoice_id=inv.id).all()))
    paid = confirmed_paid(inv)
    balance = money_round(max(float(inv.amount_due) + fees - paid, 0))
    kind = getattr(inv, "kind", None)
    signing = False
    if kind in ("deposit", "first_month") and getattr(inv, "lease_id", None):
        from models import Lease
        lease = Lease.query.get(inv.lease_id)
        signing = bool(lease and lease.status == "pending_signature")
    if inv.is_paid or balance <= 0.004:
        status = "paid"
    elif signing:
        status = "due_at_signing"           # never late while the lease is still waiting to be signed
    elif today > inv.due_date:
        status = "late"
    elif paid > 0:
        status = "partial"
    elif (inv.due_date - today).days <= DUE_SOON_DAYS:
        status = "due_soon"
    else:
        status = "upcoming"
    return {"status": status, "paid_so_far": paid, "late_fees": fees, "balance": balance,
            "kind": kind or "rent", "description": getattr(inv, "description", None) or "Rent",
            "days_late": (today - inv.due_date).days if status == "late" else 0,
            "days_until_due": (inv.due_date - today).days if today <= inv.due_date else 0}


def tenant_rent_summary(tenant_id, today=None):
    """Worst status across a tenant's open invoices, plus what they owe right now."""
    from models import RentInvoice
    today = today or date.today()
    rank = {"late": 4, "partial": 3, "due_at_signing": 2, "due_soon": 1, "upcoming": 0, "paid": -1}
    worst, owed_now, days_late, total = "current", 0.0, 0, 0.0
    best = -1
    for inv in RentInvoice.query.filter_by(tenant_id=tenant_id, is_paid=False).all():
        s = invoice_state(inv, today)
        if s["status"] == "paid":
            continue
        total += s["balance"]
        if s["status"] in ("late",):
            owed_now += s["balance"]
            days_late = max(days_late, s["days_late"])
        if rank[s["status"]] > best:
            best, worst = rank[s["status"]], s["status"]
    return {"rent_status": worst, "overdue_balance": money_round(owed_now), "days_late": days_late, "balance": money_round(total)}


def confirmed_condition():
    """SQL condition: money actually received (confirmed payments and refunds), not pending/rejected/disputed claims."""
    from sqlalchemy import or_
    from models import PaymentRecord
    return or_(PaymentRecord.status.is_(None), PaymentRecord.status == "confirmed")


def outstanding_total(invoices, today=None):
    """What tenants still owe on these invoices: balance after confirmed payments, including late fees."""
    return money_round(sum(invoice_state(i, today)["balance"] for i in invoices if not i.is_paid))
