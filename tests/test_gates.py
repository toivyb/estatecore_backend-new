from datetime import date, timedelta


def _setup(client, world, auth):
    """Tenant with plate and an active lease at A's property; returns ids."""
    from extensions import db
    import models as M
    t = M.User.query.get(world["A"]["tenant"])
    t.plate = "ABC123"
    db.session.commit()
    return world["A"]


def test_add_gate_to_property_and_per_gate_key_scopes_decisions(client, world, auth):
    A = _setup(client, world, auth)
    h = auth.adminA
    r = client.post("/gates", json={"property_id": A["prop"], "name": "Main gate"}, headers=h)
    assert r.status_code == 201, r.get_data(as_text=True)
    g = r.get_json()
    assert g["api_key"].startswith("gk_") and g["property_id"] == A["prop"] and g["controller_type"] == "manual"
    assert "api_key" not in client.get("/gates", headers=h).get_json()[0]            # key shown once only
    # a property is required, and it must be yours
    assert client.post("/gates", json={"name": "x"}, headers=h).status_code == 400
    assert client.post("/gates", json={"property_id": world["B"]["prop"], "name": "x"}, headers=h).status_code == 400
    # the gate's own key can ask about plates; a wrong key can't
    dev = {"X-Gate-Key": g["api_key"]}
    # make tenant A's invoice badly overdue (past the grace days): an entrance still lets them in, and alerts the landlord
    from extensions import db
    import models as M
    M.RentInvoice.query.filter_by(tenant_id=A["tenant"]).update({"due_date": date.today() - timedelta(days=30)})
    db.session.commit()
    r = client.post("/access/check", json={"plate": "abc-123", "confidence": 95}, headers=dev)
    assert r.status_code == 200 and r.get_json()["access"] == "granted" and "overdue" in r.get_json()["note"]
    assert M.Notification.query.filter(M.Notification.user_id == A["admin"], M.Notification.title.like("Overdue tenant at gate%")).count() == 1
    # an entrance can never be set to refuse; a garage can, once the landlord confirms the agreement allows it
    assert client.patch(f"/gates/{g['id']}", json={"deny_overdue": True, "confirm_agreement_allows": True}, headers=h).status_code == 400
    assert client.patch(f"/gates/{g['id']}", json={"kind": "garage", "deny_overdue": True}, headers=h).status_code == 428
    assert client.patch(f"/gates/{g['id']}", json={"kind": "garage", "deny_overdue": True, "confirm_agreement_allows": True}, headers=h).status_code == 200
    r = client.post("/access/check", json={"plate": "abc-123", "confidence": 95}, headers=dev)
    assert r.status_code == 200 and r.get_json()["access"] == "denied" and r.get_json()["reason"] == "Unpaid rent"
    assert M.AuditEvent.query.filter_by(action="gate.overdue_denial_on").count() == 1
    assert client.post("/access/check", json={"plate": "ABC123", "confidence": 95}, headers={"X-Gate-Key": "gk_wrong"}).status_code == 401
    # pay it, and the same gate now grants; the log records gate + property
    M.RentInvoice.query.filter_by(tenant_id=A["tenant"]).update({"is_paid": True})
    db.session.commit()
    assert client.post("/access/check", json={"plate": "ABC123", "confidence": 95}, headers=dev).get_json()["access"] == "granted"
    # a read without a confidence never opens anything
    r = client.post("/access/check", json={"plate": "ABC123"}, headers=dev)
    assert r.get_json()["access"] == "denied" and r.get_json()["reason"] == "No confidence score"
    log = client.get(f"/access-logs?property_id={A['prop']}", headers=h).get_json()[0]
    assert log["door"] == "Main gate" and log["gate_id"] == g["id"] and log["property_id"] == A["prop"]
    # a gate at ANOTHER property never admits this tenant (no lease there)
    p2 = client.post("/properties", json={"name": "Other", "units": 1}, headers=h).get_json()["id"]
    g2 = client.post("/gates", json={"property_id": p2, "name": "Other gate"}, headers=h).get_json()
    r = client.post("/access/check", json={"plate": "ABC123", "confidence": 95}, headers={"X-Gate-Key": g2["api_key"]})
    assert r.get_json()["access"] == "denied" and r.get_json()["reason"] == "No active lease"


def test_gate_isolation_between_organisations(client, world, auth):
    g = client.post("/gates", json={"property_id": world["A"]["prop"], "name": "G"}, headers=auth.adminA).get_json()
    assert client.get("/gates", headers=auth.adminB).get_json() == []
    assert client.patch(f"/gates/{g['id']}", json={"name": "hax"}, headers=auth.adminB).status_code == 404
    assert client.post(f"/gates/{g['id']}/unlock", headers=auth.adminB).status_code == 404
    assert client.delete(f"/gates/{g['id']}", headers=auth.adminB).status_code == 404
    assert client.post(f"/gates/{g['id']}/unlock", headers=auth.tenantA).status_code == 403


