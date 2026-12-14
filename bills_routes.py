"""Building bills API: list and summary, upload, check/confirm, mark paid, addresses, CSV export."""
import csv
import io
import json
from datetime import date, datetime, timedelta

from flask import Blueprint, Response, abort, jsonify, request
from flask_jwt_extended import jwt_required

from audit import audit
from bill_reader import CATEGORIES, parse_date
from decorators import ADMIN_ROLES, acting_org, get_current_user, org_scope, require_property_access
from extensions import db
from models import BuildingBill, JobStatus, Organization, Property
from money import money_round

bills_bp = Blueprint("bills", __name__)

EDITABLE = ("vendor", "category", "account_number", "amount", "due_date", "bill_date", "period_start", "period_end",
            "usage", "usage_unit", "property_id")
PAID_METHODS = ("ach", "check", "card", "autopay", "cash", "other")


def _admin():
    user = get_current_user()
    if user.role not in ADMIN_ROLES:
        abort(403)
    return user


def _get(user, bid):
    bill = org_scope(BuildingBill.query, BuildingBill, user).filter(BuildingBill.id == bid).first()
    if not bill:
        abort(404)
    return bill


def _iso(d):
    return d.isoformat() if d else None


def _state(b, today):
    if b.status in ("review", "paid", "void"):
        return b.status
    if b.due_date and b.due_date < today:
        return "overdue"
    if b.due_date and b.due_date <= today + timedelta(days=7):
        return "due_soon"
    return "unpaid"


def _row(b, today=None, full=False):
    today = today or date.today()
    out = {"id": b.id, "status": b.status, "state": _state(b, today), "property_id": b.property_id,
           "property_name": b.property.name if b.property else None, "vendor": b.vendor, "category": b.category,
           "account_number": b.account_number, "amount": b.amount, "due_date": _iso(b.due_date), "bill_date": _iso(b.bill_date),
           "period_start": _iso(b.period_start), "period_end": _iso(b.period_end), "usage": b.usage, "usage_unit": b.usage_unit,
           "source": b.source, "file_name": b.file_name, "has_file": bool(b.file_path), "read_note": b.read_note,
           "alert_level": b.alert_level, "alert": b.alert, "paid_on": _iso(b.paid_on), "paid_method": b.paid_method,
           "paid_note": b.paid_note, "org_id": b.org_id, "created_at": b.created_at.isoformat() if b.created_at else None,
           "days_left": (b.due_date - today).days if b.due_date and b.status == "unpaid" else None}
    if full:
        from uploads import signed_url
        out["file_url"] = signed_url(b.file_path) if b.file_path else None
        out["email_from"], out["email_subject"] = b.email_from, b.email_subject
        out["text"] = (b.raw_text or "")[:6000]
        try:
            out["found"] = json.loads(b.guesses or "{}").get("found", [])
        except ValueError:
            out["found"] = []
        hist = []
        if b.account_number or b.property_id:
            q = BuildingBill.query.filter(BuildingBill.org_id == b.org_id, BuildingBill.id != b.id,
                                          BuildingBill.status.in_(("unpaid", "paid")))
            q = q.filter(BuildingBill.account_number == b.account_number) if b.account_number else \
                q.filter(BuildingBill.property_id == b.property_id, BuildingBill.vendor == b.vendor)
            for h in q.order_by(BuildingBill.due_date.desc()).limit(13).all():
                hist.append({"id": h.id, "due_date": _iso(h.due_date), "period_end": _iso(h.period_end), "amount": h.amount,
                             "usage": h.usage, "usage_unit": h.usage_unit, "status": h.status})
        out["history"] = hist
    return out


