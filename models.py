from extensions import db
from money import Money          # exact cents in the database, dollars in Python
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime


class User(db.Model):
    __tablename__ = "user"
    __table_args__ = (db.Index("uq_user_google_sub", "google_sub", unique=True),)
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
    is_active = db.Column(db.Boolean, default=True, server_default=db.true())   # False = login blocked, history kept
    # Managers/admins: True = every property in the organisation; False = only rows in UserProperty.
    all_properties = db.Column(db.Boolean, default=True, server_default=db.true())
    phone = db.Column(db.String(40), nullable=True)
    email_verified_at = db.Column(db.DateTime, nullable=True)
    google_sub = db.Column(db.String(64), nullable=True)   # the Google account this login is tied to (unique index)
    # Bumped when the password changes, the role changes or the login is deactivated: every token minted before is rejected.
    token_version = db.Column(db.Integer, default=0, server_default="0", nullable=False)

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
    # This building's own bills address: <mailbox>+<token>@<domain> (Building bills)
    bills_token = db.Column(db.String(16), unique=True, nullable=True)

    rent_invoices = db.relationship("RentInvoice", backref="property", lazy=True)
    maintenance_requests = db.relationship("MaintenanceRequest", backref="property", lazy=True)


class Unit(db.Model):
    """A rentable unit inside a property, with its own monthly rent.

    Occupancy is derived from an active Lease whose (property_id, unit_number) matches.
    """
    __tablename__ = "unit"
    __table_args__ = (db.UniqueConstraint("property_id", "unit_number", name="uq_unit_property_number"),)
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    unit_number = db.Column(db.String(32), nullable=False)
    monthly_rent = db.Column(Money, nullable=False, default=0.0)
    bedrooms = db.Column(db.Integer, nullable=True)
    bathrooms = db.Column(db.Float, nullable=True)
    sqft = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    property = db.relationship("Property", backref=db.backref("unit_rows", lazy=True))


class RentRecord(db.Model):
    """Legacy model used by gate-access check (routes.py)."""
    __tablename__ = "rent_record"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120))          # tenant name, matched against User.name
    amount = db.Column(Money, default=0.0)
    due_date = db.Column(db.Date, nullable=True)
    paid_on = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(50), default="Unpaid")  # "Paid" / "Unpaid" / "Late"
    late_fee = db.Column(Money, default=0.0)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AccessLog(db.Model):
    __tablename__ = "access_log"
    id = db.Column(db.Integer, primary_key=True)
    time = db.Column(db.String(32))
    user = db.Column(db.String(120))
    door = db.Column(db.String(64))
    status = db.Column(db.String(64))
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    gate_id = db.Column(db.Integer, db.ForeignKey("gate.id", name="fk_access_log_gate"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id", name="fk_access_log_property"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Gate(db.Model):
    """An access-control point (gate/door) at a property.

    controller_type: "manual" (EstateCore only records the decision) or "http" (EstateCore calls the
    controller's unlock URL — relay board, Shelly, door controller bridge, etc.).
    Each gate has its own device key (X-Gate-Key) so a camera/reader can only ever act for ITS property.
    """
    __tablename__ = "gate"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    controller_type = db.Column(db.String(20), nullable=False, default="manual")
    config_encrypted = db.Column(db.Text)             # {url, method, headers, body} — encrypted at rest
    auto_open = db.Column(db.Boolean, default=False)  # open the controller automatically when access is granted
    key_hash = db.Column(db.String(64), nullable=False)
    key_prefix = db.Column(db.String(12))
    is_active = db.Column(db.Boolean, default=True)
    last_seen = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # entrance (a residential way in) | garage | amenity. Refusing tenants with overdue rent is OFF by default and can
    # only be switched on for a garage or amenity gate, by an admin who confirms their lease allows it. Never for an
    # entrance: locking a resident out of their home for non-payment is illegal in New York.
    kind = db.Column(db.String(12), default="entrance", server_default="entrance")
    deny_overdue = db.Column(db.Boolean, default=False, server_default=db.false())
    deny_overdue_ack_at = db.Column(db.DateTime, nullable=True)
    deny_overdue_ack_by = db.Column(db.Integer, nullable=True)


class PlateEntry(db.Model):
    """A plate EstateCore should treat specially at a property: allow (guest/vendor) or block (blacklist)."""
    __tablename__ = "plate_entry"
    __table_args__ = (db.UniqueConstraint("property_id", "plate", name="uq_plate_property"),)
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    plate = db.Column(db.String(20), nullable=False)          # normalised: A-Z0-9
    label = db.Column(db.String(120))                          # "Plumber - Joe", "Banned: vandalism"
    kind = db.Column(db.String(8), nullable=False, default="allow")   # allow | block
    valid_until = db.Column(db.DateTime, nullable=True)       # None = no expiry
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class PlateRead(db.Model):
    """Every plate an LPR camera/software reported, with what EstateCore decided."""
    __tablename__ = "plate_read"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=True, index=True)
    gate_id = db.Column(db.Integer, db.ForeignKey("gate.id"), nullable=True, index=True)
    plate = db.Column(db.String(20), nullable=False, index=True)
    confidence = db.Column(db.Float)
    camera = db.Column(db.String(120))
    image_url = db.Column(db.String(500))
    decision = db.Column(db.String(10))                        # granted | denied
    reason = db.Column(db.String(120))
    opened = db.Column(db.Boolean)
    read_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class GateCommand(db.Model):
    """An unlock request waiting for an on-site connector to carry it out (e.g. a Hartmann panel on the client's LAN)."""
    __tablename__ = "gate_command"
    id = db.Column(db.Integer, primary_key=True)
    gate_id = db.Column(db.Integer, db.ForeignKey("gate.id"), nullable=False, index=True)
    action = db.Column(db.String(20), default="unlock")
    status = db.Column(db.String(12), default="pending")   # pending -> sent -> done | failed | expired
    requested_by = db.Column(db.String(120))
    message = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime)


