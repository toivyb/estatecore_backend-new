"""Access-log org scoping, login attempts, one late fee per invoice

Revision ID: 0006_gate_org_login_attempts
Revises: 0005_connect_revoked_audit
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_gate_org_login_attempts"
down_revision = "0005_connect_revoked_audit"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)

    # 1) access_log.org_id (named FK: SQLite batch mode requires it)
    if "org_id" not in {c["name"] for c in insp.get_columns("access_log")}:
        with op.batch_alter_table("access_log") as batch:
            batch.add_column(sa.Column("org_id", sa.Integer(), nullable=True))
            batch.create_foreign_key("fk_access_log_org_id", "organization", ["org_id"], ["id"])
            batch.create_index("ix_access_log_org_id", ["org_id"])

    # 2) login_attempt
    if not insp.has_table("login_attempt"):
        op.create_table("login_attempt",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("email", sa.String(255), index=True),
            sa.Column("ip", sa.String(64)),
            sa.Column("success", sa.Boolean, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime, index=True))

    # 3) one late fee per invoice: drop historical duplicates (keep the earliest), then enforce
    uniques = {u["name"] for u in insp.get_unique_constraints("late_fee_charge")}
    if "uq_late_fee_invoice" not in uniques:
        bind.execute(sa.text(
            "DELETE FROM late_fee_charge WHERE id NOT IN (SELECT MIN(id) FROM late_fee_charge GROUP BY invoice_id)"))
        with op.batch_alter_table("late_fee_charge") as batch:
            batch.create_unique_constraint("uq_late_fee_invoice", ["invoice_id"])


def downgrade():
    pass
