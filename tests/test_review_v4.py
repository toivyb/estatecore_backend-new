"""Fixes from the v4 review list."""
from datetime import date, timedelta

import pytest


def test_only_the_owner_starts_stripe_setup(client, auth, world, monkeypatch):
    import stripe
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    r = client.post("/payments/connect/onboard", headers=auth.adminA, json={})
    assert r.status_code == 403                                         # a manager can't choose who gets paid


def _pending_ach(world):
    from extensions import db
    import models as M
    A = world["A"]
    pr = M.PaymentRecord(tenant_id=A["tenant"], invoice_id=A["inv"], amount_paid=1000, method="stripe_autopay_ach",
                         status="pending", stripe_ref="pi_ach_1")
    db.session.add(pr); db.session.commit()
    return pr.id


def test_online_bank_debits_cant_be_settled_by_hand(client, auth, world):
    pid = _pending_ach(world)
    rows = client.get("/payments/pending", headers=auth.adminA).get_json()
    assert [r["automatic"] for r in rows if r["id"] == pid] == [True]
    r = client.post(f"/payments/{pid}/confirm", headers=auth.adminA, json={"action": "confirm"})
    assert r.status_code == 409 and r.get_json()["code"] == "BANK_DEBIT_SETTLES_ITSELF"
    assert client.post(f"/payments/{pid}/confirm", headers=auth.adminA, json={"action": "reject"}).status_code == 409
    r = client.patch(f"/invoices/{world['A']['inv']}", headers=auth.adminA, json={})
    assert r.status_code == 409 and r.get_json()["code"] == "ACH_PENDING"


def test_import_never_overrides_online_payments(client, auth, world):
    from extensions import db
    import models as M
    from integrations import core
    A = world["A"]
    _pending_ach(world)
    org = A["org"]
    core.apply_records(org, "csv", {"tenants": [{"ext_id": "t1", "name": "Tenant A", "email": "tenantA@test.com"}]})
    # link the existing invoice to an import id, as if it had come from the other system
    db.session.add(M.ExternalRef(org_id=org, provider="csv", entity="invoices", external_id="i1", local_id=A["inv"]))
    db.session.add(M.ExternalRef(org_id=org, provider="csv", entity="properties", external_id="p1", local_id=A["prop"]))
    db.session.commit()
    core.apply_records(org, "csv", {"invoices": [{"ext_id": "i1", "tenant_ext_id": "t1", "property_ext_id": "p1",
                                                  "amount": "1000", "due_date": date.today().isoformat(), "paid": "yes"}]})
    assert db.session.get(M.RentInvoice, A["inv"]).is_paid is False      # the clearing bank debit decides, not the file


def test_import_keeps_signed_lease_terms_and_local_edits(client, auth, world):
    from extensions import db
    import models as M
    from integrations import core
    org = world["A"]["org"]
    roll = {"properties": [{"ext_id": "p", "name": "Elm", "address": "1 Elm"}],
            "tenants": [{"ext_id": "t", "name": "Kim Lee", "email": "kim@example.com", "phone": "(555) 010-2000"}],
            "leases": [{"ext_id": "l", "tenant_ext_id": "t", "property_ext_id": "p", "unit": "2", "monthly_rent": "1500",
                        "start_date": "2026-01-01"}]}
    core.apply_records(org, "csv", roll)
    kim = M.User.query.filter_by(email="kim@example.com").one()
    assert kim.phone == "(555) 010-2000"
    lease = M.Lease.query.filter_by(tenant_id=kim.id).one()
    # edited here: the next import leaves it alone
    lease.monthly_rent = 1550
    db.session.commit()
    roll["leases"][0]["monthly_rent"] = "1600"
    res = core.apply_records(org, "csv", roll)
    assert db.session.get(M.Lease, lease.id).monthly_rent == 1550 and res["kept_local_edits"] >= 1
    # not edited here: the import updates it
    roll["leases"][0]["unit"] = "3"
    core.apply_records(org, "csv", roll)
    assert db.session.get(M.Lease, lease.id).unit_number == "3"
    # once signed, the other system can't change the terms
    lease = db.session.get(M.Lease, lease.id)
    lease.signed_doc_path, lease.monthly_rent = "/uploads/leases/x.pdf", 1550
    db.session.commit()
    roll["leases"][0]["monthly_rent"] = "9999"
    res = core.apply_records(org, "csv", roll)
    assert db.session.get(M.Lease, lease.id).monthly_rent == 1550
    assert any("signed" in e for e in res["errors"])
    # out-of-range values and junk emails are refused
    bad = core.apply_records(org, "csv", {"leases": [{"ext_id": "l2", "tenant_ext_id": "t", "property_ext_id": "p",
                                                      "monthly_rent": "-5"}],
                                          "tenants": [{"ext_id": "t9", "name": "No Mail", "email": "not-an-email"}]})
    assert bad["entities"]["leases"]["skipped"] == 1 and any("isn't an email" in e for e in bad["errors"])