@bills_bp.route("/bills", methods=["GET"])
@jwt_required()
def list_bills():
    user = _admin()
    today = date.today()
    q = org_scope(BuildingBill.query, BuildingBill, user).filter(BuildingBill.status != "void")
    pid = request.args.get("property_id")
    if pid:
        if not pid.isdigit():
            return jsonify({"error": "property_id must be a number"}), 400
        q = q.filter(BuildingBill.property_id == int(pid))
    if request.args.get("client_id") and user.role == "platform_admin" and request.args["client_id"].isdigit():
        q = q.filter(BuildingBill.org_id == int(request.args["client_id"]))
    bills = q.all()
    month_start = today.replace(day=1)
    summary = {"review": 0, "overdue": 0, "due_soon": 0, "unpaid_total": 0.0, "unpaid": 0, "paid_this_month": 0.0, "alerts": 0}
    for b in bills:
        st = _state(b, today)
        if st == "review":
            summary["review"] += 1
        elif st in ("overdue", "due_soon", "unpaid"):
            summary["unpaid"] += 1
            summary["unpaid_total"] += b.amount or 0
            if st == "overdue":
                summary["overdue"] += 1
            elif st == "due_soon":
                summary["due_soon"] += 1
        elif st == "paid" and b.paid_on and b.paid_on >= month_start:
            summary["paid_this_month"] += b.amount or 0
        if b.alert_level == "spike" and b.status != "paid":
            summary["alerts"] += 1
    summary["unpaid_total"] = money_round(summary["unpaid_total"])
    summary["paid_this_month"] = money_round(summary["paid_this_month"])
    want = request.args.get("status")              # review | open | overdue | paid | all
    order = {"review": 0, "overdue": 1, "due_soon": 2, "unpaid": 3, "paid": 4}
    rows = [_row(b, today) for b in bills]
    if want == "open":
        rows = [r for r in rows if r["state"] in ("overdue", "due_soon", "unpaid")]
    elif want in ("review", "overdue", "paid"):
        rows = [r for r in rows if r["state"] == want]
    rows.sort(key=lambda r: (order.get(r["state"], 9), r["due_date"] or "9999", -r["id"]))
    if want == "paid":
        rows.sort(key=lambda r: r["paid_on"] or "", reverse=True)
    import bills as B
    st = db.session.get(JobStatus, "bills_inbox")
    inbox = {"ready": B.inbox_ready(), "address": B.mailbox_base(),
             "last_check": st.ran_at.isoformat() + "Z" if st and st.ran_at else None,
             "last_ok": st.ok if st else None, "last_detail": st.detail if st else None}
    return jsonify({"summary": summary, "bills": rows[:500], "inbox": inbox, "categories": CATEGORIES,
                    "paid_methods": PAID_METHODS})


@bills_bp.route("/bills/<int:bid>", methods=["GET"])
@jwt_required()
def get_bill(bid):
    user = _admin()
    return jsonify(_row(_get(user, bid), full=True))


@bills_bp.route("/bills/upload", methods=["POST"])
@jwt_required()
def upload_bill():
    """multipart/form-data: file (PDF or photo), optional property_id. Reads it and returns the bill to check."""
    from uploads import max_upload_bytes, sniff_document
    import bills as B
    user = _admin()
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "Attach the bill (a PDF or a photo)"}), 400
    limit = max_upload_bytes()
    data = f.read(limit + 1)
    if len(data) > limit:
        return jsonify({"error": "That file is too large"}), 413
    ext = sniff_document(data)
    if not ext:
        return jsonify({"error": "The bill must be a PDF or a photo (JPG/PNG)"}), 400
    pid = request.form.get("property_id")
    org_id = None
    if pid:
        if not str(pid).isdigit():
            return jsonify({"error": "property_id must be a number"}), 400
        require_property_access(user, int(pid))
        org_id = db.session.get(Property, int(pid)).org_id
    if org_id is None:
        if user.role == "platform_admin" and not request.form.get("client_id"):
            return jsonify({"error": "Pick the building this bill is for"}), 400
        org_id = acting_org(user, {"client_id": request.form.get("client_id")})
    try:
        bill, dup = B.create_bill(org_id, data=data, ext=ext, file_name=f.filename, property_id=int(pid) if pid else None,
                                  user_id=user.id, notify=False)
    except B.QuotaFull as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 413
    audit(user, "bill.uploaded", "building_bill", bill.id, org_id=org_id)
    db.session.commit()
    out = _row(bill, full=True)
    if dup is bill:
        out["duplicate"] = True
        return jsonify(out), 200
    return jsonify(out), 201


def _apply(bill, data, user):
    errors = []
    for k in EDITABLE:
        if k not in data:
            continue
        v = data[k]
        if v in ("", None):
            if k == "property_id" and bill.status != "review":
                errors.append("A confirmed bill needs a building")
                continue
            setattr(bill, k, None)
            continue
        if k == "amount":
            try:
                v = money_round(v)
            except ValueError:
                errors.append("Amount must be a number"); continue
            if v < 0 or v >= 10_000_000:
                errors.append("Amount doesn't look right"); continue
        elif k in ("due_date", "bill_date", "period_start", "period_end"):
            d = parse_date(str(v))
            if not d:
                errors.append(f"{k.replace('_', ' ').capitalize()} must be a date (YYYY-MM-DD)"); continue
            v = d
        elif k == "usage":
            try:
                v = float(str(v).replace(",", ""))
            except ValueError:
                errors.append("Usage must be a number"); continue
        elif k == "property_id":
            if not str(v).isdigit():
                errors.append("Pick a building"); continue
            require_property_access(user, int(v))
            p = db.session.get(Property, int(v))
            if p.org_id != bill.org_id:
                abort(404)
            v = int(v)
        elif k == "category":
            v = str(v).lower()
            if v not in CATEGORIES:
                errors.append("Unknown bill type"); continue
        else:
            v = str(v).strip()[:120 if k == "vendor" else 64 if k == "account_number" else 12]
        setattr(bill, k, v)
    if bill.period_start and bill.period_end and bill.period_start > bill.period_end:
        errors.append("The service period ends before it starts")
    return errors


