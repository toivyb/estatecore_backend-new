"""Client plans and self sign-up: what each client (a property company) pays the platform, like SpaceCore.

* Three flat monthly plans (prices in Server settings → Client plans & sign-up); a yearly plan is 12 × monthly.
* A new client signs up on its own (when sign-up is switched on) and gets a free trial (30 days by default).
* The client adds a card while on trial (Stripe Checkout on the PLATFORM's own Stripe account). Nothing is charged
  until the trial ends; then the plan renews automatically on that card.
* A one-time setup fee ($995, or $495 on a yearly plan) is added to the first bill after the trial.
* A missed payment (or a trial that ends with no card) starts a grace period (30 days). After it, the client's
  staff logins are paused until it's paid; the client pays on its own from the Plan screen. Tenants keep paying
  rent and gates keep working: a pause never locks people out of their homes.
* Clients from before plans existed, and clients the operator marks free, are exempt (plan_status NULL).

Features by plan: Essentials = running the buildings (rent, tenants, leases, maintenance, bills, reports);
Access adds gates, plate recognition and door access; Complete adds cameras and AI insights.
"""
import re
from datetime import date, datetime, time, timedelta, timezone

import stripe
from flask import Blueprint, abort, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required, verify_jwt_in_request

import platform_config as pc
from audit import audit
from extensions import db
from models import Organization, User
from money import to_cents

plans_bp = Blueprint("plans", __name__)

PLANS = {
    "essentials": {"name": "Essentials", "price_key": "PLAN1_PRICE", "features": {"core"},
                   "includes": "Rent collection, tenants and leases, maintenance, building bills, reports, announcements, HOA"},
    "access": {"name": "Access", "price_key": "PLAN2_PRICE", "features": {"core", "access"},
               "includes": "Everything in Essentials, plus gates, license-plate entry and door access"},
    "complete": {"name": "Complete", "price_key": "PLAN3_PRICE", "features": {"core", "access", "complete"},
                 "includes": "Everything in Access, plus security cameras and AI insights"},
}
CYCLES = ("monthly", "yearly")
# Staff tools that need a bigger plan (device endpoints that use a gate/connector key are not staff requests)
FEATURE_PATHS = [
    (re.compile(r"^/(gates|lpr|plates|access-logs|access/|relay/)|^/properties/\d+/plates"), "access"),
    (re.compile(r"^/(camera|ai)/"), "complete"),
]
# What a paused client's staff can still reach: signing in/out and paying
OPEN_WHEN_PAUSED = re.compile(r"^/(auth/|billing|signup|health|uploads/)")


# ── prices ───────────────────────────────────────────────────────────────────

def monthly_price(plan):
    return pc.get_float(PLANS[plan]["price_key"])


def price_for(plan, cycle):
    return monthly_price(plan) * (12 if cycle == "yearly" else 1)


def setup_fee(cycle):
    return pc.get_float("PLAN_SETUP_FEE_YEARLY" if cycle == "yearly" else "PLAN_SETUP_FEE")


def plan_catalog():
    return [{"id": k, "name": v["name"], "includes": v["includes"], "price_month": monthly_price(k),
             "price_year": price_for(k, "yearly")} for k, v in PLANS.items()]


def is_exempt(org):
    return org is None or org.plan_status is None


def has_feature(org, feature):
    return is_exempt(org) or feature in PLANS.get(org.plan or "", {}).get("features", set())


def is_paused(org):
    return org is not None and org.plan_status == "suspended"


# ── requests from a paused client, or for a feature the plan lacks ────────────

def check_request():
    """before_request: pause a suspended client's staff, and keep plan features to the plans that include them."""
    path = request.path
    feature = next((f for rx, f in FEATURE_PATHS if rx.search(path)), None)
    if request.method == "OPTIONS" or OPEN_WHEN_PAUSED.search(path):
        return None
    try:
        verify_jwt_in_request(optional=True)
        ident = get_jwt_identity()
    except Exception:
        return None                      # the route itself answers bad/expired tokens
    if not ident or not str(ident).isdigit():
        return None
    user = db.session.get(User, int(ident))
    if not user or user.role in ("platform_admin", "tenant") or not user.org_id:
        return None
    org = db.session.get(Organization, user.org_id)
    if is_exempt(org):
        return None
    if is_paused(org):
        who = "Pay the plan on the Plan screen to continue." if user.role == "super_admin" else "Ask the account owner to pay the plan."
        return jsonify({"error": f"This account is paused because the EstateCore plan isn't paid. {who}",
                        "code": "ACCOUNT_PAUSED"}), 402
    if feature and not has_feature(org, feature):
        need = "Access" if feature == "access" else "Complete"
        return jsonify({"error": f"That's part of the {need} plan. The account owner can upgrade on the Plan screen.",
                        "code": "PLAN_UPGRADE", "needs": need.lower()}), 403
    return None


