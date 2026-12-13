"""
Stripe payment integration for EstateCore.

Endpoints:
  POST /payments/create-checkout-session   → create a Stripe hosted payment page
  POST /payments/webhook                   → Stripe webhook (marks invoice paid)
  GET  /payments/invoices                  → list invoices for current tenant
  POST /payments/record-cash               → record an offline cash payment (admin)
"""
import os
import stripe
from flask import Blueprint, request, jsonify, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity, get_jwt
from extensions import db
from models import RentInvoice, PaymentRecord, User
from decorators import get_current_user, org_scope

ADMIN_ROLES = ("super_admin", "property_manager", "property_admin")

payments_bp = Blueprint("payments", __name__, url_prefix="/payments")

stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")


# ── Create Stripe Checkout Session ───────────────────────────────────────────
@payments_bp.route("/create-checkout-session", methods=["POST"])
@jwt_required()
def create_checkout_session():
    if not stripe.api_key:
        return jsonify({"error": "Stripe is not configured on this server"}), 503

    data = request.get_json() or {}
    invoice_id = data.get("invoice_id")
    if not invoice_id:
        return jsonify({"error": "invoice_id is required"}), 400

    invoice = RentInvoice.query.get(invoice_id)
    if not invoice:
        return jsonify({"error": "Invoice not found"}), 404

    if invoice.is_paid:
        return jsonify({"error": "Invoice is already paid"}), 409

    # Tenants can only pay their own invoices; admins can pay any
    claims = get_jwt()
    user_id = int(get_jwt_identity())
    if claims.get("role") == "tenant":
        if invoice.tenant_id != user_id:
            return jsonify({"error": "Forbidden"}), 403
    else:
        caller = get_current_user()
        if caller.role != "super_admin" and (not caller.org_id or invoice.org_id != caller.org_id):
            return jsonify({"error": "Invoice not found"}), 404

    base_url = os.environ.get("BASE_URL", "http://localhost:3000")

    session = stripe.checkout.Session.create(
        payment_method_types=["card"],
        line_items=[{
            "price_data": {
                "currency": "usd",
                "product_data": {
                    "name": f"Rent Invoice #{invoice.id}",
                    "description": f"Due {invoice.due_date}",
                },
                "unit_amount": int(invoice.amount_due * 100),  # cents
            },
            "quantity": 1,
        }],
        mode="payment",
        success_url=f"{base_url}/payment/success?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{base_url}/payment/cancelled",
        metadata={"invoice_id": str(invoice.id), "tenant_id": str(invoice.tenant_id)},
    )

    return jsonify({"checkout_url": session.url, "session_id": session.id})


# ── Stripe Webhook ────────────────────────────────────────────────────────────
@payments_bp.route("/webhook", methods=["POST"])
def stripe_webhook():
    payload = request.get_data()  # raw bytes: signature is computed over the exact body
    sig_header = request.headers.get("Stripe-Signature", "")
    webhook_secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

    # Fail closed: never process events if we cannot verify them.
    if not webhook_secret:
        current_app.logger.error("STRIPE_WEBHOOK_SECRET is not set; rejecting webhook")
        return jsonify({"error": "Webhook not configured"}), 503
    if not sig_header:
        return jsonify({"error": "Missing signature"}), 400

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)  # also enforces 5-min tolerance
    except (stripe.SignatureVerificationError, ValueError):
        current_app.logger.warning("Invalid Stripe webhook signature or payload")
        return jsonify({"error": "Invalid signature"}), 400

    etype = event["type"]
    obj = event["data"]["object"]
    try:
        if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            # For delayed methods 'completed' fires before funds arrive; only trust 'paid'.
            if obj.get("payment_status") == "paid":
                _handle_payment_success(obj)
        elif etype == "checkout.session.async_payment_failed":
            current_app.logger.warning(f"Async payment failed for session {obj.get('id')}")
        elif etype in ("charge.refunded", "charge.dispute.created"):
            current_app.logger.warning(f"Stripe {etype} received: needs manual review ({obj.get('id')})")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Webhook handler failed")
        return jsonify({"error": "Handler error"}), 500  # Stripe will retry

    return jsonify({"received": True})


