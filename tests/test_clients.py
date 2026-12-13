from datetime import date
from tests.conftest import login


def test_clients_only_for_platform_admin(client, auth):
    assert client.get("/clients", headers=auth.root).status_code == 200
    for h in (auth.ownerA, auth.adminA, auth.tenantA):
        assert client.get("/clients", headers=h).status_code == 403
        assert client.post("/clients", headers=h, json={"name": "X"}).status_code == 403


def test_create_client_with_owner_then_add_property_and_tenant(client, auth, world):
    r = client.post("/clients", headers=auth.root, json={"name": "Acme Realty", "owner_name": "Pat Owner",
                                                          "owner_email": "pat@acme.test", "owner_password": "Long-enough-pass1"})
    assert r.status_code == 201, r.get_data(as_text=True)
    cid = r.get_json()["id"]
    assert client.post("/clients", headers=auth.root, json={"name": "Dup", "owner_email": "pat@acme.test",
                                                             "owner_password": "Long-enough-pass1"}).status_code == 409
    assert client.post("/clients", headers=auth.root, json={"name": "Weak", "owner_email": "w@a.test", "owner_password": "short"}).status_code == 400

    p = client.post("/properties", headers=auth.root, json={"name": "Acme Tower", "units": 2, "monthly_rent": 900, "client_id": cid})
    assert p.status_code == 201
    pid = p.get_json()["id"]
    units = client.get(f"/properties/{pid}/units", headers=auth.root).get_json()
    t = client.post("/tenants", headers=auth.root, json={"name": "Tia", "email": "tia@acme.test", "password": "Long-enough-pass1",
                                                          "unit_id": units[0]["id"], "client_id": cid})
    assert t.status_code == 201, t.get_data(as_text=True)

    d = client.get(f"/clients/{cid}", headers=auth.root).get_json()
    assert [x["name"] for x in d["property_list"]] == ["Acme Tower"]
    assert d["tenant_list"][0]["name"] == "Tia" and d["tenant_list"][0]["unit_number"]
    assert d["owners"][0]["email"] == "pat@acme.test"

    # the new client's owner sees only their own data, not the other customers'
    h = login(client, "pat@acme.test", "Long-enough-pass1")
    names = [x["name"] for x in client.get("/properties", headers=h).get_json()]
    assert names == ["Acme Tower"]
    # and other customers' owners cannot see this client
    assert "Acme Tower" not in [x["name"] for x in client.get("/properties", headers=auth.ownerA).get_json()]

    # rename + owner password reset signs the owner out
    assert client.patch(f"/clients/{cid}", headers=auth.root, json={"name": "Acme Realty LLC", "owner_password": "Another-long-pass2"}).status_code == 200
    assert client.get("/properties", headers=h).status_code == 401
    login(client, "pat@acme.test", "Another-long-pass2")


def test_platform_admin_write_to_unknown_client_is_404(client, auth):
    assert client.post("/properties", headers=auth.root, json={"name": "Ghost", "client_id": 99999}).status_code == 404


def test_payment_without_invoice_creates_one(client, auth, world):
    from extensions import db
    import models as M
    tid = world["A"]["tenant"]
    M.RentInvoice.query.filter_by(tenant_id=tid).delete()
    db.session.commit()
    r = client.post(f"/tenants/{tid}/payments", headers=auth.adminA, json={"amount": 250, "method": "cash"})
    assert r.status_code == 201, r.get_data(as_text=True)
    assert r.get_json()["invoice_paid"] is True
    h = client.get(f"/tenants/{tid}/payments", headers=auth.adminA).get_json()
    assert h[0]["amount_paid"] == 250


def test_payment_for_tenant_without_lease_explains(client, auth, world):
    from extensions import db
    import models as M
    t = M.User(name="NoLease", email="nl@test.com", role="tenant", org_id=world["A"]["org"])
    t.set_password("Passw0rd!long"); db.session.add(t); db.session.commit()
    r = client.post(f"/tenants/{t.id}/payments", headers=auth.adminA, json={"amount": 100})
    assert r.status_code == 400 and "no lease" in r.get_json()["error"]
