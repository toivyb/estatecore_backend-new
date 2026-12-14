"""Building bills: bring bills in (bills mailbox or upload), read them, flag unusual ones, remind before they're due.

How a bill arrives
  * E-mail: every building has its own address, <mailbox>+<code>@<domain>, and every client one for all its
    buildings. The server checks the bills mailbox (Server settings → Building bills inbox) every few minutes,
    takes the PDF or photo attached (or the e-mail text when the bill is in the message itself) and files it
    under that building or client. A bill forwarded to the plain mailbox address by one of the client's own
    staff logins is filed under that client.
  * Upload: a photo or PDF from the Bills screen.

Every new bill is "to check": text recognition fills in what it could find and a person confirms it. Once
confirmed it counts as unpaid until marked paid. The building is guessed from earlier bills on the same
account, so after the first bill of an account most bills only need a glance.
"""
import email
import email.policy
import hashlib
import html
import imaplib
import json
import re
import secrets
from datetime import date, datetime, timedelta

from flask import current_app

from extensions import db
from models import BuildingBill, JobStatus, Organization, Property, User
from money import money_round

STAFF_ROLES = ("super_admin", "property_admin", "property_manager")
MAX_EMAIL_BYTES = 30 * 1024 * 1024
MIN_IMAGE_BYTES = 40_000          # smaller pictures in an e-mail are logos and signatures, not bills
SENDER_PER_HOUR = 30              # bills from one sending address in an hour, per client
ORG_EMAIL_PER_DAY = 300           # e-mailed bills per client per day
ORG_STORAGE_BYTES = int(__import__("os").environ.get("BILLS_STORAGE_MB", "2048")) * 1024 * 1024


# ── addresses ────────────────────────────────────────────────────────────────

def _new_token(prefix):
    return prefix + secrets.token_hex(5)


def ensure_token(obj):
    if not obj.bills_token:
        obj.bills_token = _new_token("b" if isinstance(obj, Property) else "c")
    return obj.bills_token


def mailbox_base():
    import platform_config as pc
    base = (pc.get("BILLS_ADDRESS") or pc.get("BILLS_IMAP_USER") or "").strip()
    return base if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", base) else None


def address_for(token):
    base = mailbox_base()
    if not base or not token:
        return None
    local, dom = base.split("@", 1)
    return f"{local.split('+')[0]}+{token}@{dom}"


def inbox_ready():
    import platform_config as pc
    return bool(pc.get("BILLS_IMAP_HOST") and pc.get("BILLS_IMAP_USER") and pc.get("BILLS_IMAP_PASSWORD"))


# ── creating a bill ───────────────────────────────────────────────────────────

class QuotaFull(Exception):
    pass


def _guess_property(org_id, account_number):
    if account_number:
        prev = (BuildingBill.query.filter(BuildingBill.org_id == org_id, BuildingBill.account_number == account_number,
                                          BuildingBill.property_id.isnot(None), BuildingBill.status != "void")
                .order_by(BuildingBill.id.desc()).first())
        if prev:
            return prev.property_id
    props = Property.query.filter_by(org_id=org_id).limit(2).all()
    return props[0].id if len(props) == 1 else None


