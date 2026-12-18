"""Role-scoped EstateCore assistant.

Deterministic answers only: every number/name comes from a scoped DB query.
Optional LLM *phrasing* is off unless ESTATECORE_ASSISTANT_LLM=1 and
OPENAI_API_KEY are set; even then the model only rephrases the computed
answer and any failure falls back to the deterministic text.

Scopes:
  platform_admin  -> all clients/organizations
  super_admin     -> own organization only
  property_manager/property_admin -> own org, visible properties only
  tenant          -> own lease/invoices/payments/maintenance only
  maintenance     -> own assigned jobs only
"""
import calendar
import os
import re
from datetime import date

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from decorators import ADMIN_ROLES, get_current_user, visible_property_ids
from extensions import db
from models import (Lease, MaintenanceRequest, MaintenanceStaff, Notification,
                    Organization, PaymentRecord, Property, RentInvoice, User)
from money import money_round
from rent_status import invoice_state

assistant_bp = Blueprint("assistant", __name__)

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}


def _money(n):
    return f"${float(n or 0):,.2f}"


def _period(q, today):
    """(year, month, label) the question is about; default current month."""
    if "last month" in q:
        y, m = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
        return y, m, f"{calendar.month_name[m]} {y}"
    for name, num in MONTHS.items():
        if re.search(rf"\b{name}\b", q):
            y = today.year if num <= today.month else today.year - 1
            return y, num, f"{calendar.month_name[num]} {y}"
    return today.year, today.month, f"{calendar.month_name[today.month]} {today.year}"


def _in_period(inv, y, m):
    if inv.period and re.fullmatch(r"\d{4}-\d{2}", inv.period):
        return inv.period == f"{y:04d}-{m:02d}"
    return inv.due_date and inv.due_date.year == y and inv.due_date.month == m


class Scope:
    """Everything the caller may see. Queries are built from this only."""

    def __init__(self, user):
        self.user = user
        self.role = user.role
        self.is_platform = user.role == "platform_admin"
        self.is_admin = user.role in ADMIN_ROLES
        self.prop_ids = None if self.is_platform else (
            visible_property_ids(user) if self.is_admin else [])

    def invoices(self):
        q = RentInvoice.query
        if self.is_platform:
            return q.all()
        if not self.prop_ids:
            return []
        return q.filter(RentInvoice.property_id.in_(self.prop_ids)).all()

    def tenants(self):
        if self.is_platform:
            return User.query.filter_by(role="tenant").all()
        if not self.prop_ids:
            return []
        ids = {l.tenant_id for l in Lease.query.filter(
            Lease.property_id.in_(self.prop_ids)).all()}
        ids |= {i.tenant_id for i in self.invoices()}
        return User.query.filter(User.id.in_(ids), User.role == "tenant").all() if ids else []

    def properties(self):
        if self.is_platform:
            return Property.query.all()
        return Property.query.filter(Property.id.in_(self.prop_ids)).all() if self.prop_ids else []

    def maintenance(self):
        q = MaintenanceRequest.query
        if self.is_platform:
            return q.all()
        if not self.prop_ids:
            return []
        from sqlalchemy import or_
        return q.filter(or_(MaintenanceRequest.property_id.in_(self.prop_ids),
                            (MaintenanceRequest.property_id.is_(None)) &
                            (MaintenanceRequest.org_id == self.user.org_id))).all()

    def org_name(self, org_id):
        if not org_id:
            return None
        org = db.session.get(Organization, org_id)
        return org.name if org else None


def _invoice_rows(scope, today):
    """Scoped invoices with computed state + display names."""
    tenants = {t.id: t for t in User.query.filter_by(role="tenant").all()}
    props = {p.id: p for p in Property.query.all()}
    rows = []
    for inv in scope.invoices():
        st = invoice_state(inv, today)
        t, p = tenants.get(inv.tenant_id), props.get(inv.property_id)
        rows.append({
            "inv": inv, "state": st, "tenant": t.name if t else f"Tenant #{inv.tenant_id}",
            "tenant_id": inv.tenant_id, "property": p.name if p else "—",
            "org": scope.org_name(inv.org_id or (p.org_id if p else None)),
            "balance": st["balance"], "paid_so_far": st["paid_so_far"],
        })
    return rows


