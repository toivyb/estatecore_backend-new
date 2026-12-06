"""
Routes for the payment-based access control sub-application.

Auth: X-User-Email header (simple role check via util decorator).
Models are from this sub-app's own db, NOT from the root estatecore_backend package.
"""
from io import BytesIO
from datetime import datetime, timedelta
from functools import wraps
import uuid

from flask import Blueprint, request, jsonify, g, send_file
from sqlalchemy import func

from . import db
from .models import InviteToken, User, Organization, Payment, LPREvent

main = Blueprint("main", __name__)


# -----------------------------
# Role-Based Access Decorator
# -----------------------------
def require_roles(*roles):
    def wrapper(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            user = getattr(g, "current_user", None)
            if not user or user.role not in roles:
                return jsonify({"error": "Unauthorized"}), 403
            return f(*args, **kwargs)
        return decorated_function
    return wrapper


# -----------------------------
# Auth Middleware (header-based)
# -----------------------------
@main.before_request
def load_user_from_headers():
    email = request.headers.get("X-User-Email")
    if email:
        user = User.query.filter_by(email=email).first()
        g.current_user = user
    else:
        g.current_user = None


# -----------------------------
# Invite & Registration
# -----------------------------
@main.route("/generate-test-invite", methods=["POST"])
@require_roles("super_admin")
def generate_test_invite():
    data = request.json or {}
    email = data.get("email")
    role = data.get("role", "tenant")
    organization_id = data.get("organization_id")

    if not all([email, role, organization_id]):
        return jsonify({"error": "Missing required fields"}), 400

    token = str(uuid.uuid4())
    invite = InviteToken(
        email=email,
        role=role,
        token=token,
        organization_id=organization_id,
        expires_at=datetime.utcnow() + timedelta(days=1),
    )
    db.session.add(invite)
    db.session.commit()
    return jsonify({"invite_url": f"http://localhost:5000/register/{token}"}), 200


@main.route("/register/<token>", methods=["GET", "POST"])
def register_with_token(token):
    invite = InviteToken.query.filter_by(token=token, used=False).first()
    if not invite:
        return jsonify({"error": "Invalid or expired invite token"}), 404
    if invite.expires_at and invite.expires_at < datetime.utcnow():
        return jsonify({"error": "Invite token has expired"}), 410

    if request.method == "GET":
        return jsonify({
            "email": invite.email,
            "role": invite.role,
            "message": "Submit POST with {password, full_name} to complete registration",
        })

    data = request.json or {}
    password = data.get("password")
    full_name = data.get("full_name", invite.email.split("@")[0])

    if not password:
        return jsonify({"error": "Password is required"}), 400

    existing = User.query.filter_by(email=invite.email).first()
    if existing:
        return jsonify({"error": "User already exists"}), 409

    user = User(
        email=invite.email,
        full_name=full_name,
        role=invite.role,
        organization_id=invite.organization_id,
    )
    user.set_password(password)
    invite.used = True
    db.session.add(user)
    db.session.commit()
    return jsonify({"message": "Registration complete", "user_id": user.id}), 201


# -----------------------------
# Super Admin Overview
# -----------------------------
@main.route("/super-admin/overview", methods=["GET"])
@require_roles("super_admin")
def super_admin_overview():
    total_orgs = db.session.query(func.count(Organization.id)).scalar()
    total_users = db.session.query(func.count(User.id)).scalar()
    total_lpr_events = db.session.query(func.count(LPREvent.id)).scalar()

    return jsonify({
        "total_organizations": total_orgs,
        "total_users": total_users,
        "total_lpr_events": total_lpr_events,
    }), 200


# -----------------------------
# PDF Payment Receipt
# -----------------------------
@main.route("/receipt/<int:payment_id>", methods=["GET"])
@require_roles("super_admin", "property_manager", "property_admin", "tenant")
def generate_receipt(payment_id):
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas as rl_canvas
    except ImportError:
        return jsonify({"error": "reportlab is not installed"}), 500

    payment = Payment.query.get(payment_id)
    if not payment:
        return jsonify({"error": "Payment not found"}), 404

    user = User.query.get(payment.plate)  # LPR-based lookup; adjust if tenant ref changes

    buffer = BytesIO()
    p = rl_canvas.Canvas(buffer, pagesize=letter)
    p.setFont("Helvetica-Bold", 14)
    p.drawString(50, 750, "EstateCore – Payment Receipt")
    p.setFont("Helvetica", 12)
    p.drawString(50, 720, f"Payment ID: {payment.id}")
    p.drawString(50, 700, f"Plate: {payment.plate}")
    p.drawString(50, 680, f"Type: {payment.payment_type}")
    if payment.payment_type == "monthly":
        p.drawString(50, 660, f"Valid Until: {payment.valid_until.strftime('%Y-%m-%d') if payment.valid_until else 'N/A'}")
    else:
        p.drawString(50, 660, f"Remaining Uses: {payment.remaining_uses}")
    p.drawString(50, 640, f"Created: {payment.created_at.strftime('%Y-%m-%d %H:%M')}")
    p.showPage()
    p.save()
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"receipt_{payment_id}.pdf",
        mimetype="application/pdf",
    )


# -----------------------------
# User Listing (admin)
# -----------------------------
@main.route("/users", methods=["GET"])
@require_roles("super_admin")
def get_users():
    users = User.query.all()
    return jsonify([{"id": u.id, "email": u.email, "role": u.role} for u in users])
