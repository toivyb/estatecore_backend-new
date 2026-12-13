from tests.conftest import login

PW = "Passw0rd!long"


def _two_properties(client, h):
    p1 = client.post("/properties", json={"name": "North", "units": 1, "monthly_rent": 900}, headers=h).get_json()["id"]
    p2 = client.post("/properties", json={"name": "South", "units": 1, "monthly_rent": 950}, headers=h).get_json()["id"]
    out = []
    for pid, n in ((p1, "n"), (p2, "s")):
        t = client.post("/tenants", json={"name": f"Ten {n}", "email": f"{n}@t.com", "password": PW}, headers=h).get_json()
        unit = client.get(f"/properties/{pid}/units", headers=h).get_json()[0]
        from tests.conftest import sign_lease
        a = client.post(f"/units/{unit['id']}/assign", json={"tenant_id": t["id"]}, headers=h).get_json()
        sign_lease(client, h, a["lease_id"])
        out.append((pid, t["id"], unit["id"]))
    return out


def test_manager_sees_only_assigned_properties(client, world):
    root = login(client, "root@test.com")
    (p1, t1, u1), (p2, t2, u2) = _two_properties(client, root)
    r = client.post("/users", json={"name": "Mia", "email": "mia@t.com", "password": PW, "role": "property_manager",
                                    "property_ids": [p1]}, headers=root)
    assert r.status_code == 201 and r.get_json()["property_ids"] == [p1] and r.get_json()["all_properties"] is False
    mia = login(client, "mia@t.com")
    assert [p["id"] for p in client.get("/properties", headers=mia).get_json()] == [p1]
    assert [t["id"] for t in client.get("/tenants", headers=mia).get_json()] == [t1]
    assert client.get(f"/properties/{p2}", headers=mia).status_code == 404
    assert client.get(f"/properties/{p2}/units", headers=mia).status_code == 404
    assert client.get(f"/tenants/{t2}", headers=mia).status_code == 404
    assert client.post(f"/units/{u2}/unassign", headers=mia).status_code == 404
    # can't create a lease or maintenance request at the other property
    assert client.post("/leases", json={"tenant_id": t1, "property_id": p2, "monthly_rent": 1, "start_date": "2026-01-01"}, headers=mia).status_code == 403
    assert client.post("/maintenance", json={"tenant_id": t2, "property_id": p2, "title": "x"}, headers=mia).status_code == 404
    # invoices + maintenance lists only show theirs
    client.post("/invoices/generate", json={}, headers=root)
    assert {i["property_id"] for i in client.get("/invoices", headers=mia).get_json()} <= {p1}
    # cannot manage logins
    assert client.post("/users", json={"name": "x", "email": "x@t.com", "password": PW, "role": "property_manager"}, headers=mia).status_code == 403
    # widening access works, deactivating blocks the login at once
    uid = r.get_json()["id"]
    assert client.put(f"/users/{uid}", json={"all_properties": True}, headers=root).status_code == 200
    assert len(client.get("/properties", headers=mia).get_json()) == 2
    client.delete(f"/users/{uid}", headers=root)
    assert client.get("/properties", headers=mia).status_code == 401
    assert client.post("/auth/login", json={"email": "mia@t.com", "password": PW}).status_code == 401


def test_maintenance_login_sees_only_own_jobs(client, world, monkeypatch):
    import mailer
    monkeypatch.setattr(mailer, "send_mail", lambda *a, **k: True)
    root = login(client, "root@test.com")
    (p1, t1, _), (p2, t2, _) = _two_properties(client, root)
    r = client.post("/users", json={"name": "Pete", "email": "pete@t.com", "password": PW, "role": "maintenance",
                                    "trade": "plumbing", "property_ids": [p1], "phone": "555-1"}, headers=root)
    assert r.status_code == 201 and r.get_json()["trade"] == "plumbing"
    t1h = login(client, "n@t.com")
    t2h = login(client, "s@t.com")
    j1 = client.post("/portal/maintenance", json={"title": "Sink leaking"}, headers=t1h).get_json()
    j2 = client.post("/portal/maintenance", json={"title": "Pipe leak"}, headers=t2h).get_json()
    assert j1["assigned_to"] == "Pete" and j2["assigned_to"] is None          # Pete only covers North
    pete = login(client, "pete@t.com")
    jobs = client.get("/staff/me/jobs", headers=pete).get_json()
    assert [j["title"] for j in jobs] == ["Sink leaking"]
    assert client.patch(f"/staff/me/jobs/{j1['request_id']}", json={"status": "resolved"}, headers=pete).get_json()["status"] == "Resolved"
    assert client.patch(f"/staff/me/jobs/{j2['request_id']}", json={"status": "resolved"}, headers=pete).status_code == 404
    assert client.get("/properties", headers=pete).get_json() == []            # no org-wide view
    assert client.get("/tenants", headers=pete).status_code == 403
    assert client.post("/users", json={"name": "A", "email": "a@t.com", "password": "short", "role": "maintenance"}, headers=root).status_code == 400


def test_dashboard_counts_respect_property_limit(client, world):
    root = login(client, "root@test.com")
    (p1, t1, _), (p2, t2, _) = _two_properties(client, root)
    client.post("/users", json={"name": "Mia", "email": "mia@t.com", "password": PW, "role": "property_manager", "property_ids": [p1]}, headers=root)
    mia = login(client, "mia@t.com")
    m = client.get("/dashboard/metrics", headers=mia).get_json() if client.get("/dashboard/metrics", headers=mia).status_code == 200 else client.get("/dashboard", headers=mia).get_json()
    assert m["total_properties"] == 1 and m["total_tenants"] == 1
