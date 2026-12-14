import pytest
import hashlib
import hmac
import io
import json
import time
from datetime import date, timedelta

from tests.conftest import login
from tests.test_maintenance_payments import _sign, _connect


def _set_plate(world, tag="A", plate="ABC 123"):
    from extensions import db
    import models as M
    M.User.query.get(world[tag]["tenant"]).plate = plate
    db.session.commit()


# ── gate ─────────────────────────────────────────────────────────────────────
def test_gate_requires_key_and_fails_closed(client, world, monkeypatch):
    _set_plate(world)
    assert client.post("/access/check", json={"plate": "ABC123"}).status_code == 401
    assert client.post("/access/check", json={"plate": "ABC123"}, headers={"X-Gate-Key": ""}).status_code == 401
    # there is no shared/global key any more, whatever the server file says
    monkeypatch.setenv("GATE_API_KEY", "gatekey")
    assert client.post("/access/check", json={"plate": "ABC123"}, headers={"X-Gate-Key": "gatekey"}).status_code == 401
    assert client.post("/access/check", json={"plate": "ABC123"}, headers={"X-Gate-Key": "wrong"}).status_code == 401


def _garage(client, h, pid, refuse=True):
    g = client.post("/gates", json={"property_id": pid, "name": "Garage", "kind": "garage"}, headers=h).get_json()
    if refuse:
        assert client.patch(f"/gates/{g['id']}", json={"deny_overdue": True, "confirm_agreement_allows": True}, headers=h).status_code == 200
    return {"X-Gate-Key": g["api_key"]}


def test_gate_decides_from_current_invoices_not_old_payments(client, world, auth, monkeypatch):
    from extensions import db
    import models as M
    _set_plate(world)
    H = _garage(client, auth.adminA, world["A"]["prop"])        # a garage that refuses overdue tenants
    call = lambda plate="abc-123": client.post("/access/check", json={"plate": plate, "confidence": 95}, headers=H)
    inv = M.RentInvoice.query.get(world["A"]["inv"])
    inv.due_date = date.today() - timedelta(days=30)          # overdue, unpaid
    # a historical "Paid" legacy record with the same NAME must no longer open the gate
    db.session.add(M.RentRecord(name="Tenant A", status="Paid"))
    db.session.commit()
    assert call().get_json()["reason"] == "Unpaid rent"
    inv.is_paid = True
    db.session.commit()
    assert call().get_json()["access"] == "granted"          # plate normalisation: 'abc-123' == 'ABC 123'
    inv.is_paid, inv.due_date = False, date.today() - timedelta(days=2)
    db.session.commit()
    assert call().get_json()["access"] == "granted"          # inside the 5-day grace period
    assert call("NOPE").status_code == 404
    M.Lease.query.filter_by(tenant_id=world["A"]["tenant"]).update({"is_active": False})
    db.session.commit()
    assert call().get_json()["reason"] == "No active lease"


def test_gate_ambiguous_plate_denied_and_admin_is_org_scoped(client, auth, world, monkeypatch):
    from extensions import db
    import models as M
    _set_plate(world, "A", "SAME1")
    _set_plate(world, "B", "SAME1")
    twin = M.User(name="Twin", email="twin@test.com", role="tenant", org_id=world["A"]["org"], plate="SAME-1")
    twin.set_password("Passw0rd!long"); db.session.add(twin); db.session.commit()
    H = _garage(client, auth.adminA, world["A"]["prop"], refuse=False)
    r = client.post("/access/check", json={"plate": "SAME1", "confidence": 95}, headers=H)
    assert r.status_code == 409 and r.get_json()["access"] == "denied"
    twin.plate = None; db.session.commit()
    # an admin only ever sees their own organisation's tenants
    ra = client.post("/access/check", json={"plate": "SAME1"}, headers=auth.adminA)
    assert ra.status_code == 200 and ra.get_json().get("user_id") == world["A"]["tenant"]


