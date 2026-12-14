"""Security deposit + first month's rent due at signing; announcements that really go out; clients tree."""
import os
from datetime import date, timedelta

from tests.conftest import login, sign_lease

PW = "Passw0rd!long"


def _unit(client, h, rent=1200, name="Elm House"):
    pid = client.post("/properties", json={"name": name, "units": 1, "monthly_rent": rent}, headers=h).get_json()["id"]
    return pid, client.get(f"/properties/{pid}/units", headers=h).get_json()[0]


def _bills(tid):
    import models as M
    return {i.kind: i for i in M.RentInvoice.query.filter_by(tenant_id=tid).all()}


def test_deposit_and_first_month_are_due_at_signing(client, world, auth):
    import models as M
    h = auth.adminA
    pid, unit = _unit(client, h)
    start = date.today().replace(day=1)
    t = client.post("/tenants", headers=h, json={"name": "Ana", "email": "ana@t.com", "password": PW, "unit_id": unit["id"],
                                                 "start_date": start.isoformat(), "phone": "+1 555 010 2000"}).get_json()
    assert t["phone"] == "+1 555 010 2000"
    b = _bills(t["id"])
    assert set(b) == {"deposit", "first_month"}
    assert b["deposit"].amount_due == 1200 and b["first_month"].amount_due == 1200       # deposit defaults to one month
    assert b["first_month"].description.startswith("First month's rent")
    # backdate them: still not "late" while the lease waits for its signature, and never a late fee
    for i in b.values():
        i.due_date = date.today() - timedelta(days=9)
    from extensions import db
    db.session.commit()
    tenant = client.get(f"/tenants/{t['id']}", headers=h).get_json()
    assert tenant["rent_status"] == "due_at_signing" and tenant["balance"] == 2400
    from late_fees import apply_late_fees
    apply_late_fees()
    assert M.LateFeeCharge.query.filter_by(tenant_id=t["id"]).count() == 0
    rows = client.get(f"/invoices?tenant_id={t['id']}", headers=h).get_json()
    assert {r["status"] for r in rows} == {"due_at_signing"} and {r["description"] for r in rows} >= {"Security deposit"}

    # one payment covers both, deposit first
    r = client.post(f"/tenants/{t['id']}/payments", headers=h, json={"amount": 2400, "method": "cash"})
    assert r.status_code == 201, r.get_data(as_text=True)
    out = r.get_json()
    assert [a["amount"] for a in out["applied"]] == [1200, 1200] and out["still_owed"] == 0
    assert all(i.is_paid for i in _bills(t["id"]).values())

    # signed: the monthly run does not bill the first month again, but bills the next one
    lease_id = M.Lease.query.filter_by(tenant_id=t["id"]).first().id
    sign_lease(client, h, lease_id)
    from billing import generate_monthly_invoices
    generate_monthly_invoices(org_id=world["A"]["org"], tenant_id=t["id"])
    assert "rent" not in _bills(t["id"])
    nxt = (start + timedelta(days=32)).replace(day=1)
    generate_monthly_invoices(month=nxt, org_id=world["A"]["org"], tenant_id=t["id"])
    assert _bills(t["id"])["rent"].amount_due == 1200


def test_unpaid_move_in_charges_are_due_on_signing_day(client, world, auth):
    import models as M
    h = auth.adminA
    _, unit = _unit(client, h)
    t = client.post("/tenants", headers=h, json={"name": "Bo", "email": "bo@t.com", "password": PW, "unit_id": unit["id"],
                                                 "deposit_amount": 500}).get_json()
    b = _bills(t["id"])
    assert b["deposit"].amount_due == 500
    from extensions import db
    for i in b.values():
        i.due_date = date.today() - timedelta(days=5)
    db.session.commit()
    sign_lease(client, h, M.Lease.query.filter_by(tenant_id=t["id"]).first().id)
    assert all(i.due_date == date.today() for i in _bills(t["id"]).values())
    assert client.get(f"/tenants/{t['id']}", headers=h).get_json()["rent_status"] == "due_soon"


