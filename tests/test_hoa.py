from datetime import date, timedelta


def _member(client, auth, world, org="A", token="adminA"):
    r = client.post("/hoa/members", headers=getattr(auth, token),
                    json={"property_id": world[org]["prop"], "user_id": world[org]["tenant"], "unit_number": "1A"})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["id"]


def test_dues_generation_is_idempotent_and_payment_flow(client, auth, world):
    mid = _member(client, auth, world)
    r = client.post("/hoa/dues", headers=auth.adminA, json={"property_id": world["A"]["prop"], "name": "Monthly dues", "amount": 250})
    assert r.status_code == 201
    did = r.get_json()["id"]
    due = (date.today() + timedelta(days=10)).isoformat()
    assert client.post(f"/hoa/dues/{did}/generate", headers=auth.adminA, json={"due_date": due}).get_json()["created"] == 1
    again = client.post(f"/hoa/dues/{did}/generate", headers=auth.adminA, json={"due_date": due}).get_json()
    assert again["created"] == 0 and again["skipped_existing"] == 1
    a = client.get("/hoa/assessments", headers=auth.adminA).get_json()[0]
    assert a["amount"] == 250 and not a["is_paid"]
    # member sees own balance
    s = client.get("/hoa/my/summary", headers=auth.tenantA).get_json()
    assert s["member"] and s["balance"] == 250
    # partial then full payment
    assert client.post(f"/hoa/assessments/{a['id']}/pay", headers=auth.adminA, json={"amount_paid": 100}).get_json()["is_paid"] is False
    assert client.post(f"/hoa/assessments/{a['id']}/pay", headers=auth.adminA, json={"amount_paid": 150}).get_json()["is_paid"] is True
    assert client.post(f"/hoa/assessments/{a['id']}/pay", headers=auth.adminA, json={"amount_paid": 1}).status_code == 409
    assert client.post(f"/hoa/assessments/{a['id']}/pay", headers=auth.adminA, json={"amount_paid": "abc"}).status_code == 400


def test_violation_fine_creates_one_assessment(client, auth, world):
    mid = _member(client, auth, world)
    v = client.post("/hoa/violations", headers=auth.adminA, json={"member_id": mid, "category": "parking"}).get_json()
    r = client.patch(f"/hoa/violations/{v['id']}", headers=auth.adminA, json={"status": "fined", "fine_amount": 75})
    assert r.status_code == 200
    assert client.patch(f"/hoa/violations/{v['id']}", headers=auth.adminA, json={"status": "fined", "fine_amount": 75}).status_code == 409
    assert client.patch(f"/hoa/violations/{v['id']}", headers=auth.adminA, json={"status": "bogus"}).status_code == 400
    items = client.get("/hoa/assessments", headers=auth.adminA).get_json()
    assert len(items) == 1 and items[0]["amount"] == 75


def test_delinquency_report(client, auth, world):
    mid = _member(client, auth, world)
    did = client.post("/hoa/dues", headers=auth.adminA, json={"property_id": world["A"]["prop"], "name": "Dues", "amount": 100}).get_json()["id"]
    client.post(f"/hoa/dues/{did}/generate", headers=auth.adminA, json={"due_date": (date.today() - timedelta(days=40)).isoformat()})
    d = client.get("/hoa/delinquency", headers=auth.adminA).get_json()
    assert d["total"] == 100 and d["members"][0]["days_overdue"] >= 40


def test_requests_and_announcements(client, auth, world):
    _member(client, auth, world)
    r = client.post("/hoa/my/requests", headers=auth.tenantA, json={"title": "Paint door blue"})
    assert r.status_code == 201
    rid = r.get_json()["id"]
    assert client.patch(f"/hoa/requests/{rid}", headers=auth.tenantA, json={"status": "approved"}).status_code == 403
    assert client.patch(f"/hoa/requests/{rid}", headers=auth.adminA, json={"status": "approved"}).status_code == 200
    assert client.patch(f"/hoa/requests/{rid}", headers=auth.adminA, json={"status": "denied"}).status_code == 409
    assert client.post("/hoa/announcements", headers=auth.adminA,
                       json={"property_id": world["A"]["prop"], "kind": "meeting", "title": "Annual"}).status_code == 400
    ok = client.post("/hoa/announcements", headers=auth.adminA, json={
        "property_id": world["A"]["prop"], "kind": "meeting", "title": "Annual", "meeting_at": "2027-01-15T19:00:00"})
    assert ok.status_code == 201
    assert client.get("/hoa/my/summary", headers=auth.tenantA).get_json()["announcements"][0]["title"] == "Annual"


def test_hoa_org_isolation(client, auth, world):
    _member(client, auth, world)
    B = world["B"]
    assert client.post("/hoa/members", headers=auth.adminA, json={"property_id": B["prop"], "user_id": B["tenant"]}).status_code == 404
    assert client.post("/hoa/dues", headers=auth.adminA, json={"property_id": B["prop"], "name": "x", "amount": 5}).status_code == 404
    assert client.get("/hoa/members", headers=auth.adminB).get_json() == []
    assert client.get("/hoa/assessments", headers=auth.adminB).get_json() == []
