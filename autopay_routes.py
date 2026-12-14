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
from money import to_cents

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
        base = __import__("platform_config").base_url()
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
        pm.autopay_consent_ip = (__import__("client_ip").client_ip() or "")[:64]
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
        # The bank says the debit wasn't authorised / the account is closed or unusable: under Nacha rules we must
        # not debit it again. Stop for good until the tenant saves a new authorisation.
        pm.failures = MAX_FAILURES
        pm.autopay = False
        from audit import audit
        audit(None, "autopay.hard_stop", "payment_method", pm.id, org_id=pm.org_id, code=code)
    paused = pm.failures >= MAX_FAILURES
    if hard:
        _notify(invoice.tenant_id, "Autopay stopped",
                f"Your bank refused the debit for rent invoice #{invoice.id} ({code.replace('_', ' ')}), so autopay is off and "
                "we won't try that account again. Please pay manually, or save a payment method again to restart autopay.")
        _notify_org_admins(org, "Autopay stopped by the bank",
                           f"Tenant #{invoice.tenant_id}'s bank refused the debit for invoice #{invoice.id} ({code}). Autopay is off "
                           "for them and that account won't be debited again.")
        return
    _notify(invoice.tenant_id, "Autopay payment failed",
            f"We couldn't charge your saved payment method for rent invoice #{invoice.id}. {'Autopay is stopped: save a payment method again to turn it back on. ' if paused else ''}Please pay manually.")
    _notify_org_admins(org, "Autopay failed", f"Autopay failed for tenant #{invoice.tenant_id}, invoice #{invoice.id} ({reason}).")


def _failure_code(pi_or_err, account_id=None):
    """The specific reason a payment failed. For bank debits it lives on the charge (failure_code), not the intent."""
    err = (pi_or_err.get("last_payment_error") if hasattr(pi_or_err, "get") else None) or {}
    code = err.get("decline_code") or err.get("code")
    charge_id = pi_or_err.get("latest_charge") if hasattr(pi_or_err, "get") else None
    if isinstance(charge_id, dict):
        return charge_id.get("failure_code") or code
    if charge_id and account_id and stripe.api_key:
        try:
            ch = stripe.Charge.retrieve(charge_id, stripe_account=account_id)
            return ch.get("failure_code") or code
        except stripe.StripeError:
            pass
    return code


def _record_autopay(invoice, org, pi, cents):
    """Save the outcome of an autopay PaymentIntent (succeeded or still processing) exactly once."""
    from payments.stripe_routes import refresh_paid, flag_overpaid
    if PaymentRecord.query.filter(PaymentRecord.stripe_ref == pi["id"],
                                  PaymentRecord.method.in_(("stripe", "stripe_autopay", "stripe_autopay_ach"))).first():
        return None
    status = pi.get("status")
    if status == "succeeded":
        rec = PaymentRecord(tenant_id=invoice.tenant_id, invoice_id=invoice.id, amount_paid=cents / 100,
                            method="stripe_autopay", status="confirmed", stripe_ref=pi["id"],
                            platform_fee=(pi.get("application_fee_amount") or 0) / 100)
        db.session.add(rec)
        db.session.flush()
        refresh_paid(invoice)
        flag_overpaid(invoice, org)
        _notify(invoice.tenant_id, "Rent paid automatically", f"${cents / 100:.2f} was charged to your saved payment method.")
        return "paid"
    if status == "processing":       # bank debit: settles in a few days
        rec = PaymentRecord(tenant_id=invoice.tenant_id, invoice_id=invoice.id, amount_paid=cents / 100,
                            method="stripe_autopay_ach", status="pending", stripe_ref=pi["id"],
                            platform_fee=(pi.get("application_fee_amount") or 0) / 100)
        db.session.add(rec)
        _notify(invoice.tenant_id, "Bank payment started", f"${cents / 100:.2f} is being debited from your bank. It can take a few days.")
        return "pending"
    return None


LOOKBACK_PAGES = 10          # 10 x 100 charges over the last 40 days


