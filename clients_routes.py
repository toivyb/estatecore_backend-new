"""Clients (customer organisations) for the platform operator.

A client is an Organization. Only the platform admin can list or add clients; each client has an account owner
(role 'super_admin') who then sees only that client's own data. The operator can add and edit a client's
properties and tenants by passing client_id to the normal /properties and /tenants endpoints.
"""
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required

from audit import audit
from decorators import get_current_user, require_roles
from extensions import db
from models import Lease, Organization, Property, Unit, User

clients_bp = Blueprint("clients", __name__)


def _owner_dict(u):
    return {"id": u.id, "name": u.name, "email": u.email, "is_active": u.is_active is not False}


def fee_ledger(org_id, since=None):
    """What the platform kept from this client's online rent payments: fees taken, returned (refunds, lost disputes), net."""
    from models import PaymentRecord, RentInvoice
    q = db.session.query(db.func.coalesce(db.func.sum(PaymentRecord.platform_fee), 0),
                         db.func.coalesce(db.func.sum(PaymentRecord.fee_refunded), 0), db.func.count(PaymentRecord.id)) \
        .join(RentInvoice, RentInvoice.id == PaymentRecord.invoice_id) \
        .filter(RentInvoice.org_id == org_id, PaymentRecord.platform_fee.isnot(None), PaymentRecord.platform_fee > 0,
                PaymentRecord.status.in_(["confirmed", "disputed", "disputed_lost"]))
    if since:
        q = q.filter(PaymentRecord.payment_date >= since)
    taken, back, n = q.one()
    from money import money_round
    return {"payments": n, "taken": money_round(taken or 0), "returned": money_round(back or 0),
            "net": money_round((taken or 0) - (back or 0))}


def _payments(org):
    from payments.stripe_routes import fee_terms
    from datetime import datetime
    pct, src, free_until = fee_terms(org)
    state = ("ready" if org.stripe_charges_enabled else "incomplete") if org.stripe_account_id else "not_connected"
    return {"stripe": state, "stripe_account_id": org.stripe_account_id,
            "fee_percent": pct, "fee_source": src,                       # 'client' | 'default' | 'free'
            "fee_override": org.platform_fee_percent,
            "fee_after_free": (org.platform_fee_percent if org.platform_fee_percent is not None
                               else __import__("platform_config").get_float("PLATFORM_FEE_PERCENT")),
            "fee_free_until": free_until.isoformat() if free_until else None,
            "fees_this_month": fee_ledger(org.id, datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)),
            "fees_all_time": fee_ledger(org.id)}


def _summary(org):
    owners = User.query.filter_by(org_id=org.id, role="super_admin").order_by(User.id).all()
    return {"id": org.id, "name": org.name, "operating_mode": org.operating_mode or "primary",
            "payments": _payments(org),
            "plan": __import__("plans").plan_info(org),
            "created_at": org.created_at.isoformat() if org.created_at else None,
            "properties": Property.query.filter_by(org_id=org.id).count(),
            "tenants": User.query.filter_by(org_id=org.id, role="tenant").count(),
            "owners": [_owner_dict(o) for o in owners]}


@clients_bp.route("/clients", methods=["GET"])
@jwt_required()
@require_roles("platform_admin")
def list_clients():
    return jsonify([_summary(o) for o in Organization.query.order_by(Organization.name).all()])


