"""Management/headquarters can file maintenance directly: no tenant, no lease."""
import mailer


def test_headquarters_request_without_tenant_or_property(client, world, auth, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send_mail", lambda to, subject, body, **k: sent.append((to, subject, body)) or True)
    client.post("/maintenance-staff", headers=auth.adminA,
                json={"name": "Eli Electric", "email": "eli@fix.com", "trade": "electrical"})
    r = client.post("/maintenance", headers=auth.adminA, json={
        "title": "Outlet doesn't work", "location": "Headquarters / common area", "category": "electrical"})
    assert r.status_code == 201, r.get_data(as_text=True)
    body = r.get_json()
    assert body["tenant_id"] is None and body["property_id"] is None
    assert body["reporter_type"] == "management" and body["reporter_name"] == "Admin A"
    assert body["location"] == "Headquarters / common area"
    assert body["dispatch"]["assigned_to"] == "Eli Electric"
    assert sent and "Reported by management" in sent[-1][2] and "Headquarters" in sent[-1][2]
    # visible in list + detail, status update notifies management reporter (no tenant to notify)
    assert any(x["id"] == body["id"] for x in client.get("/maintenance?status=all", headers=auth.adminA).get_json())
    assert client.get(f"/maintenance/{body['id']}", headers=auth.adminA).status_code == 200
    r = client.patch(f"/maintenance/{body['id']}/status", headers=auth.adminA, json={"status": "resolved"})
    assert r.status_code == 200 and r.get_json()["status"] == "resolved"
    # other org cannot see or touch it
    assert client.get(f"/maintenance/{body['id']}", headers=auth.adminB).status_code == 404
    assert not any(x["id"] == body["id"] for x in client.get("/maintenance?status=all", headers=auth.adminB).get_json())
    assert client.post(f"/maintenance/{body['id']}/assign", headers=auth.adminB, json={}).status_code == 404


def test_management_request_for_vacant_unit_and_common_area(client, world, auth, app):
    from extensions import db
    import models as M
    unit = M.Unit(org_id=world["A"]["org"], property_id=world["A"]["prop"], unit_number="2B", monthly_rent=900)
    db.session.add(unit)
    db.session.commit()
    unit_id = unit.id
    r = client.post("/maintenance", headers=auth.adminA, json={
        "title": "Paint peeling", "property_id": world["A"]["prop"], "unit_id": unit_id})
    assert r.status_code == 201, r.get_data(as_text=True)
    assert r.get_json()["tenant_id"] is None and r.get_json()["unit"] == "2B"
    assert r.get_json()["reporter_type"] == "management"
    r = client.post("/maintenance", headers=auth.adminA, json={
        "title": "Lobby light out", "property_id": world["A"]["prop"], "location": "Lobby"})
    assert r.status_code == 201 and r.get_json()["unit"] is None and r.get_json()["location"] == "Lobby"
    # unit must belong to the chosen property; other org's property is denied
    assert client.post("/maintenance", headers=auth.adminA, json={
        "title": "x", "property_id": world["B"]["prop"], "unit_id": unit_id}).status_code == 404
    assert client.post("/maintenance", headers=auth.adminB, json={
        "title": "x", "property_id": world["B"]["prop"], "unit_id": unit_id}).status_code == 404


def test_management_on_behalf_of_tenant_still_works(client, world, auth):
    r = client.post("/maintenance", headers=auth.adminA, json={
        "title": "Sink drip", "tenant_id": world["A"]["tenant"], "property_id": world["A"]["prop"]})
    assert r.status_code == 201, r.get_data(as_text=True)
    assert r.get_json()["tenant_id"] == world["A"]["tenant"] and r.get_json()["reporter_type"] == "management"
    assert client.post("/maintenance", headers=auth.adminA, json={"title": ""}).status_code == 400