def test_access_logs_and_unlock_are_admin_only_and_org_scoped(client, auth, world, monkeypatch):
    assert client.post("/relay/unlock", headers=auth.tenantA).status_code == 403
    assert client.post("/access-logs/simulate", headers=auth.tenantA, json={}).status_code == 403
    assert client.get("/access-logs", headers=auth.tenantA).status_code == 403
    assert client.post("/relay/unlock", headers=auth.adminA).status_code == 200
    assert any(l["status"] == "manual unlock" for l in client.get("/access-logs", headers=auth.adminA).get_json())
    assert client.get("/access-logs", headers=auth.adminB).get_json() == []


# ── uploads ──────────────────────────────────────────────────────────────────
def test_upload_validates_content_and_size(client, auth, world, monkeypatch):
    rid = world["A"]["req"]
    post = lambda data, name: client.post(f"/maintenance/{rid}/photos", headers=auth.adminA,
                                          data={"photo": (io.BytesIO(data), name)}, content_type="multipart/form-data")
    assert post(b"<?php system($_GET[1]); ?>", "evil.jpg").status_code == 400      # extension lies
    assert post(b"\x89PNG\r\n\x1a\nrest", "x.exe").status_code == 201               # bytes are what count
    monkeypatch.setattr("uploads.MAX_UPLOAD_BYTES", 100)
    assert post(b"\xff\xd8\xff" + b"0" * 500, "big.jpg").status_code == 413


# ── background jobs ──────────────────────────────────────────────────────────
def test_late_fee_unique_per_invoice_and_job_is_idempotent(app, world):
    from extensions import db
    import models as M
    from late_fees import apply_late_fees
    M.RentInvoice.query.get(world["A"]["inv"]).due_date = date.today() - timedelta(days=20)
    db.session.commit()
    apply_late_fees(app)
    apply_late_fees(app)
    assert M.LateFeeCharge.query.filter_by(invoice_id=world["A"]["inv"]).count() == 1
    dup = M.LateFeeCharge(invoice_id=world["A"]["inv"], tenant_id=world["A"]["tenant"], amount=1)
    db.session.add(dup)
    import pytest, sqlalchemy
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_only_one_process_becomes_scheduler_leader(monkeypatch, tmp_path):
    import scheduler_leader as sl, os, subprocess, sys
    monkeypatch.setenv("RUN_SCHEDULER", "0")
    assert sl.is_scheduler_leader() is False
    # two real processes: exactly one wins the lock
    code = "import os,sys;sys.path.insert(0,'.');os.environ.pop('RUN_SCHEDULER',None);import scheduler_leader as s,time;print(s.is_scheduler_leader());sys.stdout.flush();time.sleep(2)"
    env = {**os.environ, "SCHEDULER_LOCK_FILE": str(tmp_path / "lock")}
    env.pop("RUN_SCHEDULER", None)
    procs = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=env,
                              cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) for _ in range(2)]
    outs = sorted(p.communicate()[0].strip() for p in procs)
    assert outs == ["False", "True"]


# ── lockout / password reset ─────────────────────────────────────────────────
def test_account_lockout_after_repeated_failures(client, world):
    for _ in range(5):
        assert client.post("/auth/login", json={"email": "tenantA@test.com", "password": "bad"}).status_code == 401
    r = client.post("/auth/login", json={"email": "tenantA@test.com", "password": "Passw0rd!long"})
    assert r.status_code == 429 and r.get_json()["code"] == "ACCOUNT_LOCKED" and int(r.headers["Retry-After"]) > 0
    assert client.post("/auth/login", json={"email": "tenantB@test.com", "password": "Passw0rd!long"}).status_code == 200


def test_password_reset_flow_single_use(client, world, monkeypatch):
    sent = []
    monkeypatch.setattr("mailer.send_mail", lambda to, subject, body, **k: sent.append((to, body)) or True)
    assert client.post("/auth/forgot-password", json={"email": "nobody@test.com"}).status_code == 200
    assert not sent                                                           # no account, no email, same answer
    assert client.post("/auth/forgot-password", json={"email": "tenantA@test.com"}).status_code == 200
    token = sent[0][1].split("token=")[1].split()[0]
    assert client.post("/auth/reset-password", json={"token": token, "new_password": "short"}).status_code == 400
    assert client.post("/auth/reset-password", json={"token": "junk", "new_password": "NewPassw0rd!long"}).status_code == 400
    assert client.post("/auth/reset-password", json={"token": token, "new_password": "NewPassw0rd!long"}).status_code == 200
    assert client.post("/auth/reset-password", json={"token": token, "new_password": "Another0ne!long"}).status_code == 400  # used
    assert client.post("/auth/login", json={"email": "tenantA@test.com", "password": "Passw0rd!long"}).status_code == 401
    assert client.post("/auth/login", json={"email": "tenantA@test.com", "password": "NewPassw0rd!long"}).status_code == 200