def _handle_payment_success(session):
    """Mark the invoice paid only if the amount Stripe collected matches the invoice."""
    invoice_id = (session.get("metadata") or {}).get("invoice_id")
    if not invoice_id:
        return

    invoice = RentInvoice.query.get(int(invoice_id))
    if not invoice:
        current_app.logger.warning(f"Stripe payment for unknown invoice {invoice_id}")
        return
    if invoice.is_paid:
        return  # idempotent: Stripe retries and sends both completed + async events

    amount_total_cents = int(session.get("amount_total") or 0)
    expected_cents = int(round(float(invoice.amount_due) * 100))
    if (session.get("currency") or "usd").lower() != "usd" or amount_total_cents != expected_cents:
        current_app.logger.error(
            f"Stripe amount mismatch on invoice #{invoice.id}: got {amount_total_cents}c, expected {expected_cents}c"
        )
        return  # do not mark paid; needs manual review

    invoice.is_paid = True
    db.session.add(PaymentRecord(
        tenant_id=invoice.tenant_id,
        invoice_id=invoice.id,
        amount_paid=amount_total_cents / 100,
        method="stripe",
        status="confirmed",
    ))
    db.session.commit()
    current_app.logger.info(f"Invoice #{invoice.id} marked paid via Stripe")


# ── List Invoices (tenant sees own; admin/manager sees all) ───────────────────
@payments_bp.route("/invoices", methods=["GET"])
@jwt_required()
def list_invoices():
    claims = get_jwt()
    user_id = int(get_jwt_identity())
    role = claims.get("role", "tenant")

    if role == "tenant":
        invoices = RentInvoice.query.filter_by(tenant_id=user_id).order_by(RentInvoice.due_date.desc()).all()
    else:
        caller = get_current_user()
        invoices = org_scope(RentInvoice.query, RentInvoice, caller).order_by(RentInvoice.due_date.desc()).all()

    return jsonify([{
        "id": inv.id,
        "tenant_id": inv.tenant_id,
        "property_id": inv.property_id,
        "amount_due": inv.amount_due,
        "due_date": str(inv.due_date),
        "is_paid": inv.is_paid,
        "created_at": inv.created_at.isoformat(),
    } for inv in invoices])


# ── Record Cash Payment (admin/manager only) ──────────────────────────────────
@payments_bp.route("/record-cash", methods=["POST"])
@jwt_required()
def record_cash_payment():
    claims = get_jwt()
    if claims.get("role") not in ("super_admin", "property_manager", "property_admin"):
        return jsonify({"error": "Forbidden"}), 403

    caller = get_current_user()
    data = request.get_json() or {}
    invoice_id = data.get("invoice_id")
    amount_paid = data.get("amount_paid")

    if not invoice_id or amount_paid is None:
        return jsonify({"error": "invoice_id and amount_paid are required"}), 400
    try:
        amount_paid = round(float(amount_paid), 2)
    except (TypeError, ValueError):
        return jsonify({"error": "amount_paid must be a number"}), 400
    if amount_paid <= 0:
        return jsonify({"error": "amount_paid must be greater than zero"}), 400

    invoice = org_scope(RentInvoice.query, RentInvoice, caller).filter_by(id=invoice_id).first()
    if not invoice:
        return jsonify({"error": "Invoice not found"}), 404
    if invoice.is_paid:
        return jsonify({"error": "Invoice is already paid"}), 409

    record = PaymentRecord(
        tenant_id=invoice.tenant_id,
        invoice_id=invoice.id,
        amount_paid=amount_paid,
        method=data.get("method", "cash"),
        status="confirmed",
    )
    db.session.add(record)
    db.session.flush()

    # Mark paid only once confirmed payments cover the amount due (supports partial payments).
    total = sum(p.amount_paid or 0 for p in PaymentRecord.query.filter_by(invoice_id=invoice.id).all()
                if p.status in (None, "confirmed"))
    invoice.is_paid = total + 0.005 >= float(invoice.amount_due)
    db.session.commit()

    return jsonify({"message": "Payment recorded", "payment_id": record.id,
                    "invoice_paid": invoice.is_paid, "total_paid": round(total, 2),
                    "remaining": round(max(float(invoice.amount_due) - total, 0), 2)})
