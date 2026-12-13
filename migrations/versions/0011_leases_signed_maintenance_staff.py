"""Signed lease documents, maintenance staff and issue categories

Revision ID: 0011_signed_leases_staff
Revises: 0010_plates
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_signed_leases_staff"
down_revision = "0010_plates"
branch_labels = None
depends_on = None


def _cols(table):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    insp = sa.inspect(op.get_bind())
    lc = _cols("lease")
    with op.batch_alter_table("lease") as b:
        if "status" not in lc:
            b.add_column(sa.Column("status", sa.String(20), server_default="active"))
        if "signed_doc_path" not in lc:
            b.add_column(sa.Column("signed_doc_path", sa.String(512)))
        if "signed_at" not in lc:
            b.add_column(sa.Column("signed_at", sa.DateTime))
        if "signed_by" not in lc:
            b.add_column(sa.Column("signed_by", sa.Integer))
            b.create_foreign_key("fk_lease_signed_by", "user", ["signed_by"], ["id"])
    op.execute("UPDATE lease SET status = CASE WHEN is_active THEN 'active' ELSE 'ended' END WHERE status IS NULL OR status = 'active'")

    if not insp.has_table("maintenance_staff"):
        op.create_table("maintenance_staff",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), index=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("phone", sa.String(40)),
            sa.Column("trade", sa.String(32), nullable=False, server_default="general"),
            sa.Column("is_active", sa.Boolean, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime))
    mc = _cols("maintenance_request")
    with op.batch_alter_table("maintenance_request") as b:
        if "category" not in mc:
            b.add_column(sa.Column("category", sa.String(32)))
        if "assigned_staff_id" not in mc:
            b.add_column(sa.Column("assigned_staff_id", sa.Integer))
            b.create_foreign_key("fk_maint_staff", "maintenance_staff", ["assigned_staff_id"], ["id"])
        if "assigned_at" not in mc:
            b.add_column(sa.Column("assigned_at", sa.DateTime))


def downgrade():
    pass