def test_change_password_needs_current_password(client, auth, world):
    assert client.post("/auth/change-password", headers=auth.adminA, json={"current_password": "x", "new_password": "NewPassw0rd!long"}).status_code == 403
    assert client.post("/auth/change-password", headers=auth.adminA, json={"current_password": "Passw0rd!long", "new_password": "tiny"}).status_code == 400
    assert client.post("/auth/change-password", headers=auth.adminA, json={"current_password": "Passw0rd!long", "new_password": "NewPassw0rd!long"}).status_code == 200
    assert client.get("/dashboard/metrics", headers=auth.adminA).status_code == 401      # this session is revoked


# ── refunds and disputes ─────────────────────────────────────────────────────
def _connect_event(etype, obj, account="acct_A"):
    return json.dumps({"id": "evt_x", "object": "event", "type": etype, "account": account, "data": {"object": obj}}).encode()


def test_refund_reopens_invoice_and_is_idempotent(client, world, monkeypatch):
    import models as M
    inv = world["A"]["inv"]
    _connect(world["A"]["org"], "acct_A")
    monkeypatch.setenv("STRIPE_CONNECT_WEBHOOK_SECRET", "whsec_test")
    send = lambda b: client.post("/payments/connect/webhook", data=b, headers={"Stripe-Signature": _sign(b)})
    paid = _connect_event("checkout.session.completed", {"id": "cs", "payment_status": "paid", "amount_total": 100000,
                                                         "currency": "usd", "metadata": {"invoice_id": str(inv)}})
    send(paid)
    assert M.RentInvoice.query.get(inv).is_paid is True
    refund = _connect_event("charge.refunded", {"id": "ch_1", "amount_refunded": 40000, "metadata": {"invoice_id": str(inv)}})
    assert send(refund).status_code == 200
    assert send(refund).status_code == 200                                     # retried by Stripe
    assert M.RentInvoice.query.get(inv).is_paid is False
    assert sum(p.amount_paid for p in M.PaymentRecord.query.filter_by(invoice_id=inv)) == 600.0
    assert M.Notification.query.filter_by(type="payment").count() == 2          # one alert to each of the org's two admins (manager + owner)
    other = _connect_event("charge.refunded", {"id": "ch_2", "amount_refunded": 100000, "metadata": {"invoice_id": str(inv)}}, account="acct_B")
    send(other)                                                                # wrong account: ignored
    assert sum(p.amount_paid for p in M.PaymentRecord.query.filter_by(invoice_id=inv)) == 600.0


def test_dispute_flags_payment_and_alerts_landlord(client, world, monkeypatch):
    import models as M
    inv = world["A"]["inv"]
    _connect(world["A"]["org"], "acct_A")
    monkeypatch.setenv("STRIPE_CONNECT_WEBHOOK_SECRET", "whsec_test")
    send = lambda b: client.post("/payments/connect/webhook", data=b, headers={"Stripe-Signature": _sign(b)})
    send(_connect_event("checkout.session.completed", {"id": "cs", "payment_status": "paid", "amount_total": 100000,
                                                       "currency": "usd", "metadata": {"invoice_id": str(inv)}}))
    send(_connect_event("charge.dispute.created", {"id": "dp_1", "charge": "ch_1", "amount": 100000, "metadata": {"invoice_id": str(inv)}}))
    assert M.RentInvoice.query.get(inv).is_paid is False
    assert {p.status for p in M.PaymentRecord.query.filter_by(invoice_id=inv, method="stripe")} == {"disputed"}


