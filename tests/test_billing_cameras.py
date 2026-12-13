from tests.conftest import sign_lease
from datetime import date, timedelta
from tests.conftest import login


def test_monthly_invoices_are_generated_once_and_only_when_due(client, world, auth, app):
    from billing import generate_monthly_invoices, due_date_for
    from extensions import db
    import models as M
    h = auth.adminA
    pid = client.post("/properties", json={"name": "P", "units": 1, "monthly_rent": 1000}, headers=h).get_json()["id"]
    unit = client.get(f"/properties/{pid}/units", headers=h).get_json()[0]
    t = client.post("/tenants", json={"name": "Sam", "email": "sam@t.com", "password": "Passw0rd!long"}, headers=h).get_json()
    start = date.today().replace(day=1) - timedelta(days=40)
    r = client.post(f"/units/{unit['id']}/assign", json={"tenant_id": t["id"], "start_date": start.isoformat()}, headers=h)
    assert r.status_code == 201
    sign_lease(client, h, r.get_json()["lease_id"])
    before = M.RentInvoice.query.filter_by(tenant_id=t["id"]).count()
    r1 = client.post("/invoices/generate", json={}, headers=h).get_json()
    assert r1["created"] >= 1
    r2 = client.post("/invoices/generate", json={}, headers=h).get_json()
    assert r2["created"] == 0 and r2["skipped_existing"] >= 1          # idempotent
    invs = M.RentInvoice.query.filter_by(tenant_id=t["id"]).all()
    assert len(invs) == before + 1 and invs[-1].amount_due == 1000.0
    due = due_date_for(date.today().replace(day=1))
    if date.today() > due:      # billed after the due date: the tenant gets a few days rather than an instant late bill
        from billing import LATE_BILL_DAYS
        from calendar import monthrange
        last = date.today().replace(day=monthrange(date.today().year, date.today().month)[1])
        due = min(date.today() + timedelta(days=LATE_BILL_DAYS), last)
    assert invs[-1].due_date == due
    # a lease that starts after this month's due date is not billed until next month
    t2 = client.post("/tenants", json={"name": "Kim", "email": "kim@t.com", "password": "Passw0rd!long"}, headers=h).get_json()
    u2 = client.post(f"/properties/{pid}/units", json={"unit_number": "2", "monthly_rent": 800}, headers=h).get_json()[0]
    r = client.post(f"/units/{u2['id']}/assign", json={"tenant_id": t2["id"], "start_date": (date.today() + timedelta(days=5)).isoformat()}, headers=h)
    sign_lease(client, h, r.get_json()["lease_id"])
    client.post("/invoices/generate", json={}, headers=h)
    assert M.RentInvoice.query.filter_by(tenant_id=t2["id"], kind="rent").count() == 0
    # ...only the move-in charges made when the lease was prepared: deposit + first month's rent
    assert sorted(i.kind for i in M.RentInvoice.query.filter_by(tenant_id=t2["id"]).all()) == ["deposit", "first_month"]
    assert client.post("/invoices/generate", json={"month": "nope"}, headers=h).status_code == 400


def test_shadow_org_is_not_invoiced(client, world, auth):
    assert client.put("/integrations/mode", json={"mode": "shadow"}, headers=auth.adminA).status_code == 403   # managers can't flip it
    assert client.put("/integrations/mode", json={"mode": "shadow"}, headers=auth.ownerA).status_code == 200
    assert client.post("/invoices/generate", json={}, headers=auth.adminA).status_code == 409


def test_add_camera_to_property_and_remove(client, world, auth):
    h = auth.adminA
    A, B = world["A"], world["B"]
    r = client.post("/camera/cameras", json={"property_id": A["prop"], "name": "Lobby", "location": "Front door",
                                             "zone_type": "entrance"}, headers=h)
    assert r.status_code == 201, r.get_data(as_text=True)
    cam = r.get_json()
    assert cam["property_id"] == A["prop"]
    cams = client.get("/camera/cameras", headers=h).get_json()
    assert any(c["id"] == cam["id"] and c["property_id"] == A["prop"] for c in cams)
    assert client.post("/camera/cameras", json={"property_id": B["prop"], "name": "x"}, headers=h).status_code == 400   # not their property
    assert client.post("/camera/cameras", json={"name": "x"}, headers=h).status_code == 400                             # property required
    assert client.post("/camera/cameras", json={"property_id": A["prop"], "name": "x", "zone_type": "bogus"}, headers=h).status_code == 400
    assert client.delete(f"/camera/cameras/{cam['id']}", headers=h).status_code == 200
    assert client.delete(f"/camera/cameras/{cam['id']}", headers=h).status_code == 404
