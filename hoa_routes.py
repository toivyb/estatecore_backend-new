"""HOA module: members, dues, assessments, violations, announcements, architectural requests.

Admins (super_admin / property_manager / property_admin) manage everything within their org.
Members (role 'tenant' users linked through HOAMember) see only their own records via /hoa/my/*.
Dues are tracked and recorded by an admin; there is no online card payment for HOA dues yet.
"""
from datetime import date, datetime

from flask import Blueprint, jsonify, request, abort
from flask_jwt_extended import jwt_required

from extensions import db
from models import (User, Property, Notification, HOAMember, HOADues, HOAAssessment,
                    HOAViolation, HOAAnnouncement, HOARequest)
from uploads import signed_url, is_internal
from decorators import admin_required, get_current_user, org_scope
from money import money_round

hoa_bp = Blueprint("hoa", __name__, url_prefix="/hoa")

FREQ_MONTHS = {"monthly": 1, "quarterly": 3, "annual": 12, "one_time": 0}
VIOLATION_STATUSES = {"open", "warning", "fined", "resolved", "dismissed"}


# ── helpers ──────────────────────────────────────────────────────────────────
def _property_or_404(user, property_id):
    prop = org_scope(Property.query, Property, user).filter_by(id=property_id).first()
    if not prop:
        abort(404)
    return prop


def _get(model, user, rid):
    row = org_scope(model.query, model, user).filter_by(id=rid).first()
    if not row:
        abort(404)
    return row


def _num(value, field, minimum=0.0, allow_zero=False):
    try:
        v = money_round(value)
    except (TypeError, ValueError):
        abort(400, description=f"{field} must be a number")
    if v < minimum or (v == minimum and not allow_zero):
        abort(400, description=f"{field} must be greater than {minimum}")
    return v


def _parse_date(value, field):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        abort(400, description=f"{field} must be YYYY-MM-DD")


def _notify(user_id, title, body):
    db.session.add(Notification(user_id=user_id, title=title, body=body, type="hoa",
                                is_read=False, created_at=datetime.utcnow()))


def _member_for(user):
    return HOAMember.query.filter_by(user_id=user.id, is_active=True).all()


def d_member(m):
    return {"id": m.id, "user_id": m.user_id, "name": m.user.name if m.user else None,
            "email": m.user.email if m.user else None, "property_id": m.property_id,
            "unit_number": m.unit_number, "is_active": m.is_active}


def d_assessment(a):
    return {"id": a.id, "member_id": a.member_id, "property_id": a.property_id, "dues_id": a.dues_id,
            "violation_id": a.violation_id, "description": a.description, "amount": a.amount,
            "amount_paid": a.amount_paid or 0.0, "balance": money_round(a.amount - (a.amount_paid or 0.0)),
            "due_date": a.due_date.isoformat(), "is_paid": a.is_paid,
            "overdue": (not a.is_paid) and a.due_date < date.today()}


def d_violation(v):
    return {"id": v.id, "member_id": v.member_id, "property_id": v.property_id, "category": v.category,
            "description": v.description, "status": v.status, "fine_amount": v.fine_amount,
            "photo_url": signed_url(v.photo_url), "created_at": v.created_at.isoformat(),
            "resolved_at": v.resolved_at.isoformat() if v.resolved_at else None}


def d_announcement(a):
    return {"id": a.id, "property_id": a.property_id, "kind": a.kind, "title": a.title, "body": a.body,
            "meeting_at": a.meeting_at.isoformat() if a.meeting_at else None, "location": a.location,
            "created_at": a.created_at.isoformat()}


def d_request(r):
    return {"id": r.id, "member_id": r.member_id, "property_id": r.property_id, "title": r.title,
            "description": r.description, "status": r.status, "decision_note": r.decision_note,
            "created_at": r.created_at.isoformat(),
            "decided_at": r.decided_at.isoformat() if r.decided_at else None}


# ── members ──────────────────────────────────────────────────────────────────
@hoa_bp.route("/members", methods=["GET"])
@jwt_required()
@admin_required
def list_members():
    user = get_current_user()
    q = org_scope(HOAMember.query, HOAMember, user)
    if request.args.get("property_id"):
        q = q.filter_by(property_id=request.args.get("property_id", type=int))
    return jsonify([d_member(m) for m in q.order_by(HOAMember.id).all()])