def test_http_controller_unlock_and_safety(client, world, auth, monkeypatch):
    import gates_routes
    h = auth.adminA
    pid = world["A"]["prop"]
    # loopback / metadata addresses are refused
    for bad in ("http://127.0.0.1/open", "http://169.254.169.254/x", "ftp://relay.local/x"):
        r = client.post("/gates", json={"property_id": pid, "name": "bad", "controller_type": "http", "unlock_url": bad}, headers=h)
        assert r.status_code == 400, bad
    monkeypatch.setattr(gates_routes, "_check_url", lambda u: None)
    calls = []

    class R:
        status_code = 200

    import requests
    monkeypatch.setattr(requests, "request", lambda m, u, **kw: calls.append((m, u, kw.get("headers"))) or R())
    g = client.post("/gates", json={"property_id": pid, "name": "Relay", "controller_type": "http",
                                    "unlock_url": "http://10.0.0.5/relay/1/on", "unlock_method": "GET",
                                    "unlock_headers": {"Authorization": "Bearer abc"}}, headers=h).get_json()
    assert g["unlock_url"] == "http://10.0.0.5/relay/1/on"
    from models import Gate
    assert "Bearer abc" not in Gate.query.get(g["id"]).config_encrypted            # encrypted at rest
    r = client.post(f"/gates/{g['id']}/unlock", headers=h)
    assert r.status_code == 200 and r.get_json()["ok"] and calls == [("GET", "http://10.0.0.5/relay/1/on", {"Authorization": "Bearer abc"})]
    # controller error -> 502 and logged as failed
    R.status_code = 500
    assert client.post(f"/gates/{g['id']}/unlock", headers=h).status_code == 502
    assert "FAILED" in client.get("/access-logs", headers=h).get_json()[0]["status"]
    # gates with history are switched off, not deleted; keys can be rotated
    assert "api_key" in client.patch(f"/gates/{g['id']}", json={"rotate_key": True}, headers=h).get_json()
    assert client.delete(f"/gates/{g['id']}", headers=h).status_code == 200
    assert client.post(f"/gates/{g['id']}/unlock", headers=h).status_code == 409


def test_hartmann_panel_via_onsite_connector(client, world, auth):
    from datetime import datetime, timedelta
    h = auth.adminA
    pid = world["A"]["prop"]
    assert client.post("/gates", json={"property_id": pid, "name": "Lobby door", "controller_type": "hartmann"}, headers=h).status_code == 400
    g = client.post("/gates", json={"property_id": pid, "name": "Lobby door", "controller_type": "hartmann",
                                    "panel": "Panel 1", "door": "3", "pulse_seconds": 4}, headers=h).get_json()
    assert (g["panel"], g["door"], g["pulse_seconds"]) == ("Panel 1", "3", 4)
    dev = {"X-Gate-Key": g["api_key"]}
    assert client.get("/gates/commands").status_code == 401
    assert client.get("/gates/commands", headers={"X-Gate-Key": "gk_nope"}).status_code == 401
    assert client.get("/gates/commands", headers=dev).get_json()["commands"] == []
    r = client.post(f"/gates/{g['id']}/unlock", headers=h)
    assert r.status_code == 200 and "connector" in r.get_json()["msg"]
    cmds = client.get("/gates/commands", headers=dev).get_json()["commands"]
    assert len(cmds) == 1 and cmds[0]["panel"] == "Panel 1" and cmds[0]["door"] == "3" and cmds[0]["pulse_seconds"] == 4
    assert client.get("/gates/commands", headers=dev).get_json()["commands"] == []        # delivered once
    assert client.post(f"/gates/commands/{cmds[0]['id']}/ack", json={"ok": False, "message": "panel offline"}, headers=dev).status_code == 200
    assert "FAILED" in client.get("/access-logs", headers=h).get_json()[0]["status"]
    # a stale command is expired, never delivered late
    client.post(f"/gates/{g['id']}/unlock", headers=h)
    from extensions import db
    import models as M
    M.GateCommand.query.filter_by(status="pending").update({"created_at": datetime.utcnow() - timedelta(minutes=5)})
    db.session.commit()
    assert client.get("/gates/commands", headers=dev).get_json()["commands"] == []
    assert M.GateCommand.query.filter_by(status="expired").count() == 1
    # another gate's key can't acknowledge this gate's command
    g2 = client.post("/gates", json={"property_id": pid, "name": "Back door"}, headers=h).get_json()
    assert client.post(f"/gates/{cmds[0]['id']}/ack", json={"ok": True}, headers={"X-Gate-Key": g2["api_key"]}).status_code == 404
