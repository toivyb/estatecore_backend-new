"""Per-client platform fee and free-trial date (each client is paid into their own Stripe account)

Revision ID: 0017_client_fees
Revises: 0016_platform_config
"""
from alembic import op
import sqlalchemy as sa

revision = "0017_client_fees"
down_revision = "0016_platform_config"
branch_labels = None
depends_on = None


def upgrade():
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("organization")}
    with op.batch_alter_table("organization") as b:
        if "platform_fee_percent" not in have:
            b.add_column(sa.Column("platform_fee_percent", sa.Float))
        if "fee_free_until" not in have:
            b.add_column(sa.Column("fee_free_until", sa.Date))


def downgrade():
    with op.batch_alter_table("organization") as b:
        b.drop_column("fee_free_until")
        b.drop_column("platform_fee_percent")