@hoa_bp.route("/members", methods=["POST"])
@jwt_required()
@admin_required
def add_member():
    user = get_current_user()
    data = request.get_json() or {}
    prop = _property_or_404(user, data.get("property_id"))
    target = User.query.get(data.get("user_id"))
    from decorators import same_org
    if not target or not same_org(user, target.org_id):
        abort(404)
    if HOAMember.query.filter_by(property_id=prop.id, user_id=target.id).first():
        return jsonify({"error": "User is already a member of this community"}), 409
    m = HOAMember(org_id=prop.org_id, property_id=prop.id, user_id=target.id,
                  unit_number=(data.get("unit_number") or "").strip() or None)
    db.session.add(m)
    db.session.commit()
    return jsonify(d_member(m)), 201


@hoa_bp.route("/members/<int:mid>", methods=["DELETE"])
@jwt_required()
@admin_required
def deactivate_member(mid):
    m = _get(HOAMember, get_current_user(), mid)
    m.is_active = False
    db.session.commit()
    return jsonify({"msg": "Member deactivated"})


# ── dues & assessments ───────────────────────────────────────────────────────
@hoa_bp.route("/dues", methods=["GET"])
@jwt_required()
@admin_required
def list_dues():
    q = org_scope(HOADues.query, HOADues, get_current_user())
    return jsonify([{"id": d.id, "property_id": d.property_id, "name": d.name, "amount": d.amount,
                     "frequency": d.frequency, "is_active": d.is_active} for d in q.all()])


@hoa_bp.route("/dues", methods=["POST"])
@jwt_required()
@admin_required
def create_dues():
    user = get_current_user()
    data = request.get_json() or {}
    prop = _property_or_404(user, data.get("property_id"))
    freq = data.get("frequency", "monthly")
    if freq not in FREQ_MONTHS:
        return jsonify({"error": f"frequency must be one of {sorted(FREQ_MONTHS)}"}), 400
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    d = HOADues(org_id=prop.org_id, property_id=prop.id, name=name,
                amount=_num(data.get("amount"), "amount"), frequency=freq)
    db.session.add(d)
    db.session.commit()
    return jsonify({"id": d.id}), 201


@hoa_bp.route("/dues/<int:did>/generate", methods=["POST"])
@jwt_required()
@admin_required
def generate_assessments(did):
    """Charge every active member for one period. Safe to call twice (idempotent per period)."""
    user = get_current_user()
    dues = _get(HOADues, user, did)
    data = request.get_json() or {}
    due_date = _parse_date(data.get("due_date"), "due_date")
    period = data.get("period") or due_date.strftime("%Y-%m")
    created = skipped = 0
    for m in HOAMember.query.filter_by(property_id=dues.property_id, is_active=True).all():
        if HOAAssessment.query.filter_by(dues_id=dues.id, member_id=m.id, period=period).first():
            skipped += 1
            continue
        db.session.add(HOAAssessment(org_id=dues.org_id, property_id=dues.property_id, member_id=m.id,
                                     dues_id=dues.id, description=f"{dues.name} {period}",
                                     amount=dues.amount, due_date=due_date, period=period))
        _notify(m.user_id, "HOA dues posted", f"{dues.name} ${dues.amount:.2f} due {due_date.isoformat()}")
        created += 1
    db.session.commit()
    return jsonify({"created": created, "skipped_existing": skipped, "period": period})


@hoa_bp.route("/assessments", methods=["GET"])
@jwt_required()
@admin_required
def list_assessments():
    q = org_scope(HOAAssessment.query, HOAAssessment, get_current_user())
    if request.args.get("property_id"):
        q = q.filter_by(property_id=request.args.get("property_id", type=int))
    status = request.args.get("status")
    if status == "unpaid":
        q = q.filter_by(is_paid=False)
    elif status == "paid":
        q = q.filter_by(is_paid=True)
    return jsonify([d_assessment(a) for a in q.order_by(HOAAssessment.due_date.desc()).limit(500).all()])


@hoa_bp.route("/assessments/<int:aid>/pay", methods=["POST"])
@jwt_required()
@admin_required
def record_assessment_payment(aid):
    a = _get(HOAAssessment, get_current_user(), aid)
    amount = _num((request.get_json() or {}).get("amount_paid"), "amount_paid")
    if a.is_paid:
        return jsonify({"error": "Assessment is already paid"}), 409
    a.amount_paid = money_round((a.amount_paid or 0.0) + amount)
    if a.amount_paid + 0.005 >= a.amount:
        a.is_paid, a.paid_at = True, datetime.utcnow()
    db.session.commit()
    _notify(a.member.user_id, "HOA payment recorded", f"${amount:.2f} received for {a.description}")
    db.session.commit()
    return jsonify(d_assessment(a))


