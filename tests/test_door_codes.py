"""Tenant door codes: tenant-chosen 4 digits, collision-safe per building, revoked on move-out."""
import hashlib
from datetime import date, datetime, timedelta


def _lease_id(world, tag="A"):
    import models as M
    return M.Lease.query.filter_by(tenant_id=world[tag]["tenant"]).first().id


def _connector_key(world, tag="A"):
    from extensions import db
    import models as M
    key = "ec_test_connector_key"
    db.session.add(M.Connector(org_id=world[tag]["org"], property_id=world[tag]["prop"], name="Bldg PC",
                               key_hash=hashlib.sha256(key.encode()).hexdigest(), key_prefix=key[:8],
                               is_active=True))
    # a Hartmann door for the property, so commands carry door ids
    from integrations.crypto import encrypt_config
    db.session.add(M.Gate(org_id=world[tag]["org"], property_id=world[tag]["prop"], name="Front door",
                          controller_type="hartmann", config_encrypted=encrypt_config({"panel": "P1", "door": "6"}),
                          key_hash=hashlib.sha256(b"gk_test").hexdigest(), key_prefix="gk_test", is_active=True))
    db.session.commit()
    return {"X-Connector-Key": key}


def test_tenant_chooses_code_connector_confirms(client, world, auth):
    dev = _connector_key(world)
    r = client.post("/door-codes", json={"code": "7391"}, headers=auth.tenantA)
    assert r.status_code == 201, r.get_data(as_text=True)
    body = r.get_json()
    assert body["status"] == "pending" and "7391" not in r.get_data(as_text=True)   # code never echoed
    # connector polls: gets the PIN + doors, only with the property's key
    assert client.get("/door-codes/commands").status_code == 401
    cmds = client.get("/door-codes/commands", headers=dev).get_json()["commands"]
    assert len(cmds) == 1 and cmds[0]["action"] == "upsert" and cmds[0]["code"] == "7391"
    assert cmds[0]["label"].startswith("EC-") and cmds[0]["doors"][0]["door_id"] == 6
    # not re-offered while freshly sent; ack activates
    assert client.get("/door-codes/commands", headers=dev).get_json()["commands"] == []
    r = client.post(f"/door-codes/commands/{cmds[0]['id']}/ack",
                    json={"ok": True, "external_user_id": "42"}, headers=dev)
    assert r.status_code == 200
    mine = client.get("/door-codes", headers=auth.tenantA).get_json()
    assert mine[0]["status"] == "active" and "7391" not in str(mine)


def test_code_rules_and_collision(client, world, auth):
    _connector_key(world)
    for bad in ("123", "12345", "0123", "1234", "1111", "abcd", ""):
        r = client.post("/door-codes", json={"code": bad}, headers=auth.tenantA)
        assert r.status_code == 400, bad
    assert client.post("/door-codes", json={"code": "7391"}, headers=auth.tenantA).status_code == 201
    # second tenant in the same building can't take the same code; another building can
    from extensions import db
    import models as M
    t2 = M.User(name="Tenant A2", email="tenantA2@test.com", role="tenant", org_id=world["A"]["org"])
    t2.set_password("Passw0rd!long")
    db.session.add(t2)
    db.session.flush()
    db.session.add(M.Lease(tenant_id=t2.id, property_id=world["A"]["prop"], unit_number="2B",
                           monthly_rent=900.0, start_date=date.today(), is_active=True, org_id=world["A"]["org"]))
    db.session.commit()
    from tests.conftest import login
    h2 = login(client, "tenantA2@test.com")
    r = client.post("/door-codes", json={"code": "7391"}, headers=h2)
    assert r.status_code == 409 and "already in use" in r.get_json()["error"]
    assert client.post("/door-codes", json={"code": "7391"}, headers=auth.tenantA).status_code in (201, 403)
    # tenant B (other org/building) is unaffected and can't see A's codes
    assert client.get("/door-codes", headers=auth.adminB).get_json() == []


def test_change_requires_password_and_old_code_replaced(client, world, auth):
    dev = _connector_key(world)
    assert client.post("/door-codes", json={"code": "7391"}, headers=auth.tenantA).status_code == 201
    cmd = client.get("/door-codes/commands", headers=dev).get_json()["commands"][0]
    client.post(f"/door-codes/commands/{cmd['id']}/ack", json={"ok": True, "external_user_id": "42"}, headers=dev)
    # change without / with wrong password refused; with password queues a fresh upsert
    assert client.post("/door-codes", json={"code": "8642"}, headers=auth.tenantA).status_code == 403
    assert client.post("/door-codes", json={"code": "8642", "password": "wrong"}, headers=auth.tenantA).status_code == 403
    r = client.post("/door-codes", json={"code": "8642", "password": "Passw0rd!long"}, headers=auth.tenantA)
    assert r.status_code == 201 and r.get_json()["status"] == "pending"
    cmds = client.get("/door-codes/commands", headers=dev).get_json()["commands"]
    assert len(cmds) == 1 and cmds[0]["code"] == "8642" and cmds[0]["external_user_id"] == "42"


