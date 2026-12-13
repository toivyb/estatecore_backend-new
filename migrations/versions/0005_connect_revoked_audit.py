"""Stripe Connect columns, revoked tokens, audit tables

Revision ID: 0005_connect_revoked_audit
Revises: 0004_hoa_and_camera

Also creates the three estatecore_audit tables, which no earlier migration covered
(fresh installs were missing them).
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_connect_revoked_audit"
down_revision = "0004_hoa_and_camera"
branch_labels = None
depends_on = None


def _has_table(name):
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade():
    insp = sa.inspect(op.get_bind())
    have = {c["name"] for c in insp.get_columns("organization")}
    with op.batch_alter_table("organization", schema=None) as batch:
        if "stripe_account_id" not in have:
            batch.add_column(sa.Column("stripe_account_id", sa.String(64), nullable=True))
            batch.create_unique_constraint("uq_organization_stripe_account", ["stripe_account_id"])
        if "stripe_charges_enabled" not in have:
            batch.add_column(sa.Column("stripe_charges_enabled", sa.Boolean(), server_default=sa.false()))
        if "stripe_details_submitted" not in have:
            batch.add_column(sa.Column("stripe_details_submitted", sa.Boolean(), server_default=sa.false()))

    if not _has_table("revoked_token"):
        op.create_table("revoked_token",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("jti", sa.String(64), nullable=False, unique=True, index=True),
            sa.Column("token_type", sa.String(10)),
            sa.Column("expires_at", sa.DateTime, nullable=False, index=True))

    if not _has_table("audit_events"):
        op.create_table("audit_events",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("client_id", sa.Integer, nullable=False, index=True),
            sa.Column("actor_id", sa.Integer, nullable=True, index=True),
            sa.Column("entity_type", sa.String(50), nullable=False),
            sa.Column("entity_id", sa.String(64)),
            sa.Column("action", sa.String(64), nullable=False),
            sa.Column("meta", sa.JSON),
            sa.Column("created_at", sa.DateTime, index=True))
        op.create_index("ix_audit_events_client_created", "audit_events", ["client_id", "created_at"])
    if not _has_table("feature_usage_daily"):
        op.create_table("feature_usage_daily",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("client_id", sa.Integer, nullable=False, index=True),
            sa.Column("feature", sa.String(64), nullable=False, index=True),
            sa.Column("day", sa.String(10), nullable=False, index=True),
            sa.Column("count", sa.Integer))
    if not _has_table("usage_summary"):
        op.create_table("usage_summary",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("client_id", sa.Integer, nullable=False, index=True),
            sa.Column("computed_at", sa.DateTime),
            sa.Column("top_features", sa.JSON),
            sa.Column("underused_features", sa.JSON))


def downgrade():
    for t in ("usage_summary", "feature_usage_daily", "audit_events", "revoked_token"):
        op.drop_table(t)
    with op.batch_alter_table("organization", schema=None) as batch:
        batch.drop_constraint("uq_organization_stripe_account", type_="unique")
        batch.drop_column("stripe_details_submitted")
        batch.drop_column("stripe_charges_enabled")
        batch.drop_column("stripe_account_id")
