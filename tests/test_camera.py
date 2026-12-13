import base64
from datetime import datetime, timedelta

import camera_routes as C


def _connector(client, auth, world, token="adminA", org="A"):
    r = client.post("/camera/connectors", headers=getattr(auth, token), json={"property_id": world[org]["prop"], "name": "Lobby PC"})
    assert r.status_code == 201
    return r.get_json()["api_key"]


def _post(client, key, **body):
    return client.post("/camera/events", headers={"X-Connector-Key": key}, json=body)


def test_connector_key_required_and_stored_hashed(client, auth, world):
    key = _connector(client, auth, world)
    assert _post(client, "wrong", camera_id="c1", kind="person").status_code == 401
    assert client.post("/camera/events", json={"camera_id": "c1", "kind": "person"}).status_code == 401
    import models as M
    assert key not in {c.key_hash for c in M.Connector.query.all()}      # only the hash is stored
    listed = client.get("/camera/connectors", headers=auth.adminA).get_json()
    assert "api_key" not in listed[0] and listed[0]["key_prefix"] == key[:8]


def test_severity_rules():
    night = datetime(2026, 12, 13, 6, 0)     # 01:00 New York
    noon = datetime(2026, 12, 13, 17, 0)     # 12:00 New York
    assert C.classify("intrusion", "general", noon)[0] == "high"
    assert C.classify("package_removed", "package_area", noon)[0] == "high"
    assert C.classify("person", "package_area", night)[0] == "high"
    assert C.classify("person", "general", night)[0] == "medium"
    assert C.classify("person", "package_area", noon)[0] == "low"
    assert C.classify("motion", "general", night)[0] == "low"


def test_ingest_notifies_admins_only_for_serious_events_and_dedupes(client, auth, world):
    import models as M
    key = _connector(client, auth, world)
    assert _post(client, key, camera_id="lobby", kind="motion").status_code == 201
    assert M.Notification.query.filter_by(type="camera").count() == 0
    r = _post(client, key, camera_id="lobby", kind="intrusion", event_id="e-1")
    assert r.status_code == 201 and r.get_json()["severity"] == "high"
    assert M.Notification.query.filter_by(type="camera", user_id=world["A"]["admin"]).count() == 1
    assert M.Notification.query.filter_by(type="camera", user_id=world["B"]["admin"]).count() == 0
    assert _post(client, key, camera_id="lobby", kind="intrusion", event_id="e-1").get_json()["status"] == "duplicate"
    assert M.CameraEvent.query.count() == 2


def test_validation_and_snapshot(client, auth, world):
    key = _connector(client, auth, world)
    assert _post(client, key, camera_id="c", kind="dance").status_code == 400
    assert _post(client, key, kind="person").status_code == 400
    assert _post(client, key, camera_id="c", kind="person", confidence="x").status_code == 400
    assert _post(client, key, camera_id="c", kind="person", occurred_at="garbage").status_code == 400
    assert _post(client, key, camera_id="c", kind="person", snapshot_b64="!!!").status_code == 400
    assert _post(client, key, camera_id="c", kind="person", snapshot_b64=base64.b64encode(b"notajpeg").decode()).status_code == 400
    jpeg = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 100).decode()
    r = _post(client, key, camera_id="c", kind="intrusion", snapshot_b64=jpeg, occurred_at="2026-12-12T01:00:00-05:00")
    assert r.status_code == 201
    ev = client.get("/camera/events?severity=high", headers=auth.adminA).get_json()[0]
    assert ev["snapshot_url"].split("?")[0].endswith(".jpg") and ev["occurred_at"].startswith("2026-12-12T06:00")


def test_events_are_org_scoped_and_revocable(client, auth, world):
    key = _connector(client, auth, world)
    _post(client, key, camera_id="c", kind="intrusion")
    assert len(client.get("/camera/events", headers=auth.adminA).get_json()) == 1
    assert client.get("/camera/events", headers=auth.adminB).get_json() == []
    eid = client.get("/camera/events", headers=auth.adminA).get_json()[0]["id"]
    assert client.patch(f"/camera/events/{eid}", headers=auth.adminB, json={"status": "dismissed"}).status_code == 404
    assert client.patch(f"/camera/events/{eid}", headers=auth.adminA, json={"status": "acknowledged"}).status_code == 200
    cid = client.get("/camera/connectors", headers=auth.adminA).get_json()[0]["id"]
    assert client.delete(f"/camera/connectors/{cid}", headers=auth.adminB).status_code == 404
    client.delete(f"/camera/connectors/{cid}", headers=auth.adminA)
    assert _post(client, key, camera_id="c", kind="person").status_code == 401
    assert client.post("/camera/connectors", headers=auth.adminA, json={"property_id": world["B"]["prop"], "name": "x"}).status_code == 404


def test_offline_sweep_flags_once_and_recovers(client, auth, world):
    import models as M
    from extensions import db
    key = _connector(client, auth, world)
    _post(client, key, camera_id="garage", kind="motion")
    cam = M.Camera.query.first()
    cam.last_seen = datetime.utcnow() - timedelta(minutes=30)
    db.session.commit()
    assert C.sweep_offline() == 1
    assert C.sweep_offline() == 0                                        # not flagged twice
    assert M.CameraEvent.query.filter_by(kind="offline").count() == 1
    assert client.get("/camera/summary", headers=auth.adminA).get_json()["cameras"]["offline"] == 1
    client.post("/camera/heartbeat", headers={"X-Connector-Key": key}, json={"cameras": [{"camera_id": "garage", "online": True}]})
    assert M.Camera.query.first().is_offline is False
    assert M.CameraEvent.query.filter_by(kind="online").count() == 1