def create_bill(org_id, *, data=None, ext=None, file_name=None, body_text=None, property_id=None, source="upload",
                user_id=None, email_from=None, email_subject=None, message_key=None, notify=True):
    """Store, read and file one bill. Returns (bill, duplicate_of or None). Commits."""
    from bill_reader import extract_text, jsonable, parse_bill
    sha = hashlib.sha256(data).hexdigest() if data else None
    if sha:
        same = BuildingBill.query.filter(BuildingBill.org_id == org_id, BuildingBill.file_sha256 == sha,
                                         BuildingBill.status != "void").first()
        if same:
            return same, same
    bill = BuildingBill(org_id=org_id, status="review", source=source, created_by=user_id, email_from=(email_from or "")[:255] or None,
                        email_subject=(email_subject or "")[:255] or None, message_key=(message_key or "")[:300] or None,
                        file_sha256=sha, created_at=datetime.utcnow())
    note = None
    if data:
        used = db.session.query(db.func.coalesce(db.func.sum(BuildingBill.file_bytes), 0)).filter(BuildingBill.org_id == org_id).scalar()
        if (used or 0) + len(data) > ORG_STORAGE_BYTES:
            raise QuotaFull("This client's space for bill files is full. Remove old bills or ask us for more space.")
        bill.file_bytes = len(data)
        from uploads import save_bytes, stored_path
        name = f"{org_id}/{secrets.token_hex(8)}{ext}"
        save_bytes(f"bills/{name}", data)
        bill.file_path = stored_path("bills", name)
        bill.file_name = (file_name or f"bill{ext}")[:255]
        text, note = extract_text(data, ext)
    else:
        text = body_text or ""
    g = parse_bill(text, sender=email_from, subject=email_subject)
    bill.raw_text = (text or "")[:20000]
    bill.guesses = json.dumps(jsonable(g))
    for k in ("vendor", "category", "account_number", "amount", "due_date", "bill_date", "period_start", "period_end",
              "usage", "usage_unit"):
        setattr(bill, k, g.get(k))
    bill.property_id = property_id or _guess_property(org_id, bill.account_number)
    if not note and len(g["found"]) < 3:
        note = "Only part of this bill could be read, so please fill in what's missing."
    dup = None
    if bill.account_number and bill.amount is not None and bill.due_date:
        dup = BuildingBill.query.filter(BuildingBill.org_id == org_id, BuildingBill.account_number == bill.account_number,
                                        BuildingBill.amount == bill.amount, BuildingBill.due_date == bill.due_date,
                                        BuildingBill.status != "void").first()
        if dup:
            note = f"This looks like a copy of bill #{dup.id} (same account, amount and due date)."
    bill.read_note = note
    db.session.add(bill)
    db.session.flush()
    if notify:
        what = " · ".join(x for x in (bill.vendor, f"${bill.amount:,.2f}" if bill.amount is not None else None) if x)
        _notify_staff(org_id, bill.property_id, "New bill to check", f"{what or 'A bill'} arrived{_where(bill)}. Check the details and confirm it.",
                      email=False)
    db.session.commit()
    return bill, dup


def _where(bill):
    p = db.session.get(Property, bill.property_id) if bill.property_id else None
    return f" for {p.name}" if p else ""


def _staff(org_id, property_id=None):
    from decorators import allowed_property_ids
    out = []
    for u in User.query.filter(User.org_id == org_id, User.role.in_(STAFF_ROLES)).all():
        if u.is_active is False:
            continue
        allowed = allowed_property_ids(u)
        if allowed is None or (property_id is not None and property_id in allowed):
            out.append(u)
    return out


def _notify_staff(org_id, property_id, title, body, email=True):
    people = _staff(org_id, property_id)
    if not people:
        return None
    if email:
        from messaging import deliver
        return deliver(people, title, body, kind="bill", whatsapp=False)
    from models import Notification
    for u in people:
        db.session.add(Notification(user_id=u.id, title=title, body=body, type="bill", is_read=False, created_at=datetime.utcnow()))
    return None


# ── is this bill unusual? ─────────────────────────────────────────────────────

def _when(b):
    return b.period_end or b.bill_date or b.due_date


def _days(b):
    if b.period_start and b.period_end and (b.period_end - b.period_start).days > 0:
        return (b.period_end - b.period_start).days
    return None


