"""Server settings edited in the app by the platform admin (instead of the server's .env file)."""
from datetime import date, timedelta

PW = "Passw0rd!long"
SK = "sk_test_" + "A1b2C3d4E5f6G7h8I9j0"


def _put(client, h, values=None, clear=None, password=PW):
    return client.put("/platform/settings", headers=h, json={"values": values or {}, "clear": clear or [], "password": password})


def test_only_the_platform_admin_and_only_with_password(client, world, auth):
    assert client.get("/platform/settings", headers=auth.ownerA).status_code == 403
    assert client.put("/platform/settings", headers=auth.adminA, json={"values": {"RENT_DUE_DAY": 5}, "password": PW}).status_code == 403
    v = client.get("/platform/settings", headers=auth.root).get_json()
    keys = {f["key"] for s in v["sections"] for f in s["fields"]}
    assert {"STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "BASE_URL", "RENT_DUE_DAY", "LPR_MIN_CONFIDENCE"} <= keys and "GATE_API_KEY" not in keys
    assert "SECRET_KEY" in v["server_only"] and "DATABASE_URL" not in keys
    r = _put(client, auth.root, {"RENT_DUE_DAY": 5}, password="wrong")
    assert r.status_code == 403 and r.get_json()["code"] == "PASSWORD_REQUIRED"


def test_stripe_key_is_saved_encrypted_and_never_shown(client, world, auth):
    import stripe
    import models as M
    assert _put(client, auth.root, {"STRIPE_SECRET_KEY": "pk_test_nope"}).status_code == 400
    r = _put(client, auth.root, {"STRIPE_SECRET_KEY": SK, "STRIPE_WEBHOOK_SECRET": "whsec_" + "x" * 20})
    assert r.status_code == 200, r.get_data(as_text=True)
    body = r.get_data(as_text=True)
    assert SK not in body and "whsec_xxxx" not in body
    f = {x["key"]: x for s in r.get_json()["sections"] for x in s["fields"]}
    assert f["STRIPE_SECRET_KEY"]["set"] and f["STRIPE_SECRET_KEY"]["masked"].endswith("I9j0") and f["STRIPE_SECRET_KEY"]["source"] == "app"
    assert stripe.api_key == SK
    row = M.PlatformConfig.query.get(1)
    assert SK not in (row.data_encrypted or "")                       # stored encrypted
    ev = M.AuditEvent.query.filter_by(action="platform.settings_changed").all()
    assert ev and all(SK not in (e.detail or "") for e in ev)         # the log names keys, never values
    # a blank secret keeps the saved one; "clear" removes it
    _put(client, auth.root, {"STRIPE_SECRET_KEY": ""})
    assert stripe.api_key == SK
    _put(client, auth.root, clear=["STRIPE_SECRET_KEY"])
    import os
    assert stripe.api_key == os.environ.get("STRIPE_SECRET_KEY", "")      # back to the server file's key


def test_rent_rules_from_the_app(client, world, auth, app):
    import models as M
    from extensions import db
    from billing import due_date_for
    from late_fees import apply_late_fees
    assert _put(client, auth.root, {"RENT_DUE_DAY": 40}).status_code == 400
    assert _put(client, auth.root, {"RENT_DUE_DAY": 5, "LATE_FEE_GRACE_DAYS": 10, "LATE_FEE_PERCENT": 10, "LATE_FEE_MIN": 0}).status_code == 200
    assert due_date_for(date(2027, 3, 1)) == date(2027, 3, 5)
    inv_id = world["A"]["inv"]                              # $1000, 3 days late: inside the 10-day grace
    db.session.commit()
    apply_late_fees(app)
    assert M.LateFeeCharge.query.filter_by(invoice_id=inv_id).count() == 0
    M.RentInvoice.query.get(inv_id).due_date = date.today() - timedelta(days=11)
    db.session.commit()
    apply_late_fees(app)
    assert M.LateFeeCharge.query.filter_by(invoice_id=inv_id).one().amount == 100.0


def test_web_address_gate_key_and_platform_admins(client, world, auth):
    import models as M
    assert _put(client, auth.root, {"BASE_URL": "app.example.com/x"}).status_code == 400
    v = _put(client, auth.root, {"BASE_URL": "https://app.example.com/", "LPR_MIN_CONFIDENCE": 80}).get_json()
    assert v["public_url"] == "https://app.example.com"
    assert v["webhooks"]["connect"] == "https://app.example.com/api/payments/connect/webhook"
    import platform_config
    assert platform_config.get_float("LPR_MIN_CONFIDENCE") == 80
    # extra platform admin logins take effect right away
    from extensions import db
    newop = M.User(name="New operator", email="newop@test.com", role="super_admin")      # no client of their own
    newop.set_password("Passw0rd!long")
    db.session.add(newop)
    db.session.commit()
    assert _put(client, auth.root, {"PLATFORM_ADMIN_EMAILS": "newop@test.com,ownerB@test.com"}).status_code == 200
    assert M.User.query.filter_by(email="newop@test.com").one().role == "platform_admin"
    assert M.User.query.filter_by(email="ownerB@test.com").one().role == "super_admin"    # a client's owner is never promoted
    assert _put(client, auth.root, {"PLATFORM_ADMIN_EMAILS": "not-an-email"}).status_code == 400


def test_login_lifetime_from_the_app_and_back(client, world, auth, app):
    from datetime import timedelta as td
    assert _put(client, auth.root, {"ACCESS_TOKEN_MINUTES": 45}).status_code == 200
    client.get("/health")
    assert app.config["JWT_ACCESS_TOKEN_EXPIRES"] == td(minutes=45)
    _put(client, auth.root, clear=["ACCESS_TOKEN_MINUTES"])
    client.get("/health")
    assert app.config["JWT_ACCESS_TOKEN_EXPIRES"] == td(minutes=30)