class RentInvoice(db.Model):
    __tablename__ = "rent_invoice"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False)
    amount_due = db.Column(Money, nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    is_paid = db.Column(db.Boolean, default=False)
    # Multi-tenancy: denormalised from property for fast scoped queries
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # 'rent' (monthly), 'first_month' / 'deposit' (move-in charges due at signing) or 'other'. NULL = rent (older rows).
    kind = db.Column(db.String(20), nullable=True)
    description = db.Column(db.String(120), nullable=True)
    lease_id = db.Column(db.Integer, nullable=True, index=True)
    # What the bill is for: "2027-01" for monthly rent, "move-in" for deposit / first month. With lease_id and kind
    # it is unique, so two billing runs at the same moment can never bill the same month twice.
    period = db.Column(db.String(16), nullable=True)
    __table_args__ = (db.UniqueConstraint("lease_id", "kind", "period", name="uq_invoice_lease_kind_period"),)

    tenant = db.relationship("User", backref="rent_invoices")


class PaymentRecord(db.Model):
    """Rent payment record (renamed from Payment to avoid conflict with gate-access Payment)."""
    __tablename__ = "payment_record"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    invoice_id = db.Column(db.Integer, db.ForeignKey("rent_invoice.id"), nullable=True)
    amount_paid = db.Column(Money, nullable=False)
    payment_date = db.Column(db.DateTime, default=datetime.utcnow)
    method = db.Column(db.String(50))  # 'card', 'cash', 'bank_transfer', etc.
    # 'pending'  — cash/bank claimed by tenant, awaiting admin confirmation
    # 'confirmed'— admin verified or Stripe webhook confirmed
    # 'rejected' — admin rejected (wrong amount, bounce, etc.)
    status = db.Column(db.String(20), default="confirmed")
    # The Stripe PaymentIntent behind this payment (card checkout or autopay), so refunds, disputes and bank
    # results find exactly this payment.
    stripe_ref = db.Column(db.String(80), nullable=True, index=True)
    # The platform's cut of this online payment (Stripe application fee) and how much of it went back on refunds
    # or lost disputes: the fee ledger.
    platform_fee = db.Column(Money, nullable=True)
    fee_refunded = db.Column(Money, nullable=True)
    # A key the app sends with "record payment" so a double tap records it once
    request_key = db.Column(db.String(64), nullable=True)

    tenant = db.relationship("User", backref="payment_records")
    invoice = db.relationship("RentInvoice", backref="payment_records")

    # One record per online payment: two webhooks racing can't record the same PaymentIntent twice
    __table_args__ = (db.Index("uq_payment_request_key", "request_key", unique=True),
                      db.Index("uq_payment_stripe_ref", "stripe_ref", unique=True,
                               sqlite_where=db.text("method IN ('stripe','stripe_autopay','stripe_autopay_ach')"),
                               postgresql_where=db.text("method IN ('stripe','stripe_autopay','stripe_autopay_ach')")),)


class MaintenanceRequest(db.Model):
    __tablename__ = "maintenance_request"
    id = db.Column(db.Integer, primary_key=True)
    # A tenant request has tenant_id; a management/headquarters request need not have a tenant or lease.
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)
    reporter_type = db.Column(db.String(20), nullable=True)          # tenant | management
    unit_id = db.Column(db.Integer, db.ForeignKey("unit.id"), nullable=True, index=True)
    unit_number = db.Column(db.String(32), nullable=True)            # snapshot; also allows a unit label with no Unit row
    location = db.Column(db.String(255), nullable=True)              # common area / headquarters / where in the building
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    status = db.Column(db.String(50), default="Pending")  # Pending, In Progress, Resolved
    photo_url = db.Column(db.String(512), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    category = db.Column(db.String(32), nullable=True)               # plumbing, electrical, hvac...
    assigned_staff_id = db.Column(db.Integer, db.ForeignKey("maintenance_staff.id"), nullable=True)
    assigned_at = db.Column(db.DateTime, nullable=True)

    tenant = db.relationship("User", foreign_keys=[tenant_id], backref="maintenance_requests")
    reporter = db.relationship("User", foreign_keys=[reporter_id])
    unit = db.relationship("Unit", foreign_keys=[unit_id])
    assigned_staff = db.relationship("MaintenanceStaff", foreign_keys=[assigned_staff_id])


class TenantPaymentMethod(db.Model):
    """A tenant's saved card / bank account, kept at Stripe on the landlord's connected account (we store only references)."""
    __tablename__ = "tenant_payment_method"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), unique=True, nullable=False)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=False)
    stripe_customer_id = db.Column(db.String(64), nullable=False)
    payment_method_id = db.Column(db.String(64))
    kind = db.Column(db.String(20))            # card | us_bank_account
    brand = db.Column(db.String(30))
    last4 = db.Column(db.String(8))
    autopay = db.Column(db.Boolean, default=False)
    autopay_consent_at = db.Column(db.DateTime)       # when the tenant authorised recurring charges
    autopay_consent_text = db.Column(db.Text)         # the exact wording they agreed to
    autopay_consent_ip = db.Column(db.String(64))
    last_failure_at = db.Column(db.DateTime)
    last_failure_code = db.Column(db.String(80))
    failures = db.Column(db.Integer, default=0)   # autopay stops after 3 failed attempts until the method is replaced
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)


