"""
Database models for the payment-based access control system.

Covers organisations, locations, users (with roles), invite tokens,
payments/subscriptions, and licence plate recognition events.
"""
import uuid
from datetime import datetime
from typing import Optional

from werkzeug.security import generate_password_hash, check_password_hash

from . import db


def gen_uuid() -> str:
    return str(uuid.uuid4())


class Organization(db.Model):
    __tablename__ = "pac_organization"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    locations = db.relationship("Location", backref="organization", lazy=True)
    users = db.relationship("User", backref="organization", lazy=True)


class Location(db.Model):
    __tablename__ = "pac_location"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    organization_id = db.Column(db.Integer, db.ForeignKey("pac_organization.id"), nullable=False)


class User(db.Model):
    __tablename__ = "pac_user"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(50), nullable=False)
    password_hash = db.Column(db.String(256))
    organization_id = db.Column(db.Integer, db.ForeignKey("pac_organization.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)


class InviteToken(db.Model):
    __tablename__ = "pac_invite_token"
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(36), unique=True, default=gen_uuid, nullable=False)
    email = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(50), nullable=False)
    organization_id = db.Column(db.Integer, db.ForeignKey("pac_organization.id"), nullable=True)
    used = db.Column(db.Boolean, default=False)
    expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Payment(db.Model):
    """
    Represents a gate-access payment for a licence plate.

    Valid if:
    - payment_type == 'monthly' and valid_until is in the future, OR
    - payment_type == 'per_use' and remaining_uses > 0.
    """
    __tablename__ = "pac_payment"
    id = db.Column(db.Integer, primary_key=True)
    plate = db.Column(db.String(32), unique=True, nullable=False)
    payment_type = db.Column(db.String(20), nullable=False)  # 'monthly' or 'per_use'
    valid_until = db.Column(db.DateTime, nullable=True)
    remaining_uses = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def is_valid(self, at_time: Optional[datetime] = None) -> bool:
        now = at_time or datetime.utcnow()
        if self.payment_type == "monthly":
            return self.valid_until is not None and self.valid_until >= now
        elif self.payment_type == "per_use":
            return self.remaining_uses is not None and self.remaining_uses > 0
        return False

    def consume_use(self) -> bool:
        if self.payment_type != "per_use":
            return False
        if self.remaining_uses and self.remaining_uses > 0:
            self.remaining_uses -= 1
            return True
        return False


class LPREvent(db.Model):
    __tablename__ = "pac_lpr_event"
    id = db.Column(db.Integer, primary_key=True)
    plate = db.Column(db.String(32), nullable=False)
    confidence = db.Column(db.Float, nullable=True)
    timestamp = db.Column(db.DateTime, nullable=True)
    camera = db.Column(db.String(64), nullable=True)
    image_url = db.Column(db.String(256), nullable=True)
    notes = db.Column(db.String(256), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<LPREvent id={self.id} plate={self.plate}>"
