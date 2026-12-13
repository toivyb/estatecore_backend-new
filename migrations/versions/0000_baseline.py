"""baseline schema (everything that existed before multi-tenancy)

Fresh installs run this first; databases that already have these tables skip it.

Revision ID: 0000_baseline
Revises: (none)
"""
from alembic import op
import sqlalchemy as sa

revision = "0000_baseline"
down_revision = None
branch_labels = None
depends_on = None


def _has_table(name):
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade():
    if not _has_table('access_log'):
        op.create_table(
            'access_log',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('time', sa.String(length=32)),
            sa.Column('user', sa.String(length=120)),
            sa.Column('door', sa.String(length=64)),
            sa.Column('status', sa.String(length=64)),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('lpr_event'):
        op.create_table(
            'lpr_event',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('plate', sa.String(length=32), nullable=False),
            sa.Column('confidence', sa.Float()),
            sa.Column('timestamp', sa.DateTime()),
            sa.Column('camera', sa.String(length=64)),
            sa.Column('image_url', sa.String(length=512)),
            sa.Column('notes', sa.String(length=256)),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('organization'):
        op.create_table(
            'organization',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('name', sa.String(length=120), nullable=False),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('training_log'):
        op.create_table(
            'training_log',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('model_name', sa.String(length=100), nullable=False, unique=True),
            sa.Column('last_trained', sa.DateTime()),
            sa.Column('is_enabled', sa.Boolean()),
        )
    if not _has_table('invite_token'):
        op.create_table(
            'invite_token',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('token', sa.String(length=36), nullable=False, unique=True),
            sa.Column('email', sa.String(length=120), nullable=False),
            sa.Column('role', sa.String(length=50), nullable=False),
            sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organization.id')),
            sa.Column('used', sa.Boolean()),
            sa.Column('expires_at', sa.DateTime()),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('property'):
        op.create_table(
            'property',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('name', sa.String(length=120), nullable=False),
            sa.Column('address', sa.String(length=255)),
            sa.Column('units', sa.Integer()),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('user'):
        op.create_table(
            'user',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('name', sa.String(length=120), nullable=False),
            sa.Column('email', sa.String(length=120), nullable=False, unique=True),
            sa.Column('password_hash', sa.String(length=256)),
            sa.Column('role', sa.String(length=50), nullable=False),
            sa.Column('plate', sa.String(length=32)),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('broadcast_message'):
        op.create_table(
            'broadcast_message',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('sender_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('body', sa.Text(), nullable=False),
            sa.Column('type', sa.String(length=64)),
            sa.Column('property_id', sa.Integer(), sa.ForeignKey('property.id')),
            sa.Column('recipient_count', sa.Integer()),
            sa.Column('sent_at', sa.DateTime()),
        )
    if not _has_table('lease'):
        op.create_table(
            'lease',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=False),
            sa.Column('property_id', sa.Integer(), sa.ForeignKey('property.id'), nullable=False),
            sa.Column('unit_number', sa.String(length=32)),
            sa.Column('monthly_rent', sa.Float(), nullable=False),
            sa.Column('deposit_amount', sa.Float()),
            sa.Column('start_date', sa.Date(), nullable=False),
            sa.Column('end_date', sa.Date()),
            sa.Column('is_active', sa.Boolean()),
            sa.Column('notes', sa.Text()),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('maintenance_request'):
        op.create_table(
            'maintenance_request',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=False),
            sa.Column('property_id', sa.Integer(), sa.ForeignKey('property.id'), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text()),
            sa.Column('status', sa.String(length=50)),
            sa.Column('photo_url', sa.String(length=512)),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('notification'):
        op.create_table(
            'notification',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('body', sa.Text(), nullable=False),
            sa.Column('type', sa.String(length=64)),
            sa.Column('is_read', sa.Boolean()),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('rent_invoice'):
        op.create_table(
            'rent_invoice',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=False),
            sa.Column('property_id', sa.Integer(), sa.ForeignKey('property.id'), nullable=False),
            sa.Column('amount_due', sa.Float(), nullable=False),
            sa.Column('due_date', sa.Date(), nullable=False),
            sa.Column('is_paid', sa.Boolean()),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('rent_record'):
        op.create_table(
            'rent_record',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('name', sa.String(length=120)),
            sa.Column('amount', sa.Float()),
            sa.Column('due_date', sa.Date()),
            sa.Column('paid_on', sa.DateTime()),
            sa.Column('status', sa.String(length=50)),
            sa.Column('late_fee', sa.Float()),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('user.id')),
            sa.Column('created_at', sa.DateTime()),
        )
    if not _has_table('late_fee_charge'):
        op.create_table(
            'late_fee_charge',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('rent_invoice.id'), nullable=False),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=False),
            sa.Column('amount', sa.Float(), nullable=False),
            sa.Column('reason', sa.String(length=255)),
            sa.Column('applied_at', sa.DateTime()),
        )
    if not _has_table('payment_record'):
        op.create_table(
            'payment_record',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=False),
            sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('rent_invoice.id')),
            sa.Column('amount_paid', sa.Float(), nullable=False),
            sa.Column('payment_date', sa.DateTime()),
            sa.Column('method', sa.String(length=50)),
        )


def downgrade():
    pass  # baseline is never dropped automatically
