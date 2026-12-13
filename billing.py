"""Monthly rent invoicing.

Every active lease gets one invoice per month, due on RENT_DUE_DAY (default 1st, capped at 28).
Running it repeatedly is safe: a tenant/property pair never gets two invoices in the same month.
A lease that starts after this month's due date waits for next month (no proration), so a
mid-month move-in is never born late. Organisations in shadow mode are skipped: their other
platform does the billing.
"""
import os
from calendar import monthrange
from datetime import date, datetime

from extensions import db
from models import Lease, RentInvoice, Notification


def due_date_for(month_start):
    day = max(1, min(int(os.environ.get("RENT_DUE_DAY", "1") or 1), 28))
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
        exists = RentInvoice.query.filter(
            RentInvoice.tenant_id == lease.tenant_id, RentInvoice.property_id == lease.property_id,
            RentInvoice.due_date >= month, RentInvoice.due_date <= last).first()
        if exists:
            out["skipped_existing"] += 1
            continue
        db.session.add(RentInvoice(tenant_id=lease.tenant_id, property_id=lease.property_id,
                                   amount_due=float(lease.monthly_rent), due_date=due, is_paid=False,
                                   org_id=lease.org_id))
        db.session.add(Notification(user_id=lease.tenant_id, title="Rent invoice", type="info", is_read=False,
                                    body=f"Your rent of ${lease.monthly_rent:.2f} is due {due.isoformat()}.",
                                    created_at=datetime.utcnow()))
        out["created"] += 1
    db.session.commit()
    return out


def run_scheduled(app):
    with app.app_context():
        try:
            generate_monthly_invoices()
        except Exception as e:           # never let a job crash the scheduler
            db.session.rollback()
            print(f"invoice generation failed: {e}")
