"""Tenants save a card or bank account (kept at Stripe, on the landlord's connected account) and can turn on autopay.

Autopay charges the remaining balance of an invoice on its due date (and daily while it is late), off-session.
Cards settle at once; bank (ACH) payments stay 'pending' until Stripe confirms them. After 3 failed attempts autopay
pauses and the tenant and landlord are told. Not exercised against live Stripe: see tests with a mocked Stripe."""
import os
from datetime import date, datetime, timedelta

import stripe
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required

from decorators import get_current_user
from extensions import db
from models import ExternalRef, Notification, Organization, PaymentRecord, RentInvoice, TenantPaymentMethod, User

autopay_bp = Blueprint("autopay", __name__, url_prefix="/payments")
MAX_FAILURES = 3
NOTICE_DAYS = 3             # tenants are told this many days before the first charge for an invoice
RETRY_AFTER_DAYS = 3          # after a failed charge, wait this long before trying again
# Bank (ACH) problems that must STOP all further debits at once (revoked authorisation, closed/invalid account...).
HARD_STOP_CODES = {"debit_not_authorized", "account_closed", "no_account", "invalid_account_number", "bank_account_restricted",
                   "bank_account_unusable", "bank_account_unverified", "payment_method_unactivated", "payment_method_unexpected_state",
                   "authorization_revoked", "customer_notified_of_unauthorized_debit"}
CONSENT_VERSION = "2026-12-v1"
CONSENT_TEXT = ("I authorise my landlord to charge the saved card or bank account for my rent, including any late fees owed, "
                "on or after each invoice's due date. The amount can vary month to month. I can turn autopay off or remove "
                "this payment method at any time in the app, or revoke this authorisation by contacting my landlord or my bank.")


def _tenant():
    u = get_current_user()
    if u.role != "tenant":
        return None, (jsonify({"error": "Only tenants have saved payment methods"}), 403)
    return u, None


def _org_ready(user):
    org = Organization.query.get(user.org_id) if user.org_id else None
    from integrations_routes import shadow_block
    blocked = shadow_block(user.org_id, "Saved payment methods and autopay")
    if blocked:
        return None, blocked
    if not stripe.api_key:
        return None, (jsonify({"error": "Stripe is not configured on this server"}), 503)
    if not org or not org.stripe_account_id or not org.stripe_charges_enabled:
        return None, (jsonify({"error": "Online payments are not enabled for your property manager yet", "code": "CONNECT_NOT_READY"}), 409)
    return org, None


def _view(pm):
    if not pm or not pm.payment_method_id:
        return {"saved": False, "autopay": False}
    return {"saved": True, "kind": pm.kind, "brand": pm.brand, "last4": pm.last4, "autopay": bool(pm.autopay),
            "paused": (pm.failures or 0) >= MAX_FAILURES}


@autopay_bp.route("/methods", methods=["GET"])
@jwt_required()
def get_method():
    user, err = _tenant()
    return err or jsonify(_view(TenantPaymentMethod.query.filter_by(tenant_id=user.id).first()))


@autopay_bp.route("/methods/setup", methods=["POST"])
@jwt_required()
def start_setup():
    user, err = _tenant()
    if err:
        return err
    org, err = _org_ready(user)
    if err:
        return err
    pm = TenantPaymentMethod.query.filter_by(tenant_id=user.id).first()
    try:
        if not pm:
            cust = stripe.Customer.create(email=user.email, name=user.name, metadata={"tenant_id": str(user.id)},
                                          stripe_account=org.stripe_account_id)
            pm = TenantPaymentMethod(tenant_id=user.id, org_id=org.id, stripe_customer_id=cust["id"], autopay=False, failures=0)
            db.session.add(pm)
            db.session.commit()
        base = os.environ.get("BASE_URL", "http://localhost:3000")
        sess = stripe.checkout.Session.create(
            mode="setup", customer=pm.stripe_customer_id, payment_method_types=["card", "us_bank_account"],
            success_url=f"{base}/payment/saved?session_id={{CHECKOUT_SESSION_ID}}", cancel_url=f"{base}/payment/cancelled",
            metadata={"tenant_id": str(user.id), "org_id": str(org.id)}, stripe_account=org.stripe_account_id)
    except stripe.StripeError as e:
        current_app.logger.warning("Saved-method setup failed: %s", e)
        return jsonify({"error": "Could not start saving a payment method"}), 502
    return jsonify({"url": sess.url})


