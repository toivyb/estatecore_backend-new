"""
Stripe payment integration for EstateCore.

Endpoints:
  POST /payments/create-checkout-session   → create a Stripe hosted payment page
  POST /payments/connect/onboard|GET /payments/connect/status → landlord Stripe Connect onboarding
  POST /payments/connect/webhook           → Connect webhook (marks invoice paid, verifies account)
  POST /payments/webhook                   → platform webhook (never marks rent paid)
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
from decimal import Decimal
from money import to_cents

ADMIN_ROLES = ("platform_admin", "super_admin", "property_manager", "property_admin")
# Records that ARE an online payment (one per PaymentIntent); refunds and dispute holds point at it too.
PAYMENT_METHODS = ("stripe", "stripe_autopay", "stripe_autopay_ach")

payments_bp = Blueprint("payments", __name__, url_prefix="/payments")

stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")


def confirmed_paid(invoice):
    """Money actually received on an invoice: confirmed payments net of refunds (refunds are negative rows)."""
    return round(sum(p.amount_paid or 0 for p in PaymentRecord.query.filter_by(invoice_id=invoice.id).all()
                     if p.status in (None, "confirmed")), 2)


def remaining_due(invoice):
    """What the tenant still owes on this invoice, never below zero."""
    return round(max(float(invoice.amount_due) - confirmed_paid(invoice), 0.0), 2)


def pending_debits(invoice):
    """Bank (ACH) debits on this invoice that are still settling: (total, [records])."""
    recs = PaymentRecord.query.filter(PaymentRecord.invoice_id == invoice.id, PaymentRecord.status == "pending",
                                      PaymentRecord.method.like("stripe%")).all()
    return round(sum(r.amount_paid or 0 for r in recs), 2), recs


def ach_pending_response(invoice, total):
    return jsonify({"error": f"A ${total:,.2f} bank payment for this bill is still clearing (it takes a few business days). "
                             "Taking another payment now could charge the tenant twice.",
                    "code": "ACH_PENDING", "pending_amount": total}), 409


def refresh_paid(invoice):
    invoice.is_paid = confirmed_paid(invoice) + 0.005 >= float(invoice.amount_due)


def flag_overpaid(invoice, org=None):
    """After a payment lands: if the bill is now paid more than once over, tell the landlord (refund or keep as credit)."""
    over = round(confirmed_paid(invoice) - float(invoice.amount_due), 2)
    if over > 0.004:
        from models import Organization
        org = org or (Organization.query.get(invoice.org_id) if invoice.org_id else None)
        if org:
            _notify_org_admins(org, "Bill paid twice",
                               f"Invoice #{invoice.id} has now been paid ${over:,.2f} more than it was for (for example a cash payment "
                               "recorded while a bank debit was clearing). Refund the tenant or keep it as credit.")
        from audit import audit
        audit(None, "payment.overpaid", "rent_invoice", invoice.id, org_id=invoice.org_id, over=over)
    return over


def _admin_org(owner_only=False):
    """(user, org) for an org admin, or (None, error-response). owner_only: the account owner only (who gets
    paid is the owner's decision, not a manager's)."""
    from models import Organization
    user = get_current_user()
    allowed = ("super_admin",) if owner_only else ADMIN_ROLES
    if not user or user.role not in allowed:
        return None, (jsonify({"error": "Only the account owner can do that" if owner_only else "Admin access required"}), 403)
    org = Organization.query.get(user.org_id) if user.org_id else None
    if not org:
        return None, (jsonify({"error": "Your account is not attached to an organization"}), 400)
    return org, None


def fee_terms(org):
    """(percent, source, free_until) — what the platform keeps from this client's online rent payments."""
    from datetime import date
    import platform_config
    free_until = getattr(org, "fee_free_until", None) if org else None
    if free_until and date.today() <= free_until:
        return 0.0, "free", free_until
    if org is not None and getattr(org, "platform_fee_percent", None) is not None:
        return float(org.platform_fee_percent), "client", free_until
    return platform_config.get_float("PLATFORM_FEE_PERCENT"), "default", free_until


def _platform_fee_cents(amount_cents, org=None):
    """The platform's cut, taken by Stripe from the payment (application fee); the rest settles to the client."""
    pct = fee_terms(org)[0]
    return to_cents(Decimal(amount_cents) * Decimal(str(pct)) / 10000) if pct > 0 else 0