def test_move_out_revokes_everywhere(client, world, auth):
    dev = _connector_key(world)
    assert client.post("/door-codes", json={"code": "7391"}, headers=auth.tenantA).status_code == 201
    cmd = client.get("/door-codes/commands", headers=dev).get_json()["commands"][0]
    client.post(f"/door-codes/commands/{cmd['id']}/ack", json={"ok": True, "external_user_id": "42"}, headers=dev)
    # admin ends the lease (move-out) -> revoke queued, no PIN in the payload
    lid = _lease_id(world)
    assert client.delete(f"/leases/{lid}", headers=auth.adminA).status_code == 200
    cmds = client.get("/door-codes/commands", headers=dev).get_json()["commands"]
    assert len(cmds) == 1 and cmds[0]["action"] == "revoke" and "code" not in cmds[0]
    assert client.get("/door-codes", headers=auth.adminA).get_json()[0]["status"] == "revoking"
    # a failed ack retries (never expires); success marks revoked and frees the code for reuse
    client.post(f"/door-codes/commands/{cmds[0]['id']}/ack", json={"ok": False, "error": "panel offline"}, headers=dev)
    import models as M
    c = M.DoorCodeCommand.query.get(cmds[0]["id"])
    assert c.status == "pending" and c.next_attempt_at is not None
    c.next_attempt_at = datetime.utcnow() - timedelta(minutes=1)
    from extensions import db
    db.session.commit()
    cmds = client.get("/door-codes/commands", headers=dev).get_json()["commands"]
    assert len(cmds) == 1 and cmds[0]["action"] == "revoke"
    client.post(f"/door-codes/commands/{cmds[0]['id']}/ack", json={"ok": True}, headers=dev)
    assert client.get("/door-codes", headers=auth.adminA).get_json()[0]["status"] == "revoked"


def test_pin_conflict_asks_tenant_to_choose_another(client, world, auth):
    dev = _connector_key(world)
    assert client.post("/door-codes", json={"code": "7391"}, headers=auth.tenantA).status_code == 201
    cmd = client.get("/door-codes/commands", headers=dev).get_json()["commands"][0]
    client.post(f"/door-codes/commands/{cmd['id']}/ack",
                json={"ok": False, "pin_conflict": True, "error": "PIN already used"}, headers=dev)
    assert client.get("/door-codes", headers=auth.tenantA).get_json()[0]["status"] == "conflict"
    import models as M
    assert M.Notification.query.filter_by(user_id=world["A"]["tenant"],
                                         title="Choose a different door code").count() == 1
    # choosing another code works from conflict
    assert client.post("/door-codes", json={"code": "8642"}, headers=auth.tenantA).status_code == 201


def test_no_code_in_audit_or_notifications_and_rate_limit(client, world, auth):
    _connector_key(world)
    for i, code in enumerate(("7391", "8642", "9753", "6428", "5319")):
        r = client.post("/door-codes", json={"code": code, "password": "Passw0rd!long"}, headers=auth.tenantA)
        assert r.status_code == 201, (code, r.get_data(as_text=True))
    r = client.post("/door-codes", json={"code": "4207", "password": "Passw0rd!long"}, headers=auth.tenantA)
    assert r.status_code == 429
    import models as M
    blob = " ".join((e.detail or "") for e in M.AuditEvent.query.all())
    blob += " ".join(n.body for n in M.Notification.query.all())
    for code in ("7391", "8642", "9753", "6428", "5319"):
        assert code not in blob
    assert M.AuditEvent.query.filter(M.AuditEvent.action.like("door_code%")).count() >= 5


def test_reconcile_revokes_expired_lease_and_admin_scope(client, world, auth):
    dev = _connector_key(world)
    assert client.post("/door-codes", json={"code": "7391"}, headers=auth.tenantA).status_code == 201
    cmd = client.get("/door-codes/commands", headers=dev).get_json()["commands"][0]
    client.post(f"/door-codes/commands/{cmd['id']}/ack", json={"ok": True, "external_user_id": "42"}, headers=dev)
    # lease end date slips into the past without anyone ending it -> daily reconcile revokes
    from extensions import db
    import models as M
    lease = M.Lease.query.get(_lease_id(world))
    lease.end_date = date.today() - timedelta(days=1)
    db.session.commit()
    from door_codes import reconcile
    assert reconcile()["revoked"] == 1
    cmds = client.get("/door-codes/commands", headers=dev).get_json()["commands"]
    assert len(cmds) == 1 and cmds[0]["action"] == "revoke"
    # admin of another org can't delete it; tenant of another org can't either
    code_id = client.get("/door-codes", headers=auth.adminA).get_json()[0]["id"]
    assert client.delete(f"/door-codes/{code_id}", headers=auth.adminB).status_code == 404


def test_admin_list_filters_by_lease_for_ui(client, world, auth):
    assert client.post("/door-codes", json={"code": "7391"}, headers=auth.tenantA).status_code == 201
    lease_id = _lease_id(world)
    rows = client.get(f"/door-codes?lease_id={lease_id}", headers=auth.adminA).get_json()
    assert len(rows) == 1 and rows[0]["lease_id"] == lease_id and "code" not in rows[0]
    assert client.get(f"/door-codes?lease_id={lease_id + 999}", headers=auth.adminA).get_json() == []
    # tenant cannot widen scope with filters
    assert client.get("/door-codes?tenant_id=1", headers=auth.tenantA).get_json()[0]["lease_id"] == lease_id
