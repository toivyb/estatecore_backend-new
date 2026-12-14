"""Money is stored as exact cents and rounded one way (half a cent up)."""
import os

import pytest
import sqlalchemy as sa
from flask_migrate import upgrade

from money import money_round, to_cents


def test_rounding_rule():
    assert to_cents("10.005") == 1001          # half a cent rounds up, not to even
    assert to_cents(0.1 + 0.2) == 30
    assert to_cents("$1,250.50") == 125050
    assert money_round(33.333) == 33.33
    assert money_round(2.675) == 2.68          # float 2.675 is 2.67499…, still rounds as people expect
    with pytest.raises(ValueError):
        to_cents("abc")
    with pytest.raises(ValueError):
        to_cents(float("nan"))


def test_amounts_are_exact_after_many_payments(app):
    from extensions import db
    from models import PaymentRecord, Property, RentInvoice, User
    from datetime import date, datetime
    with app.app_context():
        p = Property(name="P")
        t = User(name="T", email="t@example.com", role="tenant")
        db.session.add_all([p, t]); db.session.flush()
        inv = RentInvoice(tenant_id=t.id, property_id=p.id, amount_due=100.0, due_date=date.today())
        db.session.add(inv); db.session.flush()
        for _ in range(10):
            db.session.add(PaymentRecord(tenant_id=t.id, invoice_id=inv.id, amount_paid=0.1, payment_date=datetime.utcnow()))
        db.session.commit()
        total = db.session.query(db.func.coalesce(db.func.sum(PaymentRecord.amount_paid), 0)).scalar()
        assert total == 1.0                     # ten dimes are exactly a dollar
        raw = db.session.execute(sa.text("select amount_due from rent_invoice")).scalar()
        assert raw == 10000                     # stored as whole cents
        assert db.session.query(RentInvoice).filter(RentInvoice.amount_due == 100).count() == 1


def test_migration_converts_existing_dollars_to_cents(tmp_path):
    from estatecore_backend import create_app
    from tests.conftest import TestConfig

    class C(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'old.db'}"
    app = create_app(C)
    mig = os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations")
    with app.app_context():
        from extensions import db
        upgrade(directory=mig, revision="0018_review_fixes")
        db.session.execute(sa.text("insert into property (id, name) values (1, 'P')"))
        db.session.execute(sa.text("insert into \"user\" (id, name, email, role) values (1, 'T', 't@example.com', 'tenant')"))
        db.session.execute(sa.text(
            "insert into rent_invoice (id, tenant_id, property_id, amount_due, due_date) values (1, 1, 1, 1234.565, '2026-01-01')"))
        db.session.execute(sa.text(
            "insert into payment_record (tenant_id, invoice_id, amount_paid, payment_date) values (1, 1, 0.3, '2026-01-02')"))
        db.session.commit()
        upgrade(directory=mig)
        assert db.session.execute(sa.text("select amount_due from rent_invoice")).scalar() == 123457
        baks = [p for p in os.listdir(tmp_path) if ".before-money-in-cents-" in p]
        assert len(baks) == 1                          # the old database was copied first
        import sqlite3
        old = sqlite3.connect(str(tmp_path / baks[0]))
        assert old.execute("select amount_due from rent_invoice").fetchone()[0] == 1234.565
        old.close()
        assert db.session.execute(sa.text("select amount_paid from payment_record")).scalar() == 30
        from models import RentInvoice
        db.session.expire_all()
        assert db.session.get(RentInvoice, 1).amount_due == 1234.57
        # the unique rule from 0018 survived the table rebuild
        idx = {i["name"] for i in sa.inspect(db.engine).get_indexes("rent_invoice")}
        assert "uq_invoice_lease_kind_period" in idx


def test_interrupted_money_conversion_is_not_done_twice(tmp_path):
    """If the conversion stopped after converting a table, running it again must not multiply that money by 100 again."""
    from estatecore_backend import create_app
    from tests.conftest import TestConfig

    class C(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'half.db'}"
    app = create_app(C)
    mig = os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations")
    with app.app_context():
        from extensions import db
        upgrade(directory=mig, revision="0018_review_fixes")
        db.session.execute(sa.text("insert into property (id, name) values (1, 'P')"))
        db.session.execute(sa.text("insert into \"user\" (id, name, email, role) values (1, 'T', 't@example.com', 'tenant')"))
        # as if a first attempt had already converted rent_invoice (to cents) and noted it, then stopped
        db.session.execute(sa.text(
            "insert into rent_invoice (id, tenant_id, property_id, amount_due, due_date) values (1, 1, 1, 123456, '2026-01-01')"))
        db.session.execute(sa.text("create table _money_cents_progress (tbl varchar(64) primary key)"))
        db.session.execute(sa.text("insert into _money_cents_progress (tbl) values ('rent_invoice')"))
        db.session.execute(sa.text(
            "insert into payment_record (tenant_id, invoice_id, amount_paid, payment_date) values (1, 1, 12.5, '2026-01-02')"))
        db.session.commit()
        upgrade(directory=mig)
        assert db.session.execute(sa.text("select amount_due from rent_invoice")).scalar() == 123456     # not x100 again
        assert db.session.execute(sa.text("select amount_paid from payment_record")).scalar() == 1250
        assert not sa.inspect(db.engine).has_table("_money_cents_progress")


def test_money_conversion_stops_if_it_cannot_back_up():
    import importlib
    m = importlib.import_module("migrations.versions.0019_money_in_cents") if False else None
    import importlib.util
    spec = importlib.util.spec_from_file_location("m0019", os.path.join(os.path.dirname(os.path.dirname(__file__)),
                                                                        "migrations", "versions", "0019_money_in_cents.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    class Bind:
        class dialect:
            name = "sqlite"

        class engine:
            class url:
                database = "/nowhere/estatecore.db"
    with pytest.raises(RuntimeError):
        m._backup(Bind, "x")
