"""Fresh installs and pre-existing databases must both reach the current schema."""
import os

import sqlalchemy as sa
from flask_migrate import upgrade

from config import Config


def _app(tmp_path, name):
    from estatecore_backend import create_app
    from tests.conftest import TestConfig

    class C(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / name}"
    return create_app(C)


def _schema(engine):
    insp = sa.inspect(engine)
    return {t: {c["name"] for c in insp.get_columns(t)} for t in insp.get_table_names() if t != "alembic_version"}


def _expected():
    from extensions import db
    return {t.name: {c.name for c in t.columns} for t in db.metadata.tables.values()}


def test_fresh_install_upgrade_matches_models(tmp_path):
    app = _app(tmp_path, "fresh.db")
    with app.app_context():
        upgrade(directory=os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations"))
        from extensions import db
        assert _schema(db.engine) == _expected()
        # fresh install must not invent a "Default" organisation
        assert db.session.execute(sa.text("select count(*) from organization")).scalar() == 0


def test_existing_create_all_database_upgrades_cleanly(tmp_path):
    app = _app(tmp_path, "existing.db")
    with app.app_context():
        from extensions import db
        db.create_all()                      # how older installs were built (no alembic_version)
        upgrade(directory=os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations"))
        assert _schema(db.engine) == _expected()