def test_import_source_is_a_fixed_list_and_is_audited(client, auth, world):
    import io
    import models as M
    roll = b"Property,Unit,Tenant,Rent\nMaple,1,Ann,1000\n"
    r = client.post("/integrations/import/rent-roll", headers=auth.ownerA, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(roll), "r.csv"), "source": "AppFolio2"})
    assert r.status_code == 400
    r = client.post("/integrations/import/rent-roll", headers=auth.ownerA, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(roll), "r.csv"), "source": "AppFolio"})
    assert r.status_code == 200
    assert M.AuditEvent.query.filter_by(action="import.rent_roll").count() == 1


def _stripe_paid(world, amount, ref, fee=0.0):
    from extensions import db
    import models as M
    A = world["A"]
    pr = M.PaymentRecord(tenant_id=A["tenant"], invoice_id=A["inv"], amount_paid=amount, method="stripe", status="confirmed",
                         stripe_ref=ref, platform_fee=fee)
    db.session.add(pr); db.session.commit()
    return pr


def test_partial_dispute_without_a_clear_payment_holds_the_amount(app, world):
    from extensions import db
    import models as M
    from payments import stripe_routes as S
    org = db.session.get(M.Organization, world["A"]["org"]); org.stripe_account_id = "acct_A"; db.session.commit()
    _stripe_paid(world, 500, None); _stripe_paid(world, 500, None)              # two equal payments: can't tell which
    inv = db.session.get(M.RentInvoice, world["A"]["inv"])
    S.refresh_paid(inv); db.session.commit()
    assert inv.is_paid
    d = {"id": "dp_9", "charge": "ch_9", "amount": 30000, "metadata": {"invoice_id": str(inv.id)}}
    S._handle_dispute(d, "acct_A")
    S._handle_dispute(d, "acct_A")                                               # retried: held once
    assert {p.status for p in M.PaymentRecord.query.filter_by(invoice_id=inv.id, method="stripe")} == {"confirmed"}
    assert S.remaining_due(inv) == 300.0 and not db.session.get(M.RentInvoice, inv.id).is_paid
    S._handle_dispute_closed({**d, "status": "won"}, "acct_A")
    assert S.remaining_due(inv) == 0 and db.session.get(M.RentInvoice, inv.id).is_paid


def test_platform_fee_goes_back_with_refunds_and_lost_disputes(app, world, monkeypatch):
    import stripe
    from extensions import db
    import models as M
    from payments import stripe_routes as S
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    back = []
    monkeypatch.setattr(stripe.ApplicationFee, "create_refund", staticmethod(lambda fid, **kw: back.append((fid, kw["amount"])) or {}))
    rec = _stripe_paid(world, 1000, "pi_1", fee=20.0)
    ch = {"id": "ch_1", "amount": 100000, "amount_refunded": 25000, "payment_intent": "pi_1", "application_fee": "fee_1"}
    S._return_fee(ch, 25000, "refund")
    S._return_fee(ch, 25000, "refund")                                           # retried: nothing more
    assert back == [("fee_1", 500)] and db.session.get(M.PaymentRecord, rec.id).fee_refunded == 5.0
    S._return_fee({**ch, "amount_refunded": 100000}, 100000, "refund")
    assert back[-1] == ("fee_1", 1500) and db.session.get(M.PaymentRecord, rec.id).fee_refunded == 20.0
    from clients_routes import fee_ledger
    assert fee_ledger(world["A"]["org"]) == {"payments": 1, "taken": 20.0, "returned": 20.0, "net": 0.0}