def create_connected_account(org, business_type=None):
    """The client's own Stripe account, set up the same way as SpaceCore: Stripe handles risk and losses and
    charges its processing fees to the client's account; the client logs in to their own Stripe dashboard.
    Rent is charged on that account and the platform's cut comes off each payment."""
    import platform_config
    acct = stripe.Account.create(
        country=platform_config.get("STRIPE_CONNECT_COUNTRY", "US"),
        controller={"losses": {"payments": "stripe"}, "fees": {"payer": "account"},
                    "requirement_collection": "stripe", "stripe_dashboard": {"type": "full"}},
        capabilities={"card_payments": {"requested": True}, "us_bank_account_ach_payments": {"requested": True}},
        business_type=business_type or None,
        business_profile={"name": (org.name or "")[:100] or None},
        metadata={"org_id": str(org.id)},
    )
    org.stripe_account_id = acct["id"]
    db.session.commit()
    return acct


def onboarding_link(org, back_path="/connect/return"):
    """A fresh Stripe setup link (they expire within minutes, so make one each time)."""
    import platform_config
    base_url = platform_config.base_url()
    if not org.stripe_account_id:
        create_connected_account(org)
    return stripe.AccountLink.create(
        account=org.stripe_account_id,
        refresh_url=f"{base_url}/connect/refresh", return_url=f"{base_url}{back_path}",
        type="account_onboarding",
    )["url"]


# ── Stripe Connect onboarding (landlord = merchant of record) ─────────────────
# Rent is charged on the landlord's own connected account (direct charges), so funds settle to
# THEM, not to the platform. The platform never holds tenant rent.
@payments_bp.route("/connect/onboard", methods=["POST"])
@jwt_required()
def connect_onboard():
    if not stripe.api_key:
        return jsonify({"error": "Stripe is not configured on this server"}), 503
    org, err = _admin_org(owner_only=True)
    if err:
        return err
    try:
        if not org.stripe_account_id:
            create_connected_account(org, (request.get_json(silent=True) or {}).get("business_type"))
        url = onboarding_link(org)
    except stripe.StripeError as e:
        db.session.rollback()
        current_app.logger.warning("Stripe Connect onboarding failed: %s", e)
        return jsonify({"error": f"Could not start Stripe setup: {getattr(e, 'user_message', None) or type(e).__name__}"}), 502
    return jsonify({"onboarding_url": url, "account_id": org.stripe_account_id})


@payments_bp.route("/connect/status", methods=["GET"])
@jwt_required()
def connect_status():
    org, err = _admin_org()
    if err:
        return err
    if org.stripe_account_id and stripe.api_key:
        try:  # refresh from Stripe so the app shows the truth, not a stale flag
            acct = stripe.Account.retrieve(org.stripe_account_id)
            _apply_account(org, acct)
            db.session.commit()
        except stripe.StripeError:
            current_app.logger.warning("Could not refresh Stripe account %s", org.stripe_account_id)
    pct, src, free_until = fee_terms(org)
    return jsonify({"connected": bool(org.stripe_account_id), "charges_enabled": bool(org.stripe_charges_enabled),
                    "details_submitted": bool(org.stripe_details_submitted),
                    "platform_fee_percent": pct, "fee_free_until": free_until.isoformat() if free_until else None})


def _apply_account(org, acct):
    org.stripe_charges_enabled = bool(acct.get("charges_enabled"))
    org.stripe_details_submitted = bool(acct.get("details_submitted"))


