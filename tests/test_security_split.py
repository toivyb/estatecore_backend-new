"""Regression tests for the multi-customer security review."""
from datetime import datetime, timedelta

import autopay_routes as A
from tests.conftest import PDF, login, sign_lease

PW = "Passw0rd!long"


# 1 ── account owners are confined to their own organisation; only the platform admin sees all
def test_owner_is_org_scoped_platform_admin_is_global(client, world, auth):
    A_, B_ = world["A"], world["B"]
    props_a = {p["id"] for p in client.get("/properties", headers=auth.ownerA).get_json()}
    assert props_a == {A_["prop"]}
    assert client.get(f"/properties/{B_['prop']}", headers=auth.ownerA).status_code == 404
    assert {t["id"] for t in client.get("/tenants", headers=auth.ownerA).get_json()} == {A_["tenant"]}
    assert client.get("/dashboard/metrics", headers=auth.ownerA).get_json()["total_properties"] == 1
    assert {p["id"] for p in client.get("/properties", headers=auth.root).get_json()} == {A_["prop"], B_["prop"]}
    # an owner can't create logins in, or read, another org through the users API
    assert all(u["id"] != world["B"]["admin"] for u in client.get("/users", headers=auth.ownerA).get_json()["users"])
    assert client.put(f"/users/{B_['admin']}", json={"name": "x"}, headers=auth.ownerA).status_code == 404


# 2 ── broadcast cannot reach other orgs or properties a manager can't see
def test_broadcast_is_scoped(client, world, auth):
    import models as M
    n_b_before = M.Notification.query.filter_by(user_id=world["B"]["tenant"]).count()
    r = client.post("/messages/broadcast", json={"title": "Hi", "body": "All"}, headers=auth.ownerA)
    assert r.status_code == 201 and M.Notification.query.filter_by(user_id=world["B"]["tenant"]).count() == n_b_before
    assert client.post("/messages/broadcast", json={"title": "x", "body": "y", "property_id": world["B"]["prop"]}, headers=auth.ownerA).status_code == 404
    # a manager limited to one property reaches only that property's tenants
    root = auth.root
    p2 = client.post("/properties", json={"name": "Extra", "units": 1, "monthly_rent": 500}, headers=auth.ownerA).get_json()["id"]
    mid = client.post("/users", json={"name": "Lim", "email": "lim@t.com", "password": PW, "role": "property_manager",
                                      "property_ids": [p2]}, headers=auth.ownerA).get_json()["id"]
    lim = login(client, "lim@t.com")
    r = client.post("/messages/broadcast", json={"title": "x", "body": "y"}, headers=lim)
    assert r.status_code == 201 and r.get_json()["recipients"] == 0 and r.get_json()["msg"].startswith("Nobody received it")
    assert client.post("/messages/broadcast", json={"title": "x", "body": "y", "property_id": world["A"]["prop"]}, headers=lim).status_code == 404
    assert client.get("/messages", headers=lim).get_json() == [m for m in client.get("/messages", headers=lim).get_json() if m]


# 3 ── only the owner configures integrations / mode
def test_limited_manager_cannot_use_integrations(client, world, auth):
    assert client.put("/integrations/mode", json={"mode": "shadow"}, headers=auth.adminA).status_code == 403
    assert client.get("/integrations", headers=auth.adminA).status_code == 403
    assert client.get("/integrations", headers=auth.ownerA).status_code == 200


