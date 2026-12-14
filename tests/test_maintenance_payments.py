import hmac, hashlib, json, time

from extensions import db


def test_maintenance_create_update_and_status_slugs(client, auth, world):
    A = world["A"]
    r = client.post("/maintenance", headers=auth.adminA, json={
        "property_id": A["prop"], "tenant_id": A["tenant"], "title": "Broken heater", "description": "cold"})
    assert r.status_code == 201, r.get_json()
    rid = r.get_json()["id"]
    assert r.get_json()["status"] == "open"            # mobile slug
    # mobile filters by slug; DB stores "Pending"
    open_ids = {i["id"] for i in client.get("/maintenance?status=open", headers=auth.adminA).get_json()}
    assert rid in open_ids
    r = client.patch(f"/maintenance/{rid}", headers=auth.adminA, json={"status": "in_progress"})
    assert r.status_code == 200 and r.get_json()["status"] == "in_progress"
    assert rid in {i["id"] for i in client.get("/maintenance?status=in_progress", headers=auth.adminA).get_json()}
    assert rid not in {i["id"] for i in client.get("/maintenance?status=open", headers=auth.adminA).get_json()}


def test_maintenance_rejects_bad_status_and_foreign_tenant(client, auth, world):
    A, B = world["A"], world["B"]
    r = client.post("/maintenance", headers=auth.adminA, json={
        "property_id": A["prop"], "tenant_id": A["tenant"], "title": "x", "status": "banana"})
    assert r.status_code == 400
    r = client.post("/maintenance", headers=auth.adminA, json={
        "property_id": A["prop"], "tenant_id": B["tenant"], "title": "x"})
    assert r.status_code == 404


def _pending_claim(world, amount=1000):
    """A payment waiting for staff to confirm (e.g. an older tenant claim, or a bank payment still settling)."""
    import models as M
    from extensions import db
    A = world["A"]
    pr = M.PaymentRecord(tenant_id=A["tenant"], invoice_id=A["inv"], amount_paid=amount, method="cash", status="pending")
    db.session.add(pr)
    db.session.commit()
    return pr.id


def test_tenant_cannot_record_cash_or_any_offline_payment(client, auth, world):
    import models as M
    A = world["A"]
    for method in ("cash", "bank_transfer", "cheque", "card"):
        r = client.post(f"/portal/pay/{A['inv']}", headers=auth.tenantA, json={"amount": 1000, "method": method})
        assert r.status_code == 403 and r.get_json()["code"] == "STAFF_RECORDS_PAYMENTS"
    assert M.RentInvoice.query.get(A["inv"]).is_paid is False
    assert M.PaymentRecord.query.filter_by(invoice_id=A["inv"]).count() == 0
    assert client.get("/payments/pending", headers=auth.adminA).get_json() == []
    # nor through the staff routes
    assert client.post(f"/tenants/{A['tenant']}/payments", headers=auth.tenantA, json={"amount": 10}).status_code in (401, 403)
    assert client.post("/payments/record-cash", headers=auth.tenantA, json={"invoice_id": A["inv"], "amount_paid": 10}).status_code == 403


def test_pending_claim_needs_staff_to_confirm(client, auth, world):
    import models as M
    A = world["A"]
    pid = _pending_claim(world)
    assert M.RentInvoice.query.get(A["inv"]).is_paid is False
    assert client.post(f"/payments/{pid}/confirm", headers=auth.tenantA, json={"action": "confirm"}).status_code == 403
    assert client.post(f"/payments/{pid}/confirm", headers=auth.adminA, json={"action": "confirm"}).status_code == 200
    assert M.RentInvoice.query.get(A["inv"]).is_paid is True
    assert client.post(f"/payments/{pid}/confirm", headers=auth.adminA, json={"action": "confirm"}).status_code == 400


def test_admin_reject_leaves_invoice_unpaid(client, auth, world):
    A = world["A"]
    pid = _pending_claim(world)
    assert client.post(f"/payments/{pid}/confirm", headers=auth.adminA, json={"action": "reject", "note": "no cash"}).status_code == 200
    import models as M
    assert M.RentInvoice.query.get(A["inv"]).is_paid is False


def test_record_cash_partial_then_full(client, auth, world):
    import models as M
    inv = world["A"]["inv"]
    r = client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": inv, "amount_paid": 400}).get_json()
    assert r["invoice_paid"] is False and r["remaining"] == 600.0
    r = client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": inv, "amount_paid": 600}).get_json()
    assert r["invoice_paid"] is True
    assert client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": inv, "amount_paid": 5}).status_code == 409
    assert client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": inv, "amount_paid": -5}).status_code in (400, 409)


# ── Stripe webhook ───────────────────────────────────────────────────────────
def _sign(body, secret="whsec_test"):
    t = int(time.time())
    return f"t={t},v1=" + hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()


def _event(invoice_id, amount, status="paid", account="acct_A"):
    ev = {"id": "evt_1", "object": "event", "type": "checkout.session.completed", "data": {"object": {
        "id": "cs_1", "object": "checkout.session", "payment_status": status, "amount_total": amount,
        "currency": "usd", "metadata": {"invoice_id": str(invoice_id)}}}}
    if account:
        ev["account"] = account
    return json.dumps(ev).encode()


def _connect(org_id, acct, enabled=True):
    from extensions import db
    import models as M
    o = M.Organization.query.get(org_id)
    o.stripe_account_id, o.stripe_charges_enabled = acct, enabled
    db.session.commit()


