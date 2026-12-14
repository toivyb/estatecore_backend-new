import io
import json
from datetime import date, timedelta

import pytest

ROLL = b"""Property,Unit,Tenant,Email,Rent,Deposit,Lease From,Lease To,Property Address
Maple Court,1A,Jane Doe,jane@example.com,"$1,200.00",1200,01/01/2026,12/31/2026,1 Maple St
Maple Court,1B,Vacant,,,,,,1 Maple St
Maple Court,2A,Bob Roe,,950,950,03/15/2026,03/14/2027,1 Maple St
Oak Flats,5,Ann Poe,ann@example.com,(0),,2025-06-01,,9 Oak Ave
"""


def _post(client, headers, path, data, name="roll.csv", **form):
    return client.post(path, headers=headers, content_type="multipart/form-data",
                       data={"file": (io.BytesIO(data), name), **form})


def test_rent_roll_import_creates_everything_and_is_idempotent(client, auth, world):
    import models as M
    r = _post(client, auth.ownerA, "/integrations/import/rent-roll", ROLL, source="appfolio")
    assert r.status_code == 200, r.get_data(as_text=True)
    ent = r.get_json()["entities"]
    assert ent["properties"]["created"] == 2 and ent["tenants"]["created"] == 3 and ent["leases"]["created"] == 3
    org = world["A"]["org"]
    maple = M.Property.query.filter_by(org_id=org, name="Maple Court").one()
    assert maple.units == 3 and maple.address == "1 Maple St"
    jane = M.User.query.filter_by(email="jane@example.com").one()
    lease = M.Lease.query.filter_by(tenant_id=jane.id).one()
    assert lease.monthly_rent == 1200.0 and lease.start_date == date(2026, 1, 1) and lease.org_id == org
    bob = M.User.query.filter_by(name="Bob Roe").one()
    assert bob.email.endswith("@imported.invalid") and bob.password_hash is None        # cannot log in
    again = _post(client, auth.ownerA, "/integrations/import/rent-roll", ROLL, source="appfolio").get_json()["entities"]
    assert again["properties"]["created"] == 0 and again["tenants"]["created"] == 0 and again["leases"]["created"] == 0
    assert again["leases"]["updated"] == 3
    assert M.Property.query.filter_by(org_id=org).count() == 3                          # 2 imported + the fixture's


def test_changed_rent_in_next_export_updates_not_duplicates(client, auth, world):
    import models as M
    _post(client, auth.ownerA, "/integrations/import/rent-roll", ROLL)
    _post(client, auth.ownerA, "/integrations/import/rent-roll", ROLL.replace(b'"$1,200.00"', b"1300"))
    jane = M.User.query.filter_by(email="jane@example.com").one()
    leases = M.Lease.query.filter_by(tenant_id=jane.id).all()
    assert len(leases) == 1 and leases[0].monthly_rent == 1300.0


def test_dry_run_writes_nothing(client, auth, world):
    import models as M
    before = M.Property.query.count()
    r = _post(client, auth.ownerA, "/integrations/import/rent-roll", ROLL, dry_run="true")
    assert r.get_json()["dry_run"] is True and r.get_json()["entities"]["properties"]["created"] == 2
    assert M.Property.query.count() == before and M.ExternalRef.query.count() == 0


def test_import_is_org_scoped_and_admin_only(client, auth, world):
    import models as M
    assert _post(client, auth.tenantA, "/integrations/import/rent-roll", ROLL).status_code == 403
    _post(client, auth.ownerA, "/integrations/import/rent-roll", ROLL)
    _post(client, auth.ownerB, "/integrations/import/rent-roll", ROLL)                    # same file, other landlord
    a = M.Property.query.filter_by(org_id=world["A"]["org"], name="Maple Court").count()
    b = M.Property.query.filter_by(org_id=world["B"]["org"], name="Maple Court").count()
    assert (a, b) == (1, 1)
    # the other org's tenant email already exists -> imported without stealing the account
    assert M.User.query.filter_by(email="jane@example.com").count() == 1


