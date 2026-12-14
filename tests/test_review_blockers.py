"""Fixes from the Dec 13 review list (blockers 1-6 and follow-ups)."""
import io
from datetime import date, datetime, timedelta

from tests.conftest import PDF, login, sign_lease

PW = "Passw0rd!long"
JPG = b"\xff\xd8\xff\xe0" + b"0" * 200


def _orgless_admin(client):
    import models as M
    from extensions import db
    u = M.User(name="Loose", email="loose@test.com", role="property_manager", org_id=None)
    u.set_password(PW)
    db.session.add(u)
    db.session.commit()
    return login(client, "loose@test.com")


# 1 ── an admin without an organisation reaches nothing by direct id
def test_orgless_admin_cannot_touch_other_orgs_payments_or_photos(client, world, auth):
    import models as M
    from extensions import db
    A = world["A"]
    pr = M.PaymentRecord(tenant_id=A["tenant"], invoice_id=A["inv"], amount_paid=1000, method="cash", status="pending")
    db.session.add(pr)
    db.session.commit()
    h = _orgless_admin(client)
    assert client.post(f"/payments/{pr.id}/confirm", headers=h, json={"action": "confirm"}).status_code == 404
    assert M.PaymentRecord.query.get(pr.id).status == "pending" and M.RentInvoice.query.get(A["inv"]).is_paid is False
    assert client.get("/payments/pending", headers=h).get_json() == []
    r = client.post(f"/maintenance/{A['req']}/photos", headers=h, data={"photo": (io.BytesIO(JPG), "x.jpg")},
                    content_type="multipart/form-data")
    assert r.status_code == 404
    assert client.get(f"/maintenance/{A['req']}", headers=h).status_code == 404
    assert client.get(f"/tenants/{A['tenant']}/payments", headers=h).status_code == 404
    assert client.post(f"/tenants/{A['tenant']}/payments", headers=h, json={"amount": 5}).status_code == 404
    assert client.post("/payments/record-cash", headers=h, json={"invoice_id": A["inv"], "amount_paid": 5}).status_code == 404
    # an org-less tenant can't be billed by an org-less admin either
    t = M.User(name="T0", email="t0@test.com", role="tenant", org_id=None); t.set_password(PW)
    db.session.add(t); db.session.commit()
    assert client.post("/invoices", headers=h, json={"tenant_id": t.id, "property_id": A["prop"], "amount_due": 5,
                                                     "due_date": "2027-01-01"}).status_code == 404
    # and the other org's admin can't either
    assert client.post(f"/payments/{pr.id}/confirm", headers=auth.adminB, json={"action": "confirm"}).status_code == 404


def _stripe_org(world, acct="acct_A"):
    import models as M
    from extensions import db
    org = M.Organization.query.get(world["A"]["org"])
    org.stripe_account_id, org.stripe_charges_enabled = acct, True
    db.session.commit()
    return org


def _pending_ach(world, amount=1000, ref="pi_ach"):
    import models as M
    from extensions import db
    rec = M.PaymentRecord(tenant_id=world["A"]["tenant"], invoice_id=world["A"]["inv"], amount_paid=amount,
                          method="stripe_autopay_ach", status="pending", stripe_ref=ref)
    db.session.add(rec)
    db.session.commit()
    return rec


