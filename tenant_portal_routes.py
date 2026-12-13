"""
Tenant Self-Service Portal Routes
-----------------------------------
Everything a tenant needs to manage their own tenancy.

GET  /portal/me              — my profile + current lease
GET  /portal/lease           — my active lease details
GET  /portal/invoices        — my invoices (all / unpaid)
GET  /portal/payments        — my payment history
POST /portal/pay/<invoice_id>— initiate a payment (triggers Stripe or marks cash pending)
GET  /portal/maintenance     — my maintenance requests
POST /portal/maintenance     — submit a new maintenance request
GET  /portal/notifications   — my notifications (shortcut → notifications_routes)
"""
from datetime import datetime

from flask import Blueprint, request, jsonify, abort
from flask_jwt_extended import jwt_required, get_jwt_identity

from extensions import db
from uploads import signed_url, is_internal
from management_routes import _status_slug
from models import (
    User, Lease, RentInvoice, PaymentRecord, MaintenanceRequest,
    Notification, LateFeeCharge, Property
)

portal_bp = Blueprint("portal", __name__)


def _get_tenant():
    uid = int(get_jwt_identity())
    user = User.query.get_or_404(uid)
    if user.role != "tenant":
        abort(403, description="Tenant portal is for tenants only")
    return user


# ─── My Profile + Lease Summary ──────────────────────────────────────────────

@portal_bp.route("/portal/me", methods=["GET"])
@jwt_required()
def me():
    tenant = _get_tenant()
    lease  = Lease.query.filter_by(tenant_id=tenant.id, is_active=True).first() \
        or Lease.query.filter_by(tenant_id=tenant.id, status="pending_signature").first()   # reserved, not signed yet
    prop   = Property.query.get(lease.property_id) if lease else None

    unpaid_count = RentInvoice.query.filter_by(tenant_id=tenant.id, is_paid=False).count()
    open_requests = MaintenanceRequest.query.filter(
        MaintenanceRequest.tenant_id == tenant.id,
        MaintenanceRequest.status.in_(["Pending", "In Progress"]),
    ).count()
    unread_notifs = Notification.query.filter_by(
        user_id=tenant.id, is_read=False
    ).count()

    return jsonify({
        "id":            tenant.id,
        "name":          tenant.name,
        "email":         tenant.email,
        "plate":         tenant.plate,
        "lease": {
            "id":           lease.id,
            "unit":         lease.unit_number,
            "property":     prop.name if prop else None,
            "address":      prop.address if prop else None,
            "monthly_rent": lease.monthly_rent,
            "deposit":      lease.deposit_amount,
            "start_date":   lease.start_date.isoformat(),
            "end_date":     lease.end_date.isoformat() if lease.end_date else None,
            "is_active":    lease.is_active,
            "status":       lease.status or ("active" if lease.is_active else "ended"),
        } if lease else None,
        "unpaid_invoices":   unpaid_count,
        "open_requests":     open_requests,
        "unread_notifications": unread_notifs,
    })


# ─── Lease Detail ────────────────────────────────────────────────────────────

@portal_bp.route("/portal/lease", methods=["GET"])
@jwt_required()
def lease_detail():
    tenant = _get_tenant()
    lease  = Lease.query.filter_by(tenant_id=tenant.id, is_active=True).first()
    if not lease:
        held = Lease.query.filter_by(tenant_id=tenant.id, status="pending_signature").first()
        return jsonify({"lease": None, "msg": "No active lease found",
                        "pending": {"unit": held.unit_number, "monthly_rent": held.monthly_rent} if held else None}), 200
    prop = Property.query.get(lease.property_id)
    return jsonify({
        "document_url": signed_url(lease.signed_doc_path) if lease.signed_doc_path else None,
        "id":           lease.id,
        "unit":         lease.unit_number,
        "property":     prop.name if prop else None,
        "address":      prop.address if prop else None,
        "monthly_rent": lease.monthly_rent,
        "deposit":      lease.deposit_amount,
        "start_date":   lease.start_date.isoformat(),
        "end_date":     lease.end_date.isoformat() if lease.end_date else None,
        "is_active":    lease.is_active,
        "notes":        lease.notes,
    })


# ─── Invoices ────────────────────────────────────────────────────────────────