def spike_check(bill):
    """Compare a confirmed bill with the same account's earlier bills. Sets alert/alert_level; returns the level.

    Flags a bill when the money OR the usage is well above the last 3 bills (usage alone catches a leak hidden by
    estimated billing, where the dollars stay flat). When every bill compared has its service dates, amounts are
    compared per day, so a 35-day bill isn't 'higher' than a 28-day one just for being longer. A bill in line with
    the same time last year is only noted (heating/cooling seasons), not flagged."""
    import platform_config as pc
    bill.alert_level, bill.alert = None, None
    when = _when(bill)
    if bill.amount is None or not when:
        return None
    q = BuildingBill.query.filter(BuildingBill.org_id == bill.org_id, BuildingBill.id != bill.id,
                                  BuildingBill.status.in_(("unpaid", "paid")), BuildingBill.amount.isnot(None))
    if bill.account_number:
        q = q.filter(BuildingBill.account_number == bill.account_number)
    else:
        q = q.filter(BuildingBill.property_id == bill.property_id, BuildingBill.vendor == bill.vendor,
                     BuildingBill.category == bill.category)
    earlier = sorted((b for b in q.all() if _when(b) and _when(b) < when), key=_when, reverse=True)
    recent = earlier[:3]
    if len(recent) < 2:
        return None
    limit = pc.get_float("BILLS_SPIKE_PERCENT") / 100.0
    per_day = _days(bill) is not None and all(_days(b) for b in recent)
    norm = (lambda b, v: v / _days(b)) if per_day else (lambda b, v: v)
    unit_word = " a day" if per_day else ""

    avg = sum(norm(b, b.amount) for b in recent) / len(recent)
    cur = norm(bill, bill.amount)
    money_up = (cur / avg - 1) if avg > 0 else 0.0

    with_usage = [b for b in recent if b.usage and b.usage_unit == bill.usage_unit]
    u_avg = sum(norm(b, b.usage) for b in with_usage) / len(with_usage) if bill.usage and with_usage else 0.0
    u_cur = norm(bill, bill.usage) if bill.usage else 0.0
    usage_up = (u_cur / u_avg - 1) if u_avg > 0 else 0.0
    unit = bill.usage_unit or ""

    if money_up <= limit and usage_up < limit:
        return None
    parts = []
    if money_up > limit:
        parts.append(f"${cur:,.2f}{unit_word} is {money_up * 100:.0f}% above the last {len(recent)} bills "
                     f"(average ${money_round(avg):,.2f}{unit_word}).")
    if usage_up >= limit:
        parts.append(f"Usage is up {usage_up * 100:.0f}% ({u_avg:,.0f} → {u_cur:,.0f} {unit}{unit_word}): check for a leak, "
                     "a stuck meter or a wrong reading.")
        if money_up <= limit:
            parts.append("The bill itself looks normal, which can happen with estimated readings: the higher usage may "
                         "show up on a later bill.")
    elif money_up > limit and with_usage:
        parts.append(f"Usage is about normal ({u_cur:,.0f} {unit}{unit_word}), so the price went up.")
    # the same time last year: heating and cooling bills rise every winter/summer
    year_ago = when - timedelta(days=365)
    last_year = [b for b in earlier if abs((_when(b) - year_ago).days) <= 20]
    if last_year:
        ly = min(last_year, key=lambda b: abs((_when(b) - year_ago).days))
        ly_ok_money = money_up <= limit or (cur <= norm(ly, ly.amount) * (1 + limit) if (not per_day or _days(ly)) else False)
        ly_ok_usage = usage_up < limit or (bool(ly.usage) and ly.usage_unit == bill.usage_unit and
                                           (not per_day or _days(ly)) and u_cur <= norm(ly, ly.usage) * (1 + limit))
        if ly_ok_money and ly_ok_usage:
            bill.alert_level = "seasonal"
            bill.alert = (f"Higher than recent months but in line with the same time last year (${ly.amount:,.2f}"
                          f"{f', {ly.usage:,.0f} {unit}' if ly.usage else ''}).")[:500]
            return "seasonal"
        parts.append(f"Last year at this time it was ${ly.amount:,.2f}.")
    bill.alert_level, bill.alert = "spike", " ".join(parts)[:500]
    return "spike"


def confirm(bill, user):
    bill.status = "unpaid" if bill.status == "review" else bill.status
    bill.confirmed_by, bill.confirmed_at = user.id if user else None, datetime.utcnow()
    level = spike_check(bill)
    if level == "spike":
        db.session.commit()
        p = db.session.get(Property, bill.property_id) if bill.property_id else None
        _notify_staff(bill.org_id, bill.property_id, f"Unusual bill: {bill.vendor or 'a bill'}{' at ' + p.name if p else ''}", bill.alert)
    return level


