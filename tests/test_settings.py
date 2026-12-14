import mailer
from tests.conftest import login

PW = "Passw0rd!long"


def test_settings_super_admin_only_and_secrets_hidden(client, world, monkeypatch):
    monkeypatch.setattr("org_settings.socket.getaddrinfo", lambda h, p: [(2, 1, 6, "", ("93.184.216.34", 0))])
    mgr = login(client, world["A"]["admin_email"])
    assert client.get("/settings", headers=mgr).status_code == 403
    root = login(client, "root@test.com")
    r = client.put("/settings/email", json={"password": "Passw0rd!long", "smtp_host": "smtp.example.com", "smtp_port": 587, "smtp_user": "u",
                                            "smtp_password": "s3cret", "mail_from": "me@example.com"}, headers=root)
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "s3cret" not in body and r.get_json()["email"]["has_password"] and r.get_json()["email"]["active_source"] == "app"
    # blank password keeps the saved one
    client.put("/settings/email", json={"password": "Passw0rd!long", "smtp_host": "smtp.example.com", "mail_from": "me@example.com"}, headers=root)
    assert client.get("/settings", headers=root).get_json()["email"]["has_password"] is True


def test_mail_host_must_not_be_local(client, world):
    root = login(client, "root@test.com")
    r = client.put("/settings/email", json={"password": "Passw0rd!long", "smtp_host": "127.0.0.1", "mail_from": "a@b.com"}, headers=root)
    assert r.status_code == 400


def test_test_email_and_whatsapp(client, world, monkeypatch):
    root = login(client, "root@test.com")
    assert client.post("/settings/email/test", json={"to": "a@b.com"}, headers=root).status_code == 422   # not configured
    sent = {}
    monkeypatch.setattr("settings_routes.send_mail_detail", lambda to, s, b, org: (sent.setdefault("to", to) and True, "Sent"))
    assert client.post("/settings/email/test", json={"to": "a@b.com"}, headers=root).status_code == 200 and sent["to"] == "a@b.com"
    assert client.put("/settings/whatsapp", json={"password": "Passw0rd!long", "provider": "twilio"}, headers=root).status_code == 400
    assert client.put("/settings/whatsapp", json={"password": "Passw0rd!long", "provider": "twilio", "twilio_sid": "AC1", "whatsapp_from": "+15550001111", "token": "TOPSECRET99"}, headers=root).get_json()["whatsapp"]["configured"]
    calls = []

    class R:
        status_code = 201
    monkeypatch.setattr("whatsapp.requests.post", lambda url, **k: calls.append((url, k)) or R())
    assert client.post("/settings/whatsapp/test", json={"to": "+1 555 222 3333"}, headers=root).status_code == 200
    assert "twilio.com" in calls[0][0] and calls[0][1]["data"]["To"] == "whatsapp:+15552223333"
    assert "TOPSECRET99" not in client.get("/settings", headers=root).get_data(as_text=True)