class AuditEvent(db.Model):
    """Append-only record of sensitive actions (who, what, when, from where)."""
    __tablename__ = "audit_event"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, index=True)
    user_id = db.Column(db.Integer, index=True)
    action = db.Column(db.String(60), nullable=False, index=True)
    entity = db.Column(db.String(40))
    entity_id = db.Column(db.Integer)
    detail = db.Column(db.Text)
    ip = db.Column(db.String(64))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class UserProperty(db.Model):
    """Which properties a restricted manager/admin/maintenance login may see."""
    __tablename__ = "user_property"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    __table_args__ = (db.UniqueConstraint("user_id", "property_id", name="uq_user_property"),)


class OrgSettings(db.Model):
    """Per-organisation settings (email server, WhatsApp). Secrets live encrypted in data_encrypted."""
    __tablename__ = "org_settings"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), unique=True, nullable=False)
    data_encrypted = db.Column(db.Text)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)


class MaintenanceStaff(db.Model):
    """A repair person (plumber, electrician...). Contacted by email when a matching issue comes in."""
    __tablename__ = "maintenance_staff"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(40))
    trade = db.Column(db.String(32), nullable=False, default="general")
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)   # their login, if they have one
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class PlatformConfig(db.Model):
    """Server-wide settings edited from the app by the platform admin (one row, secrets encrypted).
    Anything not set here falls back to the server's .env."""
    __tablename__ = "platform_config"
    id = db.Column(db.Integer, primary_key=True)
    data_encrypted = db.Column(db.Text, nullable=True)
    updated_at = db.Column(db.DateTime, nullable=True)
    updated_by = db.Column(db.Integer, nullable=True)