# ── Create Stripe Checkout Session (on the landlord's account) ───────────────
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
        if caller.role != "platform_admin" and (not caller.org_id or invoice.org_id != caller.org_id):
            return jsonify({"error": "Invoice not found"}), 404

    from integrations_routes import shadow_block
    blocked = shadow_block(invoice.org_id, "Online payment")
    if blocked:
        return blocked

    # The money must go to the landlord. No connected, charge-enabled account => no checkout at all.
    from models import Organization
    org = Organization.query.get(invoice.org_id) if invoice.org_id else None
    if not org or not org.stripe_account_id or not org.stripe_charges_enabled:
        return jsonify({"error": "Online payments are not enabled for this property manager yet",
                        "code": "CONNECT_NOT_READY"}), 409

    pend_total, _ = pending_debits(invoice)
    if pend_total > 0:
        return ach_pending_response(invoice, pend_total)

    base_url = __import__("platform_config").base_url()
    owed = remaining_due(invoice)
    if owed <= 0.004:                       # fully covered by cash/earlier payments but not yet flagged paid
        return jsonify({"error": "Nothing is owed on this invoice", "code": "ALREADY_COVERED"}), 409
    pay_amount = owed                       # default: the REMAINING balance, not the original invoice amount
    if data.get("amount") not in (None, ""):
        try:
            pay_amount = round(float(data["amount"]), 2)
        except (TypeError, ValueError):
            return jsonify({"error": "amount must be a number"}), 400
        if pay_amount < 1.0 or pay_amount > owed + 0.004:
            return jsonify({"error": f"Pay between $1.00 and the ${owed:.2f} still owed", "code": "BAD_AMOUNT"}), 422
    amount_cents = to_cents(pay_amount)
    fee = _platform_fee_cents(amount_cents, org)
    pi_data = {"application_fee_amount": fee} if fee else {}

    try:
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[{
                "price_data": {
                    "currency": "usd",
                    "product_data": {"name": f"Rent Invoice #{invoice.id}",
                                     "description": f"Due {invoice.due_date}" + (f" (balance after ${confirmed_paid(invoice):.2f} paid)" if confirmed_paid(invoice) > 0 else "")},
                    "unit_amount": amount_cents,
                },
                "quantity": 1,
            }],
            mode="payment",
            payment_intent_data={**pi_data, "metadata": {"invoice_id": str(invoice.id), "org_id": str(org.id)}},
            success_url=f"{base_url}/payment/success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{base_url}/payment/cancelled",
            metadata={"invoice_id": str(invoice.id), "tenant_id": str(invoice.tenant_id), "org_id": str(org.id), "amount_cents": str(amount_cents),
                      "fee_cents": str(fee)},
            stripe_account=org.stripe_account_id,
        )
    except stripe.StripeError as e:
        current_app.logger.warning("Checkout creation failed: %s", e)
        return jsonify({"error": "Could not create the payment session"}), 502

    return jsonify({"checkout_url": session.url, "session_id": session.id, "amount": pay_amount, "remaining_after": round(owed - pay_amount, 2)})


# ── Stripe Webhooks ───────────────────────────────────────────────────────────
def _verified_event(secret_env):
    """Return (event, None) or (None, error-response). Fails closed when the secret is missing."""
    payload = request.get_data()  # raw bytes: signature is computed over the exact body
    sig_header = request.headers.get("Stripe-Signature", "")
    import platform_config
    secret = platform_config.get(secret_env) or ""
    if not secret:
        current_app.logger.error("%s is not set; rejecting webhook", secret_env)
        return None, (jsonify({"error": "Webhook not configured"}), 503)
    if not sig_header:
        return None, (jsonify({"error": "Missing signature"}), 400)
    try:
        return stripe.Webhook.construct_event(payload, sig_header, secret), None  # enforces 5-min tolerance
    except (stripe.SignatureVerificationError, ValueError):
        current_app.logger.warning("Invalid Stripe webhook signature or payload")
        return None, (jsonify({"error": "Invalid signature"}), 400)


@payments_bp.route("/webhook", methods=["POST"])
def stripe_webhook():
    """Platform-account events. Rent is never collected on the platform account, so this endpoint
    deliberately does NOT mark invoices paid; it only records anything that needs attention."""
    event, err = _verified_event("STRIPE_WEBHOOK_SECRET")
    if err:
        return err
    import plans
    if plans.handle_event(event):                 # clients paying their EstateCore plan
        return jsonify({"received": True})
    if event["type"].startswith("checkout.session."):
        current_app.logger.error("Rent-style checkout event on the PLATFORM account (%s): ignored", event["data"]["object"].get("id"))
    return jsonify({"received": True})


@payments_bp.route("/connect/webhook", methods=["POST"])
def stripe_connect_webhook():
    """Events from connected (landlord) accounts: rent payments and account status."""
    event, err = _verified_event("STRIPE_CONNECT_WEBHOOK_SECRET")
    if err:
        return err
    account_id = event.get("account")
    if not account_id:
        return jsonify({"error": "Not a connected-account event"}), 400

    etype = event["type"]
    obj = event["data"]["object"]
    try:
        if etype == "account.updated":
            from models import Organization
            org = Organization.query.filter_by(stripe_account_id=account_id).first()
            if org:
                _apply_account(org, obj)
                db.session.commit()
        elif etype in ("checkout.session.completed", "payment_intent.succeeded", "payment_intent.processing",
                       "payment_intent.payment_failed", "mandate.updated", "payment_method.detached") \
                and __import__("autopay_routes").handle_connect_event(etype, obj, account_id):
            pass
        elif etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            # For delayed methods 'completed' fires before funds arrive; only trust 'paid'.
            if obj.get("payment_status") == "paid":
                _handle_payment_success(obj, account_id)
        elif etype == "checkout.session.async_payment_failed":
            current_app.logger.warning(f"Async payment failed for session {obj.get('id')}")
        elif etype == "charge.refunded":
            _handle_refund(obj, account_id)
        elif etype == "charge.dispute.created":
            _handle_dispute(obj, account_id)
        elif etype == "charge.dispute.closed":
            _handle_dispute_closed(obj, account_id)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Connect webhook handler failed")
        return jsonify({"error": "Handler error"}), 500  # Stripe will retry

    return jsonify({"received": True})