@portal_bp.route("/portal/invoices", methods=["GET"])
@jwt_required()
def invoices():
    tenant   = _get_tenant()
    paid_q   = request.args.get("paid")  # ?paid=false for unpaid only
    q        = RentInvoice.query.filter_by(tenant_id=tenant.id)
    if paid_q == "false":
        q = q.filter_by(is_paid=False)
    invs = q.order_by(RentInvoice.due_date.desc()).all()

    result = []
    for inv in invs:
        fees = LateFeeCharge.query.filter_by(invoice_id=inv.id).all()
        fee_total = sum(f.amount for f in fees)
        from payments.stripe_routes import confirmed_paid
        paid_so_far = confirmed_paid(inv)
        from rent_status import invoice_state
        result.append({
            **invoice_state(inv),
            "id":          inv.id,
            "amount_due":  inv.amount_due,
            "paid_so_far": paid_so_far,
            "late_fees":   fee_total,
            "total_due":   round(max(inv.amount_due + fee_total - paid_so_far, 0), 2),   # what is still owed
            "due_date":    inv.due_date.isoformat(),
            "is_paid":     inv.is_paid,
            "created_at":  inv.created_at.isoformat(),
        })
    return jsonify(result)


@portal_bp.route("/portal/invoices/upcoming", methods=["POST"])
@jwt_required()
def pay_ahead():
    """Create next month's invoice now (for the tenant's own active lease) so it can be paid ahead of time."""
    from datetime import date
    from billing import generate_monthly_invoices
    from integrations_routes import shadow_block
    tenant = _get_tenant()
    blocked = shadow_block(tenant.org_id, "Paying through EstateCore")
    if blocked:
        return blocked
    today = date.today()
    nxt = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    out = generate_monthly_invoices(month=nxt, org_id=tenant.org_id, tenant_id=tenant.id)
    return jsonify({**out, "month": nxt.strftime("%Y-%m")})


# ─── Payment History ─────────────────────────────────────────────────────────

@portal_bp.route("/portal/payments", methods=["GET"])
@jwt_required()
def payment_history():
    tenant = _get_tenant()
    pays   = (
        PaymentRecord.query
        .filter_by(tenant_id=tenant.id)
        .order_by(PaymentRecord.payment_date.desc())
        .limit(50)
        .all()
    )
    return jsonify([{
        "id":           p.id,
        "invoice_id":   p.invoice_id,
        "amount_paid":  p.amount_paid,
        "method":       p.method,
        "payment_date": p.payment_date.isoformat(),
    } for p in pays])


# ─── Pay Invoice (cash / pending) ────────────────────────────────────────────

@portal_bp.route("/portal/pay/<int:invoice_id>", methods=["POST"])
@jwt_required()
def pay_invoice(invoice_id):
    """
    Mark an invoice as paid via cash / bank transfer.
    For card payments, use the Stripe routes (/payments/checkout).
    Body: { "method": "cash" | "bank_transfer", "amount": float (optional) }
    """
    tenant  = _get_tenant()
    invoice = RentInvoice.query.filter_by(id=invoice_id, tenant_id=tenant.id).first_or_404()

    if invoice.is_paid:
        return jsonify({"msg": "Invoice already paid"}), 400

    data   = request.get_json() or {}
    method = data.get("method", "cash")

    # Security: include any accrued late fees in the amount owed
    fees = LateFeeCharge.query.filter_by(invoice_id=invoice.id).all()
    fee_total = sum(f.amount for f in fees)
    from payments.stripe_routes import confirmed_paid
    total_due = round(max(invoice.amount_due + fee_total - confirmed_paid(invoice), 0), 2)   # remaining balance

    from integrations_routes import shadow_block
    blocked = shadow_block(tenant.org_id, "Paying through EstateCore")
    if blocked:
        return blocked

    amount = data.get("amount")
    if amount is None:
        # Caller omitted amount — tell them what they owe
        return jsonify({
            "error": "amount is required",
            "amount_due":  invoice.amount_due,
            "late_fees":   fee_total,
            "total_due":   total_due,
        }), 400

    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return jsonify({"error": "amount must be a number"}), 400

    if amount <= 0 or amount > total_due + 0.004:     # part-payments are welcome; overpaying one invoice is not
        return jsonify({
            "error": f"Enter an amount between $0.01 and the ${total_due:.2f} still owed",
            "amount_due":  invoice.amount_due,
            "late_fees":   fee_total,
            "total_due":   total_due,
            "submitted":   amount,
        }), 422

    # Card payments go through Stripe; this route is cash/bank only.
    # Cash/bank payments are PENDING until an admin confirms money was received.
    # We never mark is_paid=True here — that happens when admin confirms.
    MANUAL_METHODS = {"cash", "bank_transfer", "bank transfer", "cheque", "check"}
    if method.lower() not in MANUAL_METHODS:
        return jsonify({
            "error": "Use the Stripe payment route (/payments/checkout) for card payments.",
            "hint":  "Accepted methods for this route: cash, bank_transfer, cheque",
        }), 400

    pr = PaymentRecord(
        tenant_id    = tenant.id,
        invoice_id   = invoice.id,
        amount_paid  = amount,
        payment_date = datetime.utcnow(),
        method       = method,
        status       = "pending",   # admin must confirm before invoice is marked paid
    )
    db.session.add(pr)

    # Notify tenant that claim was received (not confirmed yet)
    notif = Notification(
        user_id    = tenant.id,
        title      = "Payment Claim Received",
        body       = (
            f"Your ${amount:.2f} {method} payment claim for invoice #{invoice.id} "
            f"is pending admin confirmation. You will be notified when it is verified."
        ),
        type       = "payment",
        is_read    = False,
        created_at = datetime.utcnow(),
    )
    db.session.add(notif)
    db.session.commit()

    return jsonify({
        "msg":        "Payment claim recorded — awaiting admin confirmation",
        "payment_id": pr.id,
        "status":     "pending",
    }), 201


