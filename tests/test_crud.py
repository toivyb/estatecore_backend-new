from tests.conftest import login


def test_first_admin_without_org_can_add_and_remove(client, world):
    h = login(client, "root@test.com")
    r = client.post("/properties", json={"name": "Maple Court", "address": "5 Oak St", "units": 6}, headers=h)
    assert r.status_code == 201, r.get_data(as_text=True)
    pid, org = r.get_json()["id"], r.get_json()["org_id"]
    assert org is not None                       # attached to a real organisation, not orphaned
    r = client.post("/tenants", json={"name": "Sam", "email": "sam@test.com", "password": "Passw0rd!long"}, headers=h)
    assert r.status_code == 201 and r.get_json()["org_id"] == org
    tid = r.get_json()["id"]
    assert client.delete(f"/tenants/{tid}", headers=h).status_code == 200
    assert client.delete(f"/properties/{pid}", headers=h).status_code == 200


def test_delete_property_and_tenant_that_have_history(client, world, auth):
    A = world["A"]
    r = client.delete(f"/tenants/{A['tenant']}", headers=auth.adminA)
    assert r.status_code == 409, r.get_data(as_text=True)      # history is protected, never a 500
    r = client.delete(f"/properties/{A['prop']}", headers=auth.adminA)
    assert r.status_code == 409, r.get_data(as_text=True)