def _invoice_for_charge(charge, account_id):
    """Invoice + org for a charge on a connected account, only if that account owns the invoice."""
    from models import Organization
    invoice_id = (charge.get("metadata") or {}).get("invoice_id")
    if not invoice_id and charge.get("payment_intent") and stripe.api_key:
        try:  # disputes carry only the charge id; metadata lives on the PaymentIntent
            pi = stripe.PaymentIntent.retrieve(charge["payment_intent"], stripe_account=account_id)
            invoice_id = (pi.get("metadata") or {}).get("invoice_id")
        except stripe.StripeError:
            return None, None
    if not invoice_id:
        return None, None
    invoice = RentInvoice.query.get(int(invoice_id))
    org = Organization.query.get(invoice.org_id) if invoice and invoice.org_id else None
    if not org or org.stripe_account_id != account_id:
        return None, None
    return invoice, org


def _notify_org_admins(org, title, body):
    from models import Notification
    from datetime import datetime
    for u in User.query.filter(User.org_id == org.id, User.role.in_(ADMIN_ROLES)).all():
        db.session.add(Notification(user_id=u.id, title=title, body=body, type="payment", is_read=False,
                                    created_at=datetime.utcnow()))


def _handle_refund(charge, account_id):
    """Record the refunded amount as a negative payment and re-open the invoice if it is no longer covered."""
    invoice, org = _invoice_for_charge(charge, account_id)
    if not invoice:
        current_app.logger.warning("Refund on %s could not be matched to an invoice: needs manual review", charge.get("id"))
        return
    refunded = int(charge.get("amount_refunded") or 0) / 100.0
    already = -sum(p.amount_paid or 0 for p in PaymentRecord.query.filter_by(invoice_id=invoice.id, method="stripe_refund").all())
    delta = round(refunded - already, 2)
    if delta <= 0:
        return   # idempotent: Stripe retries events
    db.session.add(PaymentRecord(tenant_id=invoice.tenant_id, invoice_id=invoice.id, amount_paid=-delta,
                                 method="stripe_refund", status="confirmed", stripe_ref=charge.get("payment_intent")))
    db.session.flush()
    _return_fee(charge, int(charge.get("amount_refunded") or 0), "refund")
    total = sum(p.amount_paid or 0 for p in PaymentRecord.query.filter_by(invoice_id=invoice.id).all()
                if p.status in (None, "confirmed"))
    invoice.is_paid = total + 0.005 >= float(invoice.amount_due)
    _notify_org_admins(org, "Rent payment refunded", f"${delta:.2f} was refunded on invoice #{invoice.id}.")
    db.session.commit()


