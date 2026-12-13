"""Review fixes: unique bill per lease+period, Stripe ref on payments, gate overdue rules, signed lease terms

Revision ID: 0018_review_fixes
Revises: 0017_client_fees
"""
from alembic import op
import sqlalchemy as sa

revision = "0018_review_fixes"
down_revision = "0017_client_fees"
branch_labels = None
depends_on = None


def _cols(t):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade():
    bind = op.get_bind()
    if "period" not in _cols("rent_invoice"):
        with op.batch_alter_table("rent_invoice") as b:
            b.add_column(sa.Column("period", sa.String(16)))
    # Backfill: monthly rent -> "YYYY-MM", move-in charges -> "move-in"; only the first of any duplicate gets it.
    rows = bind.execute(sa.text("SELECT id, lease_id, kind, due_date FROM rent_invoice WHERE lease_id IS NOT NULL "
                                "AND kind IN ('rent','deposit','first_month') AND period IS NULL ORDER BY id")).fetchall()
    seen = set()
    for rid, lease_id, kind, due in rows:
        period = "move-in" if kind in ("deposit", "first_month") else str(due)[:7]
        if (lease_id, kind, period) in seen:
            continue
        seen.add((lease_id, kind, period))
        bind.execute(sa.text("UPDATE rent_invoice SET period = :p WHERE id = :i"), {"p": period, "i": rid})
    idx = {i["name"] for i in sa.inspect(bind).get_indexes("rent_invoice")}
    uqs = {u["name"] for u in sa.inspect(bind).get_unique_constraints("rent_invoice")}
    if "uq_invoice_lease_kind_period" not in idx | uqs:
        op.create_index("uq_invoice_lease_kind_period", "rent_invoice", ["lease_id", "kind", "period"], unique=True)

    if "stripe_ref" not in _cols("payment_record"):
        with op.batch_alter_table("payment_record") as b:
            b.add_column(sa.Column("stripe_ref", sa.String(80)))
        op.create_index("ix_payment_record_stripe_ref", "payment_record", ["stripe_ref"])

    gc = _cols("gate")
    with op.batch_alter_table("gate") as b:
        if "kind" not in gc:
            b.add_column(sa.Column("kind", sa.String(12), server_default="entrance"))
        if "deny_overdue" not in gc:
            b.add_column(sa.Column("deny_overdue", sa.Boolean, server_default=sa.false()))
        if "deny_overdue_ack_at" not in gc:
            b.add_column(sa.Column("deny_overdue_ack_at", sa.DateTime))
        if "deny_overdue_ack_by" not in gc:
            b.add_column(sa.Column("deny_overdue_ack_by", sa.Integer))

    if "signed_terms" not in _cols("lease"):
        with op.batch_alter_table("lease") as b:
            b.add_column(sa.Column("signed_terms", sa.Text))


def downgrade():
    with op.batch_alter_table("lease") as b:
        b.drop_column("signed_terms")
    with op.batch_alter_table("gate") as b:
        for c in ("deny_overdue_ack_by", "deny_overdue_ack_at", "deny_overdue", "kind"):
            b.drop_column(c)
    op.drop_index("ix_payment_record_stripe_ref", table_name="payment_record")
    with op.batch_alter_table("payment_record") as b:
        b.drop_column("stripe_ref")
    op.drop_index("uq_invoice_lease_kind_period", table_name="rent_invoice")
    with op.batch_alter_table("rent_invoice") as b:
        b.drop_column("period")
