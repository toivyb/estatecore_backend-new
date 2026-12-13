from datetime import date, timedelta
from tests.conftest import login


def _gate(client, h, pid, **kw):
    body = {"property_id": pid, "name": "Main gate", "controller_type": "hartmann", "panel": "P1", "door": "1", "auto_open": True}
    body.update(kw)
    r = client.post("/gates", json=body, headers=h)
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.get_json()


def _tenant_with_plate(world, plate="ABC123"):
    from extensions import db
    import models as M
    t = M.User.query.get(world["A"]["tenant"]); t.plate = plate
    M.RentInvoice.query.filter_by(tenant_id=t.id).update({"is_paid": True})
    db.session.commit()


def test_plate_read_triggers_door_for_tenant_and_logs(client, world, auth):
    _tenant_with_plate(world)
    A, h = world["A"], auth.adminA
    g = _gate(client, h, A["prop"])
    dev = {"X-Gate-Key": g["api_key"]}
    r = client.post("/lpr/read", json={"plate": "abc 123", "confidence": 0.97, "camera": "gate-cam"}, headers=dev)
    assert r.status_code == 200 and r.get_json()["access"] == "granted" and r.get_json()["opened"] is True
    cmds = client.get("/gates/commands", headers=dev).get_json()["commands"]        # the on-site connector gets the order
    assert len(cmds) == 1 and cmds[0]["door"] == "1"
    # same car again a moment later: granted, but the door is not pulsed twice
    r = client.post("/lpr/read", json={"plate": "ABC123", "confidence": 95}, headers=dev)
    assert r.get_json()["access"] == "granted" and r.get_json()["opened"] is False
    assert client.get("/gates/commands", headers=dev).get_json()["commands"] == []
    reads = client.get(f"/lpr/reads?property_id={A['prop']}", headers=h).get_json()
    assert reads[-1]["plate"] == "ABC123" and reads[-1]["decision"] == "granted" and reads[-1]["opened"] is True
    # unknown plate: denied, door untouched
    r = client.post("/lpr/read", json={"plate": "ZZZ999", "confidence": 95}, headers=dev)
    assert r.get_json()["access"] == "denied" and "opened" not in r.get_json()
    assert client.get("/gates/commands", headers=dev).get_json()["commands"] == []
    assert client.post("/lpr/read", json={"plate": "ABC123"}).status_code == 401
    # no confidence at all: logged, never opens
    r = client.post("/lpr/read", json={"plate": "ABC123"}, headers=dev)
    assert r.get_json()["access"] == "denied" and r.get_json()["opened"] is False


def test_low_confidence_never_opens(client, world, auth):
    _tenant_with_plate(world)
    g = _gate(client, auth.adminA, world["A"]["prop"])
    dev = {"X-Gate-Key": g["api_key"]}
    r = client.post("/lpr/read", json={"plate": "ABC123", "confidence": 41}, headers=dev)
    assert r.get_json()["access"] == "denied" and r.get_json()["opened"] is False
    assert client.get("/gates/commands", headers=dev).get_json()["commands"] == []


def test_guest_allow_list_blocklist_and_alert(client, world, auth):
    _tenant_with_plate(world)
    A, h = world["A"], auth.adminA
    g = _gate(client, h, A["prop"])
    dev = {"X-Gate-Key": g["api_key"]}
    # guest/vendor
    r = client.post(f"/properties/{A['prop']}/plates", json={"plate": "plum-123", "kind": "allow", "label": "Plumber Joe"}, headers=h)
    assert r.status_code == 201 and r.get_json()["plate"] == "PLUM123"
    assert client.post("/lpr/read", json={"plate": "PLUM123", "confidence": 95}, headers=dev).get_json()["access"] == "granted"
    # expired guest is denied
    client.post(f"/properties/{A['prop']}/plates", json={"plate": "OLD111", "kind": "allow", "valid_until": (date.today() - timedelta(days=1)).isoformat()}, headers=h)
    assert client.post("/lpr/read", json={"plate": "OLD111", "confidence": 95}, headers=dev).get_json()["access"] == "denied"
    # blocklist beats even a tenant in good standing, and alerts the admins
    client.post(f"/properties/{A['prop']}/plates", json={"plate": "ABC123", "kind": "block", "label": "Banned"}, headers=h)
    r = client.post("/lpr/read", json={"plate": "ABC123", "confidence": 95}, headers=dev)
    assert r.get_json()["access"] == "denied" and r.get_json()["reason"] == "Blocked plate"
    import models as M
    assert M.Notification.query.filter_by(user_id=A["admin"], title="Blocked plate seen").count() == 1
    # edge-device list: guests allowed, blocked excluded
    lst = client.get("/lpr/plates", headers=dev).get_json()
    assert "PLUM123" in lst["allow"] and "ABC123" not in lst["allow"] and "ABC123" in lst["block"]
    # validation + removal
    assert client.post(f"/properties/{A['prop']}/plates", json={"plate": "X", "kind": "allow"}, headers=h).status_code == 400
    assert client.post(f"/properties/{A['prop']}/plates", json={"plate": "ABCD12", "kind": "maybe"}, headers=h).status_code == 400
    eid = client.get(f"/properties/{A['prop']}/plates", headers=h).get_json()["entries"][0]["id"]
    assert client.delete(f"/plates/{eid}", headers=h).status_code == 200


def test_plate_lists_are_per_property_and_isolated(client, world, auth):
    A, B = world["A"], world["B"]
    client.post(f"/properties/{A['prop']}/plates", json={"plate": "GUEST1", "kind": "allow"}, headers=auth.adminA)
    assert client.get(f"/properties/{A['prop']}/plates", headers=auth.adminB).status_code == 404
    assert client.post(f"/properties/{A['prop']}/plates", json={"plate": "HAX111"}, headers=auth.adminB).status_code == 404
    eid = client.get(f"/properties/{A['prop']}/plates", headers=auth.adminA).get_json()["entries"][0]["id"]
    assert client.delete(f"/plates/{eid}", headers=auth.adminB).status_code == 404
    # a guest at A's property is not admitted by a gate at another property
    gB = _gate(client, auth.adminB, B["prop"])
    assert client.post("/lpr/read", json={"plate": "GUEST1", "confidence": 95}, headers={"X-Gate-Key": gB["api_key"]}).get_json()["access"] == "denied"
