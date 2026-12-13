"""Units: per-property rentable units with their own rent

Revision ID: 0008_units
Revises: 0007_integrations_shadow_mode
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_units"
down_revision = "0007_integrations_shadow_mode"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("unit"):
        op.create_table("unit",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), index=True),
            sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
            sa.Column("unit_number", sa.String(32), nullable=False),
            sa.Column("monthly_rent", sa.Float, nullable=False, server_default="0"),
            sa.Column("bedrooms", sa.Integer),
            sa.Column("bathrooms", sa.Float),
            sa.Column("sqft", sa.Integer),
            sa.Column("created_at", sa.DateTime),
            sa.UniqueConstraint("property_id", "unit_number", name="uq_unit_property_number"))
        # Backfill from units already named on leases so existing data keeps its unit numbers and rents.
        bind.execute(sa.text(
            "INSERT INTO unit (org_id, property_id, unit_number, monthly_rent, created_at) "
            "SELECT MAX(org_id), property_id, unit_number, MAX(monthly_rent), CURRENT_TIMESTAMP "
            "FROM lease WHERE unit_number IS NOT NULL AND unit_number <> '' "
            "GROUP BY property_id, unit_number"))


def downgrade():
    pass
