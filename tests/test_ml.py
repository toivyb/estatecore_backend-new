import random
from datetime import date, datetime, timedelta

import models as M
from extensions import db
from ai_modules.ml import rent_delay_ml, maintenance_ml, anomaly_ml
from ai_modules.rent_delay_predictor import predict_delay


def test_models_refuse_to_train_without_enough_data(app, world):
    for mod in (rent_delay_ml, maintenance_ml, anomaly_ml):
        r = mod.train(db.session)
        assert r["trained"] is False and "not enough" in r["reason"]
    # no model saved -> rule-based fallback, labelled as such
    assert predict_delay(world["A"]["tenant"], db.session)["method"] == "rules"


def test_rent_delay_model_learns_and_is_used(app, world):
    random.seed(7)
    today = date.today()
    org = world["A"]["org"]
    for i in range(30):
        t = M.User(name=f"x{i}", email=f"x{i}@t.com", role="tenant", org_id=org)
        db.session.add(t)
        db.session.flush()
        propensity = 0.85 if i % 2 else 0.05
        for m in range(12, 0, -1):
            due = today - timedelta(days=30 * m)
            inv = M.RentInvoice(tenant_id=t.id, property_id=world["A"]["prop"], amount_due=900, due_date=due, is_paid=True, org_id=org)
            db.session.add(inv)
            db.session.flush()
            late = random.random() < propensity
            paid = due + timedelta(days=random.randint(3, 10) if late else random.randint(-3, 0))
            db.session.add(M.PaymentRecord(tenant_id=t.id, invoice_id=inv.id, amount_paid=900, method="cash", status="confirmed",
                                           payment_date=datetime.combine(paid, datetime.min.time())))
    db.session.commit()
    r = rent_delay_ml.train(db.session)
    assert r["trained"] is True and r["holdout_auc"] > 0.7
    risky = M.User.query.filter_by(email="x1@t.com").first().id
    safe = M.User.query.filter_by(email="x0@t.com").first().id
    pr, ps = predict_delay(risky, db.session), predict_delay(safe, db.session)
    assert pr["method"] == "ml" and pr["risk"] > ps["risk"]


def test_models_status_and_train_endpoints(client, auth):
    assert client.get("/ai/models", headers=auth.adminA).status_code == 200
    assert client.post("/ai/models/train", headers=auth.adminA).status_code == 403   # super_admin only
    assert client.post("/ai/models/train", headers=auth.root).status_code == 200
    assert client.get("/ai/portfolio/anomalies", headers=auth.adminA).status_code == 200