@clients_bp.route("/clients", methods=["POST"])
@jwt_required()
@require_roles("platform_admin")
def create_client():
    me = get_current_user()
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Client name is required"}), 400
    owner_email = (data.get("owner_email") or "").strip().lower()
    owner_name = (data.get("owner_name") or "").strip() or name
    owner_password = data.get("owner_password") or ""
    if owner_email:
        if "@" not in owner_email:
            return jsonify({"error": "Owner email is not valid"}), 400
        if len(owner_password) < 12:
            return jsonify({"error": "Owner password must be at least 12 characters"}), 400
        if User.query.filter(db.func.lower(User.email) == owner_email).first():
            return jsonify({"error": "That email already has a login", "code": "EMAIL_TAKEN"}), 409
    import plans
    plan = (data.get("plan") or "essentials").lower()
    if plan != "free" and plan not in plans.PLANS:
        return jsonify({"error": "plan must be free, essentials, access or complete"}), 400
    mode = (data.get("operating_mode") or "primary").lower()
    if mode not in ("primary", "shadow"):
        return jsonify({"error": "operating_mode must be primary or shadow"}), 400
    org = Organization(name=name[:120], operating_mode=mode)
    if plan != "free":
        # On a plan with the usual free trial, like a self sign-up: a client is free only when chosen on purpose.
        from datetime import date, timedelta
        import platform_config as pc
        org.plan, org.billing_cycle, org.plan_status = plan, (data.get("cycle") or "monthly"), "trialing"
        org.trial_ends = date.today() + timedelta(days=pc.get_int("PLAN_TRIAL_DAYS"))
        org.setup_fee_charged = bool(data.get("waive_setup_fee"))
    db.session.add(org)
    db.session.flush()
    if owner_email:
        owner = User(name=owner_name[:120], email=owner_email, role="super_admin", org_id=org.id, is_active=True)
        owner.set_password(owner_password)
        db.session.add(owner)
    audit(me, "client.create", "organization", org.id, org_id=org.id, name=name, plan=plan, mode=mode)
    db.session.commit()
    return jsonify(_summary(org)), 201


def _delete_blocker(org):
    me = get_current_user()
    if User.query.filter(User.org_id == org.id, User.role == "platform_admin").first() or (me and me.org_id == org.id):
        return "This is your own organization (it holds your login and your own settings), so it can't be deleted"
    if org.billing_subscription_id:
        return "They still have a paid EstateCore plan. Put them on Free (Change plan) first so it is cancelled, then delete"
    return None


@clients_bp.route("/clients/<int:cid>/delete-preview", methods=["GET"])
@jwt_required()
@require_roles("platform_admin")
def delete_preview(cid):
    from client_delete import counts
    org = Organization.query.get_or_404(cid)
    c = counts(cid)
    return jsonify({"name": org.name, "blocked": _delete_blocker(org), "rows": c,
                    "properties": c.get("property", 0), "tenants": User.query.filter_by(org_id=cid, role="tenant").count(),
                    "payments": c.get("payment_record", 0)})


@clients_bp.route("/clients/<int:cid>", methods=["DELETE"])
@jwt_required()
@require_roles("platform_admin")
def delete_client(cid):
    """Permanent. Needs the operator's own password and the client's name typed exactly; a verified backup is taken first."""
    me = get_current_user()
    org = Organization.query.get_or_404(cid)
    data = request.get_json(silent=True) or {}
    if not me.check_password(data.get("password") or ""):
        return jsonify({"error": "Enter your own login password to delete a client", "code": "PASSWORD_REQUIRED"}), 403
    if (data.get("confirm_name") or "").strip() != org.name:
        return jsonify({"error": "Type the client's name exactly to confirm", "code": "NAME_MISMATCH"}), 400
    blocked = _delete_blocker(org)
    if blocked:
        return jsonify({"error": blocked, "code": "DELETE_BLOCKED"}), 409
    import backup
    from client_delete import delete_client as wipe
    try:
        b = backup.make_backup()
        if not b.get("ok"):
            raise RuntimeError("the backup did not verify")
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Not deleted: the safety backup taken first failed ({str(e)[:120]}).", "code": "BACKUP_FAILED"}), 500
    name = org.name
    try:
        removed = wipe(cid)
        audit(me, "client.delete", "organization", cid, org_id=None, name=name, removed=removed)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Deleting a client failed")
        return jsonify({"error": f"Nothing was deleted: {type(e).__name__}", "code": "DELETE_FAILED"}), 500
    return jsonify({"deleted": name, "removed": removed, "backup": True})