# ── reminders (daily) ─────────────────────────────────────────────────────────

def send_reminders(today=None):
    """One message per person: bills newly due soon or overdue, plus how many are waiting to be checked."""
    import platform_config as pc
    today = today or date.today()
    soon_until = today + timedelta(days=pc.get_int("BILLS_REMIND_DAYS"))
    open_bills = BuildingBill.query.filter(BuildingBill.status == "unpaid", BuildingBill.due_date.isnot(None)).all()
    by_org = {}
    for b in open_bills:
        if b.due_date < today and b.reminded != "overdue":
            by_org.setdefault(b.org_id, []).append(("overdue", b))
        elif today <= b.due_date <= soon_until and b.reminded not in ("soon", "overdue"):
            by_org.setdefault(b.org_id, []).append(("soon", b))
    sent = 0
    for org_id, items in by_org.items():
        per_person = {}
        for stage, b in items:
            for u in _staff(org_id, b.property_id):
                per_person.setdefault(u.id, (u, []))[1].append((stage, b))
        waiting = BuildingBill.query.filter_by(org_id=org_id, status="review").count()
        for u, rows in per_person.values():
            lines = []
            for stage, b in sorted(rows, key=lambda r: r[1].due_date):
                lab = "OVERDUE" if stage == "overdue" else "due"
                lines.append(f"• {b.vendor or 'Bill'}{_where(b)}: ${b.amount or 0:,.2f} {lab} {b.due_date:%b %d}")
            if waiting:
                lines.append(f"\n{waiting} new bill{'s' if waiting != 1 else ''} still to check.")
            over = sum(1 for s, _ in rows if s == "overdue")
            title = f"{over} bill{'s' if over != 1 else ''} overdue" if over else f"{len(rows)} bill{'s' if len(rows) != 1 else ''} due soon"
            from messaging import deliver
            deliver([u], title, "\n".join(lines), kind="bill", whatsapp=False)
            sent += 1
        for stage, b in items:
            b.reminded = stage
    db.session.commit()
    return sent


# ── the bills mailbox ─────────────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"\+([bc][0-9a-f]{10})@", re.I)
_ROUTE_HEADERS = ("Delivered-To", "X-Original-To", "Envelope-To", "X-Envelope-To", "X-Forwarded-To", "Resent-To", "To", "Cc")


def _authenticated_sender(msg):
    """The From address, only if the receiving mail server says the message passed DMARC for that domain.
    Only the topmost Authentication-Results header counts: that one is added by our own mailbox provider
    (anything lower down could have been written by the sender)."""
    sender = email.utils.parseaddr(str(msg.get("From") or ""))[1].strip().lower()
    results = msg.get_all("Authentication-Results") or []
    if not sender or "@" not in sender or not results:
        return None
    top = str(results[0]).lower()
    domain = sender.split("@", 1)[1]
    m = re.search(r"dmarc=(\w+)[^;]*?header\.from=([^\s;]+)", top)
    if m and m.group(1) == "pass" and m.group(2).strip().rstrip(".") == domain:
        return sender
    return None


def route(msg):
    """(org_id, property_id) this e-mail belongs to, or (None, None).
    A bill counts only when sent to a building's or client's own bills address, or forwarded to the plain
    mailbox address by one of a client's staff logins from a mail server that proves it's really them (DMARC)."""
    for h in _ROUTE_HEADERS:
        for value in msg.get_all(h) or []:
            for tok in _TOKEN_RE.findall(str(value)):
                tok = tok.lower()
                p = Property.query.filter_by(bills_token=tok).first()
                if p and p.org_id:
                    return p.org_id, p.id
                o = Organization.query.filter_by(bills_token=tok).first()
                if o:
                    return o.id, None
    sender = _authenticated_sender(msg)
    if sender:
        u = User.query.filter(db.func.lower(User.email) == sender, User.role.in_(STAFF_ROLES)).first()
        if u and u.org_id and u.is_active is not False:
            return u.org_id, None
    return None, None


