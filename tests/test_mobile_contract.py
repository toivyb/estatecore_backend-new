"""Every request the mobile app can make must match a real backend route (method + path)."""
import json
import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


def _mobile_calls():
    out = subprocess.run(["node", os.path.join(HERE, "mobile_calls.js")], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def _matches(app, method, path):
    adapter = app.url_map.bind("localhost")
    try:
        adapter.match(path, method=method)
        return True
    except Exception:
        return False


def test_every_mobile_call_hits_a_real_route(app):
    bad = []
    for c in _mobile_calls():
        if "error" in c:
            bad.append(f"{c['svc']}.{c['name']}: {c['error']}")
        elif not _matches(app, c["method"], c["path"]):
            bad.append(f"{c['svc']}.{c['name']}: {c['method']} {c['path']}")
    assert not bad, "mobile calls with no matching backend route:\n" + "\n".join(bad)


def _call(name, **env):
    old = {k: os.environ.get(k) for k in env}
    os.environ.update({k: str(v) for k, v in env.items()})
    try:
        return next(c for c in _mobile_calls() if f"{c['svc']}.{c['name']}" == name)
    finally:
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def _replay(client, headers, call):
    """Send exactly what the mobile app sends (method, path, body) to the backend."""
    body = call["body"] if isinstance(call["body"], dict) else None
    return client.open(call["path"], method=call["method"], headers=headers, json=body)


def test_flow_change_ticket_status_from_mobile(client, auth, world):
    rid = world["A"]["req"]
    r = _replay(client, auth.adminA, _call("maintenanceService.updateStatus", MOBILE_TEST_ID=rid))
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["status"] == "resolved"
    # the other org's admin cannot touch it
    assert _replay(client, auth.adminB, _call("maintenanceService.updateStatus", MOBILE_TEST_ID=rid)).status_code == 404


def test_flow_record_payment_from_mobile(client, auth, world):
    import models as M
    call = _call("tenantService.recordPayment", MOBILE_TEST_ID=world["A"]["tenant"])
    r = _replay(client, auth.adminA, call)
    assert r.status_code == 201, r.get_data(as_text=True)
    assert r.get_json()["remaining"] == 400.0
    assert M.PaymentRecord.query.filter_by(tenant_id=world["A"]["tenant"]).count() == 1
    # cross-org and tenant-role callers are refused
    assert _replay(client, auth.adminB, call).status_code == 404
    assert _replay(client, auth.tenantA, call).status_code == 403


def test_flow_tenant_submit_and_view_from_mobile(client, auth, world):
    sub = _replay(client, auth.tenantA, _call("portalService.submitMaintenance"))
    assert sub.status_code == 201, sub.get_data(as_text=True)
    mine = _replay(client, auth.tenantA, _call("portalService.getMaintenance"))
    assert mine.status_code == 200
    assert any(i["title"] == "Leak" and i["status"] == "open" for i in mine.get_json())
    for name in ("portalService.getMe", "portalService.getInvoices", "portalService.getPayments", "portalService.getLease"):
        assert _replay(client, auth.tenantA, _call(name)).status_code == 200, name


def test_tenant_cannot_file_against_someone_elses_property(client, auth, world):
    r = client.post("/portal/maintenance", headers=auth.tenantA,
                    json={"title": "x", "description": "y", "property_id": world["B"]["prop"]})
    assert r.status_code == 403


def test_mobile_sources_never_ship_a_placeholder_url_or_wrong_role_names():
    root = os.path.join(os.path.dirname(HERE), "mobile")
    text = ""
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d != "node_modules"]
        text += "".join(open(os.path.join(dp, f), errors="ignore").read() for f in fn if f.endswith(".js"))
    assert "your-backend-api.com" not in text
    assert "=== 'manager'" not in text and "=== 'admin'" not in text