# ── sign-up ──────────────────────────────────────────────────────────────────

@plans_bp.route("/signup/plans", methods=["GET"])
def signup_plans():
    return jsonify({"open": pc.get_yes("SIGNUP_OPEN"), "plans": plan_catalog(), "trial_days": pc.get_int("PLAN_TRIAL_DAYS"),
                    "setup_fee": setup_fee("monthly"), "setup_fee_yearly": setup_fee("yearly")})


@plans_bp.route("/signup", methods=["POST"])
def signup():
    """A new client signs up: its organisation and owner login, on a free trial. Logs the owner in."""
    if not pc.get_yes("SIGNUP_OPEN"):
        return jsonify({"error": "Sign-up isn't open. Contact us to get an account."}), 403
    d = request.get_json(silent=True) or {}
    if d.get("website"):                                   # a field people never see: filled in only by bots
        return jsonify({"error": "Sign-up failed"}), 400
    company = str(d.get("company") or "").strip()[:120]
    name = str(d.get("name") or "").strip()[:120]
    email = str(d.get("email") or "").strip().lower()
    password = d.get("password") or ""
    plan = str(d.get("plan") or "essentials")
    cycle = str(d.get("cycle") or "monthly")
    from auth import _issue_tokens, _user_dict, _valid_new_password
    if not company or not name:
        return jsonify({"error": "Company name and your name are required"}), 400
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 120:
        return jsonify({"error": "Enter a valid email address"}), 400
    problem = _valid_new_password(password)
    if problem:
        return jsonify({"error": problem}), 400
    if plan not in PLANS or cycle not in CYCLES:
        return jsonify({"error": "Pick a plan"}), 400
    if User.query.filter(db.func.lower(User.email) == email).first():
        return jsonify({"error": "That email already has an account. Sign in instead, or reset the password."}), 409
    trial = pc.get_int("PLAN_TRIAL_DAYS")
    org = Organization(name=company, plan=plan, billing_cycle=cycle, plan_status="trialing",
                       trial_ends=date.today() + timedelta(days=trial), setup_fee_charged=False, signed_up_at=datetime.utcnow())
    db.session.add(org)
    db.session.flush()
    user = User(name=name, email=email, role="super_admin", org_id=org.id)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    audit(user, "client.signed_up", "organization", org.id, org_id=org.id, plan=plan, cycle=cycle)
    db.session.commit()
    try:
        from mailer import send_mail
        send_mail(email, "Welcome to EstateCore",
                  f"Hi {name},\n\n{company} is set up on the {PLANS[plan]['name']} plan with a free trial until "
                  f"{org.trial_ends:%B %d, %Y}. Add a card any time before then on the Plan screen: nothing is charged "
                  f"until the trial ends.\n\nSign in: {pc.base_url()}\n")
    except Exception:
        current_app.logger.warning("Welcome email couldn't be sent")
    access, refresh = _issue_tokens(user)
    return jsonify({"access_token": access, "refresh_token": refresh, "token": access, "user": _user_dict(user)}), 201


# ── the client's own plan ─────────────────────────────────────────────────────

def _owner_org():
    ident = get_jwt_identity()
    user = db.session.get(User, int(ident)) if str(ident).isdigit() else None
    if not user or user.is_active is False:
        abort(401)
    if user.role != "super_admin" or not user.org_id:
        abort(403)
    return user, db.session.get(Organization, user.org_id)


def plan_info(org):
    today = date.today()
    if is_exempt(org):
        return {"exempt": True, "status": None, "plans": plan_catalog()}
    cycle = org.billing_cycle or "monthly"
    grace = pc.get_int("PLAN_GRACE_DAYS")
    out = {"exempt": False, "plan": org.plan, "plan_name": PLANS.get(org.plan, {}).get("name"), "cycle": cycle,
           "status": org.plan_status, "price": price_for(org.plan, cycle) if org.plan in PLANS else None,
           "trial_ends": org.trial_ends.isoformat() if org.trial_ends else None,
           "trial_days_left": max((org.trial_ends - today).days, 0) if org.trial_ends and org.plan_status == "trialing" else None,
           "card_on_file": bool(org.billing_subscription_id),
           "setup_fee": 0.0 if org.setup_fee_charged else setup_fee(cycle), "setup_fee_charged": bool(org.setup_fee_charged),
           "past_due_since": org.past_due_since.isoformat() if org.past_due_since else None,
           "pause_on": (org.past_due_since + timedelta(days=grace)).isoformat() if org.past_due_since and org.plan_status == "past_due" else None,
           "paused": is_paused(org), "plans": plan_catalog(), "stripe_ready": bool(_stripe_key())}
    return out