def test_entity_csvs_with_other_platforms_headers(client, auth, world):
    import models as M
    _post(client, auth.ownerA, "/integrations/import/rent-roll", ROLL)
    jane = M.User.query.filter_by(email="jane@example.com").one()
    ids = _post(client, auth.ownerA, "/integrations/import/tenants",
                b"Tenant ID,Resident Name,Email Address\nT-9,Carl Kay,carl@example.com\n").get_json()
    assert ids["entities"]["tenants"]["created"] == 1
    inv = (b"Charge ID,Tenant ID,Property ID,Amount,Due Date,Status\n"
           b"C1,T-9,mapl,$1200.00,2026-11-01,Paid\nC2,T-9,mapl,1200,2026-12-01,Unpaid\n")
    # property id "mapl" does not exist -> both rows are skipped with a clear reason, nothing half-written
    out = _post(client, auth.ownerA, "/integrations/import/invoices", inv).get_json()
    assert out["entities"]["invoices"]["skipped"] == 2 and "unknown" in out["errors"][0] or "property" in out["errors"][0]
    # the same file with the real derived property id imports cleanly
    out = _post(client, auth.ownerA, "/integrations/import/invoices", inv.replace(b"mapl", b"maplecourt")).get_json()
    assert out["entities"]["invoices"]["created"] == 2
    c = M.User.query.filter_by(email="carl@example.com").one()
    invs = M.RentInvoice.query.filter_by(tenant_id=c.id).order_by(M.RentInvoice.due_date).all()
    assert [i.is_paid for i in invs] == [True, False] and invs[0].amount_due == 1200.0
    pay = b"Payment ID,Tenant ID,Charge ID,Amount,Payment Date,Method\nP1,T-9,C1,1200,2026-11-02,ACH\n"
    p = _post(client, auth.ownerA, "/integrations/import/payments", pay).get_json()
    assert p["entities"]["payments"]["created"] == 1


def test_bad_rows_do_not_abort_the_batch(client, auth, world):
    r = _post(client, auth.ownerA, "/integrations/import/properties",
              b"Property ID,Property Name,Address\nP1,Good Place,1 St\nP2,,2 St\n").get_json()
    assert r["entities"]["properties"]["created"] == 1 and r["entities"]["properties"]["skipped"] == 1


# ── API connections ──────────────────────────────────────────────────────────
class _Resp:
    def __init__(self, body, status=200):
        self._b, self.status_code, self.text = body, status, json.dumps(body)

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code} error")


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """Names resolve to a public address in tests (IP literals resolve to themselves), without real DNS."""
    import ipaddress
    from integrations import rest_adapter

    def fake(host, port, **kw):
        try:
            ipaddress.ip_address(host)
            ip = host
        except ValueError:
            ip = {"localhost": "127.0.0.1", "metadata.internal": "169.254.169.254"}.get(host, "93.184.216.34")
        return [(2, 1, 6, "", (ip, port))]
    monkeypatch.setattr(rest_adapter, "_resolve", fake)


@pytest.fixture()
def fake_rm(monkeypatch):
    calls = []

    def request(self, method, url, **kw):
        if method == "POST":
            return post(self, url, **kw)
        return get(self, url, **kw)

    def post(self, url, **kw):
        calls.append(("POST", url, kw.get("json")))
        return _Resp("tok-123")

    def get(self, url, **kw):
        calls.append(("GET", url, kw.get("params"), self.headers.get("X-RM12Api-ApiToken")))
        page = kw["params"]["pagenumber"]
        if url.endswith("/Properties"):
            return _Resp([{"PropertyID": 1, "Name": "RM Tower", "Address1": "5 Main", "UnitCount": 12}] if page == 1 else [])
        if url.endswith("/Tenants"):
            return _Resp([{"TenantID": 77, "Name": "Rita Mae", "Email": "rita@example.com"}] if page == 1 else [])
        return _Resp([])

    import requests
    monkeypatch.setattr(requests.Session, "request", request)
    return calls


CFG = {"company": "acme", "username": "api-ro", "password": "s3cret-pass", "location_id": 1}


