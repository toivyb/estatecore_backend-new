"""One organisation must never see or touch another's data."""


def ids(resp):
    body = resp.get_json()
    items = body if isinstance(body, list) else next((v for v in body.values() if isinstance(v, list)), [])
    return {i.get("id") for i in items}


def test_lists_are_scoped(client, auth, world):
    A, B = world["A"], world["B"]
    assert ids(client.get("/properties", headers=auth.adminA)) == {A["prop"]}
    assert B["tenant"] not in ids(client.get("/tenants", headers=auth.adminA))
    assert B["req"] not in ids(client.get("/maintenance", headers=auth.adminA))
    assert B["inv"] not in ids(client.get("/invoices", headers=auth.adminA))
    assert B["inv"] not in ids(client.get("/payments/invoices", headers=auth.adminA))


def test_direct_access_to_other_org_is_404(client, auth, world):
    B = world["B"]
    assert client.get(f"/properties/{B['prop']}", headers=auth.adminA).status_code == 404
    assert client.get(f"/properties/{B['prop']}/financials", headers=auth.adminA).status_code == 404
    assert client.get(f"/tenants/{B['tenant']}", headers=auth.adminA).status_code == 404
    assert client.get(f"/tenants/{B['tenant']}/payments", headers=auth.adminA).status_code == 404
    assert client.get(f"/maintenance/{B['req']}", headers=auth.adminA).status_code == 404
    assert client.get(f"/ai/property/{B['prop']}/health", headers=auth.adminA).status_code == 404
    assert client.get(f"/ai/tenant/{B['tenant']}/delay-risk", headers=auth.adminA).status_code == 404


def test_cannot_write_into_other_org(client, auth, world):
    B = world["B"]
    r = client.post("/maintenance", headers=auth.adminA, json={"property_id": B["prop"], "tenant_id": B["tenant"], "title": "x", "description": "y"})
    assert r.status_code in (403, 404)
    r = client.patch(f"/maintenance/{B['req']}", headers=auth.adminA, json={"status": "resolved"})
    assert r.status_code in (403, 404)
    r = client.post("/payments/record-cash", headers=auth.adminA, json={"invoice_id": B["inv"], "amount_paid": 1000})
    assert r.status_code == 404


def test_tenant_cannot_use_admin_routes(client, auth):
    assert client.get("/tenants", headers=auth.tenantA).status_code == 403
    assert client.get("/payments/pending", headers=auth.tenantA).status_code == 403
    assert client.get("/hoa/members", headers=auth.tenantA).status_code == 403
    assert client.get("/camera/events", headers=auth.tenantA).status_code == 403


def test_dashboard_counts_only_own_org(client, auth):
    assert client.get("/dashboard/metrics", headers=auth.adminA).get_json()["total_properties"] == 1
    assert client.get("/dashboard/metrics", headers=auth.root).get_json()["total_properties"] == 2


def test_ai_dashboard_scoped(client, auth, world):
    body = client.get("/ai/dashboard", headers=auth.adminA).get_json()
    props = {p["property_id"] for p in body["properties_at_risk"]}
    assert world["B"]["prop"] not in props
    assert all(i.get("property_id") != world["B"]["prop"] for i in body["top_leakage_items"])