def _line(r, show_org):
    inv, st = r["inv"], r["state"]
    bits = [r["tenant"]]
    if show_org and r["org"]:
        bits.append(r["org"])
    bits.append(r["property"])
    if st["status"] == "paid":
        bits.append(f"paid {_money(r['paid_so_far'] or inv.amount_due)}")
    else:
        bits.append(f"owes {_money(r['balance'])} (due {inv.due_date.isoformat()}"
                    + (f", {st['days_late']} days late" if st["days_late"] else "") + ")")
    return "• " + " — ".join(bits)


def _admin_answer(user, q, today):
    scope = Scope(user)
    show_org = scope.is_platform
    y, m, label = _period(q, today)
    rows = _invoice_rows(scope, today)
    period_rows = [r for r in rows if _in_period(r["inv"], y, m)]

    # A named tenant in scope: "did <name> pay?"
    named = [t for t in scope.tenants()
             if t.name and len(t.name) > 2 and t.name.lower() in q]
    if named and any(w in q for w in ("pay", "paid", "owe", "overdue", "balance", "due")):
        out = []
        for t in named:
            mine = [r for r in period_rows if r["tenant_id"] == t.id]
            if not mine:
                out.append(f"{t.name}: no invoice found for {label}.")
            else:
                out.append(f"{t.name} — {label}:")
                out += [_line(r, show_org) for r in mine]
        return "\n".join(out), "tenant_status"

    if "client" in q or "customer" in q and ("how many" in q or "list" in q):
        if scope.is_platform:
            orgs = Organization.query.order_by(Organization.name).all()
            lines = [f"You have {len(orgs)} client{'s' if len(orgs) != 1 else ''}:"]
            for o in orgs:
                tc = User.query.filter_by(role="tenant", org_id=o.id).count()
                pc = Property.query.filter_by(org_id=o.id).count()
                lines.append(f"• {o.name} — {pc} propert{'ies' if pc != 1 else 'y'}, {tc} tenant{'s' if tc != 1 else ''}")
            return "\n".join(lines), "clients"
        org = db.session.get(Organization, user.org_id) if user.org_id else None
        return (f"You manage {org.name if org else 'your organization'}. "
                "Other clients are not visible from your login."), "clients"

    if any(w in q for w in ("overdue", "late", "behind")):
        late = [r for r in rows if r["state"]["status"] == "late"]
        if not late:
            return "Nobody is overdue. ✓", "overdue"
        late.sort(key=lambda r: -r["state"]["days_late"])
        total = money_round(sum(r["balance"] for r in late))
        return (f"{len(late)} overdue invoice{'s' if len(late) != 1 else ''}, "
                f"{_money(total)} outstanding:\n" + "\n".join(_line(r, show_org) for r in late[:25])), "overdue"

    if re.search(r"did ?n'?t pay|not paid|unpaid|who owes|outstanding|still owes", q):
        unpaid = [r for r in period_rows if r["state"]["status"] != "paid"]
        if not unpaid:
            return f"Everyone has paid for {label}. ✓", "unpaid"
        total = money_round(sum(r["balance"] for r in unpaid))
        return (f"Not fully paid for {label}: {len(unpaid)} invoice{'s' if len(unpaid) != 1 else ''}, "
                f"{_money(total)} still owed:\n" + "\n".join(_line(r, show_org) for r in unpaid[:25])), "unpaid"

    if "paid" in q or "pay" in q or "collected" in q:
        paid = [r for r in period_rows if r["state"]["status"] == "paid"]
        part = [r for r in period_rows if r["state"]["status"] not in ("paid",) and r["paid_so_far"] > 0]
        total = money_round(sum(r["paid_so_far"] for r in period_rows))
        if not period_rows:
            return f"No rent invoices found for {label}.", "paid"
        lines = [f"Paid in full for {label}: {len(paid)} of {len(period_rows)} invoices. "
                 f"Collected so far: {_money(total)}."]
        lines += [_line(r, show_org) for r in paid[:25]]
        if part:
            lines.append("Part-paid:")
            lines += [_line(r, show_org) for r in part[:10]]
        return "\n".join(lines), "paid"

    create = re.match(r"(?:create|add|open|report|new)\s+(?:a\s+)?(?:maintenance|repair)(?:\s+request)?\s*[:\-]?\s*(.+)", q)
    if create and len(create.group(1).strip()) >= 3:
        title = create.group(1).strip()[:255]
        org_id = user.org_id
        if scope.is_platform and not org_id:
            return "Which client is this for? Open the client first, or add it from Maintenance so it lands in the right organization.", "maintenance_create"
        req = MaintenanceRequest(tenant_id=None, property_id=None, org_id=org_id,
                                 reporter_id=user.id, reporter_type="management",
                                 location="Headquarters / common area", title=title.title(),
                                 description=title, status="Pending", category="general")
        db.session.add(req); db.session.commit()
        return f"Done — maintenance request #{req.id} created: {req.title} (Headquarters / common area, Pending).", "maintenance_create"

    if any(w in q for w in ("maintenance", "repair", "issue", "broken", "open request")):
        reqs = [r for r in scope.maintenance() if r.status in ("Pending", "In Progress")]
        if not reqs:
            return "No open maintenance requests. ✓", "maintenance"
        lines = [f"{len(reqs)} open maintenance request{'s' if len(reqs) != 1 else ''}:"]
        for r in reqs[:25]:
            where = r.location or r.unit_number or ""
            lines.append(f"• {r.title} — {r.status}" + (f" ({where})" if where else ""))
        return "\n".join(lines), "maintenance"

    if "how many" in q and "tenant" in q:
        return f"You have {len(scope.tenants())} tenants in your view.", "count"
    if "how many" in q and ("propert" in q or "building" in q):
        return f"You have {len(scope.properties())} properties in your view.", "count"
    if "occupancy" in q or "vacant" in q or "empty unit" in q:
        props = scope.properties()
        leases = Lease.query.filter(Lease.is_active == True,  # noqa: E712
                                    Lease.property_id.in_([p.id for p in props] or [-1])).all()
        units = sum(p.units or 0 for p in props)
        occ = len({(l.property_id, l.unit_number) for l in leases})
        pct = round(occ / units * 100) if units else 0
        return f"Occupancy is {pct}% — {occ} of {units} units occupied.", "occupancy"

    # Default: summary
    late = [r for r in rows if r["state"]["status"] == "late"]
    collected = money_round(sum(r["paid_so_far"] for r in period_rows))
    owed = money_round(sum(r["balance"] for r in period_rows if r["state"]["status"] != "paid"))
    open_req = len([r for r in scope.maintenance() if r.status in ("Pending", "In Progress")])
    who = (f"{Organization.query.count()} clients, " if scope.is_platform else "")
    return (f"{who}{len(scope.properties())} properties, {len(scope.tenants())} tenants. "
            f"{label}: {_money(collected)} collected, {_money(owed)} still owed, "
            f"{len(late)} overdue invoice{'s' if len(late) != 1 else ''}, "
            f"{open_req} open maintenance request{'s' if open_req != 1 else ''}.\n"
            "Ask me: who paid, who didn't pay, who is overdue"
            + (", how many clients" if scope.is_platform else "") + ", or open maintenance."), "summary"