class Organization(db.Model):
    __tablename__ = "organization"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Stripe Connect: rent is charged directly on THIS connected account, so funds settle to the
    # landlord, never to the platform account.
    stripe_account_id = db.Column(db.String(64), unique=True, nullable=True)
    stripe_charges_enabled = db.Column(db.Boolean, default=False)
    stripe_details_submitted = db.Column(db.Boolean, default=False)
    # 'primary' = EstateCore runs the business. 'shadow' = another platform stays the system of record:
    # EstateCore mirrors it read-only and never charges, bills, applies late fees or records payments.
    operating_mode = db.Column(db.String(10), default="primary", server_default="primary")
    # The platform's cut of each online rent payment for this client: NULL = the platform default
    # (Server settings → Your platform fee). No cut at all until fee_free_until (a free trial).
    platform_fee_percent = db.Column(db.Float, nullable=True)
    fee_free_until = db.Column(db.Date, nullable=True)
    # One bills address for the whole client (the building is then matched by account number)
    bills_token = db.Column(db.String(16), unique=True, nullable=True)
    # What the client pays the platform (plans.py). plan_status NULL = exempt (free, e.g. clients from before plans
    # or ones the operator set free): trialing | active | past_due | suspended | canceled.
    plan = db.Column(db.String(20), nullable=True)                 # essentials | access | complete
    billing_cycle = db.Column(db.String(10), nullable=True)        # monthly | yearly
    plan_status = db.Column(db.String(12), nullable=True)
    trial_ends = db.Column(db.Date, nullable=True)
    billing_customer_id = db.Column(db.String(64), nullable=True)
    billing_subscription_id = db.Column(db.String(64), nullable=True, index=True)
    setup_fee_charged = db.Column(db.Boolean, default=False)
    past_due_since = db.Column(db.Date, nullable=True)
    suspended_at = db.Column(db.DateTime, nullable=True)
    plan_notice = db.Column(db.String(20), nullable=True)          # last billing reminder sent (no repeats)
    signed_up_at = db.Column(db.DateTime, nullable=True)
    signup_verified_at = db.Column(db.DateTime, nullable=True)     # the owner confirmed their email (self sign-up)
    company_key = db.Column(db.String(120), nullable=True, index=True)   # normalized company name: one trial per company
    card_fingerprint = db.Column(db.String(64), nullable=True, index=True)  # one free trial per card
    setup_fee_invoice_id = db.Column(db.String(64), nullable=True)  # the Stripe invoice carrying the setup fee
    setup_fee_paid_amount = db.Column(Money, nullable=True)
    setup_fee_paid_at = db.Column(db.Date, nullable=True)


