"""Role-scoped assistant: each login only ever sees its own data."""
from datetime import date, timedelta

from tests.conftest import login


def ask(client, headers, q):
    r = client.post("/assistant/ask", json={"question": q}, headers=headers)
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def test_platform_admin_clients_and_overdue(client, auth, world):
    a = ask(client, auth.root, "How many clients do I have?")
    assert "2 clients" in a["answer"] and "Org A" in a["answer"] and "Org B" in a["answer"]
    a = ask(client, auth.root, "Who is overdue?")
    assert "Tenant A" in a["answer"] and "Tenant B" in a["answer"]


def test_management_scoped_to_own_org(client, auth, world):
    a = ask(client, auth.adminA, "Who is overdue?")
    assert "Tenant A" in a["answer"] and "Tenant B" not in a["answer"]
    a = ask(client, auth.ownerA, "Who didn't pay this month?")
    assert "Tenant B" not in a["answer"]
    a = ask(client, auth.adminA, "How many clients do I have?")
    assert "Org B" not in a["answer"]


def test_paid_answers(client, auth, world, app):
    from extensions import db
    import models as M
    with app.app_context():
        inv = M.RentInvoice.query.get(world["A"]["inv"])
        inv.is_paid = True
        db.session.add(M.PaymentRecord(tenant_id=inv.tenant_id, invoice_id=inv.id,
                                       amount_paid=1000.0, status="confirmed"))
        db.session.commit()
    a = ask(client, auth.adminA, "Who paid this month?")
    assert "Tenant A" in a["answer"]
    a = ask(client, auth.adminA, "Did Tenant A pay?")
    assert "paid" in a["answer"].lower()


def test_tenant_own_data_only(client, auth, world):
    a = ask(client, auth.tenantA, "When is my rent due?")
    assert "$1,000.00" in a["answer"]
    a = ask(client, auth.tenantA, "Who paid and who is overdue?")
    assert "only show your own" in a["answer"]
    assert "Tenant B" not in a["answer"]
    a = ask(client, auth.tenantA, "My maintenance status")
    assert "Leak A" in a["answer"] and "Leak B" not in a["answer"]


def test_tenant_typed_maintenance_create(client, auth, world, app):
    a = ask(client, auth.tenantA, "Report maintenance: kitchen sink leaking")
    assert "created" in a["answer"] or "sent" in a["answer"]
    import models as M
    with app.app_context():
        req = M.MaintenanceRequest.query.filter_by(tenant_id=world["A"]["tenant"]).order_by(
            M.MaintenanceRequest.id.desc()).first()
        assert "kitchen sink" in req.title.lower()


def test_maintenance_staff_jobs_and_typed_update(client, world, app):
    from extensions import db
    import models as M
    with app.app_context():
        u = M.User(name="Mike Fix", email="mike@test.com", role="maintenance",
                   org_id=world["A"]["org"])
        u.set_password("Passw0rd!long")
        db.session.add(u)
        db.session.flush()
        staff = M.MaintenanceStaff(org_id=world["A"]["org"], name="Mike Fix",
                                   email="mike@test.com", trade="plumbing", user_id=u.id)
        db.session.add(staff)
        db.session.flush()
        req = M.MaintenanceRequest.query.get(world["A"]["req"])
        req.assigned_staff_id = staff.id
        req.org_id = world["A"]["org"]
        other = M.MaintenanceRequest.query.get(world["B"]["req"])
        other.org_id = world["B"]["org"]
        db.session.commit()
        rid = req.id
    h = login(client, "mike@test.com")
    a = ask(client, h, "What maintenance is assigned to me?")
    assert "Leak A" in a["answer"] and "Leak B" not in a["answer"]
    a = ask(client, h, f"start {rid}")
    assert "In Progress" in a["answer"]
    a = ask(client, h, f"done {rid}")
    assert "Resolved" in a["answer"]
    # Cannot touch a job that isn't theirs
    a = ask(client, h, f"done {world['B']['req']}")
    assert "isn't assigned to you" in a["answer"]


def test_assistant_requires_login(client):
    assert client.post("/assistant/ask", json={"question": "hi"}).status_code == 401
    assert client.get("/assistant/suggestions").status_code == 401