def test_record_payment_is_once_all_or_nothing_and_credit_is_used_later(client, auth, world):
    from extensions import db
    import models as M
    tid = world["A"]["tenant"]
    body = {"amount": 1300, "method": "cash", "request_key": "tap-1"}
    r = client.post(f"/tenants/{tid}/payments", headers=auth.adminA, json=body)
    assert r.status_code == 201 and r.get_json()["credit"] == 300
    again = client.post(f"/tenants/{tid}/payments", headers=auth.adminA, json=body)
    assert again.status_code == 200 and again.get_json()["duplicate"]
    assert M.PaymentRecord.query.filter_by(tenant_id=tid, method="cash").count() == 2       # bill + credit line, once
    # the same amount again without the key, seconds later: asked first
    r = client.post(f"/tenants/{tid}/payments", headers=auth.adminA, json={"amount": 1300, "method": "cash"})
    assert r.status_code == 409 and r.get_json()["code"] == "DUPLICATE_PAYMENT"
    # a chosen bill only takes what it still owes
    inv2 = M.RentInvoice(tenant_id=tid, property_id=world["A"]["prop"], amount_due=200, due_date=date.today(), org_id=world["A"]["org"])
    db.session.add(inv2); db.session.commit()
    from billing import apply_credit
    assert apply_credit(inv2) == 200                                              # paid-ahead money covers the new bill
    db.session.commit()
    assert db.session.get(M.RentInvoice, inv2.id).is_paid
    credit = M.RentInvoice.query.filter_by(tenant_id=tid, kind="credit").one()
    assert credit.amount_due == 100                                               # $100 of credit left
    a = M.AuditEvent.query.filter_by(action="payment.recorded").count()
    assert a == 1


def test_late_fee_is_on_what_is_still_unpaid(app, client, auth, world):
    from extensions import db
    import models as M
    from late_fees import apply_late_fees
    inv = db.session.get(M.RentInvoice, world["A"]["inv"])
    inv.due_date = date.today() - timedelta(days=10)
    db.session.add(M.PaymentRecord(tenant_id=inv.tenant_id, invoice_id=inv.id, amount_paid=900, method="cash", status="confirmed"))
    db.session.commit()
    import os
    os.environ["LATE_FEE_PERCENT"], os.environ["LATE_FEE_MIN"] = "10", "0"
    try:
        apply_late_fees(app)
    finally:
        os.environ.pop("LATE_FEE_PERCENT"); os.environ.pop("LATE_FEE_MIN")
    assert M.LateFeeCharge.query.filter_by(invoice_id=inv.id).one().amount == 10.0          # 10% of the $100 unpaid


def test_missed_months_are_billed_once_but_history_never_is(app, world, monkeypatch):
    from extensions import db
    import models as M
    import billing
    today = date(2026, 12, 13)
    assert billing._months_to_bill(today) == [date(2026, 12, 1)]                 # first ever run: this month only
    db.session.add(M.JobStatus(name="invoices_monthly", detail="2026-09")); db.session.commit()
    assert billing._months_to_bill(today) == [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)]
    db.session.get(M.JobStatus, "invoices_monthly").detail = "2025-01"; db.session.commit()
    assert len(billing._months_to_bill(today)) == 4                              # at most 3 back
    # a bill made after its due date is due days later, never "late" the next morning
    lease = M.Lease.query.filter_by(tenant_id=world["A"]["tenant"]).first()
    lease.created_at = datetime_ago(200)
    db.session.commit()
    M.RentInvoice.query.delete(); db.session.commit()
    billing.generate_monthly_invoices(month=(date.today().replace(day=1) - timedelta(days=1)).replace(day=1))
    made = M.RentInvoice.query.filter_by(tenant_id=world["A"]["tenant"]).one()
    assert made.due_date == date.today() + timedelta(days=billing.LATE_BILL_DAYS)


def datetime_ago(days):
    from datetime import datetime
    return datetime.utcnow() - timedelta(days=days)