@clients_bp.route("/clients/<int:cid>", methods=["GET"])
@jwt_required()
@require_roles("platform_admin")
def get_client(cid):
    org = Organization.query.get_or_404(cid)
    props = Property.query.filter_by(org_id=cid).order_by(Property.name).all()
    tenants = User.query.filter_by(org_id=cid, role="tenant").order_by(User.name).all()
    leases = {}
    for l in Lease.query.filter(Lease.org_id == cid, Lease.status.in_(["active", "pending_signature"])).order_by(Lease.id).all():
        leases[l.tenant_id] = l
    pname = {p.id: p.name for p in props}
    from rent_status import tenant_rent_summary
    out_tenants = []
    for t in tenants:
        l = leases.get(t.id)
        r = tenant_rent_summary(t.id)
        out_tenants.append({"id": t.id, "name": t.name, "email": t.email, "phone": t.phone,
                            "property_id": l.property_id if l else None,
                            "property_name": pname.get(l.property_id) if l else None,
                            "unit_number": l.unit_number if l else None,
                            "monthly_rent": l.monthly_rent if l else None,
                            "lease_status": l.status if l else None,
                            "rent_status": r["rent_status"], "balance": r["balance"]})
    out_props = []
    for p in props:
        inside = [t for t in out_tenants if t["property_id"] == p.id]
        inside.sort(key=lambda t: (0, int(t["unit_number"])) if (t["unit_number"] or "").isdigit() else (1, t["unit_number"] or ""))
        out_props.append({"id": p.id, "name": p.name, "address": p.address, "units": p.units,
                          "occupied": sum(1 for t in inside if t["lease_status"] == "active"),
                          "reserved": sum(1 for t in inside if t["lease_status"] == "pending_signature"),
                          "tenants": inside})
    unplaced = [t for t in out_tenants if t["property_id"] is None]
    return jsonify({**_summary(org), "property_list": out_props, "tenant_list": out_tenants,
                    "unassigned_tenants": unplaced})


@clients_bp.route("/clients/<int:cid>", methods=["PUT", "PATCH"])
@jwt_required()
@require_roles("platform_admin")
def update_client(cid):
    me = get_current_user()
    org = Organization.query.get_or_404(cid)
    data = request.get_json() or {}
    if "name" in data:
        name = (data["name"] or "").strip()
        if not name:
            return jsonify({"error": "Client name can't be empty"}), 400
        org.name = name[:120]
    if data.get("owner_password"):
        if len(data["owner_password"]) < 12:
            return jsonify({"error": "Owner password must be at least 12 characters"}), 400
        owner = User.query.filter_by(org_id=cid, role="super_admin").order_by(User.id).first()
        if not owner:
            return jsonify({"error": "This client has no owner login yet"}), 404
        owner.set_password(data["owner_password"])
        owner.token_version = (owner.token_version or 0) + 1          # signs the owner out everywhere
        audit(me, "client.owner_password_reset", "user", owner.id, org_id=cid)
    if "platform_fee_percent" in data:                 # null/"" = use the platform default
        raw = data["platform_fee_percent"]
        if raw in (None, ""):
            org.platform_fee_percent = None
        else:
            try:
                pct = round(float(raw), 2)
            except (TypeError, ValueError):
                return jsonify({"error": "The fee must be a number"}), 400
            if not 0 <= pct <= 20:
                return jsonify({"error": "The fee must be between 0 and 20%"}), 400
            org.platform_fee_percent = pct
        audit(me, "client.fee_changed", "organization", cid, org_id=cid, fee=org.platform_fee_percent)
    if "fee_free_until" in data:                       # free trial: no cut until this date (inclusive)
        raw = data["fee_free_until"]
        if raw in (None, ""):
            org.fee_free_until = None
        else:
            from datetime import date
            try:
                org.fee_free_until = date.fromisoformat(str(raw)[:10])
            except ValueError:
                return jsonify({"error": "Free-until date must be YYYY-MM-DD"}), 400
        audit(me, "client.fee_free_until", "organization", cid, org_id=cid, until=str(org.fee_free_until))
    audit(me, "client.update", "organization", cid, org_id=cid)
    db.session.commit()
    return jsonify(_summary(org))