def test_connect_webhook_security_and_account_binding(client, world, monkeypatch):
    import models as M
    inv = world["A"]["inv"]
    _connect(world["A"]["org"], "acct_A")
    _connect(world["B"]["org"], "acct_B")
    url = "/payments/connect/webhook"
    monkeypatch.setenv("STRIPE_CONNECT_WEBHOOK_SECRET", "")
    body = _event(inv, 100000)
    assert client.post(url, data=body, headers={"Stripe-Signature": _sign(body)}).status_code == 503
    monkeypatch.setenv("STRIPE_CONNECT_WEBHOOK_SECRET", "whsec_test")
    assert client.post(url, data=body).status_code == 400
    assert client.post(url, data=body, headers={"Stripe-Signature": _sign(body, "bad")}).status_code == 400
    # an event from ANOTHER landlord's account cannot mark this org's invoice paid
    other = _event(inv, 100000, account="acct_B")
    assert client.post(url, data=other, headers={"Stripe-Signature": _sign(other)}).status_code == 200
    assert M.RentInvoice.query.get(inv).is_paid is False
    wrong = _event(inv, 500)
    client.post(url, data=wrong, headers={"Stripe-Signature": _sign(wrong)})
    assert M.RentInvoice.query.get(inv).is_paid is False                      # amount mismatch
    unpaid = _event(inv, 100000, status="unpaid")
    client.post(url, data=unpaid, headers={"Stripe-Signature": _sign(unpaid)})
    assert M.RentInvoice.query.get(inv).is_paid is False                      # not paid yet
    client.post(url, data=body, headers={"Stripe-Signature": _sign(body)})
    assert M.RentInvoice.query.get(inv).is_paid is True
    client.post(url, data=body, headers={"Stripe-Signature": _sign(body)})
    assert M.PaymentRecord.query.filter_by(invoice_id=inv).count() == 1       # idempotent


def test_platform_webhook_never_marks_rent_paid(client, world, monkeypatch):
    import models as M
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    inv = world["A"]["inv"]
    body = _event(inv, 100000, account=None)
    assert client.post("/payments/webhook", data=body, headers={"Stripe-Signature": _sign(body)}).status_code == 200
    assert M.RentInvoice.query.get(inv).is_paid is False
    assert client.post("/payments/webhook", data=body).status_code == 400


def test_connect_webhook_account_updated(client, world, monkeypatch):
    import models as M
    _connect(world["A"]["org"], "acct_A", enabled=False)
    monkeypatch.setenv("STRIPE_CONNECT_WEBHOOK_SECRET", "whsec_test")
    body = json.dumps({"id": "evt_2", "object": "event", "type": "account.updated", "account": "acct_A",
                       "data": {"object": {"id": "acct_A", "charges_enabled": True, "details_submitted": True}}}).encode()
    assert client.post("/payments/connect/webhook", data=body, headers={"Stripe-Signature": _sign(body)}).status_code == 200
    assert M.Organization.query.get(world["A"]["org"]).stripe_charges_enabled is True


class _FakeSession:
    url, id = "https://checkout.stripe.test/s", "cs_x"


def test_checkout_blocked_until_connected_then_charges_landlord_account(client, auth, world, monkeypatch):
    import stripe
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    calls = []
    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(lambda **kw: calls.append(kw) or _FakeSession()))
    body = {"invoice_id": world["A"]["inv"]}
    r = client.post("/payments/create-checkout-session", headers=auth.tenantA, json=body)
    assert r.status_code == 409 and r.get_json()["code"] == "CONNECT_NOT_READY" and not calls
    _connect(world["A"]["org"], "acct_A", enabled=False)
    assert client.post("/payments/create-checkout-session", headers=auth.tenantA, json=body).status_code == 409
    _connect(world["A"]["org"], "acct_A", enabled=True)
    monkeypatch.setenv("PLATFORM_FEE_PERCENT", "1.5")
    r = client.post("/payments/create-checkout-session", headers=auth.tenantA, json=body)
    assert r.status_code == 200
    assert calls[0]["stripe_account"] == "acct_A"                              # direct charge on landlord account
    assert calls[0]["payment_intent_data"]["application_fee_amount"] == 1500   # 1.5% of $1000
    assert calls[0]["metadata"]["org_id"] == str(world["A"]["org"])


def test_onboarding_admin_only_and_creates_stripe_managed_account(client, auth, world, monkeypatch):
    import stripe
    import models as M
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    created = []
    monkeypatch.setattr(stripe.Account, "create", staticmethod(lambda **kw: created.append(kw) or {"id": "acct_new"}))
    monkeypatch.setattr(stripe.AccountLink, "create", staticmethod(lambda **kw: {"url": "https://connect.stripe.test/o"}))
    assert client.post("/payments/connect/onboard", headers=auth.tenantA).status_code == 403
    assert client.post("/payments/connect/onboard", headers=auth.adminA).status_code == 403     # managers: owner only
    r = client.post("/payments/connect/onboard", headers=auth.ownerA)
    assert r.status_code == 200 and r.get_json()["onboarding_url"].startswith("https://connect.stripe.test")
    assert M.Organization.query.get(world["A"]["org"]).stripe_account_id == "acct_new"
    assert created[0]["controller"]["losses"]["payments"] == "stripe" and created[0]["controller"]["fees"]["payer"] == "account"
    client.post("/payments/connect/onboard", headers=auth.ownerA)
    assert len(created) == 1                                                   # account reused, not duplicated
    monkeypatch.setattr(stripe.Account, "retrieve", staticmethod(lambda a: {"charges_enabled": True, "details_submitted": True}))
    st = client.get("/payments/connect/status", headers=auth.adminA).get_json()
    assert st == {"connected": True, "charges_enabled": True, "details_submitted": True,
                  "platform_fee_percent": 0.0, "fee_free_until": None}
