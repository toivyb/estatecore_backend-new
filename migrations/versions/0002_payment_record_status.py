"""add status column to payment_record

Revision ID: 0002_payment_record_status
Revises: 0001_add_org_id
Create Date: 2026-12-06

Adds a 'status' column to PaymentRecord so cash/bank_transfer claims by tenants
start as 'pending' and only move to 'confirmed' once an admin verifies them.
This closes the self-pay hole where a tenant could mark any invoice as paid by
claiming a cash payment.

Allowed values:
  pending   — tenant submitted a cash/bank claim; invoice NOT yet marked paid
  confirmed — admin verified payment (or Stripe webhook fired); invoice IS paid
  rejected  — admin rejected the claim; invoice stays unpaid
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_payment_record_status"
down_revision = "0001_add_org_id"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    have_col = any(c["name"] == "status" for c in insp.get_columns("payment_record"))
    have_idx = any(i["name"] == "ix_payment_record_status" for i in insp.get_indexes("payment_record"))
    if have_col and have_idx:
        return
    with op.batch_alter_table("payment_record", schema=None) as batch_op:
        if not have_col:
            batch_op.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="confirmed"))
        if not have_idx:
            batch_op.create_index("ix_payment_record_status", ["status"])


def downgrade():
    with op.batch_alter_table("payment_record", schema=None) as batch_op:
        batch_op.drop_index("ix_payment_record_status")
        batch_op.drop_column("status")