def test_connect_encrypts_credentials_and_syncs_rent_manager(client, auth, world, fake_rm, monkeypatch):
    import models as M
    monkeypatch.setattr("integrations.rest_adapter.PRESETS", {**__import__("integrations.rest_adapter", fromlist=["x"]).PRESETS})
    r = client.post("/integrations/connect", headers=auth.ownerA, json={"provider": "rentmanager", "config": CFG})
    assert r.status_code == 201
    cid = r.get_json()["id"]
    raw = M.IntegrationConnection.query.get(cid).config_encrypted
    assert "s3cret-pass" not in raw and "acme" not in raw                                  # encrypted at rest
    assert "s3cret" not in json.dumps(client.get("/integrations", headers=auth.ownerA).get_json())
    t = client.post(f"/integrations/{cid}/test", headers=auth.ownerA).get_json()
    assert t["ok"] and t["counts"] == {"properties": 1, "tenants": 1}
    s = client.post(f"/integrations/{cid}/sync", headers=auth.ownerA)
    assert s.status_code == 200 and s.get_json()["entities"]["properties"]["created"] == 1
    assert M.Property.query.filter_by(name="RM Tower", org_id=world["A"]["org"]).one().units == 12
    assert M.User.query.filter_by(email="rita@example.com", org_id=world["A"]["org"]).one()
    assert ("POST", "https://acme.api.rentmanager.com/Authentication/AuthorizeUser",
            {"Username": "api-ro", "Password": "s3cret-pass", "LocationID": 1}) in fake_rm
    assert any(c[0] == "GET" and c[3] == "tok-123" for c in fake_rm)                       # token sent on every read
    client.post(f"/integrations/{cid}/sync", headers=auth.ownerA)
    assert M.Property.query.filter_by(name="RM Tower").count() == 1                         # no duplicates
    assert client.get(f"/integrations/runs", headers=auth.ownerA).get_json()[0]["ok"] is True
    assert client.post(f"/integrations/{cid}/sync", headers=auth.ownerB).status_code == 404  # other org's connection


def test_connect_validation_and_failed_sync_is_reported_safely(client, auth, world, monkeypatch):
    assert client.post("/integrations/connect", headers=auth.ownerA, json={"provider": "nope", "config": {}}).status_code == 400
    assert client.post("/integrations/connect", headers=auth.ownerA, json={"provider": "rentmanager", "config": {"company": "x"}}).status_code == 400
    assert client.post("/integrations/connect", headers=auth.tenantA, json={"provider": "rest", "config": {}}).status_code == 403
    plain = client.post("/integrations/connect", headers=auth.ownerA,
                        json={"provider": "rest", "config": {"base_url": "http://insecure.example.com", "resources": {"x": {}}}})
    assert plain.status_code == 400                                                         # https only
    import requests
    def boom(self, method, url, **kw):
        raise requests.ConnectionError("password=s3cret-pass could not connect")
    monkeypatch.setattr(requests.Session, "request", boom)
    cid = client.post("/integrations/connect", headers=auth.ownerA, json={"provider": "rentmanager", "config": CFG}).get_json()["id"]
    r = client.post(f"/integrations/{cid}/sync", headers=auth.ownerA)
    assert r.status_code == 502
    status = client.get("/integrations", headers=auth.ownerA).get_json()["connections"][0]
    assert status["last_status"] == "error"


# ── shadow mode ──────────────────────────────────────────────────────────────
def test_shadow_mode_blocks_every_money_action_and_late_fees(client, auth, world, app, monkeypatch):
    import models as M
    from extensions import db
    from late_fees import apply_late_fees
    import stripe
    assert client.put("/integrations/mode", headers=auth.ownerA, json={"mode": "bogus"}).status_code == 400
    assert client.put("/integrations/mode", headers=auth.tenantA, json={"mode": "shadow"}).status_code == 403
    assert client.put("/integrations/mode", headers=auth.ownerA, json={"mode": "shadow"}).get_json()["mode"] == "shadow"
    inv = world["A"]["inv"]
    M.RentInvoice.query.get(inv).due_date = date.today() - timedelta(days=30)
    M.RentInvoice.query.filter_by(org_id=world["B"]["org"]).update({"due_date": date.today() - timedelta(days=30)})
    db.session.commit()
    apply_late_fees(app)
    assert M.LateFeeCharge.query.filter_by(invoice_id=inv).count() == 0                     # shadow org: no fees
    assert M.LateFeeCharge.query.filter_by(invoice_id=world["B"]["inv"]).count() == 1       # primary org still billed
    monkeypatch.setattr(stripe, "api_key", "sk_test_x")
    for code, resp in (
        ("checkout", client.post("/payments/create-checkout-session", headers=auth.tenantA, json={"invoice_id": inv})),
        ("cash", client.post("/payments/record-cash", headers=auth.ownerA, json={"invoice_id": inv, "amount_paid": 5})),
        ("tenantpay", client.post(f"/tenants/{world['A']['tenant']}/payments", headers=auth.ownerA, json={"amount": 5})),
        ("newinvoice", client.post("/invoices", headers=auth.ownerA, json={"tenant_id": world["A"]["tenant"],
                                   "property_id": world["A"]["prop"], "amount_due": 5, "due_date": "2027-01-01"})),
    ):
        assert resp.status_code == 409 and resp.get_json()["code"] == "SHADOW_MODE", code
    assert client.get("/tenants", headers=auth.ownerA).status_code == 200                    # read side unaffected
    client.put("/integrations/mode", headers=auth.ownerA, json={"mode": "primary"})
    assert client.post("/payments/record-cash", headers=auth.ownerA, json={"invoice_id": inv, "amount_paid": 5}).status_code == 200


