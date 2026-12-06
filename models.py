from extensions import db
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime


class User(db.Model):
    __tablename__ = "user"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256))
    role = db.Column(db.String(50), nullable=False, default="tenant")
    # roles: super_admin, property_manager, property_admin, tenant
    plate = db.Column(db.String(32), nullable=True)  # vehicle plate for gate access
    # Multi-tenancy: which organisation this user belongs to.
    # super_admin may have org_id=None (platform-level access).
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.email} role={self.role}>"


class Property(db.Model):
    __tablename__ = "property"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    address = db.Column(db.String(255))
    units = db.Column(db.Integer, default=1)
    # Multi-tenancy: which organisation owns this property.
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    rent_invoices = db.relationship("RentInvoice", backref="property", lazy=True)
    maintenance_requests = db.relationship("MaintenanceRequest", backref="property", lazy=True)


class RentRecord(db.Model):
    """Legacy model used by gate-access check (routes.py)."""
    __tablename__ = "rent_record"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120))          # tenant name, matched against User.name
    amount = db.Column(db.Float, default=0.0)
    due_date = db.Column(db.Date, nullable=True)
    paid_on = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(50), default="Unpaid")  # "Paid" / "Unpaid" / "Late"
    late_fee = db.Column(db.Float, default=0.0)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AccessLog(db.Model):
    __tablename__ = "access_log"
    id = db.Column(db.Integer, primary_key=True)
    time = db.Column(db.String(32))
    user = db.Column(db.String(120))
    door = db.Column(db.String(64))
    status = db.Column(db.String(64))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class RentInvoice(db.Model):
    __tablename__ = "rent_invoice"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False)
    amount_due = db.Column(db.Float, nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    is_paid = db.Column(db.Boolean, default=False)
    # Multi-tenancy: denormalised from property for fast scoped queries
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    tenant = db.relationship("User", backref="rent_invoices")


class PaymentRecord(db.Model):
    """Rent payment record (renamed from Payment to avoid conflict with gate-access Payment)."""
    __tablename__ = "payment_record"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    invoice_id = db.Column(db.Integer, db.ForeignKey("rent_invoice.id"), nullable=True)
    amount_paid = db.Column(db.Float, nullable=False)
    payment_date = db.Column(db.DateTime, default=datetime.utcnow)
    method = db.Column(db.String(50))  # 'card', 'cash', 'bank_transfer', etc.
    # 'pending'  — cash/bank claimed by tenant, awaiting admin confirmation
    # 'confirmed'— admin verified or Stripe webhook confirmed
    # 'rejected' — admin rejected (wrong amount, bounce, etc.)
    status = db.Column(db.String(20), default="confirmed")

    tenant = db.relationship("User", backref="payment_records")
    invoice = db.relationship("RentInvoice", backref="payment_records")


class MaintenanceRequest(db.Model):
    __tablename__ = "maintenance_request"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    status = db.Column(db.String(50), default="Pending")  # Pending, In Progress, Resolved
    photo_url = db.Column(db.String(512), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    tenant = db.relationship("User", backref="maintenance_requests")


class Organization(db.Model):
    __tablename__ = "organization"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class InviteToken(db.Model):
    __tablename__ = "invite_token"
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(36), unique=True, nullable=False)
    email = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(50), nullable=False)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True)
    used = db.Column(db.Boolean, default=False)
    expires_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class LPREvent(db.Model):
    """License plate recognition events from gate cameras."""
    __tablename__ = "lpr_event"
    id = db.Column(db.Integer, primary_key=True)
    plate = db.Column(db.String(32), nullable=False, index=True)
    confidence = db.Column(db.Float, nullable=True)
    timestamp = db.Column(db.DateTime, nullable=True, index=True)
    camera = db.Column(db.String(64), nullable=True)
    image_url = db.Column(db.String(512), nullable=True)
    notes = db.Column(db.String(256), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<LPREvent plate={self.plate} ts={self.timestamp}>"


class TrainingLog(db.Model):
    """Tracks AI model training runs for the scheduler."""
    __tablename__ = "training_log"
    id = db.Column(db.Integer, primary_key=True)
    model_name = db.Column(db.String(100), unique=True, nullable=False)
    last_trained = db.Column(db.DateTime, nullable=True)
    is_enabled = db.Column(db.Boolean, default=True)


# ─────────────────────────── NEW: NOTIFICATIONS ──────────────────────────────

class Notification(db.Model):
    """In-app notification for a user (tenant or admin)."""
    __tablename__ = "notification"
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    title      = db.Column(db.String(255), nullable=False)
    body       = db.Column(db.Text, nullable=False)
    type       = db.Column(db.String(64), default="info")  # info, late_fee, maintenance, announcement, payment
    is_read    = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User", backref="notifications")

    def __repr__(self):
        return f"<Notification uid={self.user_id} type={self.type} read={self.is_read}>"


class BroadcastMessage(db.Model):
    """Log of admin-sent bulk messages to tenants."""
    __tablename__ = "broadcast_message"
    id              = db.Column(db.Integer, primary_key=True)
    sender_id       = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    title           = db.Column(db.String(255), nullable=False)
    body            = db.Column(db.Text, nullable=False)
    type            = db.Column(db.String(64), default="announcement")
    property_id     = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=True)
    recipient_count = db.Column(db.Integer, default=0)
    sent_at         = db.Column(db.DateTime, default=datetime.utcnow)

    sender = db.relationship("User", backref="broadcasts_sent")

    def __repr__(self):
        return f"<BroadcastMessage id={self.id} to={self.recipient_count} tenants>"


# ─────────────────────────── NEW: LATE FEES ──────────────────────────────────

class LateFeeCharge(db.Model):
    """Tracks individual late fee charges applied to overdue invoices."""
    __tablename__ = "late_fee_charge"
    id         = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("rent_invoice.id"), nullable=False)
    tenant_id  = db.Column(db.Integer, db.ForeignKey("user.id"),        nullable=False)
    amount     = db.Column(db.Float, nullable=False)
    reason     = db.Column(db.String(255))
    applied_at = db.Column(db.DateTime, default=datetime.utcnow)

    invoice = db.relationship("RentInvoice", backref="late_fee_charges")
    tenant  = db.relationship("User",        backref="late_fee_charges")

    def __repr__(self):
        return f"<LateFeeCharge inv={self.invoice_id} amount={self.amount}>"


# ─────────────────────────── NEW: LEASE ──────────────────────────────────────

class Lease(db.Model):
    """Formal lease agreement between a tenant and a property."""
    __tablename__ = "lease"
    id              = db.Column(db.Integer, primary_key=True)
    tenant_id       = db.Column(db.Integer, db.ForeignKey("user.id"),     nullable=False)
    property_id     = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False)
    unit_number     = db.Column(db.String(32))
    monthly_rent    = db.Column(db.Float,   nullable=False)
    deposit_amount  = db.Column(db.Float,   default=0.0)
    start_date      = db.Column(db.Date,    nullable=False)
    end_date        = db.Column(db.Date,    nullable=True)   # None = month-to-month
    is_active       = db.Column(db.Boolean, default=True)
    notes           = db.Column(db.Text,    nullable=True)
    # Multi-tenancy: denormalised from property for fast scoped queries
    org_id          = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    created_at      = db.Column(db.DateTime, default=datetime.utcnow)

    tenant   = db.relationship("User",     backref="leases")
    property = db.relationship("Property", backref="leases")

    def __repr__(self):
        return f"<Lease tenant={self.tenant_id} prop={self.property_id} unit={self.unit_number}>"
