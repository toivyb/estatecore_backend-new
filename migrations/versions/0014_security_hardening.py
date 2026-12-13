"""Platform admin vs org owner, session versions, audit log, lease doc hash, autopay consent

Revision ID: 0014_security
Revises: 0013_payment_methods
"""
from alembic import op
import sqlalchemy as sa

revision = "0014_security"
down_revision = "0013_payment_methods"
branch_labels = None
depends_on = None


def _cols(t):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade():
    bind = op.get_bind()
    if "token_version" not in _cols("user"):
        with op.batch_alter_table("user") as b:
            b.add_column(sa.Column("token_version", sa.Integer, nullable=False, server_default="0"))
    if "signed_doc_sha256" not in _cols("lease"):
        with op.batch_alter_table("lease") as b:
            b.add_column(sa.Column("signed_doc_sha256", sa.String(64)))
    tc = _cols("tenant_payment_method")
    with op.batch_alter_table("tenant_payment_method") as b:
        for name, col in (("autopay_consent_at", sa.DateTime), ("autopay_consent_text", sa.Text), ("autopay_consent_ip", sa.String(64)),
                          ("last_failure_at", sa.DateTime), ("last_failure_code", sa.String(80))):
            if name not in tc:
                b.add_column(sa.Column(name, col))
    # Existing tenants who turned autopay on before consent was recorded have no consent on file: switch it off.
    bind.execute(sa.text("UPDATE tenant_payment_method SET autopay = :f WHERE autopay_consent_at IS NULL").bindparams(f=False))
    if not sa.inspect(bind).has_table("audit_event"):
        op.create_table("audit_event",
            sa.Column("id", sa.Integer, primary_key=True), sa.Column("org_id", sa.Integer, index=True),
            sa.Column("user_id", sa.Integer, index=True), sa.Column("action", sa.String(60), nullable=False, index=True),
            sa.Column("entity", sa.String(40)), sa.Column("entity_id", sa.Integer), sa.Column("detail", sa.Text),
            sa.Column("ip", sa.String(64)), sa.Column("created_at", sa.DateTime, index=True))
    # A super_admin with no organisation was the platform-level account: it becomes platform_admin.
    # Every other super_admin is now the owner of their own organisation only.
    bind.execute(sa.text("UPDATE \"user\" SET role = 'platform_admin' WHERE role = 'super_admin' AND org_id IS NULL"))


def downgrade():
    pass
