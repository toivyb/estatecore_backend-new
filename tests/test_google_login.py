"""Sign in with Google: only people who already have an EstateCore login get in."""
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

PW = "Passw0rd!long"
CID = "123456789012-abcdefghijklmnop.apps.googleusercontent.com"


@pytest.fixture()
def google(monkeypatch):
    import auth
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class Keys:
        def get_signing_key_from_jwt(self, token):
            return type("K", (), {"key": key.public_key()})()
    monkeypatch.setattr(auth, "_google_keys", Keys())

    def token(email, verified=True, aud=CID, iss="https://accounts.google.com", signer=key):
        now = int(time.time())
        return jwt.encode({"iss": iss, "aud": aud, "sub": "1001", "email": email, "email_verified": verified,
                           "iat": now, "exp": now + 600}, signer, algorithm="RS256")
    return token


def _on(client, auth):
    r = client.put("/platform/settings", headers=auth.root, json={"values": {"GOOGLE_CLIENT_ID": CID}, "password": PW})
    assert r.status_code == 200, r.get_data(as_text=True)


def test_google_button_only_when_set_up(client, world, auth, google):
    assert client.get("/auth/config").get_json() == {"google_client_id": None}
    assert client.post("/auth/google", json={"credential": google("tenantA@test.com")}).status_code == 503
    assert client.put("/platform/settings", headers=auth.root, json={"values": {"GOOGLE_CLIENT_ID": "nope"}, "password": PW}).status_code == 400
    _on(client, auth)
    assert client.get("/auth/config").get_json()["google_client_id"] == CID


def test_google_login_for_existing_users_only(client, world, auth, google):
    _on(client, auth)
    r = client.post("/auth/google", json={"credential": google("TenantA@Test.com")})     # email case doesn't matter
    assert r.status_code == 200, r.get_data(as_text=True)
    body = r.get_json()
    assert body["user"]["email"] == "tenantA@test.com" and body["user"]["role"] == "tenant"
    assert client.get("/portal/me", headers={"Authorization": f"Bearer {body['access_token']}"}).status_code == 200
    r = client.post("/auth/google", json={"credential": google("stranger@gmail.com")})
    assert r.status_code == 403 and r.get_json()["code"] == "NO_ACCOUNT"


def test_google_tokens_are_really_checked(client, world, auth, google):
    _on(client, auth)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for bad in (google("tenantA@test.com", verified=False),
                google("tenantA@test.com", aud="999999999-other.apps.googleusercontent.com"),
                google("tenantA@test.com", iss="https://evil.example.com"),
                google("tenantA@test.com", signer=other),
                "not-a-token"):
        r = client.post("/auth/google", json={"credential": bad})
        assert r.status_code == 401, (bad[:20], r.get_data(as_text=True))


def test_deactivated_user_cannot_use_google(client, world, auth, google):
    import models as M
    from extensions import db
    _on(client, auth)
    M.User.query.filter_by(email="tenantA@test.com").one().is_active = False
    db.session.commit()
    assert client.post("/auth/google", json={"credential": google("tenantA@test.com")}).status_code == 403
