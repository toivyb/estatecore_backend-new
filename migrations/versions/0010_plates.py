"""Plate allow/block lists and a log of every plate read

Revision ID: 0010_plates
Revises: 0009_gates
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_plates"
down_revision = "0009_gates"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("plate_entry"):
        op.create_table("plate_entry",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), index=True),
            sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
            sa.Column("plate", sa.String(20), nullable=False),
            sa.Column("label", sa.String(120)),
            sa.Column("kind", sa.String(8), nullable=False, server_default="allow"),
            sa.Column("valid_until", sa.DateTime),
            sa.Column("created_at", sa.DateTime),
            sa.UniqueConstraint("property_id", "plate", name="uq_plate_property"))
    if not insp.has_table("plate_read"):
        op.create_table("plate_read",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), index=True),
            sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), index=True),
            sa.Column("gate_id", sa.Integer, sa.ForeignKey("gate.id"), index=True),
            sa.Column("plate", sa.String(20), nullable=False, index=True),
            sa.Column("confidence", sa.Float),
            sa.Column("camera", sa.String(120)),
            sa.Column("image_url", sa.String(500)),
            sa.Column("decision", sa.String(10)),
            sa.Column("reason", sa.String(120)),
            sa.Column("opened", sa.Boolean),
            sa.Column("read_at", sa.DateTime, index=True))


def downgrade():
    pass