@plans_bp.route("/billing", methods=["GET"])
@jwt_required()
def my_plan():
    _, org = _owner_org()
    return jsonify(plan_info(org))


def _stripe_key():
    pc.apply_stripe()
    return stripe.api_key


def _product(plan):
    """This plan's Stripe product on the platform account (made once, found again by its metadata)."""
    for p in stripe.Product.list(active=True, limit=100).auto_paging_iter():
        if (p.get("metadata") or {}).get("estatecore_plan") == plan:
            return p["id"]
    return stripe.Product.create(name=f"EstateCore {PLANS[plan]['name']} plan", metadata={"estatecore_plan": plan})["id"]


def _price(plan, cycle):
    """The Stripe price for this plan at today's price setting (a new one is made when the price setting changes)."""
    product = _product(plan)
    cents, interval = to_cents(price_for(plan, cycle)), ("year" if cycle == "yearly" else "month")
    for p in stripe.Price.list(product=product, active=True, limit=100).auto_paging_iter():
        if p.get("unit_amount") == cents and (p.get("recurring") or {}).get("interval") == interval and p.get("currency") == "usd":
            return p["id"]
    return stripe.Price.create(product=product, unit_amount=cents, currency="usd", recurring={"interval": interval},
                               metadata={"estatecore_plan": plan, "cycle": cycle})["id"]


def _customer(org, user):
    if not org.billing_customer_id:
        org.billing_customer_id = stripe.Customer.create(email=user.email, name=org.name, metadata={"org_id": str(org.id)})["id"]
        db.session.commit()
    return org.billing_customer_id


def _stripe_failed(e):
    current_app.logger.warning("Stripe (plans) error: %s", type(e).__name__)
    if isinstance(e, stripe.AuthenticationError):
        return jsonify({"error": "Card payments for plans aren't set up yet. Please contact us."}), 503
    return jsonify({"error": "Stripe couldn't be reached. Try again in a minute."}), 502


@plans_bp.route("/billing/checkout", methods=["POST"])
@jwt_required()
def start_checkout():
    """Add a card and start the plan on Stripe's page. During the trial nothing is charged until it ends."""
    user, org = _owner_org()
    if is_exempt(org):
        return jsonify({"error": "Your account is free: there's nothing to pay."}), 409
    if org.billing_subscription_id and org.plan_status in ("trialing", "active"):
        return jsonify({"error": "A card is already on file. Use 'Update card' to change it."}), 409
    if not _stripe_key():
        return jsonify({"error": "Card payments for plans aren't set up yet. Please contact us."}), 503
    cycle = org.billing_cycle or "monthly"
    base = pc.base_url()
    meta = {"kind": "plan", "org_id": str(org.id), "plan": org.plan, "cycle": cycle}
    try:
        items = [{"price": _price(org.plan, cycle), "quantity": 1}]
        sub_data = {"metadata": meta}
        trial_end = None
        if org.trial_ends and org.plan_status == "trialing":
            trial_end = datetime.combine(org.trial_ends, time(15, 0), tzinfo=timezone.utc)
            if trial_end - datetime.now(timezone.utc) < timedelta(hours=49):    # Stripe needs 48h+; charge now instead
                trial_end = None
        fee = 0.0 if org.setup_fee_charged else setup_fee(cycle)
        if trial_end:
            sub_data["trial_end"] = int(trial_end.timestamp())     # the setup fee joins the first bill after the trial
        elif fee > 0:
            items.append({"price_data": {"currency": "usd", "unit_amount": to_cents(fee),
                                         "product_data": {"name": "EstateCore one-time setup fee"}}, "quantity": 1})
            meta = {**meta, "setup_fee": "1"}
        session = stripe.checkout.Session.create(
            mode="subscription", customer=_customer(org, user), line_items=items, subscription_data=sub_data,
            payment_method_collection="always", metadata=meta, client_reference_id=str(org.id),
            success_url=f"{base}/plan?done=1", cancel_url=f"{base}/plan")
    except stripe.StripeError as e:
        return _stripe_failed(e)
    audit(user, "plan.checkout_started", "organization", org.id, org_id=org.id)
    db.session.commit()
    return jsonify({"url": session["url"]})


