"""Client plans: what each client pays the platform (trial, plan, Stripe subscription, grace, pause)

Revision ID: 0021_client_plans
Revises: 0020_building_bills
"""
from alembic import op
import sqlalchemy as sa

revision = "0021_client_plans"
down_revision = "0020_building_bills"
branch_labels = None
depends_on = None

COLS = [
    sa.Column("plan", sa.String(20)), sa.Column("billing_cycle", sa.String(10)), sa.Column("plan_status", sa.String(12)),
    sa.Column("trial_ends", sa.Date), sa.Column("billing_customer_id", sa.String(64)),
    sa.Column("billing_subscription_id", sa.String(64)), sa.Column("setup_fee_charged", sa.Boolean),
    sa.Column("past_due_since", sa.Date), sa.Column("suspended_at", sa.DateTime), sa.Column("plan_notice", sa.String(20)),
    sa.Column("signed_up_at", sa.DateTime),
]


def upgrade():
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("organization")}
    todo = [c for c in COLS if c.name not in have]
    if todo:
        with op.batch_alter_table("organization") as b:
            for c in todo:
                b.add_column(c)
    idx = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("organization")}
    if "ix_organization_billing_subscription_id" not in idx:
        op.create_index("ix_organization_billing_subscription_id", "organization", ["billing_subscription_id"])


def downgrade():
    op.drop_index("ix_organization_billing_subscription_id", "organization")
    with op.batch_alter_table("organization") as b:
        for c in COLS:
            b.drop_column(c.name)