class LoginAttempt(db.Model):
    """Every login try (success or failure): drives per-account lockout and the audit trail."""
    __tablename__ = "login_attempt"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), index=True)
    ip = db.Column(db.String(64))
    success = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class RevokedToken(db.Model):
    """JWT ids revoked at logout. Rows can be purged after expires_at."""
    __tablename__ = "revoked_token"
    id = db.Column(db.Integer, primary_key=True)
    jti = db.Column(db.String(64), unique=True, nullable=False, index=True)
    token_type = db.Column(db.String(10))
    expires_at = db.Column(db.DateTime, nullable=False, index=True)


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
    amount     = db.Column(Money, nullable=False)
    reason     = db.Column(db.String(255))
    applied_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint("invoice_id", name="uq_late_fee_invoice"),)  # one fee per invoice, enforced by the DB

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
    monthly_rent    = db.Column(Money,   nullable=False)
    deposit_amount  = db.Column(Money,   default=0.0)
    start_date      = db.Column(db.Date,    nullable=False)
    end_date        = db.Column(db.Date,    nullable=True)   # None = month-to-month
    is_active       = db.Column(db.Boolean, default=True)
    notes           = db.Column(db.Text,    nullable=True)
    # pending_signature -> active (once the signed lease is uploaded) -> ended. Only 'active' leases bill,
    # open gates or count as occupied; a pending one just reserves the unit.
    status          = db.Column(db.String(20), default="active", server_default="active")
    signed_doc_path = db.Column(db.String(512), nullable=True)      # /uploads/leases/... (private, signed URLs only)
    signed_at       = db.Column(db.DateTime, nullable=True)
    signed_by       = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)   # who uploaded it
    signed_doc_sha256 = db.Column(db.String(64), nullable=True)   # fingerprint of the stored document (tamper evidence)
    signed_terms = db.Column(db.Text, nullable=True)   # JSON of the terms as they were when signed; they can't change after
    # Multi-tenancy: denormalised from property for fast scoped queries
    org_id          = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    created_at      = db.Column(db.DateTime, default=datetime.utcnow)

    tenant   = db.relationship("User",     backref="leases", foreign_keys=[tenant_id])
    property = db.relationship("Property", backref="leases")

    def __repr__(self):
        return f"<Lease tenant={self.tenant_id} prop={self.property_id} unit={self.unit_number}>"


# ─────────────────────────────────────────────────────────────────────────────
# HOA module (all rows carry org_id; property = the community/association)
# ─────────────────────────────────────────────────────────────────────────────
class HOAMember(db.Model):
    """Links a user (homeowner) to a property/community and their unit."""
    __tablename__ = "hoa_member"
    id          = db.Column(db.Integer, primary_key=True)
    org_id      = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    user_id     = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    unit_number = db.Column(db.String(50))
    is_active   = db.Column(db.Boolean, default=True)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("property_id", "user_id", name="uq_hoa_member"),)

    user     = db.relationship("User")
    property = db.relationship("Property")


class HOADues(db.Model):
    """A recurring dues schedule for a community (e.g. $250 monthly)."""
    __tablename__ = "hoa_dues"
    id          = db.Column(db.Integer, primary_key=True)
    org_id      = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    name        = db.Column(db.String(120), nullable=False)
    amount      = db.Column(Money, nullable=False)
    frequency   = db.Column(db.String(20), default="monthly")   # monthly | quarterly | annual | one_time
    is_active   = db.Column(db.Boolean, default=True)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)


class HOAAssessment(db.Model):
    """One charge to one member (generated from a dues schedule, or an ad-hoc fine)."""
    __tablename__ = "hoa_assessment"
    id          = db.Column(db.Integer, primary_key=True)
    org_id      = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    member_id   = db.Column(db.Integer, db.ForeignKey("hoa_member.id"), nullable=False, index=True)
    dues_id     = db.Column(db.Integer, db.ForeignKey("hoa_dues.id"), nullable=True)
    violation_id = db.Column(db.Integer, db.ForeignKey("hoa_violation.id"), nullable=True)
    description = db.Column(db.String(255))
    amount      = db.Column(Money, nullable=False)
    amount_paid = db.Column(Money, default=0.0)
    due_date    = db.Column(db.Date, nullable=False)
    period      = db.Column(db.String(20))   # e.g. "2026-12" — with dues_id+member_id makes generation idempotent
    is_paid     = db.Column(db.Boolean, default=False)
    paid_at     = db.Column(db.DateTime, nullable=True)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("dues_id", "member_id", "period", name="uq_hoa_assessment_period"),)

    member = db.relationship("HOAMember")


