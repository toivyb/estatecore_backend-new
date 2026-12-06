"""
Financial Reports Routes
-------------------------
GET /reports/rent-roll              — CSV of all tenants + rent status
GET /reports/income?month=YYYY-MM   — CSV of all payments for a month
GET /reports/late-fees              — CSV of all late fee charges
GET /reports/summary                — JSON summary (dashboard card)
GET /reports/export/pdf             — PDF rent roll (requires reportlab)
"""
import csv
import io
from datetime import datetime, date

from flask import Blueprint, request, jsonify, Response, make_response
from flask_jwt_extended import jwt_required, get_jwt_identity

from extensions import db
from models import (
    User, RentInvoice, PaymentRecord, LateFeeCharge, Property
)
from decorators import admin_required   # noqa – we use the decorator directly below

reports_bp = Blueprint("reports", __name__)

ADMIN_ROLES = {"super_admin", "property_manager", "property_admin"}


def _check_admin():
    uid = int(get_jwt_identity())
    user = User.query.get_or_404(uid)
    if user.role not in ADMIN_ROLES:
        from flask import abort
        abort(403)
    return user


# ─── JSON Summary ─────────────────────────────────────────────────────────────

@reports_bp.route("/reports/summary", methods=["GET"])
@jwt_required()
def summary():
    _check_admin()
    total_invoices   = RentInvoice.query.count()
    paid_invoices    = RentInvoice.query.filter_by(is_paid=True).count()
    unpaid_invoices  = total_invoices - paid_invoices
    total_collected  = db.session.query(
        db.func.coalesce(db.func.sum(PaymentRecord.amount_paid), 0)
    ).scalar()
    total_outstanding = db.session.query(
        db.func.coalesce(
            db.func.sum(RentInvoice.amount_due), 0
        )
    ).filter_by(is_paid=False).scalar()
    total_late_fees  = db.session.query(
        db.func.coalesce(db.func.sum(LateFeeCharge.amount), 0)
    ).scalar()
    total_tenants    = User.query.filter_by(role="tenant").count()
    total_properties = Property.query.count()

    return jsonify({
        "total_invoices":    total_invoices,
        "paid_invoices":     paid_invoices,
        "unpaid_invoices":   unpaid_invoices,
        "total_collected":   float(total_collected),
        "total_outstanding": float(total_outstanding),
        "total_late_fees":   float(total_late_fees),
        "total_tenants":     total_tenants,
        "total_properties":  total_properties,
        "generated_at":      datetime.utcnow().isoformat(),
    })


# ─── Rent Roll CSV ────────────────────────────────────────────────────────────

@reports_bp.route("/reports/rent-roll", methods=["GET"])
@jwt_required()
def rent_roll_csv():
    _check_admin()
    tenants = User.query.filter_by(role="tenant").order_by(User.name).all()

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Tenant", "Email", "Plate", "Invoice ID", "Property", "Amount Due",
                "Due Date", "Paid", "Payment Date", "Method"])

    for t in tenants:
        invs = RentInvoice.query.filter_by(tenant_id=t.id).order_by(
            RentInvoice.due_date.desc()
        ).all()
        if not invs:
            w.writerow([t.name, t.email, t.plate or "", "", "", "", "", "No invoice", "", ""])
            continue
        for inv in invs:
            pr = PaymentRecord.query.filter_by(invoice_id=inv.id).order_by(
                PaymentRecord.payment_date.desc()
            ).first()
            prop = Property.query.get(inv.property_id)
            w.writerow([
                t.name, t.email, t.plate or "",
                inv.id, prop.name if prop else "",
                f"{inv.amount_due:.2f}", inv.due_date.isoformat(),
                "Yes" if inv.is_paid else "No",
                pr.payment_date.date().isoformat() if pr else "",
                pr.method if pr else "",
            ])

    resp = make_response(buf.getvalue())
    resp.headers["Content-Type"] = "text/csv"
    resp.headers["Content-Disposition"] = (
        f"attachment; filename=rent_roll_{date.today()}.csv"
    )
    return resp


# ─── Monthly Income CSV ───────────────────────────────────────────────────────

