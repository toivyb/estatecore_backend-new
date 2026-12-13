def test_app_boots_and_health(client):
    r = client.get("/health")
    assert r.status_code == 200


def test_expected_blueprints_registered(app):
    rules = {r.rule for r in app.url_map.iter_rules()}
    for must in ("/auth/login", "/dashboard/metrics", "/maintenance", "/hoa/dues", "/camera/events",
                 "/payments/webhook", "/ai/dashboard", "/properties/<int:pid>/financials"):
        assert must in rules, must


def test_login_ok_and_bad(client, world):
    assert client.post("/auth/login", json={"email": "adminA@test.com", "password": "Passw0rd!long"}).status_code == 200
    assert client.post("/auth/login", json={"email": "adminA@test.com", "password": "nope"}).status_code == 401
    assert client.post("/auth/login", json={}).status_code == 400


def test_protected_routes_need_token(client):
    for path in ("/dashboard/metrics", "/properties", "/maintenance", "/hoa/members", "/camera/events", "/ai/dashboard"):
        assert client.get(path).status_code == 401, path


def test_dashboard_flat_shape(client, auth, world):
    m = client.get("/dashboard/metrics", headers=auth.adminA).get_json()
    for key in ("total_properties", "total_tenants", "occupancy_rate", "open_maintenance",
                "rent_collected", "rent_outstanding"):
        assert key in m, key
    assert m["total_properties"] == 1 and m["total_tenants"] == 1
    assert m["open_maintenance"] == 1 and m["rent_outstanding"] == 1000.0