def _earlier_attempt(invoice, pm, org):
    """A charge for this invoice that Stripe already has (e.g. our side lost the response) — never charge twice.
    Reads every page of the customer's recent charges; if there are too many to read them all, or Stripe can't
    be asked, the answer is 'unknown' and nothing is charged today."""
    since = int((datetime.utcnow() - timedelta(days=40)).timestamp())
    after = None
    try:
        for _ in range(LOOKBACK_PAGES):
            args = {"customer": pm.stripe_customer_id, "created": {"gte": since}, "limit": 100,
                    "stripe_account": org.stripe_account_id}
            if after:
                args["starting_after"] = after
            found = stripe.PaymentIntent.list(**args)
            rows = found.get("data") or []
            for pi in rows:
                meta = pi.get("metadata") or {}
                if meta.get("invoice_id") == str(invoice.id) and meta.get("autopay") and pi.get("status") in ("succeeded", "processing", "requires_capture"):
                    return pi
            if not found.get("has_more") or not rows:
                return None
            after = rows[-1].get("id")
    except stripe.StripeError:
        return "unknown"                 # can't tell: don't risk a second charge today
    return "unknown"                     # more charges than we are willing to read through: don't guess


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
    if invoice.org_id != pm.org_id or invoice.tenant_id != pm.tenant_id:
        # The saved method belongs to a different landlord (or tenant): the wrong landlord must never be paid.
        current_app.logger.error("Autopay refused: invoice #%s (org %s) vs payment method #%s (org %s)",
                                 invoice.id, invoice.org_id, pm.id, pm.org_id)
        from audit import audit
        audit(None, "autopay.org_mismatch", "rent_invoice", invoice.id, org_id=invoice.org_id, pm_org=pm.org_id)
        db.session.commit()
        return "skipped"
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
    # Did an earlier attempt already reach Stripe (its answer lost on the way back)? Then record that, don't charge again.
    earlier = _earlier_attempt(invoice, pm, org)
    if earlier == "unknown":
        return "skipped"
    if earlier:
        amt = int(earlier.get("amount_received") or earlier.get("amount") or 0)
        out = _record_autopay(invoice, org, earlier, amt) or "skipped"
        db.session.commit()
        return out
    cents = to_cents(owed)
    fee = _platform_fee_cents(cents, org)
    try:
        kw = {"application_fee_amount": fee} if fee else {}
        pi = stripe.PaymentIntent.create(
            amount=cents, currency="usd", customer=pm.stripe_customer_id, payment_method=pm.payment_method_id,
            off_session=True, confirm=True, payment_method_types=[pm.kind or "card"],
            metadata={"invoice_id": str(invoice.id), "org_id": str(org.id), "autopay": "1"},
            # Same key for every retry of this bill until a definite failure (Stripe replays the first result for 24h;
            # after that the lookup above finds the original charge).
            idempotency_key=f"autopay-{invoice.id}-{cents}-try{pm.failures or 0}",
            stripe_account=org.stripe_account_id, **kw)
    except (stripe.APIConnectionError, stripe.RateLimitError) as e:
        # No answer: the charge may or may not exist at Stripe. Don't count it as a failure and don't retry blindly;
        # the next run looks it up first.
        current_app.logger.warning("Autopay for invoice #%s got no answer from Stripe: %s", invoice.id, type(e).__name__)
        return "skipped"
    except stripe.StripeError as e:
        _fail(pm, invoice, org, type(e).__name__, code=getattr(e, "code", None) or getattr(getattr(e, "error", None), "code", None))
        db.session.commit()
        return "failed"
    out = _record_autopay(invoice, org, pi, cents)
    if out:
        if out == "paid":
            pm.failures = 0
        db.session.commit()
        return out
    _fail(pm, invoice, org, f"status {pi.get('status')}", code=_failure_code(pi, org.stripe_account_id))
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
                                            RentInvoice.org_id == pm.org_id,      # only this landlord's bills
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
            from payments.stripe_routes import _notify_org_admins
            _notify_org_admins(org, "Autopay stopped", f"Tenant #{pm.tenant_id}'s bank authorisation was cancelled, so autopay is off "
                                                       "for them and that account won't be debited again.")
            from audit import audit
            audit(None, "autopay.revoked_by_bank", "payment_method", pm.id, org_id=org.id, event=etype)
            db.session.commit()
        return True
    if etype in ("payment_intent.succeeded", "payment_intent.processing", "payment_intent.payment_failed") \
            and (obj.get("metadata") or {}).get("autopay"):
        from payments.stripe_routes import refresh_paid, flag_overpaid
        meta = obj.get("metadata") or {}
        inv = RentInvoice.query.get(int(meta["invoice_id"])) if str(meta.get("invoice_id") or "").isdigit() else None
        org = Organization.query.get(inv.org_id) if inv and inv.org_id else None
        if not inv or not org or org.stripe_account_id != account_id:
            return True                  # not this account's bill: ignore
        rec = PaymentRecord.query.filter(PaymentRecord.stripe_ref == obj.get("id"),
                                         PaymentRecord.method.in_(("stripe", "stripe_autopay", "stripe_autopay_ach"))).first()
        if rec is None:                  # our side never saw the answer (lost response): record it now
            if etype in ("payment_intent.succeeded", "payment_intent.processing"):
                _record_autopay(inv, org, obj, int(obj.get("amount_received") or obj.get("amount") or 0))
                db.session.commit()
            return True
        if rec.status == "pending":
            if etype == "payment_intent.succeeded":
                rec.status = "confirmed"
                db.session.flush()
                refresh_paid(inv)
                flag_overpaid(inv, org)  # e.g. cash was also recorded while this debit was clearing
                _notify(inv.tenant_id, "Bank payment received", f"${rec.amount_paid:.2f} cleared for rent invoice #{inv.id}.")
            elif etype == "payment_intent.payment_failed":
                rec.status = "rejected"
                db.session.flush()
                refresh_paid(inv)        # the balance is open again
                pm = TenantPaymentMethod.query.filter_by(tenant_id=inv.tenant_id, org_id=org.id).first()
                if pm:
                    _fail(pm, inv, org, "bank debit failed", code=_failure_code(obj, account_id))
            db.session.commit()
        return True
    return False
