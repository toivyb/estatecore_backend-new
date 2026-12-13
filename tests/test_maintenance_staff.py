import mailer


def _staff(client, h, name, email, trade):
    r = client.post("/maintenance-staff", json={"name": name, "email": email, "trade": trade, "phone": "555-0100"}, headers=h)
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.get_json()["id"]


def test_issue_goes_to_the_right_trade_and_is_emailed(client, world, auth, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send_mail", lambda to, subject, body, **k: sent.append((to, subject, body)) or True)
    h = auth.adminA
    p1 = _staff(client, h, "Pat Plumber", "pat@fix.com", "plumbing")
    _staff(client, h, "Eli Electric", "eli@fix.com", "electrical")
    r = client.post("/portal/maintenance", headers=auth.tenantA, json={"title": "Kitchen sink is leaking", "description": "water everywhere"})
    assert r.status_code == 201 and r.get_json()["category"] == "plumbing" and r.get_json()["assigned_to"] == "Pat Plumber"
    assert sent and sent[-1][0] == "pat@fix.com" and "leaking" in sent[-1][1] and "Request #" in sent[-1][2]
    r = client.post("/portal/maintenance", headers=auth.tenantA, json={"title": "Bedroom outlet has no power"})
    assert r.get_json()["assigned_to"] == "Eli Electric" and sent[-1][0] == "eli@fix.com"
    # tenant can name the trade explicitly
    r = client.post("/portal/maintenance", headers=auth.tenantA, json={"title": "Something is off", "category": "plumbing"})
    assert r.get_json()["assigned_to"] == "Pat Plumber"
    # admin sees who has it
    reqs = client.get("/maintenance?status=all", headers=h).get_json()
    reqs = reqs if isinstance(reqs, list) else reqs.get("requests", [])
    assert any(x.get("assigned_to") == "Pat Plumber" and x.get("category") == "plumbing" for x in reqs)


def test_no_matching_staff_alerts_admin_and_load_is_balanced(client, world, auth, monkeypatch):
    import models as M
    sent = []
    monkeypatch.setattr(mailer, "send_mail", lambda to, subject, body, **k: sent.append(to) or True)
    h = auth.adminA
    r = client.post("/portal/maintenance", headers=auth.tenantA, json={"title": "Cockroaches in kitchen"})
    assert r.get_json()["category"] == "pest" and r.get_json()["assigned_to"] is None and not sent
    assert M.Notification.query.filter(M.Notification.body.like("%nobody to go to%")).count() >= 1
    a, b = _staff(client, h, "P1", "p1@fix.com", "plumbing"), _staff(client, h, "P2", "p2@fix.com", "plumbing")
    names = [client.post("/portal/maintenance", headers=auth.tenantA, json={"title": f"Toilet clogged {i}"}).get_json()["assigned_to"] for i in range(4)]
    assert sorted(names) == ["P1", "P1", "P2", "P2"]                 # shared evenly, not all to one person


def test_staff_are_org_isolated_and_reassignable(client, world, auth, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send_mail", lambda to, subject, body, **k: sent.append(to) or True)
    sa = _staff(client, auth.adminA, "A Plumber", "ap@fix.com", "plumbing")
    sb = _staff(client, auth.adminB, "B Plumber", "bp@fix.com", "plumbing")
    assert [s["id"] for s in client.get("/maintenance-staff", headers=auth.adminA).get_json()["staff"]] == [sa]
    assert client.put(f"/maintenance-staff/{sa}", json={"name": "Hax"}, headers=auth.adminB).status_code == 404
    rid = client.post("/portal/maintenance", headers=auth.tenantA, json={"title": "Pipe burst"}).get_json()["request_id"]
    assert client.post(f"/maintenance/{rid}/assign", json={"staff_id": sb}, headers=auth.adminA).status_code == 404   # other org's person
    sa2 = _staff(client, auth.adminA, "A Two", "a2@fix.com", "plumbing")
    out = client.post(f"/maintenance/{rid}/assign", json={"staff_id": sa2}, headers=auth.adminA).get_json()
    assert out["assigned_to"] == "A Two" and sent[-1] == "a2@fix.com"
    assert client.post("/maintenance-staff", json={"name": "x", "email": "nope", "trade": "plumbing"}, headers=auth.adminA).status_code == 400
    assert client.delete(f"/maintenance-staff/{sa2}", headers=auth.adminA).get_json().get("deactivated") is True   # has history
