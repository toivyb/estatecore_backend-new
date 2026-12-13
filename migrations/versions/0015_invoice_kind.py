"""Invoice kind/description/lease: move-in charges (security deposit, first month's rent) due at signing

Revision ID: 0015_invoice_kind
Revises: 0014_security
"""
from alembic import op
import sqlalchemy as sa

revision = "0015_invoice_kind"
down_revision = "0014_security"
branch_labels = None
depends_on = None


def _cols(t):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade():
    have = _cols("rent_invoice")
    with op.batch_alter_table("rent_invoice") as b:
        if "kind" not in have:
            b.add_column(sa.Column("kind", sa.String(20)))
        if "description" not in have:
            b.add_column(sa.Column("description", sa.String(120)))
        if "lease_id" not in have:
            b.add_column(sa.Column("lease_id", sa.Integer))
    idx = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("rent_invoice")}
    if "ix_rent_invoice_lease_id" not in idx:
        op.create_index("ix_rent_invoice_lease_id", "rent_invoice", ["lease_id"])


def downgrade():
    op.drop_index("ix_rent_invoice_lease_id", table_name="rent_invoice")
    with op.batch_alter_table("rent_invoice") as b:
        b.drop_column("lease_id")
        b.drop_column("description")
        b.drop_column("kind")