@hoa_bp.route("/delinquency", methods=["GET"])
@jwt_required()
@admin_required
def delinquency():
    q = org_scope(HOAAssessment.query, HOAAssessment, get_current_user()).filter(
        HOAAssessment.is_paid == False, HOAAssessment.due_date < date.today())  # noqa: E712
    by_member = {}
    for a in q.all():
        row = by_member.setdefault(a.member_id, {"member_id": a.member_id, "balance": 0.0, "oldest_due": a.due_date})
        row["balance"] = money_round(row["balance"] + a.amount - (a.amount_paid or 0.0))
        row["oldest_due"] = min(row["oldest_due"], a.due_date)
    out = sorted(by_member.values(), key=lambda r: -r["balance"])
    for r in out:
        r["days_overdue"] = (date.today() - r["oldest_due"]).days
        r["oldest_due"] = r["oldest_due"].isoformat()
    return jsonify({"total": money_round(sum(r["balance"] for r in out)), "members": out})


# ── violations ───────────────────────────────────────────────────────────────
@hoa_bp.route("/violations", methods=["GET"])
@jwt_required()
@admin_required
def list_violations():
    q = org_scope(HOAViolation.query, HOAViolation, get_current_user())
    if request.args.get("status"):
        q = q.filter_by(status=request.args["status"])
    if request.args.get("property_id"):
        q = q.filter_by(property_id=request.args.get("property_id", type=int))
    return jsonify([d_violation(v) for v in q.order_by(HOAViolation.created_at.desc()).limit(500).all()])


@hoa_bp.route("/violations", methods=["POST"])
@jwt_required()
@admin_required
def create_violation():
    user = get_current_user()
    data = request.get_json() or {}
    member = _get(HOAMember, user, data.get("member_id"))
    category = (data.get("category") or "").strip()
    if not category:
        return jsonify({"error": "category is required"}), 400
    v = HOAViolation(org_id=member.org_id, property_id=member.property_id, member_id=member.id,
                     category=category, description=data.get("description"), status="open",
                     photo_url=None if is_internal(data.get("photo_url")) else data.get("photo_url"), created_by=user.id)
    db.session.add(v)
    db.session.flush()
    _notify(member.user_id, "HOA notice", f"Violation reported: {category}")
    db.session.commit()
    return jsonify(d_violation(v)), 201


@hoa_bp.route("/violations/<int:vid>", methods=["PATCH", "PUT"])
@jwt_required()
@admin_required
def update_violation(vid):
    """Set status. status='fined' requires fine_amount and creates a billable assessment (once)."""
    user = get_current_user()
    v = _get(HOAViolation, user, vid)
    data = request.get_json() or {}
    status = data.get("status")
    if status:
        if status not in VIOLATION_STATUSES:
            return jsonify({"error": f"status must be one of {sorted(VIOLATION_STATUSES)}"}), 400
        if status == "fined":
            if v.status == "fined":
                return jsonify({"error": "Violation already fined"}), 409
            amount = _num(data.get("fine_amount"), "fine_amount")
            v.fine_amount = amount
            due = _parse_date(data.get("due_date"), "due_date") if data.get("due_date") else date.today()
            db.session.add(HOAAssessment(org_id=v.org_id, property_id=v.property_id, member_id=v.member_id,
                                         violation_id=v.id, description=f"Fine: {v.category}",
                                         amount=amount, due_date=due))
            _notify(v.member.user_id, "HOA fine issued", f"${amount:.2f} fine for {v.category}")
        if status in ("resolved", "dismissed"):
            v.resolved_at = datetime.utcnow()
        v.status = status
    if "description" in data:
        v.description = data["description"]
    db.session.commit()
    return jsonify(d_violation(v))


# ── announcements ────────────────────────────────────────────────────────────
@hoa_bp.route("/announcements", methods=["GET"])
@jwt_required()
@admin_required
def list_announcements():
    q = org_scope(HOAAnnouncement.query, HOAAnnouncement, get_current_user())
    if request.args.get("property_id"):
        q = q.filter_by(property_id=request.args.get("property_id", type=int))
    return jsonify([d_announcement(a) for a in q.order_by(HOAAnnouncement.created_at.desc()).limit(200).all()])