# 2 ── no second payment while a bank debit is clearing; reconcile when it lands
def test_ach_pending_blocks_other_payments_and_flags_double_pay(client, world, auth, monkeypatch):
    import stripe
    import models as M
    import autopay_routes as A
    A_ = world["A"]
    _stripe_org(world)
    _pending_ach(world)
    tid, inv = A_["tenant"], A_["inv"]
    r = client.post(f"/tenants/{tid}/payments", headers=auth.adminA, json={"amount": 1000, "invoice_id": inv})
    assert r.status_code == 409 and r.get_json()["code"] == "ACH_PENDING"
    r = client.post(f"/tenants/{tid}/payments", headers=auth.adminA, json={"amount": 1000})
    assert r.status_code == 409 and r.get_json()["code"] == "ACH_PENDING"
    assert M.PaymentRecord.query.filter_by(invoice_id=inv, status="confirmed").count() == 0          # nothing half-saved
    assert client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": inv, "amount_paid": 1000}).status_code == 409
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    r = client.post("/payments/create-checkout-session", headers=auth.tenantA, json={"invoice_id": inv})
    assert r.status_code == 409 and r.get_json()["code"] == "ACH_PENDING"
    # staff can still record it on purpose; it's logged, and when the debit lands the double payment is flagged
    r = client.post(f"/tenants/{tid}/payments", headers=auth.adminA, json={"amount": 1000, "invoice_id": inv, "force": True})
    assert r.status_code == 201
    ev = M.AuditEvent.query.filter_by(action="payment.recorded").one()
    assert '"during_ach": 1000' in ev.detail
    A.handle_connect_event("payment_intent.succeeded", {"id": "pi_ach", "metadata": {"autopay": "1", "invoice_id": str(inv)}}, "acct_A")
    assert M.PaymentRecord.query.filter_by(stripe_ref="pi_ach").one().status == "confirmed"
    admin_notes = M.Notification.query.filter_by(user_id=A_["admin"], title="Bill paid twice").all()
    assert admin_notes and "1,000.00" in admin_notes[0].body


def test_failed_bank_debit_reopens_the_bill(client, world, auth):
    import models as M
    import autopay_routes as A
    _stripe_org(world)
    _pending_ach(world, ref="pi_fail")
    A.handle_connect_event("payment_intent.payment_failed",
                           {"id": "pi_fail", "metadata": {"autopay": "1", "invoice_id": str(world["A"]["inv"])},
                            "last_payment_error": {"code": "insufficient_funds"}}, "acct_A")
    assert M.PaymentRecord.query.filter_by(stripe_ref="pi_fail").one().status == "rejected"
    assert M.RentInvoice.query.get(world["A"]["inv"]).is_paid is False
    r = client.post(f"/tenants/{world['A']['tenant']}/payments", headers=auth.adminA, json={"amount": 1000})
    assert r.status_code == 201                                       # nothing clearing any more


# 3 ── a saved method only ever pays its own landlord's bills
def test_autopay_refuses_a_bill_from_another_landlord(client, world, monkeypatch):
    import models as M
    import autopay_routes as A
    from extensions import db
    org = _stripe_org(world)
    pm = M.TenantPaymentMethod(tenant_id=world["A"]["tenant"], org_id=org.id, stripe_customer_id="cus", payment_method_id="pm_1",
                               kind="card", autopay=True, autopay_consent_at=datetime.utcnow(), failures=0)
    other = M.RentInvoice(tenant_id=world["A"]["tenant"], property_id=world["B"]["prop"], amount_due=500,
                          due_date=date.today() - timedelta(days=1), org_id=world["B"]["org"])
    db.session.add_all([pm, other])
    db.session.commit()
    called = []
    monkeypatch.setattr(A.stripe, "api_key", "sk_test")
    monkeypatch.setattr(A.stripe.PaymentIntent, "create", staticmethod(lambda **k: called.append(k)))
    assert A.charge_invoice(other, pm) == "skipped" and called == []
    assert M.AuditEvent.query.filter_by(action="autopay.org_mismatch").count() == 1


# 4 ── a disputed autopay stops counting as collected until the dispute is settled
def test_disputed_autopay_reopens_balance_until_resolved(client, world, auth):
    import models as M
    from extensions import db
    from payments.stripe_routes import _handle_dispute, _handle_dispute_closed
    _stripe_org(world)
    inv = M.RentInvoice.query.get(world["A"]["inv"])
    db.session.add(M.PaymentRecord(tenant_id=inv.tenant_id, invoice_id=inv.id, amount_paid=1000, method="stripe_autopay",
                                   status="confirmed", stripe_ref="pi_9"))
    inv.is_paid = True
    db.session.commit()
    before = client.get("/dashboard/metrics", headers=auth.adminA).get_json()["rent_collected"]
    d = {"id": "dp_9", "charge": "ch_9", "payment_intent": "pi_9", "amount": 100000, "metadata": {"invoice_id": str(inv.id)}}
    _handle_dispute(d, "acct_A")
    assert M.RentInvoice.query.get(inv.id).is_paid is False
    assert client.get("/dashboard/metrics", headers=auth.adminA).get_json()["rent_collected"] == before - 1000
    _handle_dispute_closed({**d, "status": "won"}, "acct_A")
    assert M.RentInvoice.query.get(inv.id).is_paid is True
    _handle_dispute(d, "acct_A")
    _handle_dispute_closed({**d, "status": "lost"}, "acct_A")
    assert M.RentInvoice.query.get(inv.id).is_paid is False
    assert M.PaymentRecord.query.filter_by(stripe_ref="pi_9").one().status == "disputed_lost"