def test_only_one_scheduler_leader_per_database(app):
    from extensions import db
    import models as M
    import scheduler_leader as L
    assert L.holds_db_lease() is True
    row = db.session.get(M.JobStatus, "scheduler_leader")
    row.detail = "other-host:1:abc"; db.session.commit()                         # someone else renewed it just now
    assert L.holds_db_lease() is False
    from datetime import datetime
    row.ran_at = datetime.utcnow() - timedelta(seconds=L.LEASE_SECONDS + 5); db.session.commit()
    assert L.holds_db_lease() is True                                             # they stopped renewing: taken over


def test_mail_and_whatsapp_changes_need_the_password_and_are_logged(client, auth, monkeypatch):
    import models as M
    import settings_routes
    monkeypatch.setattr(settings_routes, "check_public_host", lambda host: None)
    body = {"smtp_host": "smtp.example.com", "smtp_port": 587, "mail_from": "me@example.com", "smtp_password": "x"}
    r = client.put("/settings/email", headers=auth.ownerA, json=body)
    assert r.status_code == 403 and r.get_json()["code"] == "PASSWORD_REQUIRED"
    assert client.put("/settings/email", headers=auth.ownerA, json={**body, "password": "Passw0rd!long"}).status_code == 200
    ev = M.AuditEvent.query.filter_by(action="settings.email_changed").one()
    assert "password_changed" in ev.detail and '"x"' not in ev.detail
    wa = {"provider": "meta", "meta_phone_id": "123", "token": "tok"}
    assert client.put("/settings/whatsapp", headers=auth.ownerA, json=wa).status_code == 403


def test_secrets_use_their_own_key_and_survive_a_secret_key_change(app, tmp_path, monkeypatch):
    from extensions import db
    import models as M
    from integrations import crypto
    from integrations.crypto import _legacy, decrypt_config, encrypt_config, rotate_all
    from cryptography.fernet import Fernet
    monkeypatch.setenv("SECRETS_KEY_FILE", str(tmp_path / "secrets.key"))
    monkeypatch.delenv("INTEGRATION_ENC_KEY", raising=False)
    crypto._key_cache.clear()
    # a secret saved the old way (key derived from SECRET_KEY)
    old = Fernet(_legacy(app.config["SECRET_KEY"])).encrypt(b'{"STRIPE_SECRET_KEY": "sk_test_abc"}').decode()
    db.session.add(M.PlatformConfig(id=1, data_encrypted=old)); db.session.commit()
    assert rotate_all() == 1 and (tmp_path / "secrets.key").exists()
    assert rotate_all() == 0                                         # already on the new key: nothing rewritten
    blob = db.session.get(M.PlatformConfig, 1).data_encrypted
    app.config["SECRET_KEY"] = "a-completely-different-secret-key-0002"   # SECRET_KEY rotated
    assert decrypt_config(blob)["STRIPE_SECRET_KEY"] == "sk_test_abc"
    # a missing key is noticed, not silently ignored
    crypto._key_cache.clear()
    monkeypatch.setenv("SECRETS_KEY_FILE", str(tmp_path / "other.key"))
    with pytest.raises(Exception):
        decrypt_config(blob)
    assert db.session.get(M.JobStatus, "secrets").ok is False
    crypto._key_cache.clear()


def test_staff_without_an_organization_never_match_a_building_without_one(app, world):
    import models as M
    from extensions import db
    from maintenance_dispatch import pick_staff
    db.session.add(M.MaintenanceStaff(org_id=None, name="Stray", email="stray@test.com", trade="general", is_active=True))
    db.session.commit()
    assert pick_staff(None, "plumbing") is None
    assert pick_staff(world["A"]["org"], "plumbing") is None          # and no other client's logins either


def test_platform_settings_audit_is_saved_with_the_change(client, world, auth):
    import models as M
    r = client.put("/platform/settings", json={"password": "Passw0rd!long", "values": {"LPR_MIN_CONFIDENCE": 77}}, headers=auth.root)
    assert r.status_code == 200
    ev = M.AuditEvent.query.filter_by(action="platform.settings_changed").order_by(M.AuditEvent.id.desc()).first()
    assert ev and "LPR_MIN_CONFIDENCE" in ev.detail and "77" not in ev.detail     # names only, never values