@plans_bp.route("/billing/portal", methods=["POST"])
@jwt_required()
def billing_portal():
    """Stripe's page to update the card, see and download invoices."""
    user, org = _owner_org()
    if not org.billing_customer_id:
        return jsonify({"error": "There's no card on file yet. Use 'Add a card' first."}), 409
    if not _stripe_key():
        return jsonify({"error": "Card payments for plans aren't set up yet. Please contact us."}), 503
    try:
        s = stripe.billing_portal.Session.create(customer=org.billing_customer_id, return_url=f"{pc.base_url()}/plan")
    except stripe.InvalidRequestError:
        current_app.logger.error("Stripe customer portal isn't switched on (Stripe → Settings → Billing → Customer portal)")
        return jsonify({"error": "Card changes online aren't available yet. Please contact us to update your card."}), 503
    except stripe.StripeError as e:
        return _stripe_failed(e)
    return jsonify({"url": s["url"]})


@plans_bp.route("/billing/pay-now", methods=["POST"])
@jwt_required()
def pay_now():
    """Pay what's overdue: the open Stripe invoice's own payment page, or start the plan if there's no card yet."""
    user, org = _owner_org()
    if org.plan_status not in ("past_due", "suspended", "canceled"):
        return jsonify({"error": "Nothing is overdue."}), 409
    if not _stripe_key():
        return jsonify({"error": "Card payments for plans aren't set up yet. Please contact us."}), 503
    if org.billing_subscription_id:
        try:
            sub = stripe.Subscription.retrieve(org.billing_subscription_id, expand=["latest_invoice"])
            inv = sub.get("latest_invoice") or {}
            if sub.get("status") not in ("canceled", "incomplete_expired") and inv.get("status") == "open" and inv.get("hosted_invoice_url"):
                return jsonify({"url": inv["hosted_invoice_url"]})
        except stripe.StripeError as e:
            return _stripe_failed(e)
        org.billing_subscription_id = None             # ended: start a fresh plan below
        db.session.commit()
    return start_checkout()


@plans_bp.route("/billing/plan", methods=["POST"])
@jwt_required()
def change_plan():
    """Switch plan or monthly/yearly. With a card on file Stripe adjusts the next bill for the difference."""
    user, org = _owner_org()
    if is_exempt(org):
        return jsonify({"error": "Your account is free: there's no plan to change."}), 409
    d = request.get_json(silent=True) or {}
    plan, cycle = d.get("plan") or org.plan, d.get("cycle") or org.billing_cycle or "monthly"
    if plan not in PLANS or cycle not in CYCLES:
        return jsonify({"error": "Pick a plan"}), 400
    if org.billing_subscription_id:
        if not _stripe_key():
            return jsonify({"error": "Card payments for plans aren't set up yet. Please contact us."}), 503
        try:
            sub = stripe.Subscription.retrieve(org.billing_subscription_id)
            item = sub["items"]["data"][0]["id"]
            stripe.Subscription.modify(org.billing_subscription_id, items=[{"id": item, "price": _price(plan, cycle)}],
                                       proration_behavior="create_prorations",
                                       metadata={"kind": "plan", "org_id": str(org.id), "plan": plan, "cycle": cycle})
        except stripe.StripeError as e:
            return _stripe_failed(e)
    old = (org.plan, org.billing_cycle)
    org.plan, org.billing_cycle = plan, cycle
    audit(user, "plan.changed", "organization", org.id, org_id=org.id, old=list(old), new=[plan, cycle])
    db.session.commit()
    return jsonify(plan_info(org))


# ── Stripe events for plans (platform account webhook) ────────────────────────

_STATUS = {"trialing": "trialing", "active": "active", "past_due": "past_due", "unpaid": "past_due",
           "canceled": "canceled", "incomplete_expired": "canceled", "incomplete": "past_due", "paused": "past_due"}


def _org_for(obj):
    meta = obj.get("metadata") or {}
    if meta.get("org_id") and str(meta["org_id"]).isdigit():
        org = db.session.get(Organization, int(meta["org_id"]))
        if org:
            return org
    sub = obj.get("subscription") if obj.get("object") != "subscription" else obj.get("id")
    if isinstance(sub, dict):
        sub = sub.get("id")
    if sub:
        org = Organization.query.filter_by(billing_subscription_id=sub).first()
        if org:
            return org
    cust = obj.get("customer")
    return Organization.query.filter_by(billing_customer_id=cust).first() if cust else None


