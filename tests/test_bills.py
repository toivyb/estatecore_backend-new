"""Building bills: e-mailed or uploaded bills are read, checked, flagged when unusual and reminded about."""
import io
from datetime import date, timedelta
from email.message import EmailMessage

import pytest

from tests.test_bill_reader import CONED, WATER, _pdf_bytes


@pytest.fixture(autouse=True)
def _uploads(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_FOLDER", str(tmp_path / "up"))


_PDFS = {}


def _upload(client, headers, text=CONED, pid=None, name="bill.pdf"):
    # the PDF writer stamps the creation time, so the same text is not always the same bytes: keep one copy per text
    data = {"file": (io.BytesIO(_PDFS.setdefault(text, _pdf_bytes(text))), name)}
    if pid:
        data["property_id"] = str(pid)
    return client.post("/bills/upload", data=data, headers=headers, content_type="multipart/form-data")


def test_upload_reads_the_bill_and_waits_for_a_check(client, auth, world):
    r = _upload(client, auth.adminA)
    assert r.status_code == 201, r.get_data(as_text=True)
    b = r.get_json()
    assert b["status"] == "review" and b["vendor"] == "Con Edison" and b["amount"] == 398.21
    assert b["due_date"] == "2026-12-23" and b["property_id"] == world["A"]["prop"]   # only building of the client
    assert b["file_url"] and "/uploads/bills/" in b["file_url"]
    # the same file again is recognised, not added twice
    again = _upload(client, auth.adminA)
    assert again.status_code == 200 and again.get_json()["duplicate"] and again.get_json()["id"] == b["id"]
    # the other client never sees it
    assert client.get(f"/bills/{b['id']}", headers=auth.adminB).status_code == 404
    assert client.get("/bills", headers=auth.adminB).get_json()["bills"] == []
    # tenants have no access
    assert client.get("/bills", headers=auth.tenantA).status_code == 403


def test_confirm_needs_the_essentials_then_mark_paid(client, auth, world):
    b = _upload(client, auth.adminA, text="Some vendor\nhello").get_json()
    assert b["amount"] is None
    r = client.patch(f"/bills/{b['id']}", json={"confirm": True}, headers=auth.adminA)
    assert r.status_code == 400 and "amount" in r.get_json()["error"]
    # another client's building can't be chosen
    r = client.patch(f"/bills/{b['id']}", json={"property_id": world["B"]["prop"]}, headers=auth.adminA)
    assert r.status_code == 404
    r = client.patch(f"/bills/{b['id']}", json={"confirm": True, "amount": "1,250.50", "due_date": "2027-01-15",
                                                "property_id": world["A"]["prop"], "vendor": "City Water", "category": "water"},
                     headers=auth.adminA)
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["status"] == "unpaid" and r.get_json()["amount"] == 1250.50
    assert client.post(f"/bills/{b['id']}/paid", json={"method": "bitcoin"}, headers=auth.adminA).status_code == 400
    r = client.post(f"/bills/{b['id']}/paid", json={"method": "check", "note": "#1042"}, headers=auth.adminA)
    assert r.get_json()["status"] == "paid" and r.get_json()["paid_method"] == "check"
    assert client.delete(f"/bills/{b['id']}", headers=auth.adminA).status_code == 409   # paid bills stay
    s = client.get("/bills", headers=auth.adminA).get_json()["summary"]
    assert s["paid_this_month"] == 1250.50 and s["unpaid"] == 0


def _confirmed(app, world, amount, when, usage=None, account="ACC-0001", status="paid"):
    from extensions import db
    from models import BuildingBill
    b = BuildingBill(org_id=world["A"]["org"], property_id=world["A"]["prop"], status=status, vendor="Con Edison",
                     category="electric", account_number=account, amount=amount, due_date=when + timedelta(days=20),
                     period_end=when, usage=usage, usage_unit="kWh" if usage else None)
    db.session.add(b)
    db.session.commit()
    return b


def test_spike_alert_with_usage_explanation(app, client, auth, world):
    from extensions import db
    from models import Notification, User
    base = date(2026, 6, 1)
    for i, amt in enumerate((200.0, 210.0, 190.0)):
        _confirmed(app, world, amt, base + timedelta(days=30 * i), usage=1000)
    new = _confirmed(app, world, 400.0, base + timedelta(days=90), usage=2100, status="review")
    r = client.patch(f"/bills/{new.id}", json={"confirm": True}, headers=auth.adminA)
    out = r.get_json()
    assert out["alert_level"] == "spike"
    assert "100% above" in out["alert"] and "Usage is up" in out["alert"]
    admin = db.session.get(User, world["A"]["admin"])
    assert Notification.query.filter_by(user_id=admin.id).filter(Notification.title.like("Unusual bill%")).count() == 1


def test_winter_bill_in_line_with_last_winter_is_only_noted(app, client, auth, world):
    _confirmed(app, world, 600.0, date(2026, 1, 31))              # last January
    for i, amt in enumerate((180.0, 200.0, 190.0)):
        _confirmed(app, world, amt, date(2026, 9, 30) + timedelta(days=30 * i))
    new = _confirmed(app, world, 620.0, date(2027, 1, 31), status="review")
    out = client.patch(f"/bills/{new.id}", json={"confirm": True}, headers=auth.adminA).get_json()
    assert out["alert_level"] == "seasonal" and "same time last year" in out["alert"]


def test_normal_bill_has_no_alert(app, client, auth, world):
    for i, amt in enumerate((200.0, 210.0, 190.0)):
        _confirmed(app, world, amt, date(2026, 6, 1) + timedelta(days=30 * i))
    new = _confirmed(app, world, 230.0, date(2026, 9, 1), status="review")
    out = client.patch(f"/bills/{new.id}", json={"confirm": True}, headers=auth.adminA).get_json()
    assert out["alert_level"] is None


def test_reminders_go_once_per_stage(app, world):
    from bills import send_reminders
    from models import Notification
    today = date(2026, 12, 13)
    soon = _confirmed(app, world, 120.0, today, status="unpaid")
    soon.due_date = today + timedelta(days=3)
    late = _confirmed(app, world, 80.0, today, account="X2", status="unpaid")
    late.due_date = today - timedelta(days=1)
    from extensions import db
    db.session.commit()
    assert send_reminders(today) >= 1
    n = Notification.query.filter_by(user_id=world["A"]["admin"]).filter(Notification.type == "bill").all()
    assert any("overdue" in x.title for x in n)
    assert send_reminders(today) == 0                       # nothing new: no repeat
    assert Notification.query.filter_by(user_id=world["B"]["admin"], type="bill").count() == 0


def _email(to, attach=None, body="See attached", sender="billing@coned.com", subject="Your bill"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, to, subject
    m["Message-ID"] = f"<{abs(hash((to, subject, body)))}@test>"
    m.set_content(body)
    if attach:
        m.add_attachment(attach, maintype="application", subtype="pdf", filename="bill.pdf")
    return m.as_bytes()


def test_email_to_a_building_address_is_filed_there(app, client, auth, world, monkeypatch):
    import bills
    from extensions import db
    from models import BuildingBill, Property
    monkeypatch.setenv("BILLS_ADDRESS", "bills@example.com")
    addrs = client.get("/bills/addresses", headers=auth.ownerA).get_json()
    bA = next(b for b in addrs["buildings"] if b["property_id"] == world["A"]["prop"])
    assert bA["address"].startswith("bills+b") and bA["address"].endswith("@example.com")
    assert addrs["clients"] and addrs["clients"][0]["address"].startswith("bills+c")
    # a second building in client A, so the address (not "only building") decides
    p2 = Property(name="Second", org_id=world["A"]["org"])
    db.session.add(p2); db.session.commit()
    n, why = bills.handle_message(_email(bA["address"], _pdf_bytes(CONED)))
    assert n == 1 and why is None
    bill = BuildingBill.query.one()
    assert bill.property_id == world["A"]["prop"] and bill.source == "email" and bill.amount == 398.21
    # the same e-mail read twice is ignored
    assert bills.handle_message(_email(bA["address"], _pdf_bytes(CONED)))[1] == "already added"
    # unknown address: nothing is filed
    assert bills.handle_message(_email("bills+b0000000000@example.com", _pdf_bytes(WATER), subject="x"))[0] == 0
    # an e-mail bill with no attachment is read from its text
    n, _ = bills.handle_message(_email(addrs["clients"][0]["address"], None, body="Amount due: $189.98\nDue date: 1/12/27",
                                       sender="Spectrum <billing@spectrum.com>", subject="Spectrum bill"))
    assert n == 1
    assert BuildingBill.query.filter_by(vendor="Spectrum").one().amount == 189.98


def _email_auth(to, attach, sender, results, mid):
    m = EmailMessage()
    for r in results:
        m["Authentication-Results"] = r
    m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, to, "fwd", mid
    m.set_content("fwd")
    m.add_attachment(attach, maintype="application", subtype="pdf", filename="bill.pdf")
    return m.as_bytes()


def test_forward_to_plain_address_needs_a_proven_staff_sender(app, world):
    import bills
    from models import BuildingBill
    # just a From header: anyone could write that, so it's ignored
    n, why = bills.handle_message(_email("bills@example.com", _pdf_bytes(WATER), sender="adminB@test.com", subject="fwd"))
    assert n == 0 and BuildingBill.query.count() == 0
    # a fake "pass" lower down doesn't count: only the mailbox provider's own (topmost) result does
    fake = _email_auth("bills@example.com", _pdf_bytes(WATER), "adminB@test.com",
                       ["mx.google.com; dmarc=fail (p=NONE) header.from=test.com", "evil; dmarc=pass header.from=test.com"], "<a1@x>")
    assert bills.handle_message(fake)[0] == 0
    ok = _email_auth("bills@example.com", _pdf_bytes(WATER), "adminB@test.com",
                     ["mx.google.com; spf=pass smtp.mailfrom=test.com; dmarc=pass (p=REJECT) header.from=test.com"], "<a2@x>")
    assert bills.handle_message(ok)[0] == 1 and BuildingBill.query.one().org_id == world["B"]["org"]
    # a proven sender who isn't anyone's staff is ignored
    other = _email_auth("bills@example.com", _pdf_bytes(CONED), "x@evil.com",
                        ["mx.google.com; dmarc=pass header.from=evil.com"], "<a3@x>")
    assert bills.handle_message(other)[0] == 0


def test_message_id_dedupe_is_per_client_and_senders_are_limited(app, world, monkeypatch):
    import bills
    from extensions import db
    from models import BuildingBill, Property
    pa, pb = db.session.get(Property, world["A"]["prop"]), db.session.get(Property, world["B"]["prop"])
    bills.ensure_token(pa); bills.ensure_token(pb); db.session.commit()
    a = _email(f"bills+{pa.bills_token}@example.com", _pdf_bytes(CONED), subject="same")
    b = a.replace(pa.bills_token.encode(), pb.bills_token.encode())          # same Message-ID, other client
    assert bills.handle_message(a)[0] == 1
    assert bills.handle_message(b)[0] == 1                                   # not blocked by the other client's e-mail
    monkeypatch.setattr(bills, "SENDER_PER_HOUR", 1)
    c = _email(f"bills+{pa.bills_token}@example.com", _pdf_bytes(WATER), subject="another")
    assert bills.handle_message(c) == (0, "too many from one sender")
    monkeypatch.setattr(bills, "ORG_STORAGE_BYTES", 10)
    monkeypatch.setattr(bills, "SENDER_PER_HOUR", 99)
    d = _email(f"bills+{pa.bills_token}@example.com", _pdf_bytes(WATER), subject="third")
    assert bills.handle_message(d) == (0, "the client's bill storage is full")
    assert BuildingBill.query.count() == 2


def test_huge_pictures_and_pages_are_not_decoded():
    from io import BytesIO
    from PIL import Image
    from bill_reader import extract_text
    buf = BytesIO()
    Image.new("1", (8000, 8000)).save(buf, "PNG")                           # 64 MP, tiny file
    text, note = extract_text(buf.getvalue(), ".png")
    assert text == "" and "too large" in note


def test_poll_inbox_reads_unseen_and_marks_them_read(app, world, monkeypatch):
    import bills
    from models import BuildingBill, JobStatus, Property
    from extensions import db
    p = db.session.get(Property, world["A"]["prop"])
    bills.ensure_token(p); db.session.commit()
    msg = _email(f"bills+{p.bills_token}@example.com", _pdf_bytes(CONED))

    class FakeIMAP:
        stored = []
        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [b"7"]
            if cmd == "fetch" and "SIZE" in args[1]:
                return "OK", [b"7 (UID 7 RFC822.SIZE %d)" % len(msg)]
            if cmd == "fetch":
                return "OK", [(b"7 (UID 7 BODY[] {%d}" % len(msg), msg), b")"]
            if cmd == "store":
                FakeIMAP.stored.append(args)
                return "OK", []
        def logout(self):
            pass
    monkeypatch.setattr(bills, "inbox_ready", lambda: True)
    monkeypatch.setattr(bills, "_connect", lambda: FakeIMAP())
    out = bills.poll_inbox()
    assert out["bills"] == 1 and FakeIMAP.stored and BuildingBill.query.count() == 1
    st = db.session.get(JobStatus, "bills_inbox")
    assert st.ok and "1 bill added" in st.detail


def test_export_csv_is_scoped_and_safe(app, client, auth, world):
    from extensions import db
    b = _confirmed(app, world, 99.5, date(2026, 11, 30), status="unpaid")
    b.vendor = "=HYPERLINK(\"x\")"
    db.session.commit()
    link = client.post("/reports/link", json={"type": "bills"}, headers=auth.adminA).get_json()["url"]
    r = client.get(link)
    assert r.status_code == 200 and r.mimetype == "text/csv"
    text = r.get_data(as_text=True)
    assert "'=HYPERLINK" in text and "99.50" in text
    assert "99.50" not in client.get(client.post("/reports/link", json={"type": "bills"}, headers=auth.adminB).get_json()["url"]).get_data(as_text=True)


def test_settings_include_bills_inbox(client, auth):
    r = client.get("/platform/settings", headers=auth.root)
    keys = [f["key"] for s in r.get_json()["sections"] for f in s["fields"]]
    assert "BILLS_IMAP_PASSWORD" in keys and "BILLS_SPIKE_PERCENT" in keys
    r = client.post("/platform/settings/test-bills-inbox", headers=auth.root)
    assert r.status_code == 422 and "Fill in" in r.get_json()["message"]
    assert client.post("/bills/check-inbox", headers=auth.adminA).status_code == 403


def test_usage_spike_with_flat_dollars_is_flagged(app, client, auth, world):
    base = date(2026, 6, 1)
    for i in range(3):
        _confirmed(app, world, 200.0, base + timedelta(days=30 * i), usage=1000)
    new = _confirmed(app, world, 205.0, base + timedelta(days=90), usage=1900, status="review")    # estimated bill: same $
    out = client.patch(f"/bills/{new.id}", json={"confirm": True}, headers=auth.adminA).get_json()
    assert out["alert_level"] == "spike" and "Usage is up 90%" in out["alert"] and "estimated" in out["alert"]


def test_a_longer_bill_is_compared_per_day(app, client, auth, world):
    from extensions import db
    base = date(2026, 6, 1)
    for i in range(3):
        b = _confirmed(app, world, 280.0, base + timedelta(days=28 * (i + 1)), usage=None)
        b.period_start = b.period_end - timedelta(days=28)
    db.session.commit()
    new = _confirmed(app, world, 420.0, base + timedelta(days=28 * 4 + 14), status="review")     # 42 days: $10/day as before
    new.period_start = new.period_end - timedelta(days=42)
    db.session.commit()
    out = client.patch(f"/bills/{new.id}", json={"confirm": True}, headers=auth.adminA).get_json()
    assert out["alert_level"] is None


def _fake_mailbox(monkeypatch, msg):
    import bills

    class FakeIMAP:
        stored = []
        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [b"7"]
            if cmd == "fetch" and "SIZE" in args[1]:
                return "OK", [b"7 (UID 7 RFC822.SIZE %d)" % len(msg)]
            if cmd == "fetch":
                return "OK", [(b"7 (UID 7 BODY[] {%d}" % len(msg), msg), b")"]
            if cmd == "store":
                FakeIMAP.stored.append(args)
                return "OK", []
        def logout(self):
            pass
    monkeypatch.setattr(bills, "inbox_ready", lambda: True)
    monkeypatch.setattr(bills, "_connect", lambda: FakeIMAP())
    bills._FAILED_TRIES.clear()
    return FakeIMAP


def test_an_email_that_fails_stays_unread_and_is_tried_again(app, world, monkeypatch):
    import bills
    fake = _fake_mailbox(monkeypatch, b"Subject: x\r\n\r\nbody")
    calls = []

    def boom(raw):
        calls.append(1)
        raise RuntimeError("database hiccup")
    monkeypatch.setattr(bills, "handle_message", boom)
    out = bills.poll_inbox()
    assert out["errors"] == 1 and fake.stored == []                  # not marked read: the next check tries it again
    bills.poll_inbox()
    assert fake.stored == []
    out = bills.poll_inbox()                                         # third failure: given up on, so it can't block the mailbox
    assert len(calls) == 3 and out["gave_up"] == 1 and len(fake.stored) == 1


def test_an_email_that_works_after_a_failure_is_marked_read(app, world, monkeypatch):
    import bills
    fake = _fake_mailbox(monkeypatch, b"Subject: x\r\n\r\nbody")
    results = iter([RuntimeError("once"), (0, "not a bill")])

    def flaky(raw):
        r = next(results)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(bills, "handle_message", flaky)
    bills.poll_inbox()
    assert fake.stored == []
    bills.poll_inbox()
    assert len(fake.stored) == 1 and not bills._FAILED_TRIES


def test_export_link_works_once(app, client, auth, world):
    url = client.post("/reports/link", json={"type": "bills"}, headers=auth.adminA).get_json()["url"]
    assert client.get(url).status_code == 200
    assert client.get(url).status_code == 401
