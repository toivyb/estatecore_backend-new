"""
Dashboard Routes
-----------------
Aggregated metrics for the mobile DashboardScreen.

GET /dashboard/metrics  — flat keys matching DashboardScreen.js StatCard expectations
GET /dashboard/summary  — same + recent maintenance list

Field contract (what DashboardScreen reads):
  total_properties   int
  total_tenants      int
  occupancy_rate     float  (0-100)
  open_maintenance   int
  rent_collected     float  (this calendar month, paid invoices)
  rent_outstanding   float  (unpaid invoices)

Both endpoints require a valid JWT (any role).
Admins see their org's data; super_admin sees all.
"""
from datetime import datetime

from flask import Blueprint, jsonify
from flask_jwt_extended import jwt_required

from extensions import db
from models import (
    User,
    Property,
    RentInvoice,
    MaintenanceRequest,
    Lease,
    PaymentRecord,
)
from decorators import get_current_user, ADMIN_ROLES

dashboard_bp = Blueprint("dashboard", __name__)


def _scoped_prop_ids(user):
    """Return a list of property IDs the caller is allowed to see, or None = all."""
    if user.role == "super_admin":
        return None          # no filter
    if not user.org_id:
        return []            # unassigned admin sees nothing
    return [p.id for p in Property.query.filter_by(org_id=user.org_id).all()]


def _metrics_for_user(user):
    is_admin = user.role in ADMIN_ROLES

    if is_admin:
        prop_ids = _scoped_prop_ids(user)

        # --- Properties ---
        if prop_ids is None:
            prop_q = Property.query
        else:
            prop_q = Property.query.filter(Property.id.in_(prop_ids)) if prop_ids else Property.query.filter(False)

        total_properties = prop_q.count()

        # Occupancy = properties that have at least one active lease
        if prop_ids is None:
            leased_prop_ids = db.session.query(Lease.property_id).filter(Lease.is_active == True).distinct()
        elif prop_ids:
            leased_prop_ids = db.session.query(Lease.property_id).filter(
                Lease.is_active == True, Lease.property_id.in_(prop_ids)
            ).distinct()
        else:
            leased_prop_ids = []
        occupied = db.session.query(leased_prop_ids.subquery()).count() if prop_ids is None or prop_ids else 0
        occupancy_rate = round(occupied / total_properties * 100, 1) if total_properties else 0

        # --- Tenants (users with role='tenant' in org) ---
        if user.role == "super_admin":
            total_tenants = User.query.filter_by(role="tenant").count()
        else:
            total_tenants = (
                User.query.filter_by(role="tenant", org_id=user.org_id).count()
                if user.org_id else 0
            )

        # --- Invoices ---
        if prop_ids is None:
            inv_q = RentInvoice.query
        elif prop_ids:
            inv_q = RentInvoice.query.filter(RentInvoice.property_id.in_(prop_ids))
        else:
            inv_q = RentInvoice.query.filter(False)

        rent_outstanding = db.session.query(
            db.func.coalesce(db.func.sum(RentInvoice.amount_due), 0.0)
        ).filter(RentInvoice.id.in_(inv_q.filter(RentInvoice.is_paid == False).with_entities(RentInvoice.id))).scalar()

        # Rent collected this calendar month
        now = datetime.utcnow()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        paid_this_month_subq = inv_q.filter(RentInvoice.is_paid == True).with_entities(RentInvoice.id)
        rent_collected = db.session.query(
            db.func.coalesce(db.func.sum(PaymentRecord.amount_paid), 0.0)
        ).filter(
            PaymentRecord.invoice_id.in_(paid_this_month_subq),
            PaymentRecord.payment_date >= month_start,
        ).scalar()

        # --- Open maintenance ---
        if prop_ids is None:
            maint_q = MaintenanceRequest.query
        elif prop_ids:
            maint_q = MaintenanceRequest.query.filter(MaintenanceRequest.property_id.in_(prop_ids))
        else:
            maint_q = MaintenanceRequest.query.filter(False)

        open_maintenance = maint_q.filter(
            MaintenanceRequest.status.in_(["Pending", "In Progress"])
        ).count()

        return {
            "total_properties": total_properties,
            "total_tenants":    total_tenants,
            "occupancy_rate":   occupancy_rate,
            "open_maintenance": open_maintenance,
            "rent_collected":   float(rent_collected),
            "rent_outstanding": float(rent_outstanding),
        }

    else:
        # Tenant self-service: show their own numbers
        lease = Lease.query.filter_by(tenant_id=user.id, is_active=True).first()
        inv_q = RentInvoice.query.filter_by(tenant_id=user.id)
        rent_outstanding = sum(i.amount_due for i in inv_q.filter_by(is_paid=False).all())
        open_maintenance = MaintenanceRequest.query.filter(
            MaintenanceRequest.tenant_id == user.id,
            MaintenanceRequest.status.in_(["Pending", "In Progress"]),
        ).count()

        return {
            "total_properties": 1 if lease else 0,
            "total_tenants":    1,
            "occupancy_rate":   100.0 if lease else 0.0,
            "open_maintenance": open_maintenance,
            "rent_collected":   0.0,
            "rent_outstanding": float(rent_outstanding),
            "monthly_rent":     float(lease.monthly_rent) if lease else 0.0,
        }


@dashboard_bp.route("/dashboard/metrics", methods=["GET"])
@jwt_required()
def get_metrics():
    user = get_current_user()
    return jsonify(_metrics_for_user(user))


@dashboard_bp.route("/dashboard/summary", methods=["GET"])
@jwt_required()
def get_summary():
    """Flat metrics + 5 most-recent maintenance requests."""
    user    = get_current_user()
    metrics = _metrics_for_user(user)

    prop_ids = _scoped_prop_ids(user)
    if user.role in ADMIN_ROLES:
        if prop_ids is None:
            recent_q = MaintenanceRequest.query
        elif prop_ids:
            recent_q = MaintenanceRequest.query.filter(MaintenanceRequest.property_id.in_(prop_ids))
        else:
            recent_q = MaintenanceRequest.query.filter(False)
    else:
        recent_q = MaintenanceRequest.query.filter_by(tenant_id=user.id)

    recent_maintenance = [
        {
            "id":         r.id,
            "title":      r.title,
            "status":     r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in recent_q.order_by(MaintenanceRequest.created_at.desc()).limit(5).all()
    ]

    metrics["recent_maintenance"] = recent_maintenance
    return jsonify(metrics)