class HOAViolation(db.Model):
    __tablename__ = "hoa_violation"
    id          = db.Column(db.Integer, primary_key=True)
    org_id      = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    member_id   = db.Column(db.Integer, db.ForeignKey("hoa_member.id"), nullable=False, index=True)
    category    = db.Column(db.String(80), nullable=False)       # parking, noise, trash, landscaping, ...
    description = db.Column(db.Text)
    status      = db.Column(db.String(20), default="open")       # open | warning | fined | resolved | dismissed
    fine_amount = db.Column(Money, default=0.0)
    photo_url   = db.Column(db.String(500))
    created_by  = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)

    member = db.relationship("HOAMember")


class HOAAnnouncement(db.Model):
    """Notice or meeting for a community."""
    __tablename__ = "hoa_announcement"
    id          = db.Column(db.Integer, primary_key=True)
    org_id      = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    kind        = db.Column(db.String(20), default="notice")     # notice | meeting
    title       = db.Column(db.String(200), nullable=False)
    body        = db.Column(db.Text)
    meeting_at  = db.Column(db.DateTime, nullable=True)
    location    = db.Column(db.String(200))
    created_by  = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)


class HOARequest(db.Model):
    """Homeowner architectural / modification request needing board approval."""
    __tablename__ = "hoa_request"
    id          = db.Column(db.Integer, primary_key=True)
    org_id      = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    member_id   = db.Column(db.Integer, db.ForeignKey("hoa_member.id"), nullable=False, index=True)
    title       = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    status      = db.Column(db.String(20), default="pending")    # pending | approved | denied
    decision_note = db.Column(db.Text)
    decided_by  = db.Column(db.Integer, db.ForeignKey("user.id"))
    decided_at  = db.Column(db.DateTime, nullable=True)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)

    member = db.relationship("HOAMember")


# ─────────────────────────────────────────────────────────────────────────────
# Camera integration: on-site connectors push events; nothing here stores video.
# ─────────────────────────────────────────────────────────────────────────────
class Connector(db.Model):
    """An on-site agent at a client location. Authenticates with a hashed API key."""
    __tablename__ = "connector"
    id          = db.Column(db.Integer, primary_key=True)
    org_id      = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    name        = db.Column(db.String(120), nullable=False)
    key_hash    = db.Column(db.String(64), unique=True, nullable=False, index=True)  # sha256 of the key
    key_prefix  = db.Column(db.String(12))                                          # shown in UI to identify
    is_active   = db.Column(db.Boolean, default=True)
    last_seen   = db.Column(db.DateTime, nullable=True)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)


class Camera(db.Model):
    __tablename__ = "camera"
    id           = db.Column(db.Integer, primary_key=True)
    org_id       = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id  = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    connector_id = db.Column(db.Integer, db.ForeignKey("connector.id"), nullable=True)
    external_id  = db.Column(db.String(120), nullable=False)    # id the connector uses (channel, MAC, name)
    name         = db.Column(db.String(120), nullable=False)
    location     = db.Column(db.String(200))                    # "Lobby", "Package room", "Garage entrance"
    zone_type    = db.Column(db.String(30), default="general")  # general | package_area | entrance | perimeter
    is_active    = db.Column(db.Boolean, default=True)
    is_offline   = db.Column(db.Boolean, default=False)
    last_seen    = db.Column(db.DateTime, nullable=True)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("property_id", "external_id", name="uq_camera_external"),)


