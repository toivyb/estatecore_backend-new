"""Management/headquarters maintenance requests: tenant and property become optional, and a request
records who reported it (tenant vs management), its org, and unit/common-area location.

Revision ID: 0024_management_maintenance
Revises: 0023_tenant_door_codes
"""
from alembic import op
import sqlalchemy as sa

revision = "0024_management_maintenance"
down_revision = "0023_tenant_door_codes"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("maintenance_request")}
    with op.batch_alter_table("maintenance_request") as batch:
        if "org_id" not in cols:
            batch.add_column(sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id", name="fk_maintenance_request_org"), nullable=True))
        if "reporter_id" not in cols:
            batch.add_column(sa.Column("reporter_id", sa.Integer, sa.ForeignKey("user.id", name="fk_maintenance_request_reporter"), nullable=True))
        if "reporter_type" not in cols:
            batch.add_column(sa.Column("reporter_type", sa.String(20), nullable=True))
        if "unit_id" not in cols:
            batch.add_column(sa.Column("unit_id", sa.Integer, sa.ForeignKey("unit.id", name="fk_maintenance_request_unit"), nullable=True))
        if "unit_number" not in cols:
            batch.add_column(sa.Column("unit_number", sa.String(32), nullable=True))
        if "location" not in cols:
            batch.add_column(sa.Column("location", sa.String(255), nullable=True))
        batch.alter_column("tenant_id", existing_type=sa.Integer, nullable=True)
        batch.alter_column("property_id", existing_type=sa.Integer, nullable=True)
    # Backfill existing (tenant-filed) rows.
    op.execute("UPDATE maintenance_request SET reporter_id = tenant_id, reporter_type = 'tenant' "
               "WHERE reporter_id IS NULL AND tenant_id IS NOT NULL")
    op.execute("UPDATE maintenance_request SET org_id = (SELECT org_id FROM property WHERE property.id = maintenance_request.property_id) "
               "WHERE org_id IS NULL AND property_id IS NOT NULL")
    for name, col in (("ix_maintenance_request_org_id", "org_id"),
                      ("ix_maintenance_request_reporter_id", "reporter_id"),
                      ("ix_maintenance_request_unit_id", "unit_id")):
        if name not in {i["name"] for i in sa.inspect(bind).get_indexes("maintenance_request")}:
            op.create_index(name, "maintenance_request", [col])


def downgrade():
    # Management rows have no tenant; they cannot go back into the old NOT NULL shape.
    op.execute("DELETE FROM maintenance_request WHERE tenant_id IS NULL OR property_id IS NULL")
    for name in ("ix_maintenance_request_unit_id", "ix_maintenance_request_reporter_id", "ix_maintenance_request_org_id"):
        op.drop_index(name, table_name="maintenance_request")
    with op.batch_alter_table("maintenance_request") as batch:
        batch.alter_column("property_id", existing_type=sa.Integer, nullable=False)
        batch.alter_column("tenant_id", existing_type=sa.Integer, nullable=False)
        for col in ("location", "unit_number", "unit_id", "reporter_type", "reporter_id", "org_id"):
            batch.drop_column(col)