def test_no_move_in_charges_when_asked_and_cleanup_on_cancel(client, world, auth):
    import models as M
    h = auth.adminA
    _, unit = _unit(client, h)
    t = client.post("/tenants", headers=h, json={"name": "Cy", "email": "cy@t.com", "password": PW, "unit_id": unit["id"],
                                                 "move_in_charges": False}).get_json()
    assert _bills(t["id"]) == {}
    _, u2 = _unit(client, h, name="Oak")
    t2 = client.post("/tenants", headers=h, json={"name": "Di", "email": "di@t.com", "password": PW, "unit_id": u2["id"],
                                                  "deposit_amount": 0}).get_json()
    assert set(_bills(t2["id"])) == {"first_month"}
    # rent changed before signing: the charge follows
    lid = M.Lease.query.filter_by(tenant_id=t2["id"]).first().id
    assert client.patch(f"/leases/{lid}", headers=h, json={"monthly_rent": 1300, "deposit_amount": 650}).status_code == 200
    assert _bills(t2["id"])["first_month"].amount_due == 1300
    # the reservation is cancelled: the unpaid move-in charge goes away
    assert client.post(f"/units/{u2['id']}/unassign", headers=h).status_code == 200
    assert _bills(t2["id"]) == {}


def test_payment_beyond_open_bills_is_kept_as_paid_in_advance(client, world, auth):
    h = auth.adminA
    tid = world["A"]["tenant"]                     # has one $1000 rent bill open
    r = client.post(f"/tenants/{tid}/payments", headers=h, json={"amount": 1500, "method": "bank_transfer"}).get_json()
    assert [a["amount"] for a in r["applied"]] == [1000, 500] and r["applied"][1]["description"] == "Credit (paid ahead)" and r["credit"] == 500


class _FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, u, p):
        pass

    def send_message(self, msg):
        _FakeSMTP.sent.append(msg["To"])


def test_broadcast_goes_out_by_email_and_says_so(client, world, auth, monkeypatch):
    import smtplib
    import models as M
    r = client.post("/messages/broadcast", json={"title": "Water off", "body": "Tuesday 9-11"}, headers=auth.ownerA).get_json()
    assert r["recipients"] == 1 and r["delivery"]["email"] == 0 and "Email isn't set up" in r["msg"]
    assert M.Notification.query.filter_by(user_id=world["A"]["tenant"], title="Water off").count() == 1

    monkeypatch.setenv("SMTP_HOST", "mail.example.test")
    monkeypatch.setenv("MAIL_FROM", "office@example.test")
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)
    _FakeSMTP.sent = []
    r = client.post("/messages/broadcast", json={"title": "Water off", "body": "Tuesday 9-11"}, headers=auth.ownerA).get_json()
    assert r["delivery"]["email"] == 1 and "1 by email" in r["msg"] and _FakeSMTP.sent == ["tenantA@test.com"]


def test_operator_broadcast_to_one_client(client, world, auth):
    import models as M
    nb = M.Notification.query.filter_by(user_id=world["B"]["tenant"]).count()
    r = client.post("/messages/broadcast", json={"title": "Hi A", "body": "x", "client_id": world["A"]["org"]}, headers=auth.root)
    assert r.status_code == 201 and r.get_json()["recipients"] == 1
    assert M.Notification.query.filter_by(user_id=world["B"]["tenant"]).count() == nb
    assert client.post("/messages/broadcast", json={"title": "x", "body": "y", "client_id": world["B"]["org"]}, headers=auth.ownerA).status_code == 403
    assert client.post("/messages/broadcast", json={"title": "x", "body": "y", "client_id": 9999}, headers=auth.root).status_code == 404


def test_tenant_sees_announcements_in_the_app(client, world, auth):
    client.post("/messages/broadcast", json={"title": "Pool opens", "body": "Saturday"}, headers=auth.ownerA)
    rows = client.get("/notifications", headers=auth.tenantA).get_json()
    assert any(n["title"] == "Pool opens" and not n["is_read"] for n in rows)


def test_client_shows_tenants_under_each_building(client, world, auth):
    c = client.get(f"/clients/{world['A']['org']}", headers=auth.root).get_json()
    b = next(p for p in c["property_list"] if p["id"] == world["A"]["prop"])
    assert [t["name"] for t in b["tenants"]] == ["Tenant A"] and b["occupied"] == 1
    assert b["tenants"][0]["rent_status"] == "late"