@hoa_bp.route("/announcements", methods=["POST"])
@jwt_required()
@admin_required
def create_announcement():
    user = get_current_user()
    data = request.get_json() or {}
    prop = _property_or_404(user, data.get("property_id"))
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "title is required"}), 400
    kind = data.get("kind", "notice")
    if kind not in ("notice", "meeting"):
        return jsonify({"error": "kind must be notice or meeting"}), 400
    meeting_at = None
    if kind == "meeting":
        try:
            meeting_at = datetime.fromisoformat(data["meeting_at"])
        except (KeyError, TypeError, ValueError):
            return jsonify({"error": "meeting_at (ISO datetime) is required for meetings"}), 400
    a = HOAAnnouncement(org_id=prop.org_id, property_id=prop.id, kind=kind, title=title,
                        body=data.get("body"), meeting_at=meeting_at, location=data.get("location"),
                        created_by=user.id)
    db.session.add(a)
    people = [u for u in (User.query.get(m.user_id) for m in HOAMember.query.filter_by(property_id=prop.id, is_active=True).all()) if u]
    head = (("HOA meeting: " if kind == "meeting" else "HOA notice: ") + title)[:255]
    text = (data.get("body") or "")
    if meeting_at:
        text = f"When: {meeting_at:%a %d %b %Y, %H:%M}" + (f"\nWhere: {data.get('location')}" if data.get("location") else "") + ("\n\n" + text if text else "")
    from messaging import deliver, summary_line
    out = deliver(people, head, text or title, kind="hoa")       # in the app, plus email/WhatsApp when set up
    return jsonify({**d_announcement(a), "msg": summary_line(len(people), out).replace("tenant", "member"),
                    "delivery": out}), 201


@hoa_bp.route("/announcements/<int:aid>", methods=["DELETE"])
@jwt_required()
@admin_required
def delete_announcement(aid):
    db.session.delete(_get(HOAAnnouncement, get_current_user(), aid))
    db.session.commit()
    return jsonify({"msg": "Deleted"})


# ── architectural requests (admin side) ──────────────────────────────────────
@hoa_bp.route("/requests", methods=["GET"])
@jwt_required()
@admin_required
def list_requests():
    q = org_scope(HOARequest.query, HOARequest, get_current_user())
    if request.args.get("status"):
        q = q.filter_by(status=request.args["status"])
    return jsonify([d_request(r) for r in q.order_by(HOARequest.created_at.desc()).limit(300).all()])


@hoa_bp.route("/requests/<int:rid>", methods=["PATCH"])
@jwt_required()
@admin_required
def decide_request(rid):
    user = get_current_user()
    r = _get(HOARequest, user, rid)
    if r.status != "pending":
        return jsonify({"error": f"Request already {r.status}"}), 409
    data = request.get_json() or {}
    decision = data.get("status")
    if decision not in ("approved", "denied"):
        return jsonify({"error": "status must be approved or denied"}), 400
    r.status, r.decision_note = decision, data.get("note")
    r.decided_by, r.decided_at = user.id, datetime.utcnow()
    _notify(r.member.user_id, f"Request {decision}", f"{r.title}" + (f": {r.decision_note}" if r.decision_note else ""))
    db.session.commit()
    return jsonify(d_request(r))


# ── member self-service ──────────────────────────────────────────────────────
@hoa_bp.route("/my/summary", methods=["GET"])
@jwt_required()
def my_summary():
    user = get_current_user()
    members = _member_for(user)
    ids = [m.id for m in members]
    props = [m.property_id for m in members]
    if not ids:
        return jsonify({"member": False, "assessments": [], "violations": [], "announcements": [], "requests": []})
    assessments = HOAAssessment.query.filter(HOAAssessment.member_id.in_(ids)).order_by(HOAAssessment.due_date.desc()).all()
    return jsonify({
        "member": True,
        "balance": money_round(sum(a.amount - (a.amount_paid or 0.0) for a in assessments if not a.is_paid)),
        "assessments": [d_assessment(a) for a in assessments[:60]],
        "violations": [d_violation(v) for v in HOAViolation.query.filter(HOAViolation.member_id.in_(ids))
                       .order_by(HOAViolation.created_at.desc()).limit(30).all()],
        "announcements": [d_announcement(a) for a in HOAAnnouncement.query.filter(HOAAnnouncement.property_id.in_(props))
                          .order_by(HOAAnnouncement.created_at.desc()).limit(30).all()],
        "requests": [d_request(r) for r in HOARequest.query.filter(HOARequest.member_id.in_(ids))
                     .order_by(HOARequest.created_at.desc()).limit(30).all()],
    })


@hoa_bp.route("/my/requests", methods=["POST"])
@jwt_required()
def submit_request():
    user = get_current_user()
    members = _member_for(user)
    if not members:
        return jsonify({"error": "You are not a member of any community"}), 403
    data = request.get_json() or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "title is required"}), 400
    m = next((x for x in members if x.property_id == data.get("property_id")), members[0])
    r = HOARequest(org_id=m.org_id, property_id=m.property_id, member_id=m.id, title=title,
                   description=data.get("description"))
    db.session.add(r)
    db.session.commit()
    return jsonify(d_request(r)), 201