def _tenant_answer(user, q, today):
    if re.search(r"\b(who|which tenant|other|everyone|clients?|customers?)\b", q) and \
            any(w in q for w in ("paid", "pay", "overdue", "owe")):
        return ("I can only show your own account. Ask me about your rent, "
                "your balance, or your maintenance requests."), "scope"
    invoices = RentInvoice.query.filter_by(tenant_id=user.id).all()
    rows = [{"inv": i, "state": invoice_state(i, today)} for i in invoices]
    lease = Lease.query.filter_by(tenant_id=user.id, is_active=True).first()

    create = re.match(r"(?:report|create|add|open|submit|new)\s+(?:a\s+)?(?:maintenance|repair)(?:\s+request)?\s*[:\-]?\s*(.+)", q)
    if create and len(create.group(1).strip()) >= 3:
        title = create.group(1).strip()[:255]
        req = MaintenanceRequest(tenant_id=user.id,
                                 property_id=lease.property_id if lease else None,
                                 org_id=user.org_id, reporter_id=user.id, reporter_type="tenant",
                                 unit_number=lease.unit_number if lease else None,
                                 title=title.title(), description=title,
                                 status="Pending", category="general")
        db.session.add(req); db.session.commit()
        return f"Done — maintenance request #{req.id} sent: {req.title} (Pending). Management can see it now.", "maintenance_create"
    if any(w in q for w in ("maintenance", "repair", "request", "broken", "leak", "fix")):
        reqs = MaintenanceRequest.query.filter_by(tenant_id=user.id).order_by(
            MaintenanceRequest.created_at.desc()).all()
        if not reqs:
            return "You have no maintenance requests. You can add one from My Home.", "maintenance"
        lines = ["Your maintenance requests:"]
        for r in reqs[:15]:
            lines.append(f"• {r.title} — {r.status} (sent {(r.created_at.date().isoformat() if r.created_at else '—')})")
        return "\n".join(lines), "maintenance"

    if any(w in q for w in ("lease", "move out", "end", "unit", "apartment")):
        if not lease:
            return "No active lease is on your account yet. Please contact management.", "lease"
        prop = db.session.get(Property, lease.property_id)
        end = lease.end_date.isoformat() if lease.end_date else "month-to-month (no end date)"
        return (f"Your lease: {prop.name if prop else 'your building'}"
                + (f", unit {lease.unit_number}" if lease.unit_number else "")
                + f". Rent {_money(lease.monthly_rent)}/month. Lease end: {end}."), "lease"

    if any(w in q for w in ("pay", "paid", "due", "owe", "balance", "rent", "overdue")):
        open_rows = [r for r in rows if r["state"]["status"] != "paid"]
        open_rows.sort(key=lambda r: r["inv"].due_date)
        if not open_rows:
            last = PaymentRecord.query.filter_by(tenant_id=user.id).order_by(
                PaymentRecord.payment_date.desc()).first()
            extra = (f" Last payment: {_money(last.amount_paid)} on "
                     f"{last.payment_date.date().isoformat()}." if last and last.payment_date else "")
            return f"You're all paid up. Nothing is due. ✓{extra}", "rent"
        total = money_round(sum(r["state"]["balance"] for r in open_rows))
        lines = [f"You owe {_money(total)}:"]
        for r in open_rows[:10]:
            inv, st = r["inv"], r["state"]
            lines.append(f"• {inv.description or 'Rent'} — {_money(st['balance'])} due "
                         f"{inv.due_date.isoformat()}"
                         + (f" ({st['days_late']} days late)" if st["days_late"] else "")
                         + (f", {_money(st['paid_so_far'])} already paid" if st["paid_so_far"] else ""))
        nxt = open_rows[0]["inv"].due_date
        lines.append(f"Next due date: {nxt.isoformat()}.")
        return "\n".join(lines), "rent"

    open_rows = [r for r in rows if r["state"]["status"] != "paid"]
    total = money_round(sum(r["state"]["balance"] for r in open_rows))
    reqs = MaintenanceRequest.query.filter_by(tenant_id=user.id).filter(
        MaintenanceRequest.status.in_(["Pending", "In Progress"])).count()
    return (f"Your balance is {_money(total)}. You have {reqs} open maintenance "
            f"request{'s' if reqs != 1 else ''}.\n"
            "Ask me: when is rent due, what do I owe, or my maintenance status."), "summary"


