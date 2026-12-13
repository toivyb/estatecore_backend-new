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


def upgrade():
    bind = op.get_bind()
    work = _present()
    for table, cols in work.items():
        q = f'"{table}"'
        if bind.dialect.name == "postgresql":
            for c in cols:
                op.alter_column(table, c, type_=sa.BigInteger(), existing_type=sa.Float(),
                                postgresql_using=f"ROUND({c}::numeric * 100)::bigint")
        else:
            # SQLite: convert the values first (half a cent rounds up), then rebuild the table with integer columns.
            for c in cols:
                bind.execute(sa.text(f"UPDATE {q} SET {c} = CAST(ROUND({c} * 100 + (CASE WHEN {c} >= 0 THEN 0.0000001 ELSE -0.0000001 END)) AS INTEGER) WHERE {c} IS NOT NULL"))
            with op.batch_alter_table(table) as b:
                for c in cols:
                    b.alter_column(c, type_=sa.BigInteger(), existing_type=sa.Float())


def downgrade():
    bind = op.get_bind()
    for table, cols in COLUMNS.items():
        if not sa.inspect(bind).has_table(table):
            continue
        q = f'"{table}"'
        if bind.dialect.name == "postgresql":
            for c in cols:
                op.alter_column(table, c, type_=sa.Float(), existing_type=sa.BigInteger(), postgresql_using=f"{c}::float / 100")
        else:
            with op.batch_alter_table(table) as b:
                for c in cols:
                    b.alter_column(c, type_=sa.Float(), existing_type=sa.BigInteger())
            for c in cols:
                bind.execute(sa.text(f"UPDATE {q} SET {c} = {c} / 100.0 WHERE {c} IS NOT NULL"))
