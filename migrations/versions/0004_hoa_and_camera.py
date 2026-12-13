"""HOA module and camera event tables

Revision ID: 0004_hoa_and_camera
Revises: 0003_backfill_org_id
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_hoa_and_camera"
down_revision = "0003_backfill_org_id"
branch_labels = None
depends_on = None

ORG = sa.ForeignKey("organization.id")


def _org():
    return sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), nullable=True, index=True)


def upgrade():
    _create_table = op.create_table

    def guarded(name, *cols, **kw):
        if not sa.inspect(op.get_bind()).has_table(name):
            _create_table(name, *cols, **kw)
    op.create_table = guarded  # idempotent: skip tables created earlier via create_all
    try:
        _upgrade()
    finally:
        op.create_table = _create_table


def _upgrade():
    op.create_table("hoa_member", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("user.id"), nullable=False, index=True),
        sa.Column("unit_number", sa.String(50)), sa.Column("is_active", sa.Boolean, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime), sa.UniqueConstraint("property_id", "user_id", name="uq_hoa_member"))
    op.create_table("hoa_dues", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("name", sa.String(120), nullable=False), sa.Column("amount", sa.Float, nullable=False),
        sa.Column("frequency", sa.String(20)), sa.Column("is_active", sa.Boolean, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime))
    op.create_table("hoa_violation", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("member_id", sa.Integer, sa.ForeignKey("hoa_member.id"), nullable=False, index=True),
        sa.Column("category", sa.String(80), nullable=False), sa.Column("description", sa.Text),
        sa.Column("status", sa.String(20)), sa.Column("fine_amount", sa.Float),
        sa.Column("photo_url", sa.String(500)), sa.Column("created_by", sa.Integer, sa.ForeignKey("user.id")),
        sa.Column("created_at", sa.DateTime), sa.Column("resolved_at", sa.DateTime))
    op.create_table("hoa_assessment", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("member_id", sa.Integer, sa.ForeignKey("hoa_member.id"), nullable=False, index=True),
        sa.Column("dues_id", sa.Integer, sa.ForeignKey("hoa_dues.id")),
        sa.Column("violation_id", sa.Integer, sa.ForeignKey("hoa_violation.id")),
        sa.Column("description", sa.String(255)), sa.Column("amount", sa.Float, nullable=False),
        sa.Column("amount_paid", sa.Float), sa.Column("due_date", sa.Date, nullable=False),
        sa.Column("period", sa.String(20)), sa.Column("is_paid", sa.Boolean, server_default=sa.false()),
        sa.Column("paid_at", sa.DateTime), sa.Column("created_at", sa.DateTime),
        sa.UniqueConstraint("dues_id", "member_id", "period", name="uq_hoa_assessment_period"))
    op.create_table("hoa_announcement", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("kind", sa.String(20)), sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text), sa.Column("meeting_at", sa.DateTime), sa.Column("location", sa.String(200)),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("user.id")), sa.Column("created_at", sa.DateTime))
    op.create_table("hoa_request", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("member_id", sa.Integer, sa.ForeignKey("hoa_member.id"), nullable=False, index=True),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("description", sa.Text),
        sa.Column("status", sa.String(20)), sa.Column("decision_note", sa.Text),
        sa.Column("decided_by", sa.Integer, sa.ForeignKey("user.id")), sa.Column("decided_at", sa.DateTime),
        sa.Column("created_at", sa.DateTime))
    op.create_table("connector", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True, index=True),
        sa.Column("key_prefix", sa.String(12)), sa.Column("is_active", sa.Boolean, server_default=sa.true()),
        sa.Column("last_seen", sa.DateTime), sa.Column("created_at", sa.DateTime))
    op.create_table("camera", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("connector_id", sa.Integer, sa.ForeignKey("connector.id")),
        sa.Column("external_id", sa.String(120), nullable=False), sa.Column("name", sa.String(120), nullable=False),
        sa.Column("location", sa.String(200)), sa.Column("zone_type", sa.String(30)),
        sa.Column("is_active", sa.Boolean, server_default=sa.true()),
        sa.Column("is_offline", sa.Boolean, server_default=sa.false()),
        sa.Column("last_seen", sa.DateTime), sa.Column("created_at", sa.DateTime),
        sa.UniqueConstraint("property_id", "external_id", name="uq_camera_external"))
    op.create_table("camera_event", sa.Column("id", sa.Integer, primary_key=True), _org(),
        sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=False, index=True),
        sa.Column("camera_id", sa.Integer, sa.ForeignKey("camera.id"), index=True),
        sa.Column("connector_id", sa.Integer, sa.ForeignKey("connector.id")),
        sa.Column("kind", sa.String(30), nullable=False, index=True), sa.Column("severity", sa.String(10)),
        sa.Column("confidence", sa.Float), sa.Column("snapshot_url", sa.String(500)),
        sa.Column("clip_url", sa.String(500)), sa.Column("summary", sa.String(255)),
        sa.Column("occurred_at", sa.DateTime, nullable=False, index=True), sa.Column("received_at", sa.DateTime),
        sa.Column("status", sa.String(20)), sa.Column("reviewed_by", sa.Integer, sa.ForeignKey("user.id")),
        sa.Column("dedupe_key", sa.String(120)),
        sa.UniqueConstraint("connector_id", "dedupe_key", name="uq_camera_event_dedupe"))


def downgrade():
    for t in ("camera_event", "camera", "connector", "hoa_request", "hoa_announcement",
              "hoa_assessment", "hoa_violation", "hoa_dues", "hoa_member"):
        op.drop_table(t)