def _body_text(msg):
    part = msg.get_body(preferencelist=("plain", "html"))
    if not part:
        return ""
    try:
        text = part.get_content()
    except Exception:
        return ""
    if part.get_content_subtype() == "html":
        text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
        text = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", text)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return text


def handle_message(raw):
    """File one e-mail. Returns (bills added, reason when none)."""
    from uploads import sniff_document
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    mid = str(msg.get("Message-ID") or "").strip() or ("sha:" + hashlib.sha256(raw).hexdigest())
    org_id, property_id = route(msg)
    if not org_id:
        return 0, "not sent to a building's bills address"
    if BuildingBill.query.filter(BuildingBill.org_id == org_id, BuildingBill.message_key.like(mid[:280] + "#%")).first():
        return 0, "already added"
    sender, subject = str(msg.get("From") or ""), str(msg.get("Subject") or "")
    addr = email.utils.parseaddr(sender)[1].strip().lower()[:255]
    now = datetime.utcnow()
    recent = BuildingBill.query.filter(BuildingBill.org_id == org_id, BuildingBill.source == "email",
                                       BuildingBill.created_at >= now - timedelta(days=1))
    if recent.count() >= ORG_EMAIL_PER_DAY:
        return 0, "too many e-mailed bills today"
    if addr and recent.filter(BuildingBill.created_at >= now - timedelta(hours=1),
                              db.func.lower(BuildingBill.email_from).like(f"%{addr}%")).count() >= SENDER_PER_HOUR:
        return 0, "too many from one sender"
    pdfs, pictures = [], []
    for part in msg.walk():
        if part.is_multipart() or part.get_content_maintype() not in ("application", "image"):
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:
            continue
        ext = sniff_document(data)
        if not ext:
            continue
        (pdfs if ext == ".pdf" else pictures).append((part.get_filename() or f"bill{ext}", data, ext))
    use = pdfs or [p for p in pictures if len(p[1]) >= MIN_IMAGE_BYTES]
    from uploads import max_upload_bytes
    limit = max_upload_bytes()
    added = 0
    for i, (name, data, ext) in enumerate(use[:5]):
        if len(data) > limit:
            continue
        try:
            bill, dup = create_bill(org_id, data=data, ext=ext, file_name=name, property_id=property_id, source="email",
                                    email_from=sender, email_subject=subject, message_key=f"{mid[:280]}#{i}")
        except QuotaFull:
            db.session.rollback()
            return added, "the client's bill storage is full"
        added += 0 if dup is bill else 1
    if use:
        return added, None if added else "copy of a bill already added"
    body = _body_text(msg)
    if re.search(r"\$\s?\d", body) and re.search(r"(?i)\b(due|amount|balance|pay)\b", body):
        create_bill(org_id, body_text=body[:20000], property_id=property_id, source="email", email_from=sender,
                    email_subject=subject, message_key=f"{mid[:280]}#body")
        return 1, None
    return 0, "no bill attached"


def _connect():
    import platform_config as pc
    host, port = pc.get("BILLS_IMAP_HOST"), pc.get_int("BILLS_IMAP_PORT")
    if port == 993:
        m = imaplib.IMAP4_SSL(host, port, timeout=30)
    else:
        m = imaplib.IMAP4(host, port, timeout=30)
        m.starttls()
    m.login(pc.get("BILLS_IMAP_USER"), pc.get("BILLS_IMAP_PASSWORD"))
    folder = pc.get("BILLS_IMAP_FOLDER") or "INBOX"
    typ, _ = m.select('"' + folder.replace('"', "") + '"')
    if typ != "OK":
        m.logout()
        raise RuntimeError(f"The folder '{folder}' wasn't found in the bills mailbox")
    return m


def test_inbox():
    """(ok, message) for the Server settings 'Test' button."""
    if not inbox_ready():
        return False, "Fill in the mailbox server, login and password first."
    try:
        m = _connect()
        typ, data = m.uid("search", None, "UNSEEN")
        n = len(data[0].split()) if typ == "OK" and data and data[0] else 0
        m.logout()
        return True, f"Connected. {n} unread e-mail{'s' if n != 1 else ''} waiting."
    except imaplib.IMAP4.error as e:
        return False, f"The mail server refused the login ({str(e)[:120]}). For Gmail or Microsoft 365 use an app password."
    except Exception as e:
        return False, f"Couldn't reach the mailbox ({type(e).__name__}: {str(e)[:120]})."


