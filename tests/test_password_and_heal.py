import pytest
from tests.conftest import login

NEW = "Brand-new-pass-99"


@pytest.mark.parametrize("email", ["root@test.com", "ownerA@test.com", "adminA@test.com", "tenantA@test.com", "maint@test.com"])
def test_every_role_can_change_password(app, client, world, email):
    from extensions import db
    import models as M
    m = M.User(name="M", email="maint@test.com", role="maintenance", org_id=world["A"]["org"])
    m.set_password("Passw0rd!long"); db.session.add(m); db.session.commit()
    h = login(client, email)
    assert client.post("/auth/change-password", headers=h, json={"current_password": "wrong-wrong-1", "new_password": NEW}).status_code == 403
    assert client.post("/auth/change-password", headers=h, json={"current_password": "Passw0rd!long", "new_password": "short"}).status_code == 400
    r = client.post("/auth/change-password", headers=h, json={"current_password": "Passw0rd!long", "new_password": NEW})
    assert r.status_code == 200
    assert client.get("/auth/me", headers=h).status_code == 401                      # old session is dead
    assert client.post("/auth/login", json={"email": email, "password": "Passw0rd!long"}).status_code == 401
    assert client.post("/auth/login", json={"email": email, "password": NEW}).status_code == 200


def test_only_listed_orgless_logins_are_promoted(app, client, world):
    """Nobody becomes platform admin just for having no organisation; a client's login is never promoted."""
    from extensions import db
    import models as M
    from bootstrap_roles import heal_platform_admins
    u = M.User(name="Old", email="old@test.com", role="super_admin", org_id=None)
    u.set_password("Passw0rd!long")
    other = M.User(name="Env", email="env@test.com", role="super_admin", org_id=world["A"]["org"])
    other.set_password("Passw0rd!long")
    db.session.add_all([u, other]); db.session.commit()
    heal_platform_admins()
    assert M.User.query.filter_by(email="old@test.com").first().role == "super_admin"          # not listed: unchanged
    old_h = login(client, "old@test.com")
    import os; os.environ["PLATFORM_ADMIN_EMAILS"] = "OLD@test.com,env@test.com"
    try:
        heal_platform_admins()
    finally:
        os.environ.pop("PLATFORM_ADMIN_EMAILS")
    assert M.User.query.filter_by(email="old@test.com").first().role == "platform_admin"
    assert M.User.query.filter_by(email="env@test.com").first().role == "super_admin"           # a client's login: never
    assert M.User.query.filter_by(email="ownerA@test.com").first().role == "super_admin"
    assert client.get("/properties", headers=old_h).status_code == 401                          # stale token rejected
    h = login(client, "old@test.com")
    assert len(client.get("/properties", headers=h).get_json()) == 2                            # both orgs
