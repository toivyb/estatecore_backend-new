import io
from datetime import date, timedelta

from tests.conftest import PDF, login, sign_lease


def _setup(client, h, rent=1000):
    pid = client.post("/properties", json={"name": "Lease Co", "units": 1, "monthly_rent": rent}, headers=h).get_json()["id"]
    unit = client.get(f"/properties/{pid}/units", headers=h).get_json()[0]
    t = client.post("/tenants", json={"name": "Lee", "email": "lee@t.com", "password": "Passw0rd!long", "plate": "LEE 123"}, headers=h).get_json()
    return pid, unit, t


def test_tenant_cannot_move_in_without_a_signed_lease(client, world, auth, app):
    import models as M
    h = auth.adminA
    pid, unit, t = _setup(client, h)
    r = client.post(f"/units/{unit['id']}/assign", json={"tenant_id": t["id"], "start_date": (date.today() - timedelta(days=40)).isoformat()}, headers=h)
    lid = r.get_json()["lease_id"]
    assert r.get_json()["reserved"] and not r.get_json()["occupied"]
    # not active => no billing, no gate access
    assert M.Lease.query.get(lid).is_active is False
    client.post("/invoices/generate", json={}, headers=h)
    assert M.RentInvoice.query.filter_by(tenant_id=t["id"], kind="rent").count() == 0
    # can't force it active, can't hand the unit to someone else
    assert client.patch(f"/leases/{lid}", json={"is_active": True}, headers=h).get_json()["code"] == "SIGNED_LEASE_REQUIRED"
    other = client.post("/tenants", json={"name": "Kim", "email": "kim@t.com", "password": "Passw0rd!long"}, headers=h).get_json()
    assert client.post(f"/units/{unit['id']}/assign", json={"tenant_id": other["id"]}, headers=h).get_json()["code"] == "UNIT_RESERVED"
    # a non-document is refused; a real PDF activates the lease
    bad = client.post(f"/leases/{lid}/document", data={"file": (io.BytesIO(b"hello"), "x.pdf")}, headers=h, content_type="multipart/form-data")
    assert bad.status_code == 400
    out = sign_lease(client, h, lid)
    assert out["status"] == "active" and out["signed"] is True
    assert client.get(f"/properties/{pid}/units", headers=h).get_json()[0]["occupied"] is True
    client.post("/invoices/generate", json={}, headers=h)
    assert M.RentInvoice.query.filter_by(tenant_id=t["id"], kind="rent").count() == 1
    doc = client.get(f"/leases/{lid}/document", headers=h).get_json()
    assert doc["url"] and "?t=" in doc["url"]
    assert client.get(doc["url"].replace("http://localhost", "")).status_code == 200          # signed link serves the file


def test_lease_documents_are_org_isolated(client, world, auth):
    h = auth.adminA
    pid, unit, t = _setup(client, h)
    lid = client.post(f"/units/{unit['id']}/assign", json={"tenant_id": t["id"]}, headers=h).get_json()["lease_id"]
    r = client.post(f"/leases/{lid}/document", data={"file": (io.BytesIO(PDF), "l.pdf")}, headers=auth.adminB, content_type="multipart/form-data")
    assert r.status_code == 404


def test_invoice_status_partial_late_and_pay_ahead(client, world, auth, app):
    import models as M
    from extensions import db
    A = world["A"]
    inv = M.RentInvoice.query.get(A["inv"])
    inv.due_date = date.today() - timedelta(days=10)
    db.session.commit()
    rows = client.get("/portal/invoices", headers=auth.tenantA).get_json()
    row = [r for r in rows if r["id"] == A["inv"]][0]
    assert row["status"] == "late" and row["days_late"] == 10 and row["balance"] > 0
    # a part-payment claim is accepted, confirmed by admin, and the invoice stays LATE (not paid)
    r = client.post(f"/portal/pay/{A['inv']}", headers=auth.tenantA, json={"amount": 100, "method": "cash"})
    assert r.status_code == 201
    pid = r.get_json()["payment_id"]
    assert client.post(f"/payments/{pid}/confirm", headers=auth.adminA, json={"action": "confirm"}).status_code == 200
    row = [r for r in client.get("/portal/invoices", headers=auth.tenantA).get_json() if r["id"] == A["inv"]][0]
    assert row["status"] == "late" and row["paid_so_far"] == 100 and row["is_paid"] is False
    tenants = client.get("/tenants", headers=auth.adminA).get_json()
    assert [x for x in tenants if x["id"] == A["tenant"]][0]["rent_status"] == "late"
    # paying the remainder clears it
    rest = row["balance"]
    r = client.post(f"/portal/pay/{A['inv']}", headers=auth.tenantA, json={"amount": rest, "method": "cash"})
    client.post(f"/payments/{r.get_json()['payment_id']}/confirm", headers=auth.adminA, json={"action": "confirm"})
    row = [r for r in client.get("/portal/invoices", headers=auth.tenantA).get_json() if r["id"] == A["inv"]][0]
    assert row["status"] == "paid"
    # pay ahead: next month's invoice appears as 'upcoming' and can be paid early
    out = client.post("/portal/invoices/upcoming", headers=auth.tenantA).get_json()
    assert out["created"] == 1, out
    again = client.post("/portal/invoices/upcoming", headers=auth.tenantA).get_json()
    assert again["created"] == 0
