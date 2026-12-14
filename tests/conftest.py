import os
import sys
from datetime import date, datetime, timedelta

os.environ["FLASK_ENV"] = "development"
os.environ.setdefault("ML_MODEL_DIR", "/tmp/estatecore_test_models")
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/estatecore_test_uploads")
os.environ.setdefault("SECRETS_KEY_FILE", "/tmp/estatecore_test_secrets.key")
os.environ.setdefault("SCHEDULER_LOCK_FILE", "/tmp/estatecore_test_scheduler.lock")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from config import Config


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "test-secret-key-test-secret-key-0001"
    JWT_SECRET_KEY = "test-jwt-secret-key-test-secret-key-01"
    RATELIMIT_ENABLED = False


@pytest.fixture()
def app():
    from estatecore_backend import create_app
    from extensions import db
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def world(app):
    """Two organisations, each with an admin, a property, a tenant (with lease + unpaid invoice)."""
    from extensions import db
    import models as M

    def make_org(tag):
        org = M.Organization(name=f"Org {tag}")
        db.session.add(org)
        db.session.flush()
        admin = M.User(name=f"Admin {tag}", email=f"admin{tag}@test.com", role="property_manager", org_id=org.id)
        admin.set_password("Passw0rd!long")
        tenant = M.User(name=f"Tenant {tag}", email=f"tenant{tag}@test.com", role="tenant", org_id=org.id)
        tenant.set_password("Passw0rd!long")
        prop = M.Property(name=f"Building {tag}", address="1 Main St", units=4, org_id=org.id)
        db.session.add_all([admin, tenant, prop])
        db.session.flush()
        db.session.add(M.Lease(tenant_id=tenant.id, property_id=prop.id, unit_number="1A", monthly_rent=1000.0,
                               start_date=date.today() - timedelta(days=100), is_active=True, org_id=org.id))
        inv = M.RentInvoice(tenant_id=tenant.id, property_id=prop.id, amount_due=1000.0,
                            due_date=date.today() - timedelta(days=3), is_paid=False, org_id=org.id)
        req = M.MaintenanceRequest(tenant_id=tenant.id, property_id=prop.id, title=f"Leak {tag}",
                                   description="drip", status="Pending")
        db.session.add_all([inv, req])
        db.session.flush()
        return dict(org=org.id, admin=admin.id, tenant=tenant.id, prop=prop.id, inv=inv.id, req=req.id,
                    admin_email=admin.email, tenant_email=tenant.email)

    a, b = make_org("A"), make_org("B")
    sa = M.User(name="Root", email="root@test.com", role="platform_admin")      # the platform operator
    sa.set_password("Passw0rd!long")
    db.session.add(sa)
    for tag, d in (("A", a), ("B", b)):                                       # each customer's own account owner
        o = M.User(name=f"Owner {tag}", email=f"owner{tag}@test.com", role="super_admin", org_id=d["org"])
        o.set_password("Passw0rd!long")
        db.session.add(o)
    db.session.commit()
    return {"A": a, "B": b}


def login(client, email, password="Passw0rd!long"):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_data(as_text=True)
    return {"Authorization": f"Bearer {r.get_json()['access_token']}"}


@pytest.fixture()
def auth(client, world):
    class Auth:
        adminA = login(client, "adminA@test.com")
        adminB = login(client, "adminB@test.com")
        ownerA = login(client, "ownerA@test.com")
        ownerB = login(client, "ownerB@test.com")
        tenantA = login(client, "tenantA@test.com")
        root = login(client, "root@test.com")
    return Auth


@pytest.fixture(autouse=True)
def isolated_model_dir(tmp_path, monkeypatch):
    """Every test gets an empty model directory (no leakage between tests or runs)."""
    from ai_modules.ml import core
    monkeypatch.setattr(core, "MODEL_DIR", str(tmp_path / "models"))
    core._cache.clear()


PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def sign_lease(client, headers, lease_id):
    """Upload a signed lease so the pending lease becomes active (the tenant moves in)."""
    import io
    r = client.post(f"/leases/{lease_id}/document", data={"file": (io.BytesIO(PDF), "lease.pdf")},
                    headers=headers, content_type="multipart/form-data")
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.get_json()


def first_admin(client, email="first@test.com"):
    """A brand-new account owner who has no organization yet (their first write creates it); returns auth headers."""
    from extensions import db
    import models as M
    if not M.User.query.filter_by(email=email).first():
        u = M.User(name="First owner", email=email, role="super_admin")
        u.set_password("Passw0rd!long")
        db.session.add(u)
        db.session.commit()
    return login(client, email)