# 5 ── an answer lost on the way back never leads to a second charge
def test_lost_stripe_answer_is_looked_up_not_charged_again(client, world, monkeypatch):
    import models as M
    import autopay_routes as A
    from extensions import db
    org = _stripe_org(world)
    pm = M.TenantPaymentMethod(tenant_id=world["A"]["tenant"], org_id=org.id, stripe_customer_id="cus", payment_method_id="pm_1",
                               kind="card", autopay=True, autopay_consent_at=datetime.utcnow(), failures=0)
    db.session.add(pm)
    inv = M.RentInvoice.query.get(world["A"]["inv"])
    db.session.add(M.Notification(user_id=inv.tenant_id, type="autopay_notice", title=A._notice_title(inv), body="x",
                                  created_at=datetime.utcnow() - timedelta(days=5)))
    db.session.commit()
    at_stripe, creates = [], []

    def create(**k):
        creates.append(k)
        at_stripe.append({"id": "pi_lost", "status": "succeeded", "amount": k["amount"], "amount_received": k["amount"],
                          "metadata": k["metadata"]})
        raise A.stripe.APIConnectionError("connection dropped after the charge went through")
    monkeypatch.setattr(A.stripe, "api_key", "sk_test")
    monkeypatch.setattr(A.stripe.PaymentIntent, "create", staticmethod(create))
    monkeypatch.setattr(A.stripe.PaymentIntent, "list", staticmethod(lambda **k: {"data": list(at_stripe)}))
    assert A.charge_invoice(inv, pm) == "skipped"
    assert M.TenantPaymentMethod.query.get(pm.id).failures == 0              # not counted as a failure
    assert A.charge_invoice(inv, pm) == "paid" and len(creates) == 1        # found at Stripe, recorded, not charged again
    assert M.PaymentRecord.query.filter_by(stripe_ref="pi_lost").count() == 1
    assert "try0" in creates[0]["idempotency_key"]


# 6 ── what was signed stays signed
def test_signed_lease_terms_are_locked(client, world, auth):
    import json
    import models as M
    h = auth.adminA
    pid = client.post("/properties", json={"name": "Lock Co", "units": 1, "monthly_rent": 1500}, headers=h).get_json()["id"]
    unit = client.get(f"/properties/{pid}/units", headers=h).get_json()[0]
    t = client.post("/tenants", headers=h, json={"name": "Sig", "email": "sig@t.com", "password": PW, "unit_id": unit["id"]}).get_json()
    lid = M.Lease.query.filter_by(tenant_id=t["id"]).first().id
    assert client.patch(f"/leases/{lid}", headers=h, json={"monthly_rent": 1400}).status_code == 200    # not signed yet: fine
    out = sign_lease(client, h, lid)
    assert out["terms_locked"] is True and out["signed_terms"]["monthly_rent"] == 1400.0 and out["signed_terms"]["document_sha256"]
    for change in ({"monthly_rent": 1600}, {"deposit_amount": 1}, {"unit_number": "9"}, {"end_date": "2030-01-01"}):
        r = client.patch(f"/leases/{lid}", headers=h, json=change)
        assert r.status_code == 409 and r.get_json()["code"] == "SIGNED_TERMS_LOCKED", change
    assert client.patch(f"/leases/{lid}", headers=h, json={"monthly_rent": 1400, "notes": "parking spot 4"}).status_code == 200
    assert M.Lease.query.get(lid).monthly_rent == 1400
    assert M.AuditEvent.query.filter_by(action="lease.signed_terms_change_refused").count() == 4
    r = client.put(f"/units/{unit['id']}", headers=h, json={"monthly_rent": 1700, "apply_to_lease": True})
    assert r.status_code == 409 and M.Lease.query.get(lid).monthly_rent == 1400
    assert client.put(f"/units/{unit['id']}", headers=h, json={"monthly_rent": 1700}).status_code == 200     # next tenant's price
    # an amendment is a new lease, signed again; the old one ends then
    new = client.post("/leases", headers=h, json={"tenant_id": t["id"], "property_id": pid, "unit_number": unit["unit_number"],
                                                  "monthly_rent": 1600, "start_date": date.today().isoformat(), "move_in_charges": False})
    assert new.status_code == 201
    sign_lease(client, h, new.get_json()["id"])
    assert M.Lease.query.get(lid).status == "ended" and M.Lease.query.get(new.get_json()["id"]).monthly_rent == 1600


