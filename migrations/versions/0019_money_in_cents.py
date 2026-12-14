"""Store money exactly: every amount column becomes whole cents (BIGINT) instead of a floating-point number

Revision ID: 0019_money_in_cents
Revises: 0018_review_fixes
"""
from alembic import op
import sqlalchemy as sa

revision = "0019_money_in_cents"
down_revision = "0018_review_fixes"
branch_labels = None
depends_on = None

COLUMNS = {
    "unit": ["monthly_rent"],
    "rent_record": ["amount", "late_fee"],
    "rent_invoice": ["amount_due"],
    "payment_record": ["amount_paid"],
    "late_fee_charge": ["amount"],
    "lease": ["monthly_rent", "deposit_amount"],
    "hoa_dues": ["amount"],
    "hoa_assessment": ["amount", "amount_paid"],
    "hoa_violation": ["fine_amount"],
}


def _present():
    insp = sa.inspect(op.get_bind())
    out = {}
    for table, cols in COLUMNS.items():
        if not insp.has_table(table):
            continue
        have = {c["name"]: c for c in insp.get_columns(table)}
        todo = [c for c in cols if c in have and not isinstance(have[c]["type"], (sa.BigInteger, sa.Integer))]
        if todo:
            out[table] = todo
    return out


def _backup(bind, label):
    """Copy the database before its money is rewritten. Fails loudly instead of carrying on without a copy.
    SQLite: <db>.<label>-<time>.bak next to it. Postgres: pg_dump to the instance folder, unless the operator says
    they took their own copy (MONEY_MIGRATION_BACKUP_DONE=1)."""
    import os
    import shutil
    import sqlite3
    import subprocess
    from datetime import datetime
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    if bind.dialect.name == "sqlite":
        path = bind.engine.url.database
        if not path or path == ":memory:":
            return                                   # a throwaway in-memory database (tests)
        if not os.path.isfile(path):
            raise RuntimeError(f"Can't find the database file {path!r} to back it up before converting money. Stopping.")
        dst = f"{path}.{label}-{stamp}.bak"
        src = sqlite3.connect(path)
        try:
            out = sqlite3.connect(dst)
            try:
                src.backup(out)                       # reads the last committed state, safely
            finally:
                out.close()
        finally:
            src.close()
        if not os.path.isfile(dst) or os.path.getsize(dst) == 0:
            raise RuntimeError(f"The backup {dst} wasn't written. Stopping before converting money.")
        print(f"Database backed up to {dst}")
        return
    if os.environ.get("MONEY_MIGRATION_BACKUP_DONE") == "1":
        return
    exe = shutil.which("pg_dump")
    url = os.environ.get("DATABASE_URL")
    if not exe or not url:
        raise RuntimeError("Converting money needs a database backup first. Install pg_dump (PostgreSQL client tools), or take "
                           "your own backup and run again with MONEY_MIGRATION_BACKUP_DONE=1.")
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "instance")
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, f"{label}-{stamp}.dump")
    subprocess.run([exe, "--format=custom", f"--file={dst}", url], check=True, timeout=3600)
    print(f"Database backed up to {dst}")


PROGRESS = "_money_cents_progress"


def _done_tables(bind, table_name):
    bind.execute(sa.text(f'CREATE TABLE IF NOT EXISTS "{table_name}" (tbl VARCHAR(64) PRIMARY KEY)'))
    return {r[0] for r in bind.execute(sa.text(f'SELECT tbl FROM "{table_name}"'))}


def upgrade():
    bind = op.get_bind()
    work = _present()
    if not work:
        return
    _backup(bind, "before-money-in-cents")
    if bind.dialect.name == "postgresql":
        # one transaction: all of it converts or none of it does
        for table, cols in work.items():
            for c in cols:
                op.alter_column(table, c, type_=sa.BigInteger(), existing_type=sa.Float(),
                                postgresql_using=f"ROUND({c}::numeric * 100)::bigint")
        return
    # SQLite: convert the values (half a cent rounds up) and note the table as converted IN THE SAME TRANSACTION, then
    # rebuild the table with integer columns. If anything stops half way, a re-run skips tables already converted
    # instead of multiplying their money by 100 again.
    done = _done_tables(bind, PROGRESS)
    for table, cols in work.items():
        q = f'"{table}"'
        if table not in done:
            with bind.begin_nested() if bind.in_transaction() else bind.begin():
                for c in cols:
                    bind.execute(sa.text(f"UPDATE {q} SET {c} = CAST(ROUND({c} * 100 + (CASE WHEN {c} >= 0 THEN 0.0000001 ELSE -0.0000001 END)) AS INTEGER) WHERE {c} IS NOT NULL"))
                bind.execute(sa.text(f'INSERT INTO "{PROGRESS}" (tbl) VALUES (:t)'), {"t": table})
        with op.batch_alter_table(table) as b:
            for c in cols:
                b.alter_column(c, type_=sa.BigInteger(), existing_type=sa.Float())
    bind.execute(sa.text(f'DROP TABLE IF EXISTS "{PROGRESS}"'))


def downgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    _backup(bind, "before-money-back-to-dollars")
    if bind.dialect.name == "postgresql":
        for table, cols in COLUMNS.items():
            if insp.has_table(table):
                for c in cols:
                    op.alter_column(table, c, type_=sa.Float(), existing_type=sa.BigInteger(), postgresql_using=f"{c}::float / 100")
        return
    back = "_money_dollars_progress"
    done = _done_tables(bind, back)
    for table, cols in COLUMNS.items():
        if not insp.has_table(table) or table in done:
            continue
        q = f'"{table}"'
        with op.batch_alter_table(table) as b:
            for c in cols:
                b.alter_column(c, type_=sa.Float(), existing_type=sa.BigInteger())
        with bind.begin_nested() if bind.in_transaction() else bind.begin():
            for c in cols:
                bind.execute(sa.text(f"UPDATE {q} SET {c} = {c} / 100.0 WHERE {c} IS NOT NULL"))
            bind.execute(sa.text(f'INSERT INTO "{back}" (tbl) VALUES (:t)'), {"t": table})
    bind.execute(sa.text(f'DROP TABLE IF EXISTS "{back}"'))
