"""add org_id for multi-tenancy

Adds an org_id foreign-key column to User, Property, Lease and RentInvoice
so that all data can be strictly scoped to a single Organisation row.

Revision ID: 0001_add_org_id
Revises: (initial)
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0001_add_org_id"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # ── user ─────────────────────────────────────────────────────────────────
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "org_id",
                sa.Integer(),
                sa.ForeignKey("organization.id"),
                nullable=True,
            )
        )
        batch_op.create_index("ix_user_org_id", ["org_id"])

    # ── property ──────────────────────────────────────────────────────────────
    with op.batch_alter_table("property", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "org_id",
                sa.Integer(),
                sa.ForeignKey("organization.id"),
                nullable=True,
            )
        )
        batch_op.create_index("ix_property_org_id", ["org_id"])

    # ── rent_invoice ──────────────────────────────────────────────────────────
    with op.batch_alter_table("rent_invoice", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "org_id",
                sa.Integer(),
                sa.ForeignKey("organization.id"),
                nullable=True,
            )
        )
        batch_op.create_index("ix_rent_invoice_org_id", ["org_id"])

    # ── lease ─────────────────────────────────────────────────────────────────
    with op.batch_alter_table("lease", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "org_id",
                sa.Integer(),
                sa.ForeignKey("organization.id"),
                nullable=True,
            )
        )
        batch_op.create_index("ix_lease_org_id", ["org_id"])


def downgrade():
    with op.batch_alter_table("lease", schema=None) as batch_op:
        batch_op.drop_index("ix_lease_org_id")
        batch_op.drop_column("org_id")

    with op.batch_alter_table("rent_invoice", schema=None) as batch_op:
        batch_op.drop_index("ix_rent_invoice_org_id")
        batch_op.drop_column("org_id")

    with op.batch_alter_table("property", schema=None) as batch_op:
        batch_op.drop_index("ix_property_org_id")
        batch_op.drop_column("org_id")

    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.drop_index("ix_user_org_id")
        batch_op.drop_column("org_id")
