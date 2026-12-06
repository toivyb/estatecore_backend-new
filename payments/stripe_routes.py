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
    if claims.get("role") == "tenant" and invoice.tenant_id != user_id:
        return jsonify({"error": "Forbidden"}), 403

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
    payload = request.get_data(as_text=True)
    sig_header = request.headers.get("Stripe-Signature", "")
    webhook_secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
    except stripe.error.SignatureVerificationError:
        current_app.logger.warning("Invalid Stripe webhook signature")
        return jsonify({"error": "Invalid signature"}), 400
    except Exception as e:
        current_app.logger.error(f"Webhook error: {e}")
        return jsonify({"error": str(e)}), 400

    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        _handle_payment_success(session)

    return jsonify({"received": True})


def _handle_payment_success(session):
    """Mark the invoice as paid and create a PaymentRecord."""
    invoice_id = session.get("metadata", {}).get("invoice_id")
    if not invoice_id:
        return

    invoice = RentInvoice.query.get(int(invoice_id))
    if not invoice or invoice.is_paid:
        return

    invoice.is_paid = True

    amount_total = session.get("amount_total", 0) / 100  # from cents
    record = PaymentRecord(
        tenant_id=invoice.tenant_id,
        invoice_id=invoice.id,
        amount_paid=amount_total,
        method="stripe",
    )
    db.session.add(record)
    db.session.commit()
    current_app.logger.info(f"Invoice #{invoice.id} marked paid via Stripe ✅")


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
        invoices = RentInvoice.query.order_by(RentInvoice.due_date.desc()).all()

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

    data = request.get_json() or {}
    invoice_id = data.get("invoice_id")
    amount_paid = data.get("amount_paid")

    if not invoice_id or amount_paid is None:
        return jsonify({"error": "invoice_id and amount_paid are required"}), 400

    invoice = RentInvoice.query.get(invoice_id)
    if not invoice:
        return jsonify({"error": "Invoice not found"}), 404

    invoice.is_paid = True
    record = PaymentRecord(
        tenant_id=invoice.tenant_id,
        invoice_id=invoice.id,
        amount_paid=float(amount_paid),
        method=data.get("method", "cash"),
    )
    db.session.add(record)
    db.session.commit()

    return jsonify({"message": "Payment recorded", "payment_id": record.id})