def test_clients_use_the_operators_email_and_whatsapp_template(client, world, auth, monkeypatch):
    import smtplib
    import requests
    from extensions import db
    import models as M
    # the operator saves email + WhatsApp (Meta, with a template) in Settings
    import settings_routes
    monkeypatch.setattr(settings_routes, "check_public_host", lambda h: None)       # no DNS in tests
    assert client.put("/settings/email", headers=auth.root, json={"password": "Passw0rd!long", "smtp_host": "smtp.gmail.com", "smtp_port": 587,
                      "smtp_user": "u", "smtp_password": "p", "mail_from": "office@example.com"}).status_code == 200
    r = client.put("/settings/whatsapp", headers=auth.root, json={"password": "Passw0rd!long", "provider": "meta", "meta_phone_id": "123", "token": "tok",
                   "wa_template": "tenant_notice", "wa_template_lang": "en_US"})
    assert r.status_code == 200 and r.get_json()["whatsapp"]["wa_template"] == "tenant_notice"
    assert client.put("/settings/whatsapp", headers=auth.root, json={"password": "Passw0rd!long", "provider": "meta", "meta_phone_id": "1", "wa_template": "Bad Name!"}).status_code == 400
    t = M.User.query.get(world["A"]["tenant"]); t.phone = "+1 555 010 9999"; db.session.commit()
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)
    _FakeSMTP.sent = []
    calls = []

    class R:
        status_code = 200
        def json(self):
            return {}
    monkeypatch.setattr(requests, "post", lambda url, **kw: (calls.append((url, kw)), R())[1])
    out = client.post("/messages/broadcast", headers=auth.root, json={"title": "Fire drill", "body": "Friday\n10am", "client_id": world["A"]["org"]}).get_json()
    assert out["delivery"]["email"] == 1 and out["delivery"]["whatsapp"] == 1 and out["delivery"]["unreached"] == 0
    body = calls[0][1]["json"]
    assert body["type"] == "template" and body["template"]["name"] == "tenant_notice"
    assert "\n" not in body["template"]["components"][0]["parameters"][0]["text"]


def test_scheduler_leader_lock_works_without_fcntl(monkeypatch, tmp_path):
    """On Windows there is no fcntl: the first process must still become the leader, a second must not."""
    import builtins
    import importlib
    import sys
    import types
    import scheduler_leader as sl
    monkeypatch.setenv("SCHEDULER_LOCK_FILE", str(tmp_path / "lock"))
    monkeypatch.delenv("RUN_SCHEDULER", raising=False)
    real_import = builtins.__import__
    held = set()

    def fake_locking(fd, mode, n):
        key = os.path.realpath(str(tmp_path / "lock"))
        if key in held:
            raise OSError("locked")
        held.add(key)
    fake = types.SimpleNamespace(LK_NBLCK=2, locking=fake_locking)

    def no_fcntl(name, *a, **k):
        if name == "fcntl":
            raise ImportError("no fcntl here")
        if name == "msvcrt":
            return fake
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_fcntl)
    monkeypatch.setattr(sl, "_lock_fd", None)
    assert sl.is_scheduler_leader() is True          # first process leads
    monkeypatch.setattr(sl, "_lock_fd", None)        # pretend to be a second process
    assert sl.is_scheduler_leader() is False


def test_rent_billed_after_its_due_date_is_not_instantly_late(client, world, auth):
    import models as M
    from billing import generate_monthly_invoices, due_date_for
    from extensions import db
    tid = world["A"]["tenant"]
    M.RentInvoice.query.filter_by(tenant_id=tid).delete(); db.session.commit()
    generate_monthly_invoices(org_id=world["A"]["org"], tenant_id=tid)
    inv = M.RentInvoice.query.filter_by(tenant_id=tid, kind="rent").one()
    if date.today() > due_date_for(date.today().replace(day=1)):
        assert inv.due_date > date.today()
    from late_fees import apply_late_fees
    apply_late_fees()
    assert M.LateFeeCharge.query.filter_by(invoice_id=inv.id).count() == 0
