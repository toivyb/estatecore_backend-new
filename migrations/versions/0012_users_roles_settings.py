"""User active flag, property-limited access, org settings, staff logins

Revision ID: 0012_users_settings
Revises: 0011_signed_leases_staff
"""
from alembic import op
import sqlalchemy as sa

revision = "0012_users_settings"
down_revision = "0011_signed_leases_staff"
branch_labels = None
depends_on = None


def _cols(t):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade():
    insp = sa.inspect(op.get_bind())
    uc = _cols("user")
    with op.batch_alter_table("user") as b:
        if "is_active" not in uc:
            b.add_column(sa.Column("is_active", sa.Boolean, server_default=sa.true()))
        if "all_properties" not in uc:
            b.add_column(sa.Column("all_properties", sa.Boolean, server_default=sa.true()))
        if "phone" not in uc:
            b.add_column(sa.Column("phone", sa.String(40)))
    if not insp.has_table("user_property"):
        op.create_table("user_property",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("user_id", sa.Integer, sa.ForeignKey("user.id"), nullable=False, index=True),
            sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
            sa.UniqueConstraint("user_id", "property_id", name="uq_user_property"))
    if not insp.has_table("org_settings"):
        op.create_table("org_settings",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), unique=True, nullable=False),
            sa.Column("data_encrypted", sa.Text),
            sa.Column("updated_at", sa.DateTime))
    mc = _cols("maintenance_staff")
    if "user_id" not in mc:
        with op.batch_alter_table("maintenance_staff") as b:
            b.add_column(sa.Column("user_id", sa.Integer))
            b.create_foreign_key("fk_staff_user", "user", ["user_id"], ["id"])


def downgrade():
    pass
