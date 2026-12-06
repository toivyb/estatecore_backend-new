"""
Dashboard Routes
-----------------
Aggregated metrics for the mobile dashboard screens.

GET /dashboard/metrics  — high-level counts and totals
GET /dashboard/summary  — slightly richer overview (alias for metrics with extra detail)

Both require a valid JWT (any role).  Admins see their org's data; tenants see
their own data.  Uses the same org_scope helper as the rest of the app.
"""
from datetime import datetime, timedelta

from flask import Blueprint, jsonify
from flask_jwt_extended import jwt_required

from extensions import db
from models import (
    Property,
    Tenant,
    RentInvoice,
    MaintenanceRequest,
    Lease,
    PaymentRecord,
)

from decorators import get_current_user, org_scope, ADMIN_ROLES

dashboard_bp = Blueprint("dashboard", __name__)


def _metrics_for_user(user):
    """Return a dict of dashboard metrics scoped to the caller's org."""
    is_admin = user.role in ADMIN_ROLES

    if is_admin:
        # --- Property stats ---
        prop_q = org_scope(Property.query, Property, user)
        total_properties = prop_q.count()
        occupied = prop_q.filter(Property.status == "occupied").count()
        vacant   = prop_q.filter(Property.status == "vacant").count()

        # --- Tenant stats ---
        tenant_q = org_scope(Tenant.query, Tenant, user)
        total_tenants = tenant_q.count()

        # --- Invoice / payment stats ---
        inv_q = org_scope(RentInvoice.query, RentInvoice, user)
        total_invoices     = inv_q.count()
        unpaid_invoices    = inv_q.filter(RentInvoice.is_paid == False).count()
        overdue_invoices   = inv_q.filter(
            RentInvoice.is_paid == False,
            RentInvoice.due_date < datetime.utcnow().date()
        ).count()
        total_outstanding  = db.session.query(
            db.func.coalesce(db.func.sum(RentInvoice.amount_due), 0)
        ).filter(
            RentInvoice.is_paid == False,
            *([RentInvoice.org_id == user.org_id] if user.org_id else [])
        ).scalar()

        # --- Maintenance stats (scope via property join since MaintenanceRequest has no org_id) ---
        maint_q = MaintenanceRequest.query
        if user.role != "super_admin":
            if not user.org_id:
                maint_q = maint_q.filter(False)
            else:
                maint_q = maint_q.join(
                    Property, MaintenanceRequest.property_id == Property.id
                ).filter(Property.org_id == user.org_id)
        open_maintenance = maint_q.filter(
            MaintenanceRequest.status.in_(["Pending", "In Progress"])
        ).count()
        total_maintenance = maint_q.count()

        # --- Lease stats ---
        lease_q = org_scope(Lease.query, Lease, user)
        active_leases = lease_q.filter(Lease.active == True).count()
        expiring_soon = lease_q.filter(
            Lease.active == True,
            Lease.end_date <= (datetime.utcnow() + timedelta(days=30)).date()
        ).count()

        return {
            "properties": {
                "total":    total_properties,
                "occupied": occupied,
                "vacant":   vacant,
                "occupancy_rate": round(occupied / total_properties * 100, 1)
                    if total_properties else 0,
            },
            "tenants": {
                "total": total_tenants,
            },
            "invoices": {
                "total":       total_invoices,
                "unpaid":      unpaid_invoices,
                "overdue":     overdue_invoices,
                "outstanding": float(total_outstanding),
            },
            "maintenance": {
                "open":  open_maintenance,
                "total": total_maintenance,
            },
            "leases": {
                "active":        active_leases,
                "expiring_soon": expiring_soon,
            },
        }

    else:
        # --- Tenant self-service view ---
        lease    = Lease.query.filter_by(tenant_id=user.id, active=True).first()
        invoices = RentInvoice.query.filter_by(tenant_id=user.id).all() if hasattr(user, "id") else []
        unpaid   = [i for i in invoices if not i.is_paid]
        total_outstanding = sum(i.amount_due for i in unpaid)

        maint = MaintenanceRequest.query.filter_by(tenant_id=user.id).all()
        open_maint = [m for m in maint if m.status in ("Pending", "In Progress")]

        return {
            "lease": {
                "active":   lease is not None,
                "end_date": lease.end_date.isoformat() if lease and lease.end_date else None,
                "rent":     float(lease.monthly_rent) if lease else 0,
            },
            "invoices": {
                "total":       len(invoices),
                "unpaid":      len(unpaid),
                "outstanding": float(total_outstanding),
            },
            "maintenance": {
                "open":  len(open_maint),
                "total": len(maint),
            },
        }


@dashboard_bp.route("/dashboard/metrics", methods=["GET"])
@jwt_required()
def get_metrics():
    user = get_current_user()
    return jsonify(_metrics_for_user(user))


@dashboard_bp.route("/dashboard/summary", methods=["GET"])
@jwt_required()
def get_summary():
    """Richer summary — same data as metrics, plus a quick recent-activity list."""
    user    = get_current_user()
    metrics = _metrics_for_user(user)

    # Recent maintenance (last 5)
    if user.role in ADMIN_ROLES:
        recent_q = MaintenanceRequest.query
        if user.role != "super_admin" and user.org_id:
            recent_q = recent_q.join(
                Property, MaintenanceRequest.property_id == Property.id
            ).filter(Property.org_id == user.org_id)
        elif user.role != "super_admin":
            recent_q = recent_q.filter(False)
    else:
        recent_q = MaintenanceRequest.query.filter_by(tenant_id=user.id)
    recent_maintenance = [
        {
            "id":          r.id,
            "title":       r.title,
            "status":      r.status,
            "priority":    getattr(r, "priority", None),
            "created_at":  r.created_at.isoformat() if r.created_at else None,
        }
        for r in recent_q.order_by(MaintenanceRequest.created_at.desc()).limit(5).all()
    ]

    metrics["recent_maintenance"] = recent_maintenance
    return jsonify(metrics)
