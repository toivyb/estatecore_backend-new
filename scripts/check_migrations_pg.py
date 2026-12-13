import os, sys
sys.path.insert(0,'.')
os.environ["FLASK_ENV"]="development"
"""Usage: DATABASE_URL=postgresql://... python scripts/check_migrations_pg.py fresh|legacy
fresh  = empty database upgraded to head (a brand-new customer install)
legacy = database built by an older create_all() with org-less rows, then upgraded"""
mode = sys.argv[1]
assert os.environ.get("DATABASE_URL", "").startswith("postgresql"), "set DATABASE_URL to a scratch PostgreSQL database"
from estatecore_backend import create_app
from extensions import db
import sqlalchemy as sa
from flask_migrate import upgrade
app=create_app()
with app.app_context():
    if mode=="legacy":
        db.create_all()
        # simulate legacy rows with no org
        db.session.execute(sa.text("insert into \"user\"(name,email,role) values('old','old@x.com','tenant')"))
        db.session.execute(sa.text("update \"user\" set org_id=NULL"))
        db.session.commit()
    upgrade(directory="migrations")
    insp=sa.inspect(db.engine)
    got={t:{c['name'] for c in insp.get_columns(t)} for t in insp.get_table_names() if t!='alembic_version'}
    exp={t.name:{c.name for c in t.columns} for t in db.metadata.tables.values()}
    print(mode,"schema matches models:",got==exp, "| version:", db.session.execute(sa.text("select version_num from alembic_version")).scalar())
    print("orgs:",db.session.execute(sa.text("select count(*) from organization")).scalar(),"| users with org null:",db.session.execute(sa.text('select count(*) from "user" where org_id is null')).scalar())
    ok = got == exp
    sys.exit(0 if ok else 1)