@reports_bp.route("/reports/income", methods=["GET"])
@jwt_required()
def income_csv():
    _check_admin()
    month_str = request.args.get("month")  # YYYY-MM

    q = PaymentRecord.query
    if month_str:
        try:
            y, m = map(int, month_str.split("-"))
            start = datetime(y, m, 1)
            end   = datetime(y + (m // 12), (m % 12) + 1, 1)
            q = q.filter(
                PaymentRecord.payment_date >= start,
                PaymentRecord.payment_date < end,
            )
        except (ValueError, AttributeError):
            return jsonify({"error": "Invalid month format, use YYYY-MM"}), 400

    records = q.order_by(PaymentRecord.payment_date.desc()).all()

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Tenant", "Invoice ID", "Amount Paid", "Method"])

    for r in records:
        t = User.query.get(r.tenant_id)
        w.writerow([
            r.payment_date.date().isoformat(),
            t.name if t else r.tenant_id,
            r.invoice_id or "",
            f"{r.amount_paid:.2f}",
            r.method or "",
        ])

    label = month_str or "all"
    resp = make_response(buf.getvalue())
    resp.headers["Content-Type"] = "text/csv"
    resp.headers["Content-Disposition"] = (
        f"attachment; filename=income_{label}.csv"
    )
    return resp


# ─── Late Fees CSV ────────────────────────────────────────────────────────────

@reports_bp.route("/reports/late-fees", methods=["GET"])
@jwt_required()
def late_fees_csv():
    _check_admin()
    charges = LateFeeCharge.query.order_by(LateFeeCharge.applied_at.desc()).all()

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Tenant", "Invoice ID", "Fee Amount", "Reason"])

    for c in charges:
        t = User.query.get(c.tenant_id)
        w.writerow([
            c.applied_at.date().isoformat(),
            t.name if t else c.tenant_id,
            c.invoice_id,
            f"{c.amount:.2f}",
            c.reason,
        ])

    resp = make_response(buf.getvalue())
    resp.headers["Content-Type"] = "text/csv"
    resp.headers["Content-Disposition"] = (
        f"attachment; filename=late_fees_{date.today()}.csv"
    )
    return resp


# ─── PDF Rent Roll ────────────────────────────────────────────────────────────

@reports_bp.route("/reports/export/pdf", methods=["GET"])
@jwt_required()
def rent_roll_pdf():
    """Generate a PDF rent roll. Requires reportlab."""
    _check_admin()
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
    except ImportError:
        return jsonify({"error": "reportlab not installed — run: pip install reportlab"}), 503

    tenants = User.query.filter_by(role="tenant").order_by(User.name).all()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=36, rightMargin=36,
                            topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph("Estate Core — Rent Roll", styles["Title"]))
    elements.append(Paragraph(f"Generated: {date.today()}", styles["Normal"]))
    elements.append(Spacer(1, 12))

    table_data = [["Tenant", "Property", "Amount Due", "Due Date", "Status"]]
    for t in tenants:
        invs = RentInvoice.query.filter_by(tenant_id=t.id).order_by(
            RentInvoice.due_date.desc()
        ).limit(1).all()
        if not invs:
            table_data.append([t.name, "—", "—", "—", "No Invoice"])
            continue
        inv = invs[0]
        prop = Property.query.get(inv.property_id)
        table_data.append([
            t.name,
            prop.name if prop else "Unknown",
            f"${inv.amount_due:.2f}",
            inv.due_date.isoformat(),
            "PAID" if inv.is_paid else "UNPAID",
        ])

    tbl = Table(table_data, colWidths=[130, 110, 80, 80, 70])
    tbl.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (-1, 0),  colors.HexColor("#4f8ef7")),
        ("TEXTCOLOR",    (0, 0), (-1, 0),  colors.white),
        ("FONTNAME",     (0, 0), (-1, 0),  "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f0f4ff")]),
        ("GRID",         (0, 0), (-1, -1), 0.5, colors.HexColor("#dddddd")),
        ("LEFTPADDING",  (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(tbl)
    doc.build(elements)

    buf.seek(0)
    resp = make_response(buf.read())
    resp.headers["Content-Type"] = "application/pdf"
    resp.headers["Content-Disposition"] = (
        f"attachment; filename=rent_roll_{date.today()}.pdf"
    )
    return resp
