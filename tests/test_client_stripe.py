"""Each client is paid into their own Stripe account (Stripe-managed risk, like SpaceCore); the platform takes a cut."""
from datetime import date, timedelta

PW = "Passw0rd!long"


def test_fee_default_override_and_free_period(client, world, auth):
    from extensions import db
    import models as M
    from payments.stripe_routes import fee_terms, _platform_fee_cents
    cid = world["A"]["org"]
    org = M.Organization.query.get(cid)
    assert fee_terms(org)[0] == 0                                  # nothing set anywhere
    client.put("/platform/settings", headers=auth.root, json={"values": {"PLATFORM_FEE_PERCENT": 3}, "password": PW})
    org = M.Organization.query.get(cid)
    assert fee_terms(org)[:2] == (3.0, "default") and _platform_fee_cents(100000, org) == 3000
    assert client.patch(f"/clients/{cid}", headers=auth.root, json={"platform_fee_percent": 25}).status_code == 400
    r = client.patch(f"/clients/{cid}", headers=auth.root, json={"platform_fee_percent": 2.5})
    assert r.status_code == 200 and r.get_json()["payments"]["fee_percent"] == 2.5 and r.get_json()["payments"]["fee_source"] == "client"
    until = (date.today() + timedelta(days=30)).isoformat()
    p = client.patch(f"/clients/{cid}", headers=auth.root, json={"fee_free_until": until}).get_json()["payments"]
    assert p["fee_percent"] == 0 and p["fee_source"] == "free" and p["fee_free_until"] == until
    db.session.expire_all()
    assert _platform_fee_cents(100000, M.Organization.query.get(cid)) == 0
    client.patch(f"/clients/{cid}", headers=auth.root, json={"fee_free_until": "", "platform_fee_percent": ""})
    assert client.get(f"/clients/{cid}", headers=auth.root).get_json()["payments"]["fee_source"] == "default"
    assert client.patch(f"/clients/{cid}", headers=auth.ownerA, json={"platform_fee_percent": 0}).status_code == 403   # owners can't


def test_stripe_setup_link_makes_a_stripe_managed_account(client, world, auth, monkeypatch):
    import stripe
    import models as M
    cid = world["A"]["org"]
    monkeypatch.setattr(stripe, "api_key", "")
    assert client.post(f"/clients/{cid}/stripe/link", headers=auth.root).status_code == 503
    made = {}
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    monkeypatch.setattr(stripe.Account, "create", lambda **kw: (made.update(kw), {"id": "acct_123"})[1])
    monkeypatch.setattr(stripe.AccountLink, "create", lambda **kw: (made.update(link=kw), {"url": "https://connect.stripe.com/setup/x"})[1])
    r = client.post(f"/clients/{cid}/stripe/link", headers=auth.root)
    assert r.status_code == 200 and r.get_json()["url"].startswith("https://connect.stripe.com/")
    c = made["controller"]
    assert c["losses"]["payments"] == "stripe" and c["fees"]["payer"] == "account" and c["stripe_dashboard"]["type"] == "full"
    assert "type" not in made and made["metadata"]["org_id"] == str(cid)
    assert made["link"]["return_url"].endswith(f"/connect/return?client={cid}")
    assert M.Organization.query.get(cid).stripe_account_id == "acct_123"
    assert r.get_json()["payments"]["stripe"] == "incomplete"


def test_rent_checkout_goes_to_the_client_with_the_platform_cut(client, world, auth, monkeypatch):
    import stripe
    from extensions import db
    import models as M
    cid = world["A"]["org"]
    org = M.Organization.query.get(cid)
    org.stripe_account_id, org.stripe_charges_enabled, org.platform_fee_percent = "acct_A", True, 3.0
    db.session.commit()
    seen = {}

    class S:
        url, id = "https://checkout.stripe.com/x", "cs_1"
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    monkeypatch.setattr(stripe.checkout.Session, "create", lambda **kw: (seen.update(kw), S())[1])
    r = client.post("/payments/create-checkout-session", headers=auth.tenantA, json={"invoice_id": world["A"]["inv"]})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert seen["stripe_account"] == "acct_A"                                   # charged on the client's own account
    assert seen["payment_intent_data"]["application_fee_amount"] == 3000        # 3% of $1,000 to the platform


def test_invite_owner_by_email(client, world, auth):
    cid = world["A"]["org"]
    r = client.post(f"/clients/{cid}/stripe/invite", headers=auth.root)
    assert r.status_code == 422 and "not set up" in r.get_json()["error"]          # no email server in tests
    import models as M
    from extensions import db
    o = M.Organization(name="No owner"); db.session.add(o); db.session.commit()
    assert client.post(f"/clients/{o.id}/stripe/invite", headers=auth.root).status_code == 409
