"""Integrations (side-by-side sync) and shadow operating mode

Revision ID: 0007_integrations_shadow_mode
Revises: 0006_gate_org_login_attempts
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_integrations_shadow_mode"
down_revision = "0006_gate_org_login_attempts"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if "operating_mode" not in {c["name"] for c in insp.get_columns("organization")}:
        with op.batch_alter_table("organization") as b:
            b.add_column(sa.Column("operating_mode", sa.String(10), server_default="primary"))
    if not insp.has_table("integration_connection"):
        op.create_table("integration_connection",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), nullable=False, index=True),
            sa.Column("provider", sa.String(40), nullable=False),
            sa.Column("label", sa.String(120)),
            sa.Column("config_encrypted", sa.Text),
            sa.Column("enabled", sa.Boolean),
            sa.Column("sync_minutes", sa.Integer),
            sa.Column("last_sync_at", sa.DateTime),
            sa.Column("last_status", sa.String(20)),
            sa.Column("last_error", sa.String(500)),
            sa.Column("created_at", sa.DateTime))
    if not insp.has_table("external_ref"):
        op.create_table("external_ref",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), nullable=False),
            sa.Column("provider", sa.String(40), nullable=False),
            sa.Column("entity", sa.String(20), nullable=False),
            sa.Column("external_id", sa.String(120), nullable=False),
            sa.Column("local_id", sa.Integer, nullable=False),
            sa.UniqueConstraint("org_id", "provider", "entity", "external_id", name="uq_external_ref"))
    if not insp.has_table("sync_run"):
        op.create_table("sync_run",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("connection_id", sa.Integer, sa.ForeignKey("integration_connection.id"), index=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), nullable=False, index=True),
            sa.Column("provider", sa.String(40)),
            sa.Column("source", sa.String(20)),
            sa.Column("started_at", sa.DateTime),
            sa.Column("ok", sa.Boolean),
            sa.Column("summary", sa.Text))


def downgrade():
    pass
