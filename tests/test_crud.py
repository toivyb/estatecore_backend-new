import pytest

from tests.conftest import login


def test_operator_must_pick_a_client_but_an_orgless_account_owner_gets_one(client, world, app):
    from extensions import db
    from models import Organization, User
    root = login(client, "root@test.com")
    n = Organization.query.count()
    r = client.post("/properties", json={"name": "Stray", "address": "1 St", "units": 1}, headers=root)
    assert r.status_code == 400 and r.get_json()["code"] == "CLIENT_REQUIRED"      # no stray organization is created
    assert Organization.query.count() == n and User.query.filter_by(email="root@test.com").first().org_id is None
    r = client.post("/properties", json={"name": "Ok", "address": "1 St", "units": 1, "client_id": world["A"]["org"]}, headers=root)
    assert r.status_code == 201 and r.get_json()["org_id"] == world["A"]["org"]
    # a tenant never gets an organization of their own
    from decorators import ensure_org
    from werkzeug.exceptions import HTTPException
    t = User.query.filter_by(email="tenantA@test.com").first()
    t.org_id = None
    db.session.flush()
    with pytest.raises(HTTPException) as e:
        ensure_org(t)
    assert e.value.response.status_code == 403
    db.session.rollback()


def test_first_admin_without_org_can_add_and_remove(client, world):
    from extensions import db
    from models import User
    u = User(name="First", email="first@test.com", role="super_admin")
    u.set_password("Passw0rd!long")
    db.session.add(u)
    db.session.commit()
    h = login(client, "first@test.com")
    r = client.post("/properties", json={"name": "Maple Court", "address": "5 Oak St", "units": 6}, headers=h)
    assert r.status_code == 201, r.get_data(as_text=True)
    pid, org = r.get_json()["id"], r.get_json()["org_id"]
    assert org is not None                       # attached to a real organisation, not orphaned
    r = client.post("/tenants", json={"name": "Sam", "email": "sam@test.com", "password": "Passw0rd!long"}, headers=h)
    assert r.status_code == 201 and r.get_json()["org_id"] == org
    tid = r.get_json()["id"]
    assert client.delete(f"/tenants/{tid}", headers=h).status_code == 200
    assert client.delete(f"/properties/{pid}", headers=h).status_code == 200


def test_delete_property_and_tenant_that_have_history(client, world, auth):
    A = world["A"]
    r = client.delete(f"/tenants/{A['tenant']}", headers=auth.adminA)
    assert r.status_code == 409, r.get_data(as_text=True)      # history is protected, never a 500
    r = client.delete(f"/properties/{A['prop']}", headers=auth.adminA)
    assert r.status_code == 409, r.get_data(as_text=True)