def test_providers_listing_and_unverified_note(client, auth, world):
    p = client.get("/integrations/providers", headers=auth.ownerA).get_json()
    assert {"rentmanager", "appfolio", "rest", "csv"} <= set(p)
    assert "partner" in p["appfolio"]["help"].lower()


@pytest.fixture()
def fake_appfolio(monkeypatch):
    calls = []
    page2 = "https://acme.appfolio.com/api/v2/reports/next/abc"

    def request(self, method, url, **kw):
        calls.append((method, url, kw.get("json"), self.auth))
        if url.endswith("/property_directory.json"):
            return _Resp({"results": [{"property_id": 10, "property_name": "Elm Court", "property_address": "9 Elm St", "units": 6}],
                          "next_page_url": page2})
        if url == page2:
            return _Resp({"results": [{"property_id": 11, "property_name": "Birch House", "property_address": "1 Birch"}], "next_page_url": None})
        if url.endswith("/tenant_directory.json"):
            return _Resp({"results": [{"tenant_id": 501, "tenant": "Omar Diaz", "emails": "omar@example.com, o.diaz@work.example",
                                       "property_id": 10}], "next_page_url": None})
        return _Resp({"results": []})

    import requests
    monkeypatch.setattr(requests.Session, "request", request)
    return calls


def test_appfolio_reports_api_preset(client, auth, world, fake_appfolio):
    import models as M
    cfg = {"database": "acme", "client_id": "cid-1", "client_secret": "sec-2"}
    r = client.post("/integrations/connect", headers=auth.ownerA, json={"provider": "appfolio_reports", "config": cfg})
    assert r.status_code == 201, r.get_data(as_text=True)
    cid = r.get_json()["id"]
    t = client.post(f"/integrations/{cid}/test", headers=auth.ownerA).get_json()
    assert t["ok"] and t["counts"] == {"properties": 2, "tenants": 1}
    assert t["would_do"]["entities"]["properties"]["created"] == 2
    assert M.Property.query.filter_by(name="Elm Court").count() == 0                     # the test writes nothing
    assert "property_name" in t["check"]["properties"]["fields_found"]
    assert t["check"]["properties"]["always_empty"] == []
    first = fake_appfolio[0]
    assert first[0] == "POST" and first[1] == "https://acme.appfolio.com/api/v2/reports/property_directory.json"
    assert first[3] == ("cid-1", "sec-2")                                                  # Basic auth with the API keys
    assert fake_appfolio[1][2] == {}                                                       # next page: no filters
    client.post(f"/integrations/{cid}/sync", headers=auth.ownerA)
    assert M.Property.query.filter_by(name="Birch House", org_id=world["A"]["org"]).count() == 1
    assert M.User.query.filter_by(email="omar@example.com", org_id=world["A"]["org"]).count() == 1


def test_field_alternatives_and_bad_subdomain():
    from integrations.rest_adapter import RestAdapter, _dig
    row = {"FirstName": "Ana", "LastName": "Ruiz", "Contacts": [{"Email": "ana@example.com"}]}
    assert _dig(row, "Name|FirstName+LastName") == "Ana Ruiz"
    assert _dig(row, "Email|Contacts.0.Email") == "ana@example.com"
    assert _dig(row, "Missing|Contacts.5.Email") is None
    with pytest.raises(ValueError):
        RestAdapter("appfolio_reports", {"database": "evil.com/x?", "client_id": "a", "client_secret": "b"})
    with pytest.raises(ValueError):
        RestAdapter("rentmanager", {"company": "a.b", "username": "u", "password": "p", "location_id": 1})



