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


def test_tenant_cash_claim_does_not_mark_invoice_paid(client, auth, world):
    A = world["A"]
    r = client.post(f"/portal/pay/{A['inv']}", headers=auth.tenantA, json={"amount": 1000, "method": "cash"})
    assert r.status_code in (200, 201), r.get_json()
    import models as M
    assert M.RentInvoice.query.get(A["inv"]).is_paid is False
    pend = client.get("/payments/pending", headers=auth.adminA).get_json()
    assert len(pend) == 1
    pid = pend[0]["id"]
    # tenant cannot confirm own claim
    assert client.post(f"/payments/{pid}/confirm", headers=auth.tenantA, json={"action": "confirm"}).status_code == 403
    # admin confirms -> paid
    assert client.post(f"/payments/{pid}/confirm", headers=auth.adminA, json={"action": "confirm"}).status_code == 200
    assert M.RentInvoice.query.get(A["inv"]).is_paid is True
    # second confirm is refused
    assert client.post(f"/payments/{pid}/confirm", headers=auth.adminA, json={"action": "confirm"}).status_code == 400


def test_tenant_card_claim_rejected_and_wrong_amount_rejected(client, auth, world):
    A = world["A"]
    assert client.post(f"/portal/pay/{A['inv']}", headers=auth.tenantA, json={"amount": 1000, "method": "card"}).status_code == 400
    assert client.post(f"/portal/pay/{A['inv']}", headers=auth.tenantA, json={"amount": 1, "method": "cash"}).status_code in (400, 422)


def test_admin_reject_leaves_invoice_unpaid(client, auth, world):
    A = world["A"]
    client.post(f"/portal/pay/{A['inv']}", headers=auth.tenantA, json={"amount": 1000, "method": "cash"})
    pid = client.get("/payments/pending", headers=auth.adminA).get_json()[0]["id"]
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


def _event(invoice_id, amount, status="paid"):
    return json.dumps({"id": "evt_1", "object": "event", "type": "checkout.session.completed", "data": {"object": {
        "id": "cs_1", "object": "checkout.session", "payment_status": status, "amount_total": amount,
        "currency": "usd", "metadata": {"invoice_id": str(invoice_id)}}}}).encode()


def test_stripe_webhook_security(client, world, monkeypatch):
    import models as M
    inv = world["A"]["inv"]
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "")
    body = _event(inv, 100000)
    assert client.post("/payments/webhook", data=body, headers={"Stripe-Signature": _sign(body)}).status_code == 503
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    assert client.post("/payments/webhook", data=body).status_code == 400
    assert client.post("/payments/webhook", data=body, headers={"Stripe-Signature": _sign(body, "bad")}).status_code == 400
    wrong = _event(inv, 500)
    assert client.post("/payments/webhook", data=wrong, headers={"Stripe-Signature": _sign(wrong)}).status_code == 200
    assert M.RentInvoice.query.get(inv).is_paid is False                      # amount mismatch
    unpaid = _event(inv, 100000, status="unpaid")
    client.post("/payments/webhook", data=unpaid, headers={"Stripe-Signature": _sign(unpaid)})
    assert M.RentInvoice.query.get(inv).is_paid is False                      # not paid yet
    client.post("/payments/webhook", data=body, headers={"Stripe-Signature": _sign(body)})
    assert M.RentInvoice.query.get(inv).is_paid is True
    client.post("/payments/webhook", data=body, headers={"Stripe-Signature": _sign(body)})
    assert M.PaymentRecord.query.filter_by(invoice_id=inv).count() == 1       # idempotent