def _return_fee(charge, cents_back, why):
    """The platform keeps its cut only of money the landlord keeps: when part of a payment goes back to the tenant
    (refund or lost dispute), the same share of the platform fee goes back to the landlord. Idempotent."""
    total = int(charge.get("amount") or 0)
    pi_id, fee_id = charge.get("payment_intent"), charge.get("application_fee")
    if isinstance(fee_id, dict):
        fee_id = fee_id.get("id")
    if not total or not pi_id:
        return
    recs = [p for p in PaymentRecord.query.filter_by(stripe_ref=pi_id).all() if p.method in PAYMENT_METHODS]
    rec = recs[0] if recs else None
    if not rec or not rec.platform_fee:
        return
    fee_cents = to_cents(rec.platform_fee)
    want = min(fee_cents, (fee_cents * min(cents_back, total) + total // 2) // total)    # same share, rounded
    done = to_cents(rec.fee_refunded or 0)
    if want <= done:
        return
    if fee_id and stripe.api_key:
        try:
            stripe.ApplicationFee.create_refund(fee_id, amount=want - done, idempotency_key=f"feeback-{fee_id}-{want}")
        except stripe.StripeError as e:
            current_app.logger.error("Couldn't return %sc of platform fee %s (%s): %s", want - done, fee_id, why, type(e).__name__)
            return
    rec.fee_refunded = want / 100
    from audit import audit
    audit(None, "platform_fee.returned", "payment_record", rec.id, org_id=None, cents=want - done, reason=why)


def _charge(charge_id, account_id):
    if not charge_id or not stripe.api_key:
        return None
    try:
        return stripe.Charge.retrieve(charge_id, stripe_account=account_id)
    except stripe.StripeError:
        return None


def _handle_dispute(dispute, account_id):
    """A chargeback: flag the payment, re-open the invoice and alert the landlord."""
    invoice, org = _invoice_for_charge({"id": dispute.get("charge"), "payment_intent": dispute.get("payment_intent"),
                                        "metadata": dispute.get("metadata")}, account_id)
    if not invoice:
        current_app.logger.warning("Dispute %s could not be matched to an invoice: needs manual review", dispute.get("id"))
        return
    recs = _disputed_records(dispute, invoice)
    for p in recs:
        p.status = "disputed"            # no longer counted as collected; the balance re-opens
    amount = int(dispute.get("amount") or 0) / 100
    if not recs and amount > 0 and not PaymentRecord.query.filter_by(stripe_ref=dispute.get("id"), method="stripe_dispute_hold").first():
        # Which payment it is about isn't certain (no PaymentIntent, or several of the same amount): instead of guessing,
        # hold the disputed amount off the balance until the dispute is decided.
        db.session.add(PaymentRecord(tenant_id=invoice.tenant_id, invoice_id=invoice.id, amount_paid=-amount,
                                     method="stripe_dispute_hold", status="confirmed", stripe_ref=dispute.get("id")))
    db.session.flush()
    refresh_paid(invoice)
    from audit import audit
    audit(None, "payment.disputed", "rent_invoice", invoice.id, org_id=org.id, amount=amount, records=[p.id for p in recs])
    _notify_org_admins(org, "Payment dispute opened",
                       f"A tenant disputed a ${amount:,.2f} payment on invoice #{invoice.id}. It no longer counts as collected and the "
                       "balance is open again until the dispute is settled. Respond in your Stripe dashboard before the deadline.")
    db.session.commit()


def _disputed_records(dispute, invoice):
    """The payment(s) the dispute is about: by PaymentIntent, else the matching Stripe payment by amount."""
    pi = dispute.get("payment_intent")
    recs = [p for p in PaymentRecord.query.filter_by(invoice_id=invoice.id, stripe_ref=pi).all()
            if p.method in PAYMENT_METHODS] if pi else []
    if not recs:
        cents = int(dispute.get("amount") or 0)
        cands = [p for p in PaymentRecord.query.filter(PaymentRecord.invoice_id == invoice.id, PaymentRecord.method.like("stripe%"),
                                                       PaymentRecord.status.in_(["confirmed", "disputed"]))
                 .order_by(PaymentRecord.id.desc()).all() if p.method != "stripe_refund"]
        same = [p for p in cands if to_cents(p.amount_paid or 0) == cents]
        recs = same if len(same) == 1 else []      # only when it can only be that one payment; never a guess
    return recs


def _handle_dispute_closed(dispute, account_id):
    """Won: the money stays with the landlord, so the payment counts again. Lost: it stays reversed."""
    invoice, org = _invoice_for_charge({"id": dispute.get("charge"), "payment_intent": dispute.get("payment_intent"),
                                        "metadata": dispute.get("metadata")}, account_id)
    if not invoice:
        return
    won = dispute.get("status") == "won"
    for p in _disputed_records(dispute, invoice):
        if p.status == "disputed":
            p.status = "confirmed" if won else "disputed_lost"
    hold = PaymentRecord.query.filter_by(stripe_ref=dispute.get("id"), method="stripe_dispute_hold").first()
    if hold and won and hold.status == "confirmed":
        hold.status = "reversed"         # the landlord kept the money: the hold comes off again
    db.session.flush()
    if not won:
        ch = _charge(dispute.get("charge"), account_id)
        if ch:
            _return_fee(ch, int(dispute.get("amount") or 0), "lost dispute")
    refresh_paid(invoice)
    from audit import audit
    audit(None, "payment.dispute_closed", "rent_invoice", invoice.id, org_id=org.id, outcome=dispute.get("status"))
    _notify_org_admins(org, "Dispute " + ("won" if won else "closed"),
                       f"The dispute on invoice #{invoice.id} was {'won: the payment counts again' if won else 'lost: the money went back to the tenant and the balance stays open'}.")
    db.session.commit()


def _handle_payment_success(session, account_id):
    """Mark the invoice paid only if it was paid on THIS org's connected account for the right amount."""
    from models import Organization
    invoice_id = (session.get("metadata") or {}).get("invoice_id")
    if not invoice_id:
        return

    invoice = RentInvoice.query.get(int(invoice_id))
    if not invoice:
        current_app.logger.warning(f"Stripe payment for unknown invoice {invoice_id}")
        return
    org = Organization.query.get(invoice.org_id) if invoice.org_id else None
    if not org or not org.stripe_account_id or org.stripe_account_id != account_id:
        current_app.logger.error(f"Stripe event from {account_id} does not own invoice #{invoice.id}: ignored")
        return
    if invoice.is_paid:
        return  # idempotent: Stripe retries and sends both completed + async events
    from models import ExternalRef
    sid = session.get("id")
    if sid and ExternalRef.query.filter_by(org_id=org.id, provider="stripe", entity="checkout", external_id=sid).first():
        return  # this checkout session was already recorded (partial payments leave the invoice unpaid)

    amount_total_cents = int(session.get("amount_total") or 0)
    remaining_cents = to_cents(remaining_due(invoice))   # the balance at the time of payment
    asked = (session.get("metadata") or {}).get("amount_cents")
    expected_cents = int(asked) if asked and str(asked).isdigit() else remaining_cents   # partial payments name their amount
    if (session.get("currency") or "usd").lower() != "usd" or amount_total_cents != expected_cents or amount_total_cents > remaining_cents:
        current_app.logger.error(
            f"Stripe amount mismatch on invoice #{invoice.id}: got {amount_total_cents}c, expected {expected_cents}c"
        )
        return  # do not mark paid; needs manual review

    db.session.add(PaymentRecord(
        tenant_id=invoice.tenant_id,
        invoice_id=invoice.id,
        amount_paid=amount_total_cents / 100,
        method="stripe",
        status="confirmed",
        stripe_ref=(session.get("payment_intent") or None),
        platform_fee=int((session.get("metadata") or {}).get("fee_cents") or 0) / 100,
    ))
    if sid:
        db.session.add(ExternalRef(org_id=org.id, provider="stripe", entity="checkout", external_id=sid, local_id=invoice.id))
    db.session.flush()
    invoice.is_paid = confirmed_paid(invoice) + 0.005 >= float(invoice.amount_due)
    db.session.commit()
    current_app.logger.info(f"Invoice #{invoice.id} payment recorded via Stripe Connect (paid={invoice.is_paid})")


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
def apply_offline_payment(invoice, amount, method="cash", commit=True, request_key=None):
    """Record a confirmed offline payment; mark the invoice paid once confirmed payments cover it.
    commit=False lets a caller record several parts of one payment all-or-nothing."""
    record = PaymentRecord(tenant_id=invoice.tenant_id, invoice_id=invoice.id, amount_paid=amount,
                           method=method, status="confirmed", request_key=request_key)
    db.session.add(record)
    db.session.flush()
    total = sum(p.amount_paid or 0 for p in PaymentRecord.query.filter_by(invoice_id=invoice.id).all()
                if p.status in (None, "confirmed"))
    invoice.is_paid = total + 0.005 >= float(invoice.amount_due)
    if commit:
        db.session.commit()
    return record, total


@payments_bp.route("/record-cash", methods=["POST"])
@jwt_required()
def record_cash_payment():
    claims = get_jwt()
    if claims.get("role") not in ("platform_admin", "super_admin", "property_manager", "property_admin"):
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
    from integrations_routes import shadow_block
    blocked = shadow_block(invoice.org_id, "Recording payments")
    if blocked:
        return blocked
    if invoice.is_paid:
        return jsonify({"error": "Invoice is already paid"}), 409
    pend_total, _ = pending_debits(invoice)
    if pend_total > 0 and data.get("force") is not True:
        return ach_pending_response(invoice, pend_total)

    record, total = apply_offline_payment(invoice, amount_paid, data.get("method", "cash"))
    if pend_total > 0:
        from audit import audit
        audit(caller, "payment.recorded_during_ach", "rent_invoice", invoice.id, org_id=invoice.org_id, pending=pend_total)

    return jsonify({"message": "Payment recorded", "payment_id": record.id,
                    "invoice_paid": invoice.is_paid, "total_paid": round(total, 2),
                    "remaining": round(max(float(invoice.amount_due) - total, 0), 2)})