# ── regression: part-paid checkout and 'closed' status ───────────────────────
def test_part_paid_invoice_checks_out_only_the_remaining_balance(client, auth, world, monkeypatch):
    import stripe
    import models as M
    inv = world["A"]["inv"]
    _connect(world["A"]["org"], "acct_A")
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    calls = []

    class S:
        url, id = "https://co.test/s", "cs_part"
    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(lambda **kw: calls.append(kw) or S()))
    assert client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": inv, "amount_paid": 400}).status_code == 200
    r = client.post("/payments/create-checkout-session", headers=auth.tenantA, json={"invoice_id": inv})
    assert r.status_code == 200 and r.get_json()["amount"] == 600.0
    assert calls[0]["line_items"][0]["price_data"]["unit_amount"] == 60000               # $600, not $1,000
    # the tenant portal shows the same remaining balance
    row = next(i for i in client.get("/portal/invoices", headers=auth.tenantA).get_json() if i["id"] == inv)
    assert row["paid_so_far"] == 400.0 and row["total_due"] == 600.0
    # webhook for that $600 completes the invoice; a retry does not double-record
    monkeypatch.setenv("STRIPE_CONNECT_WEBHOOK_SECRET", "whsec_test")
    body = _connect_event("checkout.session.completed", {"id": "cs_part", "payment_status": "paid", "amount_total": 60000,
                                                         "currency": "usd", "metadata": {"invoice_id": str(inv)}})
    for _ in range(2):
        assert client.post("/payments/connect/webhook", data=body, headers={"Stripe-Signature": _sign(body)}).status_code == 200
    assert M.RentInvoice.query.get(inv).is_paid is True
    assert sorted(p.amount_paid for p in M.PaymentRecord.query.filter_by(invoice_id=inv)) == [400.0, 600.0]


def test_stale_full_price_webhook_for_part_paid_invoice_is_not_accepted(client, world, auth, monkeypatch):
    import models as M
    inv = world["A"]["inv"]
    _connect(world["A"]["org"], "acct_A")
    client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": inv, "amount_paid": 400})
    monkeypatch.setenv("STRIPE_CONNECT_WEBHOOK_SECRET", "whsec_test")
    body = _connect_event("checkout.session.completed", {"id": "cs_old", "payment_status": "paid", "amount_total": 100000,
                                                         "currency": "usd", "metadata": {"invoice_id": str(inv)}})
    client.post("/payments/connect/webhook", data=body, headers={"Stripe-Signature": _sign(body)})
    assert M.PaymentRecord.query.filter_by(invoice_id=inv).count() == 1                  # needs manual review, nothing silently booked


def test_fully_covered_invoice_cannot_start_checkout(client, auth, world, monkeypatch):
    import stripe
    _connect(world["A"]["org"], "acct_A")
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": world["A"]["inv"], "amount_paid": 1000})
    r = client.post("/payments/create-checkout-session", headers=auth.tenantA, json={"invoice_id": world["A"]["inv"]})
    assert r.status_code == 409


@pytest.mark.parametrize("sent,stored", [("closed", "Resolved"), ("Closed", "Resolved"), ("done", "Resolved"), ("resolved", "Resolved"),
                                         ("canceled", "Cancelled"), ("in progress", "In Progress"), ("in_progress", "In Progress"),
                                         ("In Progress", "In Progress"), ("open", "Pending"), ("Pending", "Pending")])
def test_every_status_spelling_is_accepted_everywhere(client, auth, world, sent, stored):
    import models as M
    rid = world["A"]["req"]
    r = client.patch(f"/maintenance/{rid}/status", headers=auth.adminA, json={"status": sent})
    assert r.status_code == 200, (sent, r.get_data(as_text=True))
    assert M.MaintenanceRequest.query.get(rid).status == stored
    r2 = client.put(f"/maintenance/{rid}", headers=auth.adminA, json={"status": sent})
    assert r2.status_code == 200 and M.MaintenanceRequest.query.get(rid).status == stored
    assert any(i["id"] == rid for i in client.get(f"/maintenance?status={sent}", headers=auth.adminA).get_json())


def test_unknown_status_is_still_rejected(client, auth, world):
    rid = world["A"]["req"]
    assert client.patch(f"/maintenance/{rid}/status", headers=auth.adminA, json={"status": "banana"}).status_code == 400
    assert client.put(f"/maintenance/{rid}", headers=auth.adminA, json={"status": "banana"}).status_code == 400
    assert client.get("/maintenance?status=banana", headers=auth.adminA).status_code == 400