def _pull_latest(pm, org):
    """Read the newest payment method from Stripe for this customer and store only its label (brand, last 4)."""
    methods = stripe.Customer.list_payment_methods(pm.stripe_customer_id, limit=1, stripe_account=org.stripe_account_id)
    data = methods.get("data") or []
    if not data:
        return False
    m = data[0]
    if pm.payment_method_id != m["id"]:         # a different card/bank account: start clean, but consent must be given again
        pm.failures, pm.last_failure_at, pm.last_failure_code = 0, None, None
        pm.autopay, pm.autopay_consent_at = False, None
    pm.payment_method_id, pm.kind = m["id"], m.get("type")
    detail = m.get(pm.kind) or {}
    pm.brand = detail.get("brand") or detail.get("bank_name")
    pm.last4 = detail.get("last4")
    pm.updated_at = datetime.utcnow()
    return True


@autopay_bp.route("/methods/sync", methods=["POST"])
@jwt_required()
def sync_method():
    """Called when the tenant comes back from Stripe, so the saved method shows even before the webhook arrives."""
    user, err = _tenant()
    if err:
        return err
    org, err = _org_ready(user)
    if err:
        return err
    pm = TenantPaymentMethod.query.filter_by(tenant_id=user.id).first()
    if pm:
        try:
            _pull_latest(pm, org)
            db.session.commit()
        except stripe.StripeError:
            return jsonify({"error": "Could not reach Stripe"}), 502
    return jsonify(_view(pm))


@autopay_bp.route("/methods", methods=["DELETE"])
@jwt_required()
def remove_method():
    user, err = _tenant()
    if err:
        return err
    pm = TenantPaymentMethod.query.filter_by(tenant_id=user.id).first()
    if pm and pm.payment_method_id and stripe.api_key:
        org = Organization.query.get(pm.org_id)
        try:
            stripe.PaymentMethod.detach(pm.payment_method_id, stripe_account=org.stripe_account_id)
        except stripe.StripeError:
            current_app.logger.warning("Could not detach payment method at Stripe")
    if pm:
        pm.payment_method_id = pm.kind = pm.brand = pm.last4 = None
        pm.autopay = False
        db.session.commit()
    return jsonify(_view(pm))


@autopay_bp.route("/autopay", methods=["PUT"])
@jwt_required()
def set_autopay():
    user, err = _tenant()
    if err:
        return err
    pm = TenantPaymentMethod.query.filter_by(tenant_id=user.id).first()
    body = request.get_json() or {}
    want = bool(body.get("enabled"))
    from audit import audit
    if want:
        org, err = _org_ready(user)          # shadow mode / not connected => cannot turn autopay on
        if err:
            return err
        if not pm or not pm.payment_method_id:
            return jsonify({"error": "Save a card or bank account first", "code": "NO_METHOD"}), 409
        if (pm.failures or 0) >= MAX_FAILURES or pm.last_failure_code in HARD_STOP_CODES:
            return jsonify({"error": "Autopay was stopped after failed payments. Save a new payment method to turn it back on.",
                            "code": "AUTOPAY_BLOCKED"}), 409
        if body.get("consent_version") != CONSENT_VERSION:
            return jsonify({"error": "Please read and accept the autopay authorisation", "code": "CONSENT_REQUIRED",
                            "consent_text": CONSENT_TEXT, "consent_version": CONSENT_VERSION}), 428
        pm.autopay = True
        pm.autopay_consent_at = datetime.utcnow()
        pm.autopay_consent_text = f"[{CONSENT_VERSION}] {CONSENT_TEXT} (method: {pm.kind} ending {pm.last4})"
        pm.autopay_consent_ip = (request.headers.get("X-Forwarded-For", request.remote_addr) or "")[:64]
        audit(user, "autopay.enable", "payment_method", pm.id, consent=CONSENT_VERSION, last4=pm.last4)
    elif pm:
        pm.autopay = False                      # turning it off never resets the failure counter
        audit(user, "autopay.disable", "payment_method", pm.id)
    db.session.commit()
    return jsonify({**_view(pm), "consent_version": CONSENT_VERSION})


@autopay_bp.route("/autopay/consent", methods=["GET"])
@jwt_required()
def consent_text():
    return jsonify({"consent_text": CONSENT_TEXT, "consent_version": CONSENT_VERSION})


# ── charging ──────────────────────────────────────────────────────────────────
def _notify(user_id, title, body):
    db.session.add(Notification(user_id=user_id, title=title, body=body, type="payment", is_read=False, created_at=datetime.utcnow()))


def _fail(pm, invoice, org, reason, code=None):
    from payments.stripe_routes import _notify_org_admins
    pm.failures = (pm.failures or 0) + 1
    pm.last_failure_at, pm.last_failure_code = datetime.utcnow(), (code or "")[:80]
    hard = code in HARD_STOP_CODES
    if hard:
        pm.failures = MAX_FAILURES              # no further attempts at all
        pm.autopay = False
    paused = pm.failures >= MAX_FAILURES
    _notify(invoice.tenant_id, "Autopay payment failed",
            f"We couldn't charge your saved payment method for rent invoice #{invoice.id}. {'Autopay is stopped: save a payment method again to turn it back on. ' if paused else ''}Please pay manually.")
    _notify_org_admins(org, "Autopay failed", f"Autopay failed for tenant #{invoice.tenant_id}, invoice #{invoice.id} ({reason}).")


