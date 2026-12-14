"""
Late Fee Engine
--------------
Runs daily (via APScheduler or cron). Finds unpaid RentInvoices that
are past due and have not yet been charged a late fee, then creates a
LateFeeCharge record and logs a Notification for the tenant.

Usage (standalone / shell):
    python late_fees.py

Via scheduler (scheduler.py):
    from late_fees import apply_late_fees
    scheduler.add_job(apply_late_fees, 'cron', hour=1, minute=0)
"""
from datetime import date, datetime, timedelta

from extensions import db
from sqlalchemy.exc import IntegrityError
from models import RentInvoice, LateFeeCharge, Notification
from money import money_round


LATE_FEE_RATE = 0.05   # default 5 % of amount_due (Server settings → Rent rules can change it)
MIN_LATE_FEE  = 25.00  # default floor: never charge less than $25


def _rules():
    """(rate, minimum $, grace days) from Server settings in the app, else .env, else 5% / $25 / 0 days."""
    import platform_config as pc
    return pc.get_float("LATE_FEE_PERCENT") / 100.0, pc.get_float("LATE_FEE_MIN"), pc.get_int("LATE_FEE_GRACE_DAYS")


def apply_late_fees(app=None):
    """Apply late fees to all overdue, unpaid invoices that haven't been charged yet."""

    def _run():
        today = date.today()
        rate, minimum, grace = _rules()
        if rate <= 0 and minimum <= 0:
            return 0                       # late fees switched off
        overdue = (
            RentInvoice.query
            .filter(
                RentInvoice.is_paid == False,
                RentInvoice.due_date < today - timedelta(days=grace),
            )
            .all()
        )

        from integrations_routes import is_shadow
        charged = 0
        for inv in overdue:
            if is_shadow(inv.org_id):      # another platform bills this org: never add fees on top
                continue
            if getattr(inv, "kind", None) == "deposit":      # a security deposit is never charged a late fee
                continue
            if getattr(inv, "kind", None) == "first_month" and inv.lease_id:
                from models import Lease
                held = Lease.query.get(inv.lease_id)
                if held and held.status in ("pending_signature", "cancelled"):
                    continue                 # not late while the lease is still waiting to be signed
            if getattr(inv, "kind", None) == "credit":
                continue
            already = LateFeeCharge.query.filter_by(invoice_id=inv.id).first()
            if already:
                continue
            from payments.stripe_routes import pending_debits, remaining_due
            owed = remaining_due(inv)        # what is actually still unpaid, not the original bill
            if owed <= 0.004 or pending_debits(inv)[0] + 0.004 >= owed:
                continue                     # covered, or a bank payment for it is still clearing

            fee = max(money_round(owed * rate), money_round(minimum))

            charge = LateFeeCharge(
                invoice_id=inv.id,
                tenant_id=inv.tenant_id,
                amount=fee,
                applied_at=datetime.utcnow(),
                reason=f"Late fee ({rate * 100:g}% of ${owed:,.2f} unpaid) — due {inv.due_date}",
            )
            try:
                with db.session.begin_nested():     # the unique constraint makes a concurrent duplicate harmless
                    db.session.add(charge)
                    db.session.flush()
            except IntegrityError:
                continue

            # Push an in-app notification to the tenant
            notif = Notification(
                user_id=inv.tenant_id,
                title="Late Fee Applied",
                body=(
                    f"A ${fee:.2f} late fee was added: ${owed:.2f} of your "
                    f"${inv.amount_due:.2f} bill (due {inv.due_date}) is still unpaid."
                ),
                type="late_fee",
                is_read=False,
                created_at=datetime.utcnow(),
            )
            db.session.add(notif)
            charged += 1

        db.session.commit()
        print(f"[late_fees] {charged} late fee(s) applied — {today}")
        return charged

    if app:
        with app.app_context():
            return _run()
    else:
        return _run()


if __name__ == "__main__":
    from estatecore_backend import create_app
    apply_late_fees(create_app())