# 13 ── a bank that says "not authorised" stops autopay for good (no daily retries), and everyone is told
def test_revoked_bank_authorisation_stops_autopay_and_notifies(client, world, monkeypatch):
    import models as M
    import autopay_routes as A
    from extensions import db
    org = _stripe_org(world)
    pm = M.TenantPaymentMethod(tenant_id=world["A"]["tenant"], org_id=org.id, stripe_customer_id="cus", payment_method_id="pm_b",
                               kind="us_bank_account", autopay=True, autopay_consent_at=datetime.utcnow(), failures=0)
    db.session.add(pm)
    db.session.commit()
    _pending_ach(world, ref="pi_r07")
    A.handle_connect_event("payment_intent.payment_failed",
                           {"id": "pi_r07", "metadata": {"autopay": "1", "invoice_id": str(world["A"]["inv"])},
                            "last_payment_error": {"code": "payment_intent_payment_attempt_failed"},
                            "latest_charge": {"id": "ch_1", "failure_code": "debit_not_authorized"}}, "acct_A")
    pm = M.TenantPaymentMethod.query.get(pm.id)
    assert pm.autopay is False and pm.failures >= A.MAX_FAILURES and pm.last_failure_code == "debit_not_authorized"
    assert M.Notification.query.filter_by(user_id=world["A"]["tenant"], title="Autopay stopped").count() == 1
    assert M.Notification.query.filter_by(user_id=world["A"]["admin"], title="Autopay stopped by the bank").count() == 1
    monkeypatch.setattr(A.stripe, "api_key", "sk_test")
    monkeypatch.setattr(A.stripe.PaymentIntent, "create", staticmethod(lambda **k: (_ for _ in ()).throw(AssertionError("charged"))))
    assert A.run_autopay() == {"paid": 0, "pending": 0, "failed": 0, "skipped": 0}
    # turning it back on needs a new payment method
    t = login(client, world["A"]["tenant_email"])
    r = client.put("/payments/autopay", json={"enabled": True, "consent_version": A.CONSENT_VERSION}, headers=t)
    assert r.status_code == 409 and r.get_json()["code"] == "AUTOPAY_BLOCKED"


# 7 ── two billing runs at the same moment can't bill the same month twice
def test_database_refuses_a_second_bill_for_the_same_lease_and_month(client, world):
    import pytest
    import sqlalchemy
    import models as M
    from extensions import db
    lease = M.Lease.query.filter_by(tenant_id=world["A"]["tenant"]).first()
    mk = lambda: M.RentInvoice(tenant_id=lease.tenant_id, property_id=lease.property_id, amount_due=1000, due_date=date(2027, 2, 1),
                               org_id=lease.org_id, kind="rent", lease_id=lease.id, period="2027-02")
    db.session.add(mk()); db.session.commit()
    db.session.add(mk())
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        db.session.commit()
    db.session.rollback()
    from billing import generate_monthly_invoices
    out = generate_monthly_invoices(month=date(2027, 2, 1), org_id=world["A"]["org"], tenant_id=world["A"]["tenant"])
    assert out["created"] == 0
    assert M.RentInvoice.query.filter_by(lease_id=lease.id, period="2027-02").count() == 1