def _maintenance_answer(user, q, today):
    staff = MaintenanceStaff.query.filter_by(user_id=user.id, is_active=True).first()
    if not staff:
        return "Your login isn't linked to a maintenance staff record yet. Ask management to link it, then your assigned jobs will show here.", "jobs"
    mine = MaintenanceRequest.query.filter_by(assigned_staff_id=staff.id)
    open_jobs = mine.filter(MaintenanceRequest.status.in_(["Pending", "In Progress"])).order_by(
        MaintenanceRequest.created_at.asc()).all()

    def job_line(r):
        prop = db.session.get(Property, r.property_id) if r.property_id else None
        tenant = db.session.get(User, r.tenant_id) if r.tenant_id else None
        where = " · ".join(x for x in [prop.name if prop else None,
                                        f"Unit {r.unit_number}" if r.unit_number else r.location,
                                        tenant.name if tenant else None] if x)
        return f"• #{r.id} {r.title} — {r.status}" + (f" ({where})" if where else "")

    # Typed status update instead of a form: "done 12", "start job 12", "job 12 in progress"
    m = re.search(r"\b(done|complete|completed|resolved|finish|finished|start|started|begin|in progress|working on|reopen|open)\b[^0-9]{0,20}#?(\d+)", q) or \
        re.search(r"#?(\d+)\b[^a-z]{0,10}\b(done|complete|completed|resolved|finish|finished|in progress|reopen)\b", q)
    if m:
        if m.lastindex == 2 and m.group(1).isdigit():
            rid, verb = int(m.group(1)), m.group(2)
        else:
            verb, rid = m.group(1), int(m.group(2))
        r = mine.filter_by(id=rid).first()
        if not r:
            return f"Job #{rid} isn't assigned to you, so I can't change it. Type 'my jobs' to see yours.", "job_update"
        status = ("Resolved" if verb in ("done", "complete", "completed", "resolved", "finish", "finished")
                  else "Pending" if verb in ("reopen", "open") else "In Progress")
        r.status = status
        notify_id = r.tenant_id or r.reporter_id
        if notify_id:
            from datetime import datetime
            db.session.add(Notification(user_id=notify_id, title="Maintenance update", type="maintenance",
                                        is_read=False, body=f"Your request '{r.title}' is now {status.lower()}.",
                                        created_at=datetime.utcnow()))
        db.session.commit()
        return f"Done — job #{r.id} '{r.title}' is now {status}.", "job_update"

    if any(w in q for w in ("unassigned", "available", "any other", "open jobs in")):
        # Only counts in own org; details stay with management until assigned.
        org_id = staff.org_id or user.org_id
        count = MaintenanceRequest.query.filter(
            MaintenanceRequest.org_id == org_id,
            MaintenanceRequest.assigned_staff_id.is_(None),
            MaintenanceRequest.status.in_(["Pending", "In Progress"])).count() if org_id else 0
        return (f"There {'is' if count == 1 else 'are'} {count} unassigned open "
                f"request{'s' if count != 1 else ''} in your organization. Management assigns them; "
                f"you have {len(open_jobs)} assigned to you."), "jobs"

    if any(w in q for w in ("done", "completed", "finished", "history")):
        done = mine.filter_by(status="Resolved").order_by(MaintenanceRequest.created_at.desc()).limit(15).all()
        if not done:
            return "No completed jobs on your record yet.", "jobs"
        return "Your completed jobs:\n" + "\n".join(job_line(r) for r in done), "jobs"

    if not open_jobs:
        return "You have no open jobs assigned. ✓ Type 'unassigned' to check if work is waiting.", "jobs"
    return (f"You have {len(open_jobs)} open job{'s' if len(open_jobs) != 1 else ''} assigned:\n"
            + "\n".join(job_line(r) for r in open_jobs[:25])
            + "\nType 'start 12' or 'done 12' (job number) to update one — no form needed."), "jobs"


