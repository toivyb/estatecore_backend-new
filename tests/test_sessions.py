import time
from datetime import timedelta

from tests.conftest import login


def _login_full(client, email="adminA@test.com"):
    r = client.post("/auth/login", json={"email": email, "password": "Passw0rd!long"})
    assert r.status_code == 200
    return r.get_json()


def test_login_returns_both_tokens(client, world):
    body = _login_full(client)
    assert body["access_token"] and body["refresh_token"] and body["access_token"] != body["refresh_token"]


def test_refresh_rotates_and_old_refresh_dies(client, world):
    first = _login_full(client)
    r = client.post("/auth/refresh", headers={"Authorization": f"Bearer {first['refresh_token']}"})
    assert r.status_code == 200
    second = r.get_json()
    assert second["refresh_token"] != first["refresh_token"]
    ok = client.get("/dashboard/metrics", headers={"Authorization": f"Bearer {second['access_token']}"})
    assert ok.status_code == 200
    reuse = client.post("/auth/refresh", headers={"Authorization": f"Bearer {first['refresh_token']}"})
    assert reuse.status_code == 401 and reuse.get_json()["code"] == "TOKEN_REVOKED"


def test_access_token_cannot_refresh_and_refresh_cannot_access(client, world):
    t = _login_full(client)
    assert client.post("/auth/refresh", headers={"Authorization": f"Bearer {t['access_token']}"}).status_code in (401, 422)
    assert client.get("/dashboard/metrics", headers={"Authorization": f"Bearer {t['refresh_token']}"}).status_code in (401, 422)


def test_logout_revokes_access_and_refresh(client, world):
    t = _login_full(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    assert client.post("/auth/logout", headers=h, json={"refresh_token": t["refresh_token"]}).status_code == 200
    assert client.get("/dashboard/metrics", headers=h).status_code == 401
    assert client.post("/auth/refresh", headers={"Authorization": f"Bearer {t['refresh_token']}"}).status_code == 401


def test_refresh_picks_up_role_change(client, world):
    import models as M
    from extensions import db
    t = _login_full(client)
    user = M.User.query.filter_by(email="adminA@test.com").first()
    user.role = "tenant"
    db.session.commit()
    # a role change takes effect at once: the old access token and the refresh token both stop working
    assert client.get("/tenants", headers={"Authorization": f"Bearer {t['access_token']}"}).status_code == 401
    assert client.post("/auth/refresh", headers={"Authorization": f"Bearer {t['refresh_token']}"}).status_code == 401


def test_expired_access_token_reports_code(app, client, world):
    app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(seconds=-1)
    t = _login_full(client)
    r = client.get("/dashboard/metrics", headers={"Authorization": f"Bearer {t['access_token']}"})
    assert r.status_code == 401 and r.get_json()["code"] == "TOKEN_EXPIRED"


def test_report_download_links_are_scoped_and_short_lived(client, auth, world):
    r = client.post("/reports/link", headers=auth.adminA, json={"type": "rentRoll"})
    assert r.status_code == 200
    url = r.get_json()["url"]
    assert client.get(url).status_code == 200                                        # browser tab, no header
    assert client.get("/reports/late-fees?" + url.split("?")[1]).status_code == 401  # bound to its own path
    token = url.split("dl=")[1].split("&")[0]
    assert client.get("/tenants", headers={"Authorization": f"Bearer {token}"}).status_code == 401  # useless elsewhere
    assert client.get("/reports/rent-roll").status_code == 401                       # no token at all
    assert client.post("/reports/link", headers=auth.tenantA, json={"type": "rentRoll"}).status_code == 403
    # a normal login token in the URL is not accepted as a download credential
    normal = auth.adminA["Authorization"].split()[1]
    assert client.get(f"/reports/rent-roll?dl={normal}").status_code == 401