def remaining_due_safe(inv):
    from payments.stripe_routes import remaining_due
    return remaining_due(inv)


def _notice_title(invoice):
    return f"Autopay notice (invoice #{invoice.id})"


def _notice_served(invoice, owed):
    """True once the tenant was warned at least NOTICE_DAYS ago. Sends the warning (once) if none exists yet."""
    n = Notification.query.filter_by(user_id=invoice.tenant_id, type="autopay_notice", title=_notice_title(invoice)).first()
    if n is None:
        first_charge = max(invoice.due_date, date.today() + timedelta(days=NOTICE_DAYS))
        db.session.add(Notification(
            user_id=invoice.tenant_id, type="autopay_notice", title=_notice_title(invoice), is_read=False, created_at=datetime.utcnow(),
            body=f"Autopay will charge about ${owed:.2f} to your saved payment method on or after {first_charge.isoformat()} "
                 f"for rent due {invoice.due_date.isoformat()}. The amount can change if late fees apply. "
                 "Turn autopay off in the app to stop it."))
        db.session.commit()
        return False
    return datetime.utcnow() - n.created_at >= timedelta(days=NOTICE_DAYS)


def charge_invoice(invoice, pm):
    """Charge the remaining balance. Returns 'paid' | 'pending' | 'failed' | 'skipped'."""
    from payments.stripe_routes import _platform_fee_cents, confirmed_paid, remaining_due
    org = Organization.query.get(pm.org_id)
    from integrations_routes import is_shadow
    if is_shadow(pm.org_id):                    # another platform is the system of record: never move money from here
        return "skipped"
    if not pm.autopay or not pm.autopay_consent_at:
        return "skipped"                        # no valid authorisation on file
    if pm.last_failure_at and datetime.utcnow() - pm.last_failure_at < timedelta(days=RETRY_AFTER_DAYS):
        return "skipped"
    owed = remaining_due(invoice)
    if not _notice_served(invoice, owed):
        return "skipped"                        # advance notice goes out first; the charge follows NOTICE_DAYS later
    if owed < 1.0 or not org or not org.stripe_charges_enabled or not pm.payment_method_id:
        return "skipped"
    if PaymentRecord.query.filter_by(invoice_id=invoice.id, status="pending").filter(PaymentRecord.method.like("stripe_autopay%")).first():
        return "skipped"             # an earlier bank payment is still settling
    cents = int(round(owed * 100))
    fee = _platform_fee_cents(cents)
    try:
        kw = {"application_fee_amount": fee} if fee else {}
        pi = stripe.PaymentIntent.create(
            amount=cents, currency="usd", customer=pm.stripe_customer_id, payment_method=pm.payment_method_id,
            off_session=True, confirm=True, payment_method_types=[pm.kind or "card"],
            metadata={"invoice_id": str(invoice.id), "org_id": str(org.id), "autopay": "1"},
            idempotency_key=f"autopay-{invoice.id}-{cents}-{date.today().isoformat()}",
            stripe_account=org.stripe_account_id, **kw)
    except stripe.StripeError as e:
        _fail(pm, invoice, org, type(e).__name__, code=getattr(e, "code", None) or getattr(getattr(e, "error", None), "code", None))
        db.session.commit()
        return "failed"
    status = pi.get("status")
    if status == "succeeded":
        db.session.add(PaymentRecord(tenant_id=invoice.tenant_id, invoice_id=invoice.id, amount_paid=cents / 100,
                                     method="stripe_autopay", status="confirmed"))
        db.session.add(ExternalRef(org_id=org.id, provider="stripe", entity="autopay_pi", external_id=pi["id"], local_id=invoice.id))
        db.session.flush()
        invoice.is_paid = confirmed_paid(invoice) + 0.005 >= float(invoice.amount_due)
        _notify(invoice.tenant_id, "Rent paid automatically", f"${cents / 100:.2f} was charged to your saved payment method.")
        pm.failures = 0
        db.session.commit()
        return "paid"
    if status == "processing":       # bank debit: settles in a few days
        rec = PaymentRecord(tenant_id=invoice.tenant_id, invoice_id=invoice.id, amount_paid=cents / 100,
                            method="stripe_autopay_ach", status="pending")
        db.session.add(rec)
        db.session.flush()
        db.session.add(ExternalRef(org_id=org.id, provider="stripe", entity="autopay_pi", external_id=pi["id"], local_id=rec.id))
        _notify(invoice.tenant_id, "Bank payment started", f"${cents / 100:.2f} is being debited from your bank. It can take a few days.")
        db.session.commit()
        return "pending"
    _fail(pm, invoice, org, f"status {status}")
    db.session.commit()
    return "failed"


