"""Server-wide settings edited from the app (Stripe keys, rent rules, web address...)

Revision ID: 0016_platform_config
Revises: 0015_invoice_kind
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_platform_config"
down_revision = "0015_invoice_kind"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("platform_config"):
        op.create_table("platform_config",
                        sa.Column("id", sa.Integer, primary_key=True),
                        sa.Column("data_encrypted", sa.Text),
                        sa.Column("updated_at", sa.DateTime),
                        sa.Column("updated_by", sa.Integer))


def downgrade():
    op.drop_table("platform_config")