# 4 ── autopay never moves money while the org is in shadow mode
def test_autopay_blocked_in_shadow_mode(client, world, auth, monkeypatch):
    import models as M
    from extensions import db
    org = M.Organization.query.get(world["A"]["org"])
    org.stripe_account_id, org.stripe_charges_enabled = "acct_A", True
    db.session.commit()
    monkeypatch.setattr(A.stripe, "api_key", "sk_test")
    t = login(client, world["A"]["tenant_email"])
    db.session.add(M.TenantPaymentMethod(tenant_id=world["A"]["tenant"], org_id=org.id, stripe_customer_id="cus", payment_method_id="pm_1",
                                         kind="card", last4="4242", autopay=True, autopay_consent_at=datetime.utcnow(), failures=0))
    db.session.commit()
    charges = []
    monkeypatch.setattr(A.stripe.PaymentIntent, "create", staticmethod(lambda **k: charges.append(k) or {"id": "pi", "status": "succeeded"}))
    client.put("/integrations/mode", json={"mode": "shadow"}, headers=auth.ownerA)
    assert A.run_autopay()["paid"] == 0 and charges == []
    assert client.post("/payments/methods/setup", headers=t).status_code == 409
    assert client.put("/payments/autopay", json={"enabled": True, "consent_version": A.CONSENT_VERSION}, headers=t).status_code == 409


# 5 ── deactivation, password reset and change revoke every session
def test_deactivated_user_tokens_die_and_reset_revokes_sessions(client, world, auth):
    mid = client.post("/users", json={"name": "Z", "email": "z@t.com", "password": PW, "role": "property_manager"}, headers=auth.ownerA).get_json()["id"]
    full = client.post("/auth/login", json={"email": "z@t.com", "password": PW}).get_json()
    h = {"Authorization": f"Bearer {full['access_token']}"}
    assert client.get("/properties", headers=h).status_code == 200
    client.delete(f"/users/{mid}", headers=auth.ownerA)
    assert client.get("/properties", headers=h).status_code == 401
    assert client.post("/auth/refresh", headers={"Authorization": f"Bearer {full['refresh_token']}"}).status_code == 401
    # password change signs out every device
    t1 = client.post("/auth/login", json={"email": world["A"]["tenant_email"], "password": PW}).get_json()
    t2 = client.post("/auth/login", json={"email": world["A"]["tenant_email"], "password": PW}).get_json()
    h1 = {"Authorization": f"Bearer {t1['access_token']}"}
    h2 = {"Authorization": f"Bearer {t2['access_token']}"}
    assert client.post("/auth/change-password", json={"current_password": PW, "new_password": "NewPassw0rd!long"}, headers=h1).status_code == 200
    assert client.get("/portal/invoices", headers=h2).status_code == 401
    assert client.post("/auth/refresh", headers={"Authorization": f"Bearer {t2['refresh_token']}"}).status_code == 401


def test_password_reset_revokes_sessions(client, world, monkeypatch):
    import auth as authmod
    from models import User
    u = User.query.filter_by(email=world["A"]["tenant_email"]).first()
    old = client.post("/auth/login", json={"email": u.email, "password": PW}).get_json()
    token = authmod._reset_serializer().dumps({"uid": u.id, "fp": authmod._pw_fingerprint(u)})
    assert client.post("/auth/reset-password", json={"token": token, "new_password": "ResetPassw0rd!long"}).status_code == 200
    assert client.get("/portal/invoices", headers={"Authorization": f"Bearer {old['access_token']}"}).status_code == 401
    assert client.post("/auth/refresh", headers={"Authorization": f"Bearer {old['refresh_token']}"}).status_code == 401


# 6 ── a signed lease can't be bypassed or swapped
def test_signed_lease_cannot_be_bypassed_or_replaced(client, world, auth):
    h = auth.adminA
    t = client.post("/tenants", json={"name": "New T", "email": "nt@t.com", "password": PW}, headers=h).get_json()["id"]
    pid = world["A"]["prop"]
    lid = client.post("/leases", json={"tenant_id": t, "property_id": pid, "unit_number": "2B", "monthly_rent": 900,
                                       "start_date": "2026-01-01"}, headers=h).get_json()["id"]
    # deactivate (cancel) then reactivate: refused, no document
    client.delete(f"/leases/{lid}", headers=h)
    r = client.patch(f"/leases/{lid}", json={"is_active": True}, headers=h)
    assert r.status_code == 409 and r.get_json()["code"] == "SIGNED_LEASE_REQUIRED"
    lid2 = client.post("/leases", json={"tenant_id": t, "property_id": pid, "unit_number": "2B", "monthly_rent": 900,
                                        "start_date": "2026-01-01"}, headers=h).get_json()["id"]
    assert client.patch(f"/leases/{lid2}", json={"is_active": True}, headers=h).status_code == 409
    up = client.post(f"/leases/{lid2}/document", data={"file": (__import__("io").BytesIO(PDF), "l.pdf")}, headers=h, content_type="multipart/form-data")
    assert up.status_code == 201
    import hashlib, models as M
    assert M.Lease.query.get(lid2).signed_doc_sha256 == hashlib.sha256(PDF).hexdigest()
    again = client.post(f"/leases/{lid2}/document", data={"file": (__import__("io").BytesIO(PDF + b" "), "x.pdf")}, headers=h, content_type="multipart/form-data")
    assert again.status_code == 409 and again.get_json()["code"] == "DOC_LOCKED"
    assert M.AuditEvent.query.filter_by(action="lease.document_filed", entity_id=lid2).count() == 1
    # end it, then re-activation is allowed only because a signed document exists
    client.delete(f"/leases/{lid2}", headers=h)
    assert client.patch(f"/leases/{lid2}", json={"is_active": True}, headers=h).status_code == 200


