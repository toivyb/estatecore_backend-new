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
    new = client.post("/auth/refresh", headers={"Authorization": f"Bearer {t['refresh_token']}"}).get_json()
    assert client.get("/tenants", headers={"Authorization": f"Bearer {new['access_token']}"}).status_code == 403


def test_expired_access_token_reports_code(app, client, world):
    app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(seconds=-1)
    t = _login_full(client)
    r = client.get("/dashboard/metrics", headers={"Authorization": f"Bearer {t['access_token']}"})
    assert r.status_code == 401 and r.get_json()["code"] == "TOKEN_EXPIRED"
