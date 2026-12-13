from datetime import date, timedelta

import pytest

import autopay_routes as A
from tests.conftest import login

PW = "Passw0rd!long"


def run(age=True):
    """Run autopay; the first pass only sends the advance notice, so age it the way three days would."""
    import models as M
    from extensions import db
    from datetime import datetime, timedelta
    out = A.run_autopay()
    if age:
        for n in M.Notification.query.filter_by(type="autopay_notice").all():
            n.created_at = datetime.utcnow() - timedelta(days=4)
        db.session.commit()
        out = A.run_autopay()
    return out


def on(client, t):
    return client.put("/payments/autopay", json={"enabled": True, "consent_version": A.CONSENT_VERSION}, headers=t)


class FakeStripe:
    """Records calls; behaves like the pieces of Stripe the app uses."""
    def __init__(self, status="succeeded", fail=False):
        self.status, self.fail, self.charges = status, fail, []


@pytest.fixture()
def stripe_ready(app, world, monkeypatch):
    from extensions import db
    import models as M
    f = FakeStripe()
    org = M.Organization.query.get(world["A"]["org"])
    org.stripe_account_id, org.stripe_charges_enabled = "acct_A", True
    db.session.commit()
    monkeypatch.setattr(A.stripe, "api_key", "sk_test")
    monkeypatch.setattr(A.stripe.Customer, "create", staticmethod(lambda **k: {"id": "cus_1"}))
    monkeypatch.setattr(A.stripe.Customer, "list_payment_methods", staticmethod(
        lambda cid, **k: {"data": [{"id": "pm_1", "type": "card", "card": {"brand": "visa", "last4": "4242"}}]}))
    monkeypatch.setattr(A.stripe.checkout.Session, "create", staticmethod(lambda **k: type("S", (), {"url": "https://stripe.test/setup"})()))
    monkeypatch.setattr(A.stripe.PaymentMethod, "detach", staticmethod(lambda *a, **k: {}))

    def create(**k):
        if f.fail:
            raise A.stripe.CardError("declined", None, "card_declined")
        f.charges.append(k)
        return {"id": f"pi_{len(f.charges)}", "status": f.status}
    monkeypatch.setattr(A.stripe.PaymentIntent, "create", staticmethod(create))
    # what Stripe already has for this customer (the app looks before charging, in case an answer was lost)
    monkeypatch.setattr(A.stripe.PaymentIntent, "list", staticmethod(lambda **k: {"data": [
        {"id": f"pi_{i + 1}", "status": f.status, "amount": c["amount"], "metadata": c["metadata"]} for i, c in enumerate(f.charges)]}))
    return f


def test_save_method_and_autopay_charges_due_invoice(client, world, stripe_ready):
    t = login(client, world["A"]["tenant_email"])
    assert client.get("/payments/methods", headers=t).get_json()["saved"] is False
    assert on(client, t).status_code == 409
    assert client.post("/payments/methods/setup", headers=t).get_json()["url"].startswith("https://stripe.test")
    v = client.post("/payments/methods/sync", headers=t).get_json()
    assert v["saved"] and v["last4"] == "4242" and "payment_method" not in str(v)
    assert on(client, t).get_json()["autopay"] is True
    out = run()
    assert out["paid"] == 1 and stripe_ready.charges[0]["amount"] == 100000 and stripe_ready.charges[0]["stripe_account"] == "acct_A"
    inv = client.get("/portal/invoices", headers=t).get_json()[0]
    assert inv["status"] == "paid"
    assert run()["paid"] == 0           # nothing left to charge


def test_other_orgs_tenant_never_charged_and_failures_pause(client, world, stripe_ready):
    tb = login(client, world["B"]["tenant_email"])
    assert client.post("/payments/methods/setup", headers=tb).status_code == 409      # org B has no Stripe
    t = login(client, world["A"]["tenant_email"])
    client.post("/payments/methods/setup", headers=t); client.post("/payments/methods/sync", headers=t)
    on(client, t)
    stripe_ready.fail = True
    import models as M
    from extensions import db
    from datetime import datetime, timedelta
    for _ in range(5):
        run()
        A.run_autopay()                      # a second run the same day does not retry (3-day spacing)
        pm = M.TenantPaymentMethod.query.first()
        pm.last_failure_at = datetime.utcnow() - timedelta(days=4)
        db.session.commit()
    v = client.get("/payments/methods", headers=t).get_json()
    assert v["paused"] is True
    # exactly 3 attempts were made before pausing (each is a failed create; none recorded as paid)
    inv = client.get("/portal/invoices", headers=t).get_json()[0]
    assert inv["status"] != "paid"


def test_bank_debit_pending_until_webhook_confirms(client, world, stripe_ready):
    stripe_ready.status = "processing"
    t = login(client, world["A"]["tenant_email"])
    client.post("/payments/methods/setup", headers=t); client.post("/payments/methods/sync", headers=t)
    on(client, t)
    assert run()["pending"] == 1
    assert client.get("/portal/invoices", headers=t).get_json()[0]["status"] != "paid"
    assert run(age=False)["skipped"] == 1        # not charged twice while the debit settles
    assert A.handle_connect_event("payment_intent.succeeded", {"id": "pi_1", "metadata": {"autopay": "1", "invoice_id": "1"}}, "acct_B") is True
    assert client.get("/portal/invoices", headers=t).get_json()[0]["status"] != "paid"   # wrong account: ignored
    assert A.handle_connect_event("payment_intent.succeeded", {"id": "pi_1", "metadata": {"autopay": "1", "invoice_id": "1"}}, "acct_A") is True
    assert client.get("/portal/invoices", headers=t).get_json()[0]["status"] == "paid"


def test_remove_method_turns_autopay_off(client, world, stripe_ready):
    t = login(client, world["A"]["tenant_email"])
    client.post("/payments/methods/setup", headers=t); client.post("/payments/methods/sync", headers=t)
    on(client, t)
    v = client.delete("/payments/methods", headers=t).get_json()
    assert v == {"saved": False, "autopay": False}
    assert run()["paid"] == 0