def _maybe_rephrase(answer):
    """Optional LLM phrasing; deterministic answer is the fallback and the facts."""
    if os.environ.get("ESTATECORE_ASSISTANT_LLM") != "1":
        return answer, False
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        return answer, False
    try:
        import json
        import urllib.request
        body = json.dumps({
            "model": os.environ.get("ESTATECORE_ASSISTANT_MODEL", "gpt-4o-mini"),
            "messages": [
                {"role": "system", "content": "Rephrase this property-management answer warmly and "
                 "briefly. Do not add, remove, or change any name, number, date, or fact."},
                {"role": "user", "content": answer}],
            "temperature": 0,
        }).encode()
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions", data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            text = json.loads(resp.read())["choices"][0]["message"]["content"].strip()
        return (text or answer), bool(text)
    except Exception:
        return answer, False


SUGGESTIONS = {
    "platform_admin": ["How many clients do I have?", "Who paid this month?",
                       "Who didn't pay?", "Who is overdue?", "Open maintenance"],
    "super_admin": ["Who paid this month?", "Who didn't pay?", "Who is overdue?",
                    "Open maintenance", "How many tenants?"],
    "property_manager": ["Who paid this month?", "Who didn't pay?", "Who is overdue?",
                         "Open maintenance"],
    "property_admin": ["Who paid this month?", "Who didn't pay?", "Who is overdue?",
                       "Open maintenance"],
    "tenant": ["When is my rent due?", "What do I owe?", "My maintenance status",
               "When does my lease end?"],
    "maintenance": ["My open jobs", "Unassigned jobs", "My completed jobs"],
}


@assistant_bp.route("/assistant/suggestions", methods=["GET"])
@jwt_required()
def suggestions():
    user = get_current_user()
    return jsonify({"role": user.role,
                    "suggestions": SUGGESTIONS.get(user.role, SUGGESTIONS["tenant"])})


@assistant_bp.route("/assistant/ask", methods=["POST"])
@jwt_required()
def ask():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    question = str(data.get("question") or "").strip()
    if not question:
        return jsonify({"error": "Ask a question first."}), 400
    if len(question) > 500:
        return jsonify({"error": "Question is too long."}), 400
    q = question.lower()
    today = date.today()
    if user.role in ADMIN_ROLES:
        answer, intent = _admin_answer(user, q, today)
    elif user.role == "tenant":
        answer, intent = _tenant_answer(user, q, today)
    elif user.role == "maintenance":
        answer, intent = _maintenance_answer(user, q, today)
    else:
        return jsonify({"error": "The assistant isn't available for this login."}), 403
    answer, llm = _maybe_rephrase(answer)
    return jsonify({"answer": answer, "intent": intent, "role": user.role,
                    "source": "database", "llm_phrasing": llm,
                    "suggestions": SUGGESTIONS.get(user.role, [])})
