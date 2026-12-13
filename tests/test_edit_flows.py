from tests.conftest import login


def _mk(client, h, email, plate=None):
    body = {"name": "T " + email, "email": email, "password": "Passw0rd!long"}
    if plate:
        body["plate"] = plate
    return client.post("/tenants", json=body, headers=h)


def test_duplicate_plate_is_rejected(client, world):
    h = login(client, "root@test.com")
    assert _mk(client, h, "a@test.com", "ABC 123").status_code == 201
    r = _mk(client, h, "b@test.com", "abc-123")          # same plate, different spelling
    assert r.status_code == 409 and r.get_json()["code"] == "PLATE_TAKEN"
    b = _mk(client, h, "c@test.com", "XYZ999").get_json()["id"]
    assert client.put(f"/tenants/{b}", json={"plate": "ABC123"}, headers=h).status_code == 409
    assert client.put(f"/tenants/{b}", json={"plate": "XYZ 999"}, headers=h).status_code == 200   # own plate is fine
    assert client.put(f"/tenants/{b}", json={"plate": ""}, headers=h).get_json()["plate"] is None


def test_edit_property_and_end_lease(client, world):
    h = login(client, "root@test.com")
    pid = client.post("/properties", json={"name": "Elm", "address": "1 A St", "units": 2, "monthly_rent": 900}, headers=h).get_json()["id"]
    r = client.put(f"/properties/{pid}", json={"name": "Elm Court", "address": "2 B St"}, headers=h)
    assert r.status_code == 200 and r.get_json()["name"] == "Elm Court"
    tid = _mk(client, h, "d@test.com").get_json()["id"]
    unit = client.get(f"/properties/{pid}/units", headers=h).get_json()[0]
    lease = client.post("/leases", json={"tenant_id": tid, "property_id": pid, "unit_number": unit["unit_number"], "start_date": "2026-01-01"}, headers=h)
    assert lease.status_code == 201 and lease.get_json()["monthly_rent"] == 900
    lid = lease.get_json()["id"]
    assert client.patch(f"/leases/{lid}", json={"monthly_rent": 950, "end_date": "2026-12-31"}, headers=h).get_json()["monthly_rent"] == 950
    assert client.delete(f"/leases/{lid}", headers=h).status_code == 200
    vac = [u for u in client.get(f"/properties/{pid}/units", headers=h).get_json() if u["id"] == unit["id"]][0]
    assert vac["occupied"] is False
    m = client.post("/maintenance", json={"tenant_id": tid, "property_id": pid, "title": "Leak"}, headers=h)
    assert m.status_code == 201
