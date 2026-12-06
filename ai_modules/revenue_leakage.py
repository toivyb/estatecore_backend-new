"""
Revenue Leakage Detector
--------------------------
Identifies where money is being lost across a property or the whole portfolio.

Leakage types detected:
  1. Unpaid rent      — invoiced but not collected
  2. Missing invoices — active leases with no invoice this month
  3. Under-charging   — monthly rent below market threshold (configurable)
  4. Late fee gaps    — overdue invoices with no late fee charged
  5. Vacancy loss     — empty units × avg rent = potential lost income

Output:
  {
    total_leakage: float,
    items: list[{ type, description, amount }],
    summary: str,
  }
"""
from datetime import date, datetime, timedelta


MARKET_RATE_FLOOR = 500   # Minimum expected monthly rent (adjust per market)


def detect_leakage(property_id=None, db_session=None):
    """
    property_id=None → scan entire portfolio.
    Returns leakage items sorted by amount desc.
    """
    if db_session is None:
        return {"total_leakage": 0, "items": [], "summary": "No DB session"}

    from models import RentInvoice, Lease, Property, LateFeeCharge, User

    today   = date.today()
    items   = []

    # Scope to one property or all
    prop_filter = {"property_id": property_id} if property_id else {}

    # ── 1. Unpaid rent ────────────────────────────────────────────────────────
    unpaid = (db_session.query(RentInvoice)
              .filter_by(is_paid=False, **prop_filter)
              .filter(RentInvoice.due_date < today)
              .all())
    for inv in unpaid:
        items.append({
            "type":        "unpaid_rent",
            "description": f"Invoice #{inv.id} overdue since {inv.due_date}",
            "amount":      inv.amount_due,
            "tenant_id":   inv.tenant_id,
            "property_id": inv.property_id,
        })

    # ── 2. Missing invoices (active leases, no invoice this month) ────────────
    this_month_start = today.replace(day=1)
    next_month_start = (today.replace(day=28) + timedelta(days=4)).replace(day=1)

    active_leases = (db_session.query(Lease)
                     .filter_by(is_active=True, **prop_filter)
                     .all())
    for lease in active_leases:
        has_inv = db_session.query(RentInvoice).filter(
            RentInvoice.tenant_id  == lease.tenant_id,
            RentInvoice.property_id == lease.property_id,
            RentInvoice.due_date   >= this_month_start,
            RentInvoice.due_date   <  next_month_start,
        ).first()
        if not has_inv:
            items.append({
                "type":        "missing_invoice",
                "description": f"Lease #{lease.id} has no invoice for {today.strftime('%B %Y')}",
                "amount":      lease.monthly_rent,
                "tenant_id":   lease.tenant_id,
                "property_id": lease.property_id,
            })

    # ── 3. Under-charging (rent below floor) ─────────────────────────────────
    for lease in active_leases:
        if lease.monthly_rent < MARKET_RATE_FLOOR:
            gap = MARKET_RATE_FLOOR - lease.monthly_rent
            items.append({
                "type":        "under_charging",
                "description": f"Lease #{lease.id} rent ${lease.monthly_rent:.0f} is below floor ${MARKET_RATE_FLOOR}",
                "amount":      gap,
                "tenant_id":   lease.tenant_id,
                "property_id": lease.property_id,
            })

    # ── 4. Late fee gaps (overdue but no fee charged) ─────────────────────────
    for inv in unpaid:
        days_overdue = (today - inv.due_date).days
        if days_overdue >= 5:  # grace period
            fee = db_session.query(LateFeeCharge).filter_by(invoice_id=inv.id).first()
            if not fee:
                missed_fee = max(inv.amount_due * 0.05, 25)
                items.append({
                    "type":        "missing_late_fee",
                    "description": f"Invoice #{inv.id} overdue {days_overdue}d — no late fee applied",
                    "amount":      missed_fee,
                    "tenant_id":   inv.tenant_id,
                    "property_id": inv.property_id,
                })

    # ── 5. Vacancy loss ───────────────────────────────────────────────────────
    prop_ids = [property_id] if property_id else [
        row[0] for row in db_session.query(Property.id).all()
    ]
    for pid in prop_ids:
        prop = db_session.query(Property).get(pid)
        if not prop:
            continue
        active = db_session.query(Lease).filter_by(property_id=pid, is_active=True).count()
        vacant = prop.units - active
        if vacant > 0:
            # Avg rent across active leases in this property
            leases = db_session.query(Lease).filter_by(property_id=pid, is_active=True).all()
            avg_rent = (sum(l.monthly_rent for l in leases) / len(leases)) if leases else MARKET_RATE_FLOOR
            loss = vacant * avg_rent
            items.append({
                "type":        "vacancy_loss",
                "description": f"{prop.name}: {vacant} vacant unit(s) × ${avg_rent:.0f}/mo",
                "amount":      loss,
                "tenant_id":   None,
                "property_id": pid,
            })

    items.sort(key=lambda x: x["amount"], reverse=True)
    total = sum(i["amount"] for i in items)

    if total == 0:
        summary = "✅ No revenue leakage detected"
    elif total < 1000:
        summary = f"⚠️ Minor leakage detected: ${total:,.2f}"
    elif total < 5000:
        summary = f"🔴 Significant leakage: ${total:,.2f} — action recommended"
    else:
        summary = f"🚨 Critical leakage: ${total:,.2f} — immediate attention required"

    return {
        "total_leakage": round(total, 2),
        "items":         items,
        "summary":       summary,
    }
