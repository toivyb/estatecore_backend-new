"""Building bills: bills table, per-building/per-client bills address tokens, background job status

Revision ID: 0020_building_bills
Revises: 0019_money_in_cents
"""
from alembic import op
import sqlalchemy as sa

revision = "0020_building_bills"
down_revision = "0019_money_in_cents"
branch_labels = None
depends_on = None


def _cols(table):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    insp = sa.inspect(op.get_bind())
    for table in ("property", "organization"):
        if "bills_token" not in _cols(table):
            with op.batch_alter_table(table) as b:
                b.add_column(sa.Column("bills_token", sa.String(16), nullable=True))
                b.create_unique_constraint(f"uq_{table}_bills_token", ["bills_token"])
    if not insp.has_table("building_bill"):
        op.create_table(
            "building_bill",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("org_id", sa.Integer, sa.ForeignKey("organization.id"), nullable=False),
            sa.Column("property_id", sa.Integer, sa.ForeignKey("property.id"), nullable=True),
            sa.Column("status", sa.String(10), nullable=False, server_default="review"),
            sa.Column("vendor", sa.String(120)), sa.Column("category", sa.String(20)),
            sa.Column("account_number", sa.String(64)),
            sa.Column("amount", sa.BigInteger, nullable=True),
            sa.Column("due_date", sa.Date), sa.Column("bill_date", sa.Date),
            sa.Column("period_start", sa.Date), sa.Column("period_end", sa.Date),
            sa.Column("usage", sa.Float), sa.Column("usage_unit", sa.String(12)),
            sa.Column("source", sa.String(10)), sa.Column("file_path", sa.String(255)), sa.Column("file_name", sa.String(255)),
            sa.Column("file_sha256", sa.String(64)), sa.Column("email_from", sa.String(255)), sa.Column("email_subject", sa.String(255)),
            sa.Column("message_key", sa.String(300)), sa.Column("raw_text", sa.Text), sa.Column("guesses", sa.Text),
            sa.Column("read_note", sa.String(255)), sa.Column("alert_level", sa.String(10)), sa.Column("alert", sa.String(500)),
            sa.Column("paid_on", sa.Date), sa.Column("paid_method", sa.String(30)), sa.Column("paid_note", sa.String(255)),
            sa.Column("paid_by", sa.Integer), sa.Column("reminded", sa.String(10)),
            sa.Column("confirmed_by", sa.Integer), sa.Column("confirmed_at", sa.DateTime),
            sa.Column("created_by", sa.Integer), sa.Column("created_at", sa.DateTime),
        )
        for col in ("org_id", "property_id", "status", "account_number", "due_date", "file_sha256", "message_key"):
            op.create_index(f"ix_building_bill_{col}", "building_bill", [col])
    if not insp.has_table("job_status"):
        op.create_table("job_status", sa.Column("name", sa.String(40), primary_key=True), sa.Column("ran_at", sa.DateTime),
                        sa.Column("ok", sa.Boolean), sa.Column("detail", sa.String(500)))


def downgrade():
    op.drop_table("job_status")
    op.drop_table("building_bill")
    for table in ("organization", "property"):
        with op.batch_alter_table(table) as b:
            b.drop_constraint(f"uq_{table}_bills_token", type_="unique")
            b.drop_column("bills_token")
