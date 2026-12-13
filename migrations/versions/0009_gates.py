"""Gates: access-control points per property, with their own device keys

Revision ID: 0009_gates
Revises: 0008_units
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_gates"
down_revision = "0008_units"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("gate"):
        op.create_table("gate",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), index=True),
            sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("controller_type", sa.String(20), nullable=False, server_default="manual"),
            sa.Column("config_encrypted", sa.Text),
            sa.Column("auto_open", sa.Boolean),
            sa.Column("key_hash", sa.String(64), nullable=False),
            sa.Column("key_prefix", sa.String(12)),
            sa.Column("is_active", sa.Boolean),
            sa.Column("last_seen", sa.DateTime),
            sa.Column("created_at", sa.DateTime))
    if not insp.has_table("gate_command"):
        op.create_table("gate_command",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("gate_id", sa.Integer, sa.ForeignKey("gate.id"), nullable=False, index=True),
            sa.Column("action", sa.String(20)),
            sa.Column("status", sa.String(12)),
            sa.Column("requested_by", sa.String(120)),
            sa.Column("message", sa.String(300)),
            sa.Column("created_at", sa.DateTime),
            sa.Column("updated_at", sa.DateTime))
    cols = {c["name"] for c in insp.get_columns("access_log")}
    with op.batch_alter_table("access_log") as b:
        if "gate_id" not in cols:
            b.add_column(sa.Column("gate_id", sa.Integer))
            b.create_foreign_key("fk_access_log_gate", "gate", ["gate_id"], ["id"])
            b.create_index("ix_access_log_gate_id", ["gate_id"])
        if "property_id" not in cols:
            b.add_column(sa.Column("property_id", sa.Integer))
            b.create_foreign_key("fk_access_log_property", "property", ["property_id"], ["id"])
            b.create_index("ix_access_log_property_id", ["property_id"])


def downgrade():
    pass
