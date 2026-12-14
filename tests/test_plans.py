"""Client plans like SpaceCore: self sign-up, free trial, card on file, setup fee after the trial, grace, pause."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest


SENT = []


@pytest.fixture()
def open_signup(monkeypatch):
    import mailer
    monkeypatch.setenv("SIGNUP_OPEN", "yes")
    SENT.clear()
    monkeypatch.setattr(mailer, "mail_configured", lambda org_id=None: True)
    monkeypatch.setattr(mailer, "send_mail_detail", lambda to, subj, body, org_id=None: (SENT.append((to, subj, body)), (True, "Sent"))[1])
    monkeypatch.setattr(mailer, "send_mail", lambda to, subj, body, org_id=None: SENT.append((to, subj, body)) or True)


def _link_token(to):
    import re
    body = [b for t, subj, b in SENT if t == to and "Confirm" in subj][-1]
    return re.search(r"token=([^\s]+)", body).group(1)


def _signup(client, verify=True, **kw):
    body = {"company": "Hudson Rentals", "name": "Mia Hudson", "email": "mia@hudson.test", "password": "a-long-password-1",
            "plan": "access", "cycle": "monthly"}
    body.update(kw)
    r = client.post("/signup", json=body)
    if verify and r.status_code == 201:
        assert client.post("/signup/verify", json={"token": _link_token(body["email"])}).status_code == 200
    return r


def test_signup_is_closed_by_default(client, world):
    assert client.get("/signup/plans").get_json()["open"] is False
    assert _signup(client).status_code == 403
    assert client.get("/auth/config").get_json()["signup_open"] is False


def test_signup_creates_client_on_trial_and_logs_in(client, world, open_signup):
    plans = client.get("/signup/plans").get_json()
    assert [p["price_month"] for p in plans["plans"]] == [99, 149, 199] and plans["trial_days"] == 30
    assert plans["plans"][0]["price_year"] == 99 * 12 and plans["setup_fee"] == 995 and plans["setup_fee_yearly"] == 495
    r = _signup(client)
    assert r.status_code == 201, r.get_data(as_text=True)
    h = {"Authorization": f"Bearer {r.get_json()['access_token']}"}
    assert r.get_json()["user"]["role"] == "super_admin"
    info = client.get("/billing", headers=h).get_json()
    assert info["status"] == "trialing" and info["plan"] == "access" and info["trial_days_left"] == 30
    assert info["price"] == 149 and info["setup_fee"] == 995 and info["card_on_file"] is False
    # same email again, weak password, bot field, throwaway address, same company again
    assert _signup(client).status_code == 409
    assert _signup(client, email="x@y.test", password="short").status_code == 400
    assert _signup(client, email="z@y.test", website="spam").status_code == 400
    assert _signup(client, email="a@mailinator.com", company="Other Co").status_code == 400
    assert _signup(client, email="b@hudson2.test", company="Hudson Rentals LLC").status_code == 409
    # their own new client is empty: they can't see anyone else's buildings
    assert client.get("/properties", headers=h).get_json() in ([], {"properties": []}) or len(client.get("/properties", headers=h).get_json()) == 0


def test_existing_clients_are_exempt(client, auth):
    info = client.get("/billing", headers=auth.ownerA).get_json()
    assert info["exempt"] is True
    assert client.get("/gates", headers=auth.adminA).status_code != 403


def _org(app, email="mia@hudson.test"):
    from extensions import db
    from models import Organization, User
    u = User.query.filter_by(email=email).first()
    return db.session.get(Organization, u.org_id)


def test_plan_features(client, world, open_signup, app):
    from extensions import db
    r = _signup(client, plan="essentials")
    h = {"Authorization": f"Bearer {r.get_json()['access_token']}"}
    g = client.get("/gates", headers=h)
    assert g.status_code == 403 and g.get_json()["code"] == "PLAN_UPGRADE"
    assert client.get("/ai/dashboard", headers=h).status_code == 403
    ls = client.post("/api/ai/lease-score", json={"tenant_id": 1}, headers=h)             # the other AI route is gated too
    assert ls.status_code == 403 and ls.get_json()["code"] == "PLAN_UPGRADE"
    assert client.get("/properties", headers=h).status_code == 200
    r = client.post("/billing/plan", json={"plan": "access"}, headers=h)       # no card yet: just switches
    assert r.status_code == 200 and r.get_json()["plan"] == "access"
    assert client.get("/gates", headers=h).status_code == 200
    assert client.get("/ai/dashboard", headers=h).status_code == 403


def test_unconfirmed_email_blocks_the_app_until_confirmed(client, world, open_signup):
    r = _signup(client, verify=False, email="new@hudson.test", company="Brand New Co")
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.get_json()['access_token']}"}
    g = client.get("/properties", headers=h)
    assert g.status_code == 403 and g.get_json()["code"] == "EMAIL_UNVERIFIED"
    assert client.get("/billing", headers=h).get_json()["email_verified"] is False
    assert client.post("/signup/resend-verification", headers=h).status_code == 200
    assert client.post("/signup/verify", json={"token": "nope"}).status_code == 400
    assert client.post("/signup/verify", json={"token": _link_token("new@hudson.test")}).status_code == 200
    assert client.get("/properties", headers=h).status_code == 200


def test_signup_needs_working_email(client, world, monkeypatch):
    import mailer
    monkeypatch.setenv("SIGNUP_OPEN", "yes")
    monkeypatch.setattr(mailer, "mail_configured", lambda org_id=None: False)
    assert _signup(client, verify=False).status_code == 503
    from models import User
    assert User.query.filter_by(email="mia@hudson.test").count() == 0


def test_trial_without_card_pauses_when_it_ends(client, world, open_signup, app):
    from extensions import db
    from models import Notification
    import plans
    r = _signup(client)
    h = {"Authorization": f"Bearer {r.get_json()['access_token']}"}
    org = _org(app)
    end = org.trial_ends
    assert plans.daily_check(end - timedelta(days=2))["trial_reminders"] == 1
    assert plans.daily_check(end - timedelta(days=2))["trial_reminders"] == 0           # once
    assert plans.daily_check(end - timedelta(days=1))["trial_reminders"] == 1           # the day before
    assert client.get("/properties", headers=h).status_code == 200
    plans.daily_check(end + timedelta(days=1))
    db.session.refresh(org)
    assert org.plan_status == "suspended"                                                 # no free grace month on top
    r = client.get("/properties", headers=h)
    assert r.status_code == 402 and r.get_json()["code"] == "ACCOUNT_PAUSED"
    assert client.get("/billing", headers=h).status_code == 200                          # can still pay
    titles = [n.title for n in Notification.query.all()]
    assert any("trial has ended" in t for t in titles)


def test_missed_payment_gets_a_grace_period_then_pauses(client, world, open_signup, app):
    from extensions import db
    import plans
    r = _signup(client)
    h = {"Authorization": f"Bearer {r.get_json()['access_token']}"}
    org = _org(app)
    org.plan_status, org.billing_subscription_id, org.past_due_since = "past_due", "sub_x", date.today()
    db.session.commit()
    plans.daily_check(date.today() + timedelta(days=10))
    db.session.refresh(org)
    assert org.plan_status == "past_due" and client.get("/properties", headers=h).status_code == 200
    plans.daily_check(date.today() + timedelta(days=30))
    db.session.refresh(org)
    assert org.plan_status == "suspended"


def test_tenants_and_gates_keep_working_when_paused(client, world, open_signup, app, auth):
    from extensions import db
    from models import Organization
    org = db.session.get(Organization, world["A"]["org"])
    org.plan, org.plan_status = "essentials", "suspended"
    db.session.commit()
    assert client.get("/properties", headers=auth.adminA).status_code == 402
    assert client.get("/portal/me", headers=auth.tenantA).status_code == 200


class FakeStripe:
    """Records the calls the plan code makes to Stripe."""
    def __init__(self):
        self.calls = []

    def install(self, monkeypatch):
        import stripe
        import plans
        me = self
        monkeypatch.setattr(plans, "_stripe_key", lambda: "sk_test_x")
        monkeypatch.setattr(plans, "_price", lambda plan, cycle: f"price_{plan}_{cycle}")
        monkeypatch.setattr(stripe.Customer, "create", staticmethod(lambda **kw: me.calls.append(("customer", kw)) or {"id": "cus_1"}))
        monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(lambda **kw: me.calls.append(("checkout", kw)) or {"url": "https://checkout.stripe.test/s"}))
        monkeypatch.setattr(stripe.InvoiceItem, "create", staticmethod(lambda **kw: me.calls.append(("item", kw)) or {"id": "ii_1"}))
        me.fingerprint = "fp_card_1"
        monkeypatch.setattr(stripe.Subscription, "retrieve", staticmethod(
            lambda sid, **kw: {"id": sid, "status": "trialing", "default_payment_method": {"card": {"fingerprint": me.fingerprint}}}))
        monkeypatch.setattr(stripe.Subscription, "modify", staticmethod(lambda sid, **kw: me.calls.append(("modify", sid, kw)) or {"id": sid}))


def _event(etype, obj):
    return {"type": etype, "data": {"object": obj}}


def test_card_during_trial_then_setup_fee_on_first_bill(client, world, open_signup, app, monkeypatch):
    from extensions import db
    import plans
    fake = FakeStripe(); fake.install(monkeypatch)
    r = _signup(client, cycle="yearly")
    h = {"Authorization": f"Bearer {r.get_json()['access_token']}"}
    r = client.post("/billing/checkout", headers=h)
    assert r.status_code == 200 and r.get_json()["url"].startswith("https://checkout.stripe.test")
    co = [c for n, c in fake.calls if n == "checkout"][0]
    assert co["mode"] == "subscription" and co["subscription_data"]["trial_end"] > 0
    assert len(co["line_items"]) == 1                                   # no setup fee today: it waits for the trial's end
    org = _org(app)
    assert plans.handle_event(_event("checkout.session.completed", {"object": "checkout.session", "metadata": co["metadata"],
                                                                     "customer": "cus_1", "subscription": "sub_1", "payment_status": "no_payment_required"}))
    assert plans.handle_event(_event("customer.subscription.created", {"object": "subscription", "id": "sub_1", "status": "trialing",
                                                                        "customer": "cus_1", "metadata": co["subscription_data"]["metadata"]}))
    db.session.refresh(org)
    assert org.billing_subscription_id == "sub_1" and org.plan_status == "trialing"
    # the trial's $0 invoice gets no fee; the first real bill gets the yearly setup fee, once
    plans.handle_event(_event("invoice.created", {"object": "invoice", "id": "in_0", "status": "draft", "billing_reason": "subscription_create",
                                                   "subscription": "sub_1", "customer": "cus_1"}))
    plans.handle_event(_event("invoice.created", {"object": "invoice", "id": "in_1", "status": "draft", "billing_reason": "subscription_cycle",
                                                   "subscription": "sub_1", "customer": "cus_1"}))
    plans.handle_event(_event("invoice.created", {"object": "invoice", "id": "in_2", "status": "draft", "billing_reason": "subscription_cycle",
                                                   "subscription": "sub_1", "customer": "cus_1"}))
    items = [c for n, c in fake.calls if n == "item"]
    assert len(items) == 1 and items[0]["amount"] == 49500 and items[0]["invoice"] == "in_1"
    db.session.refresh(org)
    assert not org.setup_fee_charged                     # not until that bill is actually paid
    # a failed payment starts the grace period and tells the owner; paying ends it
    plans.handle_event(_event("invoice.payment_failed", {"object": "invoice", "id": "in_1", "subscription": "sub_1", "customer": "cus_1",
                                                          "hosted_invoice_url": "https://pay.stripe.test/in_1"}))
    db.session.refresh(org)
    assert org.plan_status == "past_due" and org.past_due_since == date.today()
    plans.handle_event(_event("invoice.paid", {"object": "invoice", "id": "in_1", "subscription": "sub_1", "customer": "cus_1", "amount_paid": 228300}))
    db.session.refresh(org)
    assert org.plan_status == "active" and org.past_due_since is None and org.setup_fee_charged


def test_voided_first_bill_moves_the_setup_fee_to_the_next(client, world, open_signup, app, monkeypatch):
    from extensions import db
    import plans
    fake = FakeStripe(); fake.install(monkeypatch)
    _signup(client)
    org = _org(app)
    org.billing_subscription_id, org.billing_customer_id = "sub_2", "cus_2"
    db.session.commit()
    ev = lambda t, i, **k: plans.handle_event(_event(t, {"object": "invoice", "id": i, "subscription": "sub_2", "customer": "cus_2", **k}))
    ev("invoice.created", "in_a", status="draft", billing_reason="subscription_cycle")
    ev("invoice.voided", "in_a")
    ev("invoice.created", "in_b", status="draft", billing_reason="subscription_cycle")
    assert [c["invoice"] for n, c in fake.calls if n == "item"] == ["in_a", "in_b"]
    ev("invoice.paid", "in_b", amount_paid=114400)
    db.session.refresh(org)
    assert org.setup_fee_charged and org.setup_fee_paid_amount == 995


def test_after_trial_checkout_charges_setup_fee_now(client, world, open_signup, app, monkeypatch):
    from extensions import db
    fake = FakeStripe(); fake.install(monkeypatch)
    r = _signup(client)
    h = {"Authorization": f"Bearer {r.get_json()['access_token']}"}
    org = _org(app)
    org.plan_status, org.past_due_since, org.trial_ends = "suspended", date.today() - timedelta(days=31), date.today() - timedelta(days=31)
    db.session.commit()
    r = client.post("/billing/pay-now", headers=h)
    assert r.status_code == 200
    co = [c for n, c in fake.calls if n == "checkout"][0]
    assert "trial_end" not in co["subscription_data"] and len(co["line_items"]) == 2
    assert co["line_items"][1]["price_data"]["unit_amount"] == 99500 and co["metadata"]["setup_fee"] == "1"
    import plans
    plans.handle_event(_event("checkout.session.completed", {"object": "checkout.session", "metadata": co["metadata"], "customer": "cus_1",
                                                             "subscription": "sub_9", "payment_status": "paid"}))
    db.session.refresh(org)
    assert org.plan_status == "active" and org.setup_fee_charged and org.suspended_at is None


def test_operator_can_make_a_client_free_or_extend_a_trial(client, auth, world, open_signup, app):
    _signup(client)
    org = _org(app)
    r = client.put(f"/clients/{org.id}/plan", json={"trial_ends": (date.today() + timedelta(days=60)).isoformat()}, headers=auth.root)
    assert r.status_code == 200 and r.get_json()["trial_days_left"] == 60
    r = client.put(f"/clients/{org.id}/plan", json={"exempt": True}, headers=auth.root)
    assert r.get_json()["exempt"] is True
    assert client.put(f"/clients/{org.id}/plan", json={"exempt": True}, headers=auth.ownerA).status_code == 403
    lst = client.get("/clients", headers=auth.root).get_json()
    rows = lst if isinstance(lst, list) else lst.get("clients", [])
    assert all("plan" in c for c in rows)


def test_signup_switch_and_prices_from_the_app(client, world, auth):
    from tests.test_platform_settings import _put as save
    r = save(client, auth.root, {"SIGNUP_OPEN": "maybe"})
    assert r.status_code == 400
    r = save(client, auth.root, {"SIGNUP_OPEN": "Yes", "PLAN1_PRICE": "79"})
    assert r.status_code == 200, r.get_data(as_text=True)
    info = client.get("/signup/plans").get_json()
    assert info["open"] is True and info["plans"][0]["price_month"] == 79



def test_second_trial_on_the_same_card_starts_paying_now(client, world, open_signup, app, monkeypatch):
    from extensions import db
    import plans
    fake = FakeStripe(); fake.install(monkeypatch)
    done = lambda org, sub: plans.handle_event(_event("checkout.session.completed", {
        "object": "checkout.session", "metadata": {"kind": "plan", "org_id": str(org.id)}, "customer": "cus_" + sub,
        "subscription": sub, "payment_status": "no_payment_required"}))
    _signup(client)
    first = _org(app)
    done(first, "sub_one")
    assert not [c for c in fake.calls if c[0] == "modify"]
    _signup(client, email="mia2@other.test", company="Totally Different Rentals")
    second = _org(app, "mia2@other.test")
    done(second, "sub_two")
    assert ("modify", "sub_two", {"trial_end": "now"}) in fake.calls
    db.session.refresh(second)
    assert second.card_fingerprint == "fp_card_1" and second.trial_ends == date.today()