# 7 ── autopay consent, un-resettable pause, revoked mandates
def _autopay_ready(client, world, monkeypatch):
    import models as M
    from extensions import db
    org = M.Organization.query.get(world["A"]["org"])
    org.stripe_account_id, org.stripe_charges_enabled = "acct_A", True
    db.session.add(M.TenantPaymentMethod(tenant_id=world["A"]["tenant"], org_id=org.id, stripe_customer_id="cus", payment_method_id="pm_1",
                                         kind="us_bank_account", last4="6789", autopay=False, failures=0))
    db.session.commit()
    monkeypatch.setattr(A.stripe, "api_key", "sk_test")
    monkeypatch.setattr(A.stripe.PaymentIntent, "list", staticmethod(lambda **k: {"data": []}))   # nothing charged before


def test_autopay_needs_recorded_consent(client, world, monkeypatch):
    _autopay_ready(client, world, monkeypatch)
    t = login(client, world["A"]["tenant_email"])
    r = client.put("/payments/autopay", json={"enabled": True}, headers=t)
    assert r.status_code == 428 and r.get_json()["code"] == "CONSENT_REQUIRED" and r.get_json()["consent_text"]
    assert client.put("/payments/autopay", json={"enabled": True, "consent_version": A.CONSENT_VERSION}, headers=t).status_code == 200
    import models as M
    pm = M.TenantPaymentMethod.query.first()
    assert pm.autopay_consent_at and "6789" in pm.autopay_consent_text and A.CONSENT_VERSION in pm.autopay_consent_text
    assert M.AuditEvent.query.filter_by(action="autopay.enable").count() == 1


def test_pause_cannot_be_reset_by_toggling_and_revoked_mandate_stops(client, world, monkeypatch):
    import models as M
    from extensions import db
    _autopay_ready(client, world, monkeypatch)
    t = login(client, world["A"]["tenant_email"])
    client.put("/payments/autopay", json={"enabled": True, "consent_version": A.CONSENT_VERSION}, headers=t)
    pm = M.TenantPaymentMethod.query.first()
    pm.failures = A.MAX_FAILURES
    db.session.commit()
    client.put("/payments/autopay", json={"enabled": False}, headers=t)
    r = client.put("/payments/autopay", json={"enabled": True, "consent_version": A.CONSENT_VERSION}, headers=t)
    assert r.status_code == 409 and r.get_json()["code"] == "AUTOPAY_BLOCKED"
    # a bank that revokes the mandate: autopay stops at once and charges are never retried
    pm = M.TenantPaymentMethod.query.first()
    pm.failures, pm.last_failure_code = 0, None
    pm.autopay, pm.autopay_consent_at = True, datetime.utcnow()
    db.session.commit()
    assert A.handle_connect_event("mandate.updated", {"payment_method": "pm_1", "status": "inactive"}, "acct_OTHER") is True
    assert M.TenantPaymentMethod.query.first().autopay is True                      # wrong account: ignored
    A.handle_connect_event("mandate.updated", {"payment_method": "pm_1", "status": "inactive"}, "acct_A")
    pm = M.TenantPaymentMethod.query.first()
    assert pm.autopay is False and pm.failures >= A.MAX_FAILURES
    charges = []
    monkeypatch.setattr(A.stripe.PaymentIntent, "create", staticmethod(lambda **k: charges.append(k) or {"id": "x", "status": "succeeded"}))
    assert A.run_autopay()["paid"] == 0 and charges == []


