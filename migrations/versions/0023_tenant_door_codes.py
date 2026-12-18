"""Tenant door codes: tenant-chosen 4-digit code per lease, synced to Protector.Net by the on-site
connector, revoked on move-out. Code stored encrypted + HMAC fingerprint (unique among live codes
per property); sync commands retry until acked.

Revision ID: 0023_tenant_door_codes
Revises: 0022_review_v4
"""
from alembic import op
import sqlalchemy as sa

revision = "0023_tenant_door_codes"
down_revision = "0022_review_v4"
branch_labels = None
depends_on = None

LIVE = "status IN ('pending','active','revoking')"


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "tenant_door_code" not in insp.get_table_names():
        op.create_table(
            "tenant_door_code",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id")),
            sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("user.id"), nullable=False),
            sa.Column("lease_id", sa.Integer, sa.ForeignKey("lease.id"), nullable=False),
            sa.Column("code_encrypted", sa.Text, nullable=False),
            sa.Column("code_fingerprint", sa.String(64), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
            sa.Column("external_user_id", sa.String(40)),
            sa.Column("valid_from", sa.DateTime),
            sa.Column("valid_until", sa.DateTime),
            sa.Column("last_synced_at", sa.DateTime),
            sa.Column("last_error", sa.String(300)),
            sa.Column("created_at", sa.DateTime),
            sa.Column("updated_at", sa.DateTime),
            sa.Column("revoked_at", sa.DateTime),
            sa.Column("revoke_reason", sa.String(80)),
        )
        op.create_index("ix_tenant_door_code_org_id", "tenant_door_code", ["org_id"])
        op.create_index("ix_tenant_door_code_property_id", "tenant_door_code", ["property_id"])
        op.create_index("ix_tenant_door_code_tenant_id", "tenant_door_code", ["tenant_id"])
        op.create_index("ix_tenant_door_code_lease_id", "tenant_door_code", ["lease_id"])
        op.create_index("ix_tenant_door_code_code_fingerprint", "tenant_door_code", ["code_fingerprint"])
        op.create_index("ix_tenant_door_code_status", "tenant_door_code", ["status"])
        op.create_index("uq_door_code_property_live", "tenant_door_code",
                        ["property_id", "code_fingerprint"], unique=True,
                        sqlite_where=sa.text(LIVE), postgresql_where=sa.text(LIVE))
        op.create_index("uq_door_code_lease_live", "tenant_door_code", ["lease_id"], unique=True,
                        sqlite_where=sa.text(LIVE), postgresql_where=sa.text(LIVE))
    if "door_code_command" not in insp.get_table_names():
        op.create_table(
            "door_code_command",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id")),
            sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False),
            sa.Column("door_code_id", sa.Integer, sa.ForeignKey("tenant_door_code.id"), nullable=False),
            sa.Column("action", sa.String(10), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
            sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
            sa.Column("next_attempt_at", sa.DateTime),
            sa.Column("sent_at", sa.DateTime),
            sa.Column("message", sa.String(300)),
            sa.Column("created_at", sa.DateTime),
            sa.Column("updated_at", sa.DateTime),
        )
        op.create_index("ix_door_code_command_org_id", "door_code_command", ["org_id"])
        op.create_index("ix_door_code_command_property_id", "door_code_command", ["property_id"])
        op.create_index("ix_door_code_command_door_code_id", "door_code_command", ["door_code_id"])
        op.create_index("ix_door_code_command_status", "door_code_command", ["status"])
        op.create_index("ix_door_code_command_next_attempt_at", "door_code_command", ["next_attempt_at"])


def downgrade():
    op.drop_table("door_code_command")
    op.drop_table("tenant_door_code")
