"""add org_id for multi-tenancy

Adds an org_id foreign-key column to User, Property, Lease and RentInvoice so all data can be
scoped to one Organisation. Idempotent: skips columns/indexes that already exist (databases that
were created with create_all already have them).

Revision ID: 0001_add_org_id
Revises: 0000_baseline
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_add_org_id"
down_revision = "0000_baseline"
branch_labels = None
depends_on = None

TABLES = ("user", "property", "rent_invoice", "lease")


def upgrade():
    insp = sa.inspect(op.get_bind())
    for table in TABLES:
        have_col = any(c["name"] == "org_id" for c in insp.get_columns(table))
        have_idx = any(i["name"] == f"ix_{table}_org_id" for i in insp.get_indexes(table))
        if have_col and have_idx:
            continue
        with op.batch_alter_table(table, schema=None) as batch:
            if not have_col:
                batch.add_column(sa.Column("org_id", sa.Integer(), sa.ForeignKey("organization.id", name=f"fk_{table}_org_id"), nullable=True))
            if not have_idx:
                batch.create_index(f"ix_{table}_org_id", ["org_id"])


def downgrade():
    for table in reversed(TABLES):
        with op.batch_alter_table(table, schema=None) as batch:
            batch.drop_index(f"ix_{table}_org_id")
            batch.drop_column("org_id")