def _owners(org):
    return User.query.filter(User.org_id == org.id, User.role == "super_admin", User.is_active.isnot(False)).all()


def _tell_owner(org, title, body):
    people = _owners(org)
    if people:
        from messaging import deliver
        deliver(people, title, body, kind="billing", whatsapp=False)


def _unpause(org):
    org.plan_status, org.past_due_since, org.suspended_at, org.plan_notice = "active", None, None, None


def _start_grace(org, since=None):
    if not org.past_due_since:
        org.past_due_since = since or date.today()
    if org.plan_status != "suspended":
        org.plan_status = "past_due"


def handle_event(event):
    """Returns True when the event was about a plan (handled here)."""
    etype, obj = event["type"], event["data"]["object"]
    if etype == "checkout.session.completed":
        if (obj.get("metadata") or {}).get("kind") != "plan":
            return False
        org = _org_for(obj)
        if not org:
            return True
        org.billing_customer_id = obj.get("customer") or org.billing_customer_id
        org.billing_subscription_id = obj.get("subscription") or org.billing_subscription_id
        if (obj.get("metadata") or {}).get("setup_fee") == "1" and obj.get("payment_status") == "paid":
            org.setup_fee_charged = True
        if org.plan_status in ("past_due", "suspended", "canceled") and obj.get("payment_status") == "paid":
            _unpause(org)
        audit(None, "plan.card_added", "organization", org.id, org_id=org.id)
        db.session.commit()
        return True
    if etype.startswith("customer.subscription."):
        if (obj.get("metadata") or {}).get("kind") != "plan" and not Organization.query.filter_by(billing_subscription_id=obj.get("id")).first():
            return False
        org = _org_for(obj)
        if not org or (org.billing_subscription_id and org.billing_subscription_id != obj.get("id")):
            return True                                         # an old subscription: the current one decides
        org.billing_subscription_id = obj.get("id")
        st = _STATUS.get(obj.get("status"), org.plan_status)
        if etype == "customer.subscription.deleted":
            st = "canceled"
        if st in ("past_due", "canceled"):
            _start_grace(org)
            if st == "canceled":
                org.plan_status = "canceled" if org.plan_status != "suspended" else "suspended"
        elif st == "active" and org.plan_status in ("past_due", "suspended", "canceled", "trialing"):
            if org.plan_status != "trialing" or obj.get("status") == "active":
                _unpause(org)
        elif st == "trialing" and org.plan_status not in ("suspended",):
            org.plan_status = "trialing"
        db.session.commit()
        return True
    if etype.startswith("invoice."):
        org = _org_for(obj)
        if not org or not obj.get("subscription") or obj.get("subscription") != org.billing_subscription_id:
            return False
        if etype == "invoice.created":
            # the first real bill after the trial carries the one-time setup fee
            if obj.get("status") == "draft" and obj.get("billing_reason") == "subscription_cycle" and not org.setup_fee_charged:
                fee = setup_fee(org.billing_cycle or "monthly")
                if fee > 0:
                    _stripe_key()
                    stripe.InvoiceItem.create(customer=obj["customer"], invoice=obj["id"], amount=to_cents(fee), currency="usd",
                                              description="EstateCore one-time setup fee")
                org.setup_fee_charged = True
                db.session.commit()
        elif etype == "invoice.paid":
            if (obj.get("amount_paid") or 0) > 0 or org.plan_status != "trialing":
                _unpause(org)
                db.session.commit()
        elif etype == "invoice.payment_failed":
            first = not org.past_due_since
            _start_grace(org)
            db.session.commit()
            if first:
                grace = pc.get_int("PLAN_GRACE_DAYS")
                _tell_owner(org, "EstateCore payment failed",
                            f"We couldn't charge your card for the EstateCore plan. Please pay within {grace} days, or your "
                            f"team's logins will be paused (tenants and gates keep working). Pay here: "
                            f"{obj.get('hosted_invoice_url') or pc.base_url() + '/plan'}")
        return True
    return False


# ── daily: trial reminders, trials that ended without a card, pausing after the grace period ──