class CameraEvent(db.Model):
    __tablename__ = "camera_event"
    id           = db.Column(db.Integer, primary_key=True)
    org_id       = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id  = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    camera_id    = db.Column(db.Integer, db.ForeignKey("camera.id"), nullable=True, index=True)
    connector_id = db.Column(db.Integer, db.ForeignKey("connector.id"), nullable=True)
    kind         = db.Column(db.String(30), nullable=False, index=True)
    # person | vehicle | motion | intrusion | package_left | package_removed | tamper | offline | online | other
    severity     = db.Column(db.String(10), default="low")   # low | medium | high
    confidence   = db.Column(db.Float, nullable=True)
    snapshot_url = db.Column(db.String(500))
    clip_url     = db.Column(db.String(500))
    summary      = db.Column(db.String(255))
    occurred_at  = db.Column(db.DateTime, nullable=False, index=True)
    received_at  = db.Column(db.DateTime, default=datetime.utcnow)
    status       = db.Column(db.String(20), default="new")   # new | acknowledged | dismissed
    reviewed_by  = db.Column(db.Integer, db.ForeignKey("user.id"))
    dedupe_key   = db.Column(db.String(120))
    __table_args__ = (db.UniqueConstraint("connector_id", "dedupe_key", name="uq_camera_event_dedupe"),)


class IntegrationConnection(db.Model):
    """A link from one organization to an external platform whose data we mirror (read-only)."""
    __tablename__ = "integration_connection"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True)
    provider = db.Column(db.String(40), nullable=False)          # rentmanager | appfolio | rest | csv
    label = db.Column(db.String(120))
    config_encrypted = db.Column(db.Text)                        # Fernet-encrypted JSON (credentials, base url, field maps)
    enabled = db.Column(db.Boolean, default=True)
    sync_minutes = db.Column(db.Integer, default=60)
    last_sync_at = db.Column(db.DateTime)
    last_status = db.Column(db.String(20))                       # ok | error
    last_error = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ExternalRef(db.Model):
    """Maps an external platform's record id to our local row, so re-syncs update instead of duplicating."""
    __tablename__ = "external_ref"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=False)
    provider = db.Column(db.String(40), nullable=False)
    entity = db.Column(db.String(20), nullable=False)
    external_id = db.Column(db.String(120), nullable=False)
    local_id = db.Column(db.Integer, nullable=False)
    # The values as last imported, so a re-import only changes fields nobody edited in EstateCore since
    snapshot = db.Column(db.Text, nullable=True)
    __table_args__ = (db.UniqueConstraint("org_id", "provider", "entity", "external_id", name="uq_external_ref"),)


class SyncRun(db.Model):
    __tablename__ = "sync_run"
    id = db.Column(db.Integer, primary_key=True)
    connection_id = db.Column(db.Integer, db.ForeignKey("integration_connection.id"), nullable=True, index=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True)
    provider = db.Column(db.String(40))
    source = db.Column(db.String(20))                            # api | csv
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    ok = db.Column(db.Boolean, default=False)
    summary = db.Column(db.Text)                                 # JSON stats / error text


class BuildingBill(db.Model):
    """A bill the building owes (electric, gas, water, trash...), e-mailed in or uploaded, read by text
    recognition and confirmed by a person. status: review (just arrived, details to check) | unpaid | paid | void."""
    __tablename__ = "building_bill"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=True, index=True)
    status = db.Column(db.String(10), nullable=False, default="review", index=True)
    vendor = db.Column(db.String(120))
    category = db.Column(db.String(20))
    account_number = db.Column(db.String(64), index=True)
    amount = db.Column(Money, nullable=True)
    due_date = db.Column(db.Date, nullable=True, index=True)
    bill_date = db.Column(db.Date, nullable=True)
    period_start = db.Column(db.Date, nullable=True)
    period_end = db.Column(db.Date, nullable=True)
    usage = db.Column(db.Float, nullable=True)
    usage_unit = db.Column(db.String(12), nullable=True)
    source = db.Column(db.String(10))                         # email | upload
    file_path = db.Column(db.String(255))
    file_name = db.Column(db.String(255))
    file_sha256 = db.Column(db.String(64), index=True)
    file_bytes = db.Column(db.Integer, nullable=True)
    email_from = db.Column(db.String(255))
    email_subject = db.Column(db.String(255))
    message_key = db.Column(db.String(300), index=True)       # Message-ID + part, so a re-read e-mail isn't added twice
    raw_text = db.Column(db.Text)
    guesses = db.Column(db.Text)                              # JSON: what the reader found, before any correction
    read_note = db.Column(db.String(255))
    alert_level = db.Column(db.String(10))                    # spike | seasonal | None
    alert = db.Column(db.String(500))
    paid_on = db.Column(db.Date)
    paid_method = db.Column(db.String(30))
    paid_note = db.Column(db.String(255))
    paid_by = db.Column(db.Integer)
    reminded = db.Column(db.String(10))                       # soon | overdue — last reminder stage sent
    confirmed_by = db.Column(db.Integer)
    confirmed_at = db.Column(db.DateTime)
    created_by = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    property = db.relationship("Property")