@bills_bp.route("/bills/<int:bid>", methods=["PATCH"])
@jwt_required()
def update_bill(bid):
    """Correct the details; {"confirm": true} turns a bill to check into an unpaid bill (needs building, amount, due date)."""
    import bills as B
    user = _admin()
    bill = _get(user, bid)
    if bill.status == "void":
        return jsonify({"error": "That bill was removed"}), 409
    data = request.get_json(silent=True) or {}
    errors = _apply(bill, data, user)
    if errors:
        db.session.rollback()
        return jsonify({"error": errors[0], "errors": errors}), 400
    level = None
    if data.get("confirm") or bill.status != "review":
        missing = [n for n, v in (("building", bill.property_id), ("amount", bill.amount), ("due date", bill.due_date)) if v is None]
        if missing:
            db.session.rollback()
            return jsonify({"error": "Fill in the " + ", ".join(missing) + " first"}), 400
    if data.get("confirm") and bill.status == "review":
        level = B.confirm(bill, user)
        audit(user, "bill.confirmed", "building_bill", bill.id, org_id=bill.org_id)
    elif bill.status != "review":
        level = B.spike_check(bill)
        audit(user, "bill.edited", "building_bill", bill.id, org_id=bill.org_id, fields=sorted(k for k in data if k in EDITABLE))
    db.session.commit()
    out = _row(bill, full=True)
    out["alert_level"] = level or bill.alert_level
    return jsonify(out)


@bills_bp.route("/bills/<int:bid>/paid", methods=["POST"])
@jwt_required()
def mark_paid(bid):
    user = _admin()
    bill = _get(user, bid)
    if bill.status == "review":
        return jsonify({"error": "Check and confirm the bill's details first"}), 409
    if bill.status == "void":
        return jsonify({"error": "That bill was removed"}), 409
    data = request.get_json(silent=True) or {}
    paid_on = parse_date(str(data.get("paid_on") or date.today().isoformat()))
    if not paid_on or paid_on > date.today() + timedelta(days=1):
        return jsonify({"error": "Paid on must be a date, not in the future"}), 400
    method = str(data.get("method") or "other").lower()
    if method not in PAID_METHODS:
        return jsonify({"error": f"How it was paid must be one of {', '.join(PAID_METHODS)}"}), 400
    bill.status, bill.paid_on, bill.paid_method = "paid", paid_on, method
    bill.paid_note, bill.paid_by = (str(data.get("note") or "")[:255] or None), user.id
    audit(user, "bill.paid", "building_bill", bill.id, org_id=bill.org_id, method=method)
    db.session.commit()
    return jsonify(_row(bill, full=True))


@bills_bp.route("/bills/<int:bid>/unpaid", methods=["POST"])
@jwt_required()
def mark_unpaid(bid):
    user = _admin()
    bill = _get(user, bid)
    if bill.status != "paid":
        return jsonify({"error": "That bill isn't marked paid"}), 409
    bill.status, bill.paid_on, bill.paid_method, bill.paid_note, bill.paid_by = "unpaid", None, None, None, None
    bill.reminded = None
    audit(user, "bill.unpaid", "building_bill", bill.id, org_id=bill.org_id)
    db.session.commit()
    return jsonify(_row(bill, full=True))


@bills_bp.route("/bills/<int:bid>", methods=["DELETE"])
@jwt_required()
def remove_bill(bid):
    """Not a bill, or a duplicate: hidden from lists and totals (kept for the record)."""
    user = _admin()
    bill = _get(user, bid)
    if bill.status == "paid":
        return jsonify({"error": "A paid bill can't be removed. Mark it unpaid first if it was a mistake."}), 409
    bill.status = "void"
    audit(user, "bill.removed", "building_bill", bill.id, org_id=bill.org_id)
    db.session.commit()
    return jsonify({"ok": True})