# ── The client's own Stripe account (they get paid directly; the platform's cut comes off each payment) ─────
def _stripe_ready():
    import stripe
    import platform_config
    platform_config.apply_stripe()
    return bool(stripe.api_key)


@clients_bp.route("/clients/<int:cid>/stripe/link", methods=["POST"])
@jwt_required()
@require_roles("platform_admin")
def client_stripe_link(cid):
    """A fresh Stripe setup link for this client (for when you sit with them). Expires within minutes."""
    import stripe
    from payments.stripe_routes import onboarding_link
    me = get_current_user()
    org = Organization.query.get_or_404(cid)
    if not _stripe_ready():
        return jsonify({"error": "Save your Stripe secret key in Server settings first"}), 503
    try:
        url = onboarding_link(org, back_path=f"/connect/return?client={cid}")
    except stripe.StripeError as e:
        db.session.rollback()
        return jsonify({"error": f"Stripe refused: {getattr(e, 'user_message', None) or type(e).__name__}"}), 502
    audit(me, "client.stripe_link", "organization", cid, org_id=cid)
    db.session.commit()
    return jsonify({"url": url, "payments": _payments(org)})


@clients_bp.route("/clients/<int:cid>/stripe/refresh", methods=["POST"])
@jwt_required()
@require_roles("platform_admin")
def client_stripe_refresh(cid):
    import stripe
    from payments.stripe_routes import _apply_account
    org = Organization.query.get_or_404(cid)
    if org.stripe_account_id and _stripe_ready():
        try:
            _apply_account(org, stripe.Account.retrieve(org.stripe_account_id))
            db.session.commit()
        except stripe.StripeError:
            return jsonify({"error": "Couldn't get the account from Stripe right now"}), 502
    return jsonify({"payments": _payments(org)})


@clients_bp.route("/clients/<int:cid>/stripe/invite", methods=["POST"])
@jwt_required()
@require_roles("platform_admin")
def client_stripe_invite(cid):
    """Email the client's owner how to connect their Stripe account (a login link, not a setup link:
    Stripe's own links expire within minutes, so the owner makes a fresh one in the app)."""
    import platform_config
    from mailer import send_mail_detail
    from payments.stripe_routes import fee_terms
    me = get_current_user()
    org = Organization.query.get_or_404(cid)
    owners = User.query.filter_by(org_id=cid, role="super_admin", is_active=True).all()
    if not owners:
        return jsonify({"error": "This client has no owner login yet. Add one with Edit first."}), 409
    pct, src, free_until = fee_terms(org)
    terms = (f"EstateCore keeps {pct:g}% of each online rent payment; the rest goes to your account." if pct > 0
             else "There is no EstateCore fee on your rent payments" + (f" until {free_until.isoformat()}." if free_until else "."))
    base = platform_config.base_url()
    body = (f"Hello,\n\nTo collect rent online through EstateCore, connect your own Stripe account. Tenants' payments go "
            f"straight into it and Stripe pays them out to your bank.\n\n1. Log in at {base}/\n2. Open Settings → Payments\n"
            f"3. Tap \"Connect Stripe account\" and follow Stripe's steps (about 10 minutes; have your bank details and tax ID ready).\n\n"
            f"{terms} Stripe's own processing fees are charged by Stripe to your account.\n\nThank you,\nEstateCore")
    sent, problems = [], []
    for o in owners:
        ok, msg = send_mail_detail(o.email, "Connect your Stripe account to EstateCore", body, org_id=cid)
        (sent if ok else problems).append(o.email if ok else msg)
    audit(me, "client.stripe_invite", "organization", cid, org_id=cid, sent=len(sent))
    db.session.commit()
    if not sent:
        return jsonify({"error": problems[0] if problems else "Email couldn't be sent"}), 422
    return jsonify({"msg": f"Sent to {', '.join(sent)}"})
