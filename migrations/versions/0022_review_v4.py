"""Review v4: email confirmation for sign-ups, Google account pinning, one trial per company/card, setup fee paid only
when its bill is paid, platform-fee ledger, once-only payment recording, import snapshots, bill file sizes, one record
per online payment, paid-ahead money as credit

Revision ID: 0022_review_v4
Revises: 0021_client_plans
"""
from alembic import op
import sqlalchemy as sa

revision = "0022_review_v4"
down_revision = "0021_client_plans"
branch_labels = None
depends_on = None

ADD = {
    "user": [sa.Column("email_verified_at", sa.DateTime), sa.Column("google_sub", sa.String(64))],
    "organization": [sa.Column("signup_verified_at", sa.DateTime), sa.Column("company_key", sa.String(120)),
                     sa.Column("card_fingerprint", sa.String(64)), sa.Column("setup_fee_invoice_id", sa.String(64)),
                     sa.Column("setup_fee_paid_amount", sa.BigInteger), sa.Column("setup_fee_paid_at", sa.Date)],
    "building_bill": [sa.Column("file_bytes", sa.Integer)],
    "external_ref": [sa.Column("snapshot", sa.Text)],
    "payment_record": [sa.Column("platform_fee", sa.BigInteger), sa.Column("fee_refunded", sa.BigInteger),
                       sa.Column("request_key", sa.String(64))],
}
PAYMENT_METHODS = "method IN ('stripe','stripe_autopay','stripe_autopay_ach')"


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for table, cols in ADD.items():
        have = {c["name"] for c in insp.get_columns(table)}
        todo = [c for c in cols if c.name not in have]
        if todo:
            with op.batch_alter_table(table) as b:
                for c in todo:
                    b.add_column(c)
    idx = lambda t: {i["name"] for i in sa.inspect(bind).get_indexes(t)}
    if "uq_user_google_sub" not in idx("user"):
        op.create_index("uq_user_google_sub", "user", ["google_sub"], unique=True)
    for name, col in (("ix_organization_company_key", "company_key"), ("ix_organization_card_fingerprint", "card_fingerprint")):
        if name not in idx("organization"):
            op.create_index(name, "organization", [col])
    if "uq_payment_request_key" not in idx("payment_record"):
        op.create_index("uq_payment_request_key", "payment_record", ["request_key"], unique=True)
    if "uq_payment_stripe_ref" not in idx("payment_record"):
        # an older database might already hold a duplicate: keep the first, park the rest as 'duplicate'
        bind.execute(sa.text(f"""UPDATE payment_record SET method = method || '_duplicate'
            WHERE {PAYMENT_METHODS} AND stripe_ref IS NOT NULL AND id NOT IN (
              SELECT MIN(id) FROM payment_record WHERE {PAYMENT_METHODS} AND stripe_ref IS NOT NULL GROUP BY stripe_ref)"""))
        op.create_index("uq_payment_stripe_ref", "payment_record", ["stripe_ref"], unique=True,
                        sqlite_where=sa.text(PAYMENT_METHODS), postgresql_where=sa.text(PAYMENT_METHODS))
    # money paid ahead is credit that new bills use up
    bind.execute(sa.text("""UPDATE rent_invoice SET kind = 'credit', description = 'Credit (paid ahead)'
        WHERE kind = 'other' AND description IN ('Paid in advance', 'Payment received')"""))
    # clients who signed up before email confirmation existed keep working
    bind.execute(sa.text("UPDATE organization SET signup_verified_at = signed_up_at WHERE signed_up_at IS NOT NULL AND signup_verified_at IS NULL"))


def downgrade():
    op.drop_index("uq_payment_stripe_ref", "payment_record")
    op.drop_index("uq_payment_request_key", "payment_record")
    op.drop_index("ix_organization_card_fingerprint", "organization")
    op.drop_index("ix_organization_company_key", "organization")
    op.drop_index("uq_user_google_sub", "user")
    for table, cols in ADD.items():
        with op.batch_alter_table(table) as b:
            for c in cols:
                b.drop_column(c.name)