@bills_bp.route("/bills/addresses", methods=["GET"])
@jwt_required()
def addresses():
    """Where to send bills: one address per building and one for the whole client."""
    import bills as B
    user = _admin()
    props = org_scope(Property.query, Property, user).order_by(Property.name).all()
    for p in props:
        B.ensure_token(p)
    clients = []
    from decorators import allowed_property_ids
    if user.role != "platform_admin" and user.org_id and allowed_property_ids(user) is None:
        org = db.session.get(Organization, user.org_id)
        B.ensure_token(org)
        clients.append({"org_id": org.id, "name": org.name, "address": B.address_for(org.bills_token)})
    elif user.role == "platform_admin":
        for org in Organization.query.order_by(Organization.name).all():
            B.ensure_token(org)
            clients.append({"org_id": org.id, "name": org.name, "address": B.address_for(org.bills_token)})
    db.session.commit()
    return jsonify({"ready": B.inbox_ready(), "mailbox": B.mailbox_base(), "clients": clients,
                    "buildings": [{"property_id": p.id, "name": p.name, "org_id": p.org_id, "address": B.address_for(p.bills_token)}
                                  for p in props]})


@bills_bp.route("/bills/addresses/<kind>/<int:rid>/new", methods=["POST"])
@jwt_required()
def new_address(kind, rid):
    """Give a building (or client) a new bills address, e.g. when the old one gets spam. The old one stops working."""
    import bills as B
    user = _admin()
    if kind == "building":
        require_property_access(user, rid)
        obj = db.session.get(Property, rid)
    elif kind == "client":
        if user.role not in ("platform_admin", "super_admin") or (user.role == "super_admin" and user.org_id != rid):
            abort(403)
        obj = db.session.get(Organization, rid) or abort(404)
    else:
        abort(404)
    obj.bills_token = None
    B.ensure_token(obj)
    audit(user, "bill.address_changed", kind, rid, org_id=getattr(obj, "org_id", None) or getattr(obj, "id", None))
    db.session.commit()
    return jsonify({"address": B.address_for(obj.bills_token)})


@bills_bp.route("/bills/check-inbox", methods=["POST"])
@jwt_required()
def check_inbox():
    """Check the bills mailbox now instead of waiting for the next automatic check (platform admin)."""
    import bills as B
    user = _admin()
    if user.role != "platform_admin":
        abort(403)
    if not B.inbox_ready():
        return jsonify({"error": "The bills mailbox isn't set up yet (Server settings → Building bills inbox)"}), 400
    out = B.poll_inbox()
    st = db.session.get(JobStatus, "bills_inbox")
    return jsonify({"result": out, "detail": st.detail if st else None, "ok": st.ok if st else None})


@bills_bp.route("/bills/export.csv", methods=["GET"])
@jwt_required(locations=["headers", "query_string"])
def export_csv():
    """Confirmed bills (unpaid and paid) for the accountant. ?from=&to= (due date), ?property_id=."""
    user = _admin()
    q = org_scope(BuildingBill.query, BuildingBill, user).filter(BuildingBill.status.in_(("unpaid", "paid")))
    f, t = parse_date(request.args.get("from") or ""), parse_date(request.args.get("to") or "")
    if f:
        q = q.filter(BuildingBill.due_date >= f)
    if t:
        q = q.filter(BuildingBill.due_date <= t)
    pid = request.args.get("property_id")
    if pid and pid.isdigit():
        q = q.filter(BuildingBill.property_id == int(pid))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Building", "Vendor", "Type", "Account", "Bill date", "Service from", "Service to", "Due date", "Amount",
                "Usage", "Unit", "Status", "Paid on", "Paid by", "Note", "Flag"])

    def safe(v):                                     # a cell starting with = + - @ would run as a formula in Excel
        s = "" if v is None else str(v)
        return "'" + s if s[:1] in ("=", "+", "-", "@") else s
    for b in q.order_by(BuildingBill.due_date, BuildingBill.id).all():
        w.writerow([safe(b.property.name if b.property else ""), safe(b.vendor), b.category or "", safe(b.account_number),
                    _iso(b.bill_date) or "", _iso(b.period_start) or "", _iso(b.period_end) or "", _iso(b.due_date) or "",
                    f"{b.amount:.2f}" if b.amount is not None else "", b.usage if b.usage is not None else "", b.usage_unit or "",
                    b.status, _iso(b.paid_on) or "", b.paid_method or "", safe(b.paid_note), safe(b.alert)])
    name = f"building-bills-{date.today().isoformat()}.csv"
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})