def test_lost_response_lookup_reads_every_page(app, world, monkeypatch):
    import autopay_routes as A
    from types import SimpleNamespace as NS
    inv, pm, org = NS(id=5), NS(stripe_customer_id="cus_1"), NS(stripe_account_id="acct_1")
    pages = {None: {"data": [{"id": f"pi_{i}", "metadata": {}, "status": "succeeded"} for i in range(100)], "has_more": True},
             "pi_99": {"data": [{"id": "pi_x", "metadata": {"invoice_id": "5", "autopay": "1"}, "status": "succeeded"}], "has_more": False}}
    monkeypatch.setattr(A.stripe.PaymentIntent, "list", staticmethod(lambda **k: pages[k.get("starting_after")]))
    assert A._earlier_attempt(inv, pm, org)["id"] == "pi_x"           # found on page two, not missed
    # too much history to read it all -> unknown, so nothing is charged on a guess
    monkeypatch.setattr(A.stripe.PaymentIntent, "list",
                        staticmethod(lambda **k: {"data": [{"id": "pi_a", "metadata": {}, "status": "succeeded"}], "has_more": True}))
    assert A._earlier_attempt(inv, pm, org) == "unknown"


def test_connector_package_downloads_once_with_the_key_inside(client, world, auth):
    import io, json, zipfile
    r = client.post("/camera/connectors", json={"property_id": world["A"]["prop"], "name": "Lobby PC", "package": True}, headers=auth.adminA)
    assert r.status_code == 201
    url = r.get_json()["package_url"]
    z = client.get(url)
    assert z.status_code == 200 and z.mimetype == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(z.data))
    assert {"estate_connector.py", "config.json", "install.bat", "README.txt"} <= set(zf.namelist())
    assert json.loads(zf.read("config.json"))["connector_key"] == r.get_json()["api_key"]
    assert client.get(url).status_code == 404                      # used up


def test_operator_can_delete_a_client_and_only_that_client(client, world, auth, monkeypatch):
    import backup
    import models as M
    from extensions import db
    monkeypatch.setattr(backup, "make_backup", lambda: {"ok": True})
    b, a = world["B"]["org"], world["A"]["org"]
    name = M.Organization.query.get(b).name
    props_a = M.Property.query.filter_by(org_id=a).count()
    users_a = M.User.query.filter_by(org_id=a).count()
    assert M.User.query.filter_by(org_id=b).count() > 0
    pre = client.get(f"/clients/{b}/delete-preview", headers=auth.root).get_json()
    assert pre["blocked"] is None and pre["name"] == name
    # the three guards: password, exact name, and a paid plan must be cancelled first
    assert client.delete(f"/clients/{b}", json={"password": "wrong", "confirm_name": name}, headers=auth.root).status_code == 403
    assert client.delete(f"/clients/{b}", json={"password": "Passw0rd!long", "confirm_name": "nope"}, headers=auth.root).status_code == 400
    org = M.Organization.query.get(b)
    org.billing_subscription_id = "sub_1"
    db.session.commit()
    assert client.delete(f"/clients/{b}", json={"password": "Passw0rd!long", "confirm_name": name}, headers=auth.root).status_code == 409
    org.billing_subscription_id = None
    db.session.commit()
    assert client.delete(f"/clients/{auth_org_of_root(world)}", json={}, headers=auth.root).status_code in (400, 403, 404, 409)
    db.session.commit()
    db.session.connection().exec_driver_sql("PRAGMA foreign_keys=ON")        # refuse any leftover reference, like Postgres
    r = client.delete(f"/clients/{b}", json={"password": "Passw0rd!long", "confirm_name": name}, headers=auth.root)
    assert r.status_code == 200, r.get_data(as_text=True)
    assert M.Organization.query.get(b) is None
    assert M.User.query.filter_by(org_id=b).count() == 0 and M.Property.query.filter_by(org_id=b).count() == 0
    assert M.Property.query.filter_by(org_id=a).count() == props_a and M.User.query.filter_by(org_id=a).count() == users_a
    ev = M.AuditEvent.query.filter_by(action="client.delete").one()
    assert ev.org_id is None and name in ev.detail
    assert client.get("/clients", headers=auth.root).status_code == 200


def auth_org_of_root(world):
    return 999999