class JobStatus(db.Model):
    """Last result of a background job, for showing in the app (e.g. 'bills inbox checked 10:05, 2 added')."""
    __tablename__ = "job_status"
    name = db.Column(db.String(40), primary_key=True)
    ran_at = db.Column(db.DateTime)
    ok = db.Column(db.Boolean)
    detail = db.Column(db.String(500))


class TenantDoorCode(db.Model):
    """A tenant-chosen 4-digit door code for one lease at one property (= one Protector.Net partition).

    The code itself is stored only encrypted (Fernet, like gate settings) so it can be re-sent to the
    on-site connector until the panel confirms it; it is never returned by the API, emailed or logged.
    Collision checks use an HMAC fingerprint, unique among live codes at the property, so two tenants
    in the same building can never hold the same code at once. status:
    pending (chosen, panel not confirmed yet) -> active -> revoking -> revoked; conflict = the panel
    already has that PIN on a user EstateCore does not own, tenant must pick another.
    """
    __tablename__ = "tenant_door_code"
    __table_args__ = (
        db.Index("uq_door_code_property_live", "property_id", "code_fingerprint", unique=True,
                 sqlite_where=db.text("status IN ('pending','active','revoking')"),
                 postgresql_where=db.text("status IN ('pending','active','revoking')")),
        db.Index("uq_door_code_lease_live", "lease_id", unique=True,
                 sqlite_where=db.text("status IN ('pending','active','revoking')"),
                 postgresql_where=db.text("status IN ('pending','active','revoking')")),
    )
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    lease_id = db.Column(db.Integer, db.ForeignKey("lease.id"), nullable=False, index=True)
    code_encrypted = db.Column(db.Text, nullable=False)
    code_fingerprint = db.Column(db.String(64), nullable=False, index=True)
    status = db.Column(db.String(12), nullable=False, default="pending", index=True)
    external_user_id = db.Column(db.String(40), nullable=True)   # Protector.Net user id, once the connector reports it
    valid_from = db.Column(db.DateTime, nullable=True)
    valid_until = db.Column(db.DateTime, nullable=True)          # lease end (panel-enforced); None = month-to-month
    last_synced_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)
    revoked_at = db.Column(db.DateTime, nullable=True)
    revoke_reason = db.Column(db.String(80), nullable=True)

    @property
    def panel_label(self):
        # First name on the Protector.Net user. The connector only ever touches EC- users, so a bug or a
        # stolen connector key can never delete staff/owner access that EstateCore did not create.
        return f"EC-{self.id}"


class DoorCodeCommand(db.Model):
    """One instruction for the on-site connector: put this code on the panel (upsert) or take it off (revoke).

    Unlike a 60-second unlock, these never expire: a revoke that is not carried out leaves a former
    tenant able to open the door, so it retries with backoff until the connector acks it.
    """
    __tablename__ = "door_code_command"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("property.id"), nullable=False, index=True)
    door_code_id = db.Column(db.Integer, db.ForeignKey("tenant_door_code.id"), nullable=False, index=True)
    action = db.Column(db.String(10), nullable=False)            # upsert | revoke
    status = db.Column(db.String(12), nullable=False, default="pending", index=True)  # pending|sent|done|failed
    attempts = db.Column(db.Integer, default=0, nullable=False)
    next_attempt_at = db.Column(db.DateTime, nullable=True, index=True)
    sent_at = db.Column(db.DateTime, nullable=True)
    message = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)