def test_connections_cannot_reach_private_or_foreign_hosts(client, auth, world, monkeypatch):
    from integrations.rest_adapter import RestAdapter, check_url
    for bad in ("https://localhost/x", "https://127.0.0.1/", "https://10.0.0.5/api", "https://192.168.1.10/",
                "https://169.254.169.254/latest/meta-data", "https://metadata.internal/", "http://example.com/",
                "https://user:pw@example.com/", "https://[::1]/"):
        with pytest.raises(ValueError):
            check_url(bad)
    assert check_url("https://example.com/api")
    # a generic connection can't point at the office network
    r = client.post("/integrations/connect", headers=auth.ownerA,
                    json={"provider": "rest", "config": {"base_url": "https://192.168.1.10", "resources": {"tenants": {"path": "/t", "fields": {}}}}})
    assert r.status_code == 400 and "private" in r.get_json()["error"]     # refused up front (and on every request)
    # a preset's destination can't be overridden by the connection's settings
    ad = RestAdapter("rentmanager", {**CFG, "base_url": "https://evil.example.com", "auth": "basic",
                                     "resources": {"tenants": {"path": "@evil.example.com/x"}}})
    assert ad.base == "https://acme.api.rentmanager.com" and ad.cfg["auth"] == "rm12"
    assert ad.cfg["resources"]["tenants"]["path"] == "/Tenants"
    with pytest.raises(ValueError):
        RestAdapter("rest", {"base_url": "https://example.com", "resources": {"x": {"path": "@evil.com/", "fields": {}}}})
    # the Stack token address must be AppFolio's own
    stack = RestAdapter("appfolio", {"base_url": "https://acme.appfolio.com/api", "client_id": "a", "client_secret": "b",
                                     "token_url": "https://evil.example.com/token"})
    with pytest.raises(ValueError):
        stack._login()
    with pytest.raises(ValueError):
        RestAdapter("appfolio", {"base_url": "https://evil.example.com/api", "client_id": "a", "client_secret": "b",
                                 "token_url": "https://acme.appfolio.com/t"})


def test_next_page_on_another_site_is_not_followed(client, auth, world, monkeypatch):
    import requests
    from integrations.rest_adapter import RestAdapter
    seen = []

    def request(self, method, url, **kw):
        seen.append((url, self.auth))
        return _Resp({"results": [{"property_id": 1, "property_name": "A"}], "next_page_url": "https://evil.example.com/steal"})
    monkeypatch.setattr(requests.Session, "request", request)
    ad = RestAdapter("appfolio_reports", {"database": "acme", "client_id": "cid", "client_secret": "sec"})
    with pytest.raises(ValueError):
        ad.fetch_all()
    assert all("evil" not in u for u, _ in seen)


def test_operator_creates_a_shadow_client_and_connects_their_system(client, auth, world):
    import models as M
    r = client.post("/clients", json={"name": "Shadow Co", "operating_mode": "shadow", "plan": "free"}, headers=auth.root)
    assert r.status_code == 201 and r.get_json()["operating_mode"] == "shadow"
    cid = r.get_json()["id"]
    assert M.Organization.query.get(cid).operating_mode == "shadow"
    # a client made without the switch is a normal one, and nonsense is refused
    assert client.post("/clients", json={"name": "Normal Co", "plan": "free"}, headers=auth.root).get_json()["operating_mode"] == "primary"
    assert client.post("/clients", json={"name": "X", "operating_mode": "maybe"}, headers=auth.root).status_code == 400
    # the operator must name the client, then the file lands in THAT client only
    assert _post(client, auth.root, "/integrations/import/rent-roll", ROLL, source="appfolio").status_code == 400
    r = _post(client, auth.root, f"/integrations/import/rent-roll?client_id={cid}", ROLL, source="appfolio")
    assert r.status_code == 200, r.get_data(as_text=True)
    assert M.Property.query.filter_by(org_id=cid).count() == 2
    assert M.Property.query.filter_by(org_id=world["A"]["org"], name="Maple Court").count() == 0
    # the mode can be flipped for the client by the operator, and is recorded
    r = client.put(f"/integrations/mode?client_id={cid}", json={"mode": "primary"}, headers=auth.root)
    assert r.status_code == 200 and M.Organization.query.get(cid).operating_mode == "primary"
    assert client.get(f"/integrations?client_id={cid}", headers=auth.root).get_json()["mode"] == "primary"
    assert client.get("/integrations?client_id=999999", headers=auth.root).status_code == 404
