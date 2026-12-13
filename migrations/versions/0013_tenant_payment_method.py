"""Saved tenant payment methods and autopay

Revision ID: 0013_payment_methods
Revises: 0012_users_settings
"""
from alembic import op
import sqlalchemy as sa

revision = "0013_payment_methods"
down_revision = "0012_users_settings"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("tenant_payment_method"):
        op.create_table("tenant_payment_method",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("user.id"), unique=True, nullable=False),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), nullable=False),
            sa.Column("stripe_customer_id", sa.String(64), nullable=False),
            sa.Column("payment_method_id", sa.String(64)),
            sa.Column("kind", sa.String(20)), sa.Column("brand", sa.String(30)), sa.Column("last4", sa.String(8)),
            sa.Column("autopay", sa.Boolean), sa.Column("failures", sa.Integer), sa.Column("updated_at", sa.DateTime))


def downgrade():
    pass