def daily_check(today=None):
    today = today or date.today()
    grace = pc.get_int("PLAN_GRACE_DAYS")
    done = {"trial_reminders": 0, "trials_ended": 0, "paused": 0}
    for org in Organization.query.filter(Organization.plan_status.isnot(None)).all():
        if org.plan_status == "trialing" and not org.billing_subscription_id and org.trial_ends:
            left = (org.trial_ends - today).days
            if left < 0:
                _start_grace(org, since=org.trial_ends)
                if org.plan_notice != "trial_over":
                    org.plan_notice = "trial_over"
                    db.session.commit()
                    _tell_owner(org, "Your EstateCore trial has ended",
                                f"Add a card on the Plan screen to keep using EstateCore. Your team's logins will be paused on "
                                f"{org.past_due_since + timedelta(days=grace):%B %d} if no plan is set up by then. {pc.base_url()}/plan")
                done["trials_ended"] += 1
            elif left <= 3 and org.plan_notice != "trial_3":
                org.plan_notice = "trial_3"
                db.session.commit()
                _tell_owner(org, f"Your EstateCore trial ends in {left} day{'s' if left != 1 else ''}",
                            f"Add a card on the Plan screen before {org.trial_ends:%B %d} to keep going. Nothing is charged until the "
                            f"trial ends. {pc.base_url()}/plan")
                done["trial_reminders"] += 1
        if org.plan_status in ("past_due", "canceled") and org.past_due_since:
            pause_on = org.past_due_since + timedelta(days=grace)
            if today >= pause_on:
                org.plan_status, org.suspended_at, org.plan_notice = "suspended", datetime.utcnow(), "paused"
                audit(None, "plan.paused", "organization", org.id, org_id=org.id)
                db.session.commit()
                _tell_owner(org, "Your EstateCore account is paused",
                            "Your team's logins are paused until the plan is paid. Tenants can still pay rent and gates keep "
                            f"working. Pay on the Plan screen: {pc.base_url()}/plan")
                done["paused"] += 1
            elif (pause_on - today).days == 7 and org.plan_notice != "pause_7":
                org.plan_notice = "pause_7"
                db.session.commit()
                _tell_owner(org, "EstateCore: payment needed within 7 days",
                            f"Your team's logins will be paused on {pause_on:%B %d} unless the plan is paid. {pc.base_url()}/plan")
    db.session.commit()
    return done


def run_daily(app):
    with app.app_context():
        try:
            app.logger.info("Plan check: %s", daily_check())
        except Exception:
            db.session.rollback()
            app.logger.exception("Plan check failed")


# ── the operator ──────────────────────────────────────────────────────────────

@plans_bp.route("/clients/<int:cid>/plan", methods=["PUT"])
@jwt_required()
def set_client_plan(cid):
    """Platform admin: make a client free (exempt), put it on a plan with a trial, extend a trial, or un-pause it."""
    ident = get_jwt_identity()
    me = db.session.get(User, int(ident)) if str(ident).isdigit() else None
    if not me or me.role != "platform_admin":
        abort(403)
    org = db.session.get(Organization, cid) or abort(404)
    d = request.get_json(silent=True) or {}
    if d.get("exempt") is True:
        org.plan_status, org.past_due_since, org.suspended_at = None, None, None
    else:
        plan, cycle = d.get("plan") or org.plan or "essentials", d.get("cycle") or org.billing_cycle or "monthly"
        if plan not in PLANS or cycle not in CYCLES:
            return jsonify({"error": "Pick a plan"}), 400
        org.plan, org.billing_cycle = plan, cycle
        if d.get("trial_ends"):
            try:
                te = date.fromisoformat(str(d["trial_ends"]))
            except ValueError:
                return jsonify({"error": "Trial end must be a date (YYYY-MM-DD)"}), 400
            org.trial_ends = te
            if not org.billing_subscription_id or org.plan_status in (None, "trialing", "past_due", "suspended"):
                org.plan_status = "trialing" if te >= date.today() else org.plan_status
                if te >= date.today():
                    org.past_due_since, org.suspended_at, org.plan_notice = None, None, None
        elif org.plan_status is None:
            org.plan_status = "trialing"
            org.trial_ends = date.today() + timedelta(days=pc.get_int("PLAN_TRIAL_DAYS"))
        if d.get("waive_setup_fee") is True:
            org.setup_fee_charged = True
        if d.get("unpause") is True and org.plan_status == "suspended":
            org.plan_status, org.suspended_at = "past_due", None
            org.past_due_since = date.today()             # a fresh grace period
    audit(me, "plan.set_by_operator", "organization", org.id, org_id=org.id,
          **{k: d[k] for k in ("exempt", "plan", "cycle", "trial_ends", "waive_setup_fee", "unpause") if k in d})
    db.session.commit()
    return jsonify(plan_info(org))
