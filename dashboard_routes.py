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
from sqlalchemy import or_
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
from decorators import org_scope, get_current_user, ADMIN_ROLES

dashboard_bp = Blueprint("dashboard", __name__)


def _scoped_prop_ids(user):
    """Return a list of property IDs the caller is allowed to see, or None = all."""
    if user.role == "platform_admin":
        return None          # no filter
    from decorators import visible_property_ids
    return visible_property_ids(user)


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

        # Occupancy = rented units / all units (a unit counts once however many leases it has had)
        from models import Unit
        scoped_props = prop_q.all()
        sp_ids = [p.id for p in scoped_props]
        if sp_ids:
            unit_rows = Unit.query.filter(Unit.property_id.in_(sp_ids)).count()
            with_units = {pid for (pid,) in db.session.query(Unit.property_id).filter(Unit.property_id.in_(sp_ids)).distinct()}
            # buildings set up before units existed count their declared number of units
            total_units = unit_rows + sum((p.units or 0) for p in scoped_props if p.id not in with_units)
            occupied = db.session.query(Lease.property_id, Lease.unit_number).filter(
                Lease.is_active == True, Lease.property_id.in_(sp_ids)).distinct().count()       # noqa: E712
        else:
            total_units = occupied = 0
        occupancy_rate = round(min(occupied / total_units, 1) * 100, 1) if total_units else 0

        # --- Tenants (users with role='tenant' in org) ---
        if user.role == "platform_admin":
            total_tenants = User.query.filter_by(role="tenant").count()
        else:
            total_tenants = org_scope(User.query.filter_by(role="tenant"), User, user).count()

        # --- Invoices ---
        if prop_ids is None:
            inv_q = RentInvoice.query
        elif prop_ids:
            inv_q = RentInvoice.query.filter(RentInvoice.property_id.in_(prop_ids))
        else:
            inv_q = RentInvoice.query.filter(False)

        from rent_status import confirmed_condition, outstanding_total
        rent_outstanding = outstanding_total(inv_q.filter(RentInvoice.is_paid == False).all())   # real balance after part-payments

        # Rent collected this calendar month
        now = datetime.utcnow()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        # Money actually received this month (part-payments included, pending/rejected claims excluded, refunds netted)
        rent_collected = db.session.query(
            db.func.coalesce(db.func.sum(PaymentRecord.amount_paid), 0.0)
        ).filter(
            PaymentRecord.invoice_id.in_(inv_q.with_entities(RentInvoice.id)),
            PaymentRecord.payment_date >= month_start,
            confirmed_condition(),
        ).scalar()

        # --- Open maintenance ---
        if prop_ids is None:
            maint_q = MaintenanceRequest.query
        elif user.org_id:
            maint_q = MaintenanceRequest.query.filter(or_(
                MaintenanceRequest.property_id.in_(prop_ids),
                (MaintenanceRequest.property_id.is_(None)) & (MaintenanceRequest.org_id == user.org_id)))
        else:
            maint_q = MaintenanceRequest.query.filter(False)

        open_maintenance = maint_q.filter(
            MaintenanceRequest.status.in_(["Pending", "In Progress"])
        ).count()

        return {
            "total_properties": total_properties,
            "total_tenants":    total_tenants,
            "occupancy_rate":   occupancy_rate,
            "total_units":      total_units,
            "occupied_units":   occupied,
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
        elif user.org_id:
            recent_q = MaintenanceRequest.query.filter(or_(
                MaintenanceRequest.property_id.in_(prop_ids),
                (MaintenanceRequest.property_id.is_(None)) & (MaintenanceRequest.org_id == user.org_id)))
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