# ─── My Maintenance Requests ─────────────────────────────────────────────────

@portal_bp.route("/portal/maintenance", methods=["GET"])
@jwt_required()
def list_maintenance():
    tenant = _get_tenant()
    reqs   = (
        MaintenanceRequest.query
        .filter_by(tenant_id=tenant.id)
        .order_by(MaintenanceRequest.created_at.desc())
        .all()
    )
    return jsonify([{
        "id":          r.id,
        "title":       r.title,
        "description": r.description,
        "status":      _status_slug(r.status),   # 'open' | 'in_progress' | 'resolved'
        "status_raw":  r.status,
        "photo_url":   signed_url(r.photo_url),
        "category":    r.category,
        "assigned_to": r.assigned_staff.name if r.assigned_staff else None,
        "created_at":  r.created_at.isoformat(),
    } for r in reqs])


@portal_bp.route("/portal/maintenance", methods=["POST"])
@jwt_required()
def submit_maintenance():
    """
    Body: { "title": str, "description": str, "property_id": int, "photo_url": str (opt) }
    """
    tenant = _get_tenant()
    data   = request.get_json() or {}

    title   = data.get("title", "").strip()
    desc    = data.get("description", "").strip()
    prop_id = data.get("property_id")

    if not title:
        return jsonify({"error": "title required"}), 400

    # A tenant can only file against the property they actually lease (never a client-chosen one).
    lease = Lease.query.filter_by(tenant_id=tenant.id, is_active=True).first()
    if not lease:
        return jsonify({"error": "You need an active lease to submit a maintenance request"}), 400
    if prop_id and int(prop_id) != lease.property_id:
        return jsonify({"error": "property_id does not match your lease"}), 403
    prop_id = lease.property_id

    req = MaintenanceRequest(
        tenant_id   = tenant.id,
        property_id = prop_id,
        title       = title,
        description = desc,
        status      = "Pending",
        photo_url   = None if is_internal(data.get("photo_url")) else data.get("photo_url"),
        created_at  = datetime.utcnow(),
        category    = data.get("category"),
    )
    db.session.add(req)
    db.session.flush()
    from maintenance_dispatch import dispatch
    from models import Property as _P
    sent = dispatch(req, _P.query.get(prop_id).org_id)

    # Notify the tenant that their request was received
    notif = Notification(
        user_id    = tenant.id,
        title      = "Maintenance Request Submitted",
        body       = f"Your request '{title}' was received and will be reviewed shortly.",
        type       = "maintenance",
        is_read    = False,
        created_at = datetime.utcnow(),
    )
    db.session.add(notif)
    db.session.commit()

    return jsonify({
        "msg":        "Request submitted",
        "request_id": req.id,
        "status":     req.status,
        "category":   req.category,
        "assigned_to": sent["assigned_to"],
    }), 201
