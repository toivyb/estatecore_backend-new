from tests.conftest import login


def test_totals_count_only_confirmed_money_and_real_balances(client, world, auth):
    A = world["A"]
    inv = A["inv"]
    # a pending (unconfirmed) payment of 400 -> not income yet, balance unchanged
    t = login(client, A["tenant_email"])
    assert client.post(f"/portal/pay/{inv}", json={"method": "cash", "amount": 400}, headers=t).status_code == 403   # tenants can't record cash
    import models as M
    from extensions import db
    db.session.add(M.PaymentRecord(tenant_id=A["tenant"], invoice_id=inv, amount_paid=400, method="bank_transfer", status="pending"))
    db.session.commit()
    s = client.get("/reports/summary", headers=auth.adminA).get_json()
    assert s["total_collected"] == 0 and s["total_outstanding"] == 1000
    d = client.get("/dashboard/metrics", headers=auth.adminA).get_json()
    assert d["rent_collected"] == 0 and d["rent_outstanding"] == 1000
    # the manager confirms it: now it's income and the balance drops (part-paid)
    pays = [p for p in client.get("/payments/pending", headers=auth.adminA).get_json()] if client.get("/payments/pending", headers=auth.adminA).status_code == 200 else []
    import models as M
    rec = M.PaymentRecord.query.filter_by(invoice_id=inv).first()
    assert client.post(f"/payments/{rec.id}/confirm", json={}, headers=auth.adminA).status_code == 200
    s = client.get("/reports/summary", headers=auth.adminA).get_json()
    assert s["total_collected"] == 400 and s["total_outstanding"] == 600
    d = client.get("/dashboard/metrics", headers=auth.adminA).get_json()
    assert d["rent_collected"] == 400 and d["rent_outstanding"] == 600
    # another organisation's money never mixes in
    assert client.get("/reports/summary", headers=auth.adminB).get_json()["total_collected"] == 0