def run_autopay(today=None):
    """Daily job: charge every unpaid invoice that is due (or late) for tenants with autopay on."""
    today = today or date.today()
    out = {"paid": 0, "pending": 0, "failed": 0, "skipped": 0}
    for pm in TenantPaymentMethod.query.filter_by(autopay=True).all():
        if not pm.payment_method_id or (pm.failures or 0) >= MAX_FAILURES:
            continue
        # warn about invoices coming due, so the first charge is never a surprise
        for inv in RentInvoice.query.filter(RentInvoice.tenant_id == pm.tenant_id, RentInvoice.is_paid.is_(False),
                                            RentInvoice.due_date > today,
                                            RentInvoice.due_date <= today + timedelta(days=NOTICE_DAYS + 4)).all():
            if pm.autopay_consent_at and remaining_due_safe(inv) >= 1.0:
                _notice_served(inv, remaining_due_safe(inv))
        for inv in RentInvoice.query.filter(RentInvoice.tenant_id == pm.tenant_id, RentInvoice.is_paid.is_(False),
                                            RentInvoice.due_date <= today).all():
            out[charge_invoice(inv, pm)] += 1
            if (pm.failures or 0) >= MAX_FAILURES:
                break
    return out


def handle_connect_event(etype, obj, account_id):
    """Called from the Connect webhook for setup completion and bank-debit results."""
    if etype == "checkout.session.completed" and obj.get("mode") == "setup":
        tid = (obj.get("metadata") or {}).get("tenant_id")
        pm = TenantPaymentMethod.query.filter_by(tenant_id=int(tid)).first() if tid and str(tid).isdigit() else None
        org = Organization.query.get(pm.org_id) if pm else None
        if pm and org and org.stripe_account_id == account_id and obj.get("customer") == pm.stripe_customer_id:
            _pull_latest(pm, org)
            db.session.commit()
        return True
    if etype in ("mandate.updated", "payment_method.detached"):
        # The bank/customer revoked the debit authorisation or the method was removed at Stripe: stop charging immediately.
        pmid = obj.get("payment_method") if etype == "mandate.updated" else obj.get("id")
        revoked = etype == "payment_method.detached" or obj.get("status") == "inactive"
        pm = TenantPaymentMethod.query.filter_by(payment_method_id=pmid).first() if pmid and revoked else None
        org = Organization.query.get(pm.org_id) if pm else None
        if pm and org and org.stripe_account_id == account_id:
            pm.autopay, pm.failures, pm.last_failure_code, pm.last_failure_at = False, MAX_FAILURES, "authorization_revoked", datetime.utcnow()
            if etype == "payment_method.detached":
                pm.payment_method_id = pm.kind = pm.brand = pm.last4 = None
            _notify(pm.tenant_id, "Autopay stopped", "Your saved payment method's authorisation was cancelled, so autopay is off.")
            from audit import audit
            audit(None, "autopay.revoked_by_bank", "payment_method", pm.id, org_id=org.id, event=etype)
            db.session.commit()
        return True
    if etype in ("payment_intent.succeeded", "payment_intent.payment_failed") and (obj.get("metadata") or {}).get("autopay"):
        ref = ExternalRef.query.filter_by(provider="stripe", entity="autopay_pi", external_id=obj.get("id")).first()
        org = Organization.query.get(ref.org_id) if ref else None
        if not ref or not org or org.stripe_account_id != account_id:
            return True
        rec = PaymentRecord.query.get(ref.local_id) if (obj.get("metadata") or {}).get("invoice_id") and \
            PaymentRecord.query.filter_by(id=ref.local_id, method="stripe_autopay_ach").first() else None
        if rec and rec.status == "pending":
            from payments.stripe_routes import confirmed_paid
            inv = RentInvoice.query.get(rec.invoice_id)
            if etype == "payment_intent.succeeded":
                rec.status = "confirmed"
                db.session.flush()
                inv.is_paid = confirmed_paid(inv) + 0.005 >= float(inv.amount_due)
                _notify(inv.tenant_id, "Bank payment received", f"${rec.amount_paid:.2f} cleared for rent invoice #{inv.id}.")
            else:
                rec.status = "rejected"
                pm = TenantPaymentMethod.query.filter_by(tenant_id=inv.tenant_id).first()
                if pm:
                    err = obj.get("last_payment_error") or {}
                    _fail(pm, inv, org, "bank debit failed", code=err.get("code") or err.get("decline_code"))
            db.session.commit()
        return True
    return False
