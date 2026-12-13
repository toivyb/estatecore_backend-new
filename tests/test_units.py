from tests.conftest import sign_lease
from tests.conftest import login


def _prop(client, h, **kw):
    body = {"name": "Maple Court", "address": "5 Oak St", "units": 3, "monthly_rent": 1200}
    body.update(kw)
    r = client.post("/properties", json=body, headers=h)
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.get_json()


def test_property_gets_numbered_units_with_rent(client, world, auth):
    p = _prop(client, auth.adminA)
    assert p["units"] == 3 and p["min_rent"] == 1200 == p["max_rent"] and p["occupied_units"] == 0
    units = client.get(f"/properties/{p['id']}/units", headers=auth.adminA).get_json()
    assert [u["unit_number"] for u in units] == ["1", "2", "3"]
    assert all(u["monthly_rent"] == 1200 and not u["occupied"] for u in units)


def test_add_edit_remove_units_and_pricing(client, world, auth):
    h = auth.adminA
    pid = _prop(client, h)["id"]
    r = client.post(f"/properties/{pid}/units", json={"unit_number": "PH1", "monthly_rent": 3000, "bedrooms": 3}, headers=h)
    assert r.status_code == 201 and r.get_json()[0]["monthly_rent"] == 3000
    assert client.post(f"/properties/{pid}/units", json={"unit_number": "PH1", "monthly_rent": 1}, headers=h).status_code == 409
    more = client.post(f"/properties/{pid}/units", json={"count": 2, "monthly_rent": 900}, headers=h).get_json()
    assert [u["unit_number"] for u in more] == ["4", "5"]            # numbering continues
    uid = more[0]["id"]
    assert client.put(f"/units/{uid}", json={"monthly_rent": 950}, headers=h).get_json()["monthly_rent"] == 950
    assert client.delete(f"/units/{uid}", headers=h).status_code == 200
    props = client.get("/properties", headers=h).get_json()
    assert [p for p in props if p["id"] == pid][0]["units"] == 5      # 3 + PH1 + 1 remaining of the two


def test_tenant_affiliated_with_property_unit_and_rent(client, world, auth):
    h = auth.adminA
    pid = _prop(client, h)["id"]
    u1 = client.get(f"/properties/{pid}/units", headers=h).get_json()[0]
    client.put(f"/units/{u1['id']}", json={"monthly_rent": 1350}, headers=h)
    r = client.post("/tenants", json={"name": "Sam", "email": "sam@test.com", "password": "Passw0rd!long",
                                      "unit_id": u1["id"]}, headers=h)
    assert r.status_code == 201, r.get_data(as_text=True)
    t = r.get_json()
    assert (t["property_id"], t["unit_number"], t["monthly_rent"]) == (pid, "1", 1350.0)
    assert t["property_name"] == "Maple Court"
    listed = [x for x in client.get("/tenants", headers=h).get_json() if x["id"] == t["id"]][0]
    assert listed["unit_number"] == "1" and listed["property_id"] == pid
    assert t["lease_status"] == "awaiting_signature"
    units = client.get(f"/properties/{pid}/units", headers=h).get_json()
    assert units[0]["reserved"] and not units[0]["occupied"]          # reserved, not moved in
    sign_lease(client, h, t["lease_id"])
    units = client.get(f"/properties/{pid}/units", headers=h).get_json()
    assert units[0]["occupied"] and units[0]["tenant_name"] == "Sam"
    assert client.get("/properties", headers=h).get_json()[-1]["occupied_units"] >= 1
    # occupied: can't double-assign, can't delete, can't rename
    other = client.post("/tenants", json={"name": "Kim", "email": "kim@test.com", "password": "Passw0rd!long"}, headers=h).get_json()
    assert client.post(f"/units/{u1['id']}/assign", json={"tenant_id": other["id"]}, headers=h).status_code == 409
    assert client.delete(f"/units/{u1['id']}", headers=h).status_code == 409
    assert client.put(f"/units/{u1['id']}", json={"unit_number": "9"}, headers=h).status_code == 409
    # move out, then the next tenant can take it at the unit's rent
    assert client.post(f"/units/{u1['id']}/unassign", headers=h).get_json()["occupied"] is False
    r = client.post(f"/units/{u1['id']}/assign", json={"tenant_id": other["id"]}, headers=h)
    assert r.status_code == 201 and r.get_json()["reserved"] is True
    sign_lease(client, h, r.get_json()["lease_id"])
    assert client.get(f"/properties/{pid}/units", headers=h).get_json()[0]["lease_rent"] == 1350.0


def test_assign_needs_a_rent_and_units_are_org_isolated(client, world, auth):
    pid = _prop(client, auth.adminA, monthly_rent=0)["id"]
    u = client.get(f"/properties/{pid}/units", headers=auth.adminA).get_json()[0]
    assert client.post(f"/units/{u['id']}/assign", json={"tenant_id": world["A"]["tenant"]}, headers=auth.adminA).status_code == 400
    assert client.post(f"/units/{u['id']}/assign", json={"tenant_id": world["A"]["tenant"], "monthly_rent": 800},
                       headers=auth.adminA).status_code == 201
    # another organisation can't see or touch them
    assert client.get(f"/properties/{pid}/units", headers=auth.adminB).status_code == 404
    assert client.put(f"/units/{u['id']}", json={"monthly_rent": 1}, headers=auth.adminB).status_code == 404
    assert client.post(f"/units/{u['id']}/unassign", headers=auth.adminB).status_code == 404