def _set_status(ok, detail):
    row = db.session.get(JobStatus, "bills_inbox") or JobStatus(name="bills_inbox")
    row.ran_at, row.ok, row.detail = datetime.utcnow(), ok, detail[:500]
    db.session.add(row)
    db.session.commit()


_FAILED_TRIES = {}          # mailbox uid -> how many times reading it failed (in this run of the server)
MAX_TRIES = 3


def poll_inbox(limit=40):
    """Read unread e-mails in the bills mailbox, file the bills, mark each e-mail read. Returns a summary dict."""
    if not inbox_ready():
        return {"skipped": "not set up"}
    out = {"emails": 0, "bills": 0, "skipped": 0, "errors": 0, "reasons": {}}
    try:
        m = _connect()
    except Exception as e:
        db.session.rollback()
        detail = f"Couldn't open the bills mailbox: {type(e).__name__}: {str(e)[:150]}"
        _set_status(False, detail)
        return {"error": detail}
    try:
        typ, data = m.uid("search", None, "UNSEEN")
        uids = data[0].split()[:limit] if typ == "OK" and data and data[0] else []
        for uid in uids:
            out["emails"] += 1
            handled = True
            try:
                typ, sz = m.uid("fetch", uid, "(RFC822.SIZE)")
                size = int(re.search(rb"RFC822\.SIZE (\d+)", sz[0] if isinstance(sz[0], bytes) else sz[0][0]).group(1))
                if size > MAX_EMAIL_BYTES:
                    reason = "too large"
                    n = 0
                else:
                    typ, parts = m.uid("fetch", uid, "(BODY.PEEK[])")
                    raw = next(p[1] for p in parts if isinstance(p, tuple))
                    n, reason = handle_message(raw)
                out["bills"] += n
                if not n:
                    out["skipped"] += 1
                    out["reasons"][reason] = out["reasons"].get(reason, 0) + 1
                _FAILED_TRIES.pop(uid, None)
            except Exception:
                db.session.rollback()
                current_app.logger.exception("A bills e-mail couldn't be read")
                out["errors"] += 1
                # a failed e-mail stays unread so the next check tries it again; after a few tries it is given up on
                # (and counted) so one broken message can't block the mailbox for ever
                _FAILED_TRIES[uid] = _FAILED_TRIES.get(uid, 0) + 1
                if _FAILED_TRIES[uid] < MAX_TRIES:
                    handled = False
                else:
                    _FAILED_TRIES.pop(uid, None)
                    out["gave_up"] = out.get("gave_up", 0) + 1
            if handled:
                m.uid("store", uid, "+FLAGS", "(\\Seen)")
        m.logout()
    except Exception as e:
        db.session.rollback()
        detail = f"Reading the bills mailbox stopped: {type(e).__name__}: {str(e)[:150]}"
        _set_status(False, detail)
        out["error"] = detail
        return out
    parts = [f"{out['bills']} bill{'s' if out['bills'] != 1 else ''} added from {out['emails']} e-mail{'s' if out['emails'] != 1 else ''}"]
    if out["reasons"]:
        parts.append("skipped: " + ", ".join(f"{n} {r}" for r, n in out["reasons"].items()))
    if out["errors"]:
        parts.append(f"{out['errors']} couldn't be read" + (f" ({out['gave_up']} given up on after {MAX_TRIES} tries)" if out.get("gave_up") else " (will try again)"))
    _set_status(out["errors"] == 0, "; ".join(parts))
    return out


def run_inbox_job(app):
    with app.app_context():
        try:
            poll_inbox()
        except Exception:
            db.session.rollback()
            app.logger.exception("Bills mailbox check failed")


def run_reminder_job(app):
    with app.app_context():
        try:
            send_reminders()
        except Exception:
            db.session.rollback()
            app.logger.exception("Bill reminders failed")