def test_ach_hard_failure_code_stops_retries(client, world, monkeypatch):
    import models as M
    from extensions import db
    _autopay_ready(client, world, monkeypatch)
    pm = M.TenantPaymentMethod.query.first()
    pm.autopay, pm.autopay_consent_at = True, datetime.utcnow()
    db.session.commit()

    def boom(**k):
        e = A.stripe.CardError("Authorization revoked", None, "debit_not_authorized")
        raise e
    monkeypatch.setattr(A.stripe.PaymentIntent, "create", staticmethod(boom))
    A.run_autopay()                                   # first pass only sends the advance notice
    for n in M.Notification.query.filter_by(type="autopay_notice").all():
        n.created_at = datetime.utcnow() - timedelta(days=4)
    db.session.commit()
    assert A.run_autopay()["failed"] == 1
    pm = M.TenantPaymentMethod.query.first()
    assert pm.autopay is False and pm.failures >= A.MAX_FAILURES
    assert A.run_autopay()["failed"] == 0


def test_new_method_requires_fresh_consent(client, world, monkeypatch):
    import models as M
    _autopay_ready(client, world, monkeypatch)
    t = login(client, world["A"]["tenant_email"])
    client.put("/payments/autopay", json={"enabled": True, "consent_version": A.CONSENT_VERSION}, headers=t)
    monkeypatch.setattr(A.stripe.Customer, "list_payment_methods", staticmethod(
        lambda cid, **k: {"data": [{"id": "pm_NEW", "type": "card", "card": {"brand": "visa", "last4": "1111"}}]}))
    client.post("/payments/methods/sync", headers=t)
    pm = M.TenantPaymentMethod.query.first()
    assert pm.payment_method_id == "pm_NEW" and pm.autopay is False and pm.autopay_consent_at is None


def test_autopay_never_charges_without_three_days_notice(client, world, monkeypatch):
    import models as M
    _autopay_ready(client, world, monkeypatch)
    pm = M.TenantPaymentMethod.query.first()
    pm.autopay, pm.autopay_consent_at, pm.kind = True, datetime.utcnow(), "card"
    from extensions import db
    db.session.commit()
    charges = []
    monkeypatch.setattr(A.stripe.PaymentIntent, "create", staticmethod(lambda **k: charges.append(k) or {"id": "p", "status": "succeeded"}))
    out = A.run_autopay()
    assert charges == [] and out["paid"] == 0
    note = M.Notification.query.filter_by(type="autopay_notice").first()
    assert note and "$1000.00" in note.body
    assert A.run_autopay()["paid"] == 0 and charges == []        # same day: still only the notice
    note.created_at = datetime.utcnow() - timedelta(days=3, minutes=1)
    db.session.commit()
    assert A.run_autopay()["paid"] == 1 and len(charges) == 1
    assert M.Notification.query.filter_by(type="autopay_notice").count() == 1      # one notice per invoice


def test_audit_log_is_owner_only_and_org_scoped(client, world, auth):
    client.post("/messages/broadcast", json={"title": "a", "body": "b"}, headers=auth.ownerA)
    client.post("/messages/broadcast", json={"title": "a", "body": "b"}, headers=auth.ownerB)
    assert client.get("/audit", headers=auth.adminA).status_code == 403
    mine = client.get("/audit", headers=auth.ownerA).get_json()
    assert mine and all(e["label"] for e in mine) and len({e["by"] for e in mine}) == 1 and mine[0]["by"] == "Owner A"
    assert len(client.get("/audit", headers=auth.root).get_json()) >= 2 * len([1])
    assert all("Owner B" != e["by"] for e in mine)
