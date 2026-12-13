"""Config-driven read-only REST adapter with presets for Rent Manager, AppFolio (Reports API and Stack) and any REST API.

IMPORTANT: the presets follow the vendors' published documentation (Rent Manager 12 Web API: AuthorizeUser token,
X-RM12Api-ApiToken header, pagenumber/pagesize up to 1000; AppFolio Reports API v2: POST
{database}.appfolio.com/api/v2/reports/{report}.json with Basic auth, {"results": [...], "next_page_url": ...}) but
are UNVERIFIED against live accounts: neither vendor publishes every field name. So a field can list several
names ("property_id|PropertyId") and the first one present wins; "FirstName+LastName" joins fields; "Contacts.0.Email"
reaches into lists. "Test connection" shows the fields that came back and any mapped field that was always empty,
and every path and mapping can be overridden in the connection's config. CSV import stays the dependable path
until a preset has been checked on a real account.
"""
import re

import requests

PRESETS = {
    "rentmanager": {
        "help": "Rent Manager 12 Web API. config: company (your subdomain in company.api.rentmanager.com), username, "
                "password, location_id. Create a dedicated read-only API user in Rent Manager first.",
        "required": ["company", "username", "password", "location_id"],
        "base_url": "https://{company}.api.rentmanager.com",
        "auth": "rm12",
        "page": {"size_param": "pagesize", "page_param": "pagenumber", "size": 1000},
        "resources": {
            "properties": {"path": "/Properties",
                           "fields": {"ext_id": "PropertyID|ID", "name": "Name|ShortName", "address": "Address1|Addresses.0.Street|Street",
                                      "units": "UnitCount|NumberOfUnits"}},
            "tenants": {"path": "/Tenants", "params": {"embeds": "Contacts"},
                        "fields": {"ext_id": "TenantID|ID", "name": "Name|FirstName+LastName|Contacts.0.FirstName+Contacts.0.LastName",
                                   "email": "Email|Contacts.0.Email", "property_ext_id": "PropertyID"}},
        },
    },
    "appfolio_reports": {
        "help": "AppFolio Reports API (AppFolio Plus and Max). In AppFolio: your name (top right) → General Settings → "
                "Manage API Settings → Generate New Credentials. config: database (your subdomain in database.appfolio.com), "
                "client_id, client_secret.",
        "required": ["database", "client_id", "client_secret"],
        "base_url": "https://{database}.appfolio.com/api/v2/reports",
        "auth": "basic_client",
        "method": "POST",
        "page": {"mode": "next_url", "next_key": "next_page_url"},
        "resources": {
            "properties": {"path": "/property_directory.json", "items_key": "results",
                           "fields": {"ext_id": "property_id|PropertyId|PropertyID", "name": "property_name|PropertyName|property",
                                      "address": "property_address|PropertyAddress|property_street|address",
                                      "units": "units|unit_count|Units|UnitCount"}},
            "tenants": {"path": "/tenant_directory.json", "items_key": "results",
                        "fields": {"ext_id": "tenant_id|TenantId|occupancy_id|OccupancyId",
                                   "name": "tenant|tenant_name|Tenant|TenantName|name|first_name+last_name",
                                   "email": "emails|email|Emails|Email", "property_ext_id": "property_id|PropertyId"}},
        },
    },
    "appfolio": {
        "help": "AppFolio Stack API (partner-gated: AppFolio must approve your integration). "
                "config: base_url, client_id, client_secret, token_url. Most AppFolio customers should use "
                "'AppFolio Reports API' instead.",
        "required": ["base_url", "client_id", "client_secret", "token_url"],
        "auth": "oauth_cc",
        "page": {"size_param": "per_page", "page_param": "page", "size": 100},
        "resources": {
            "properties": {"path": "/properties", "fields": {"ext_id": "id", "name": "name", "address": "address"}},
            "tenants": {"path": "/tenants", "fields": {"ext_id": "id", "name": "name", "email": "email"}},
            "invoices": {"path": "/charges", "fields": {"ext_id": "id", "tenant_ext_id": "tenant_id", "property_ext_id": "property_id",
                                                        "amount": "amount", "due_date": "due_date", "paid": "paid"}},
        },
    },
    "rest": {
        "help": "Any REST API with Basic or Bearer auth (e.g. Rentvine, Rentec Direct). Supply base_url, auth, resources.",
        "required": ["base_url", "resources"],
        "auth": "basic",
        "page": {"size_param": "limit", "page_param": "page", "size": 100},
        "resources": {},
    },
}

TIMEOUT = 30
MAX_PAGES = 200


def _path(obj, path):
    for part in str(path).split("."):
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit():
            obj = obj[int(part)] if int(part) < len(obj) else None
        else:
            return None
    return obj


def _dig(obj, spec):
    """First non-empty of 'a|b|c'; 'First+Last' joins with a space; dotted paths and list indexes allowed."""
    for alt in str(spec).split("|"):
        if "+" in alt:
            parts = [_path(obj, p) for p in alt.split("+")]
            v = " ".join(str(x).strip() for x in parts if x not in (None, ""))
        else:
            v = _path(obj, alt)
        if v not in (None, "", []):
            return v
    return None


def build_config(provider, cfg):
    preset = PRESETS[provider]
    merged = {**preset, **{k: v for k, v in cfg.items() if v not in (None, "")}}
    merged["resources"] = {**preset["resources"], **(cfg.get("resources") or {})}
    for name, res in list(merged["resources"].items()):
        base = preset["resources"].get(name, {})
        merged["resources"][name] = {**base, **res, "fields": {**base.get("fields", {}), **res.get("fields", {})}}
    merged["page"] = {**preset["page"], **(cfg.get("page") or {})}
    for key in ("company", "database"):
        if "{" + key + "}" in merged.get("base_url", ""):
            val = str(cfg.get(key, "")).strip()
            if not val.replace("-", "").isalnum():
                raise ValueError(f"{key} must be just the name before .{'api.rentmanager' if key == 'company' else 'appfolio'}.com")
            merged["base_url"] = merged["base_url"].replace("{" + key + "}", val)
    return merged


class RestAdapter:
    def __init__(self, provider, cfg):
        self.provider, self.cfg = provider, build_config(provider, cfg)
        self.s = requests.Session()
        self.base = self.cfg["base_url"].rstrip("/")
        if not self.base.startswith("https://"):
            raise ValueError("base_url must be https://")

    def _login(self):
        c, kind = self.cfg, self.cfg.get("auth")
        if kind == "rm12":
            r = self.s.post(f"{self.base}/Authentication/AuthorizeUser", timeout=TIMEOUT,
                            json={"Username": c["username"], "Password": c["password"], "LocationID": c["location_id"]})
            r.raise_for_status()
            token = r.json() if isinstance(r.json(), str) else r.text.strip('"')
            self.s.headers["X-RM12Api-ApiToken"] = token
        elif kind == "oauth_cc":
            r = self.s.post(c["token_url"], timeout=TIMEOUT, data={"grant_type": "client_credentials",
                            "client_id": c["client_id"], "client_secret": c["client_secret"]})
            r.raise_for_status()
            self.s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        elif kind == "bearer":
            self.s.headers["Authorization"] = f"Bearer {c['token']}"
        elif kind == "basic":
            self.s.auth = (c.get("username", ""), c.get("password", ""))
        elif kind == "basic_client":
            self.s.auth = (c["client_id"], c["client_secret"])

    def _items(self, res, body):
        items = _path(body, res["items_key"]) if res.get("items_key") and isinstance(body, dict) else body
        if isinstance(items, dict):
            items = items.get("data") or items.get("results") or items.get("items") or []
        return items or []

    def fetch(self, name):
        res = self.cfg["resources"][name]
        page_cfg, out = self.cfg["page"], []
        url, method = self.base + res["path"], (res.get("method") or self.cfg.get("method") or "GET").upper()
        if page_cfg.get("mode") == "next_url":                 # AppFolio Reports: follow next_page_url
            body_json = res.get("body") or {}
            for _ in range(MAX_PAGES):
                r = self.s.request(method, url, timeout=TIMEOUT, json=body_json) if method == "POST" else \
                    self.s.request(method, url, timeout=TIMEOUT, params=res.get("params"))
                r.raise_for_status()
                body = r.json()
                out += self._items(res, body)
                nxt = body.get(page_cfg.get("next_key", "next_page_url")) if isinstance(body, dict) else None
                if not nxt:
                    break
                if not str(nxt).startswith("https://"):
                    raise ValueError("The next page address isn't https")
                url, body_json = nxt, {}                       # next pages are fetched with no filters
            return out
        for page in range(1, MAX_PAGES + 1):
            params = {**(res.get("params") or {}), page_cfg["size_param"]: page_cfg["size"], page_cfg["page_param"]: page}
            r = self.s.get(url, timeout=TIMEOUT, params=params)
            r.raise_for_status()
            items = self._items(res, r.json())
            out += items
            if len(items) < page_cfg["size"]:
                break
        return out

    def fetch_all(self):
        """-> {entity: [normalized dict]} using each resource's field map. Keeps a peek at the raw rows in self.seen."""
        self._login()
        records, self.seen = {}, {}
        for name, res in self.cfg["resources"].items():
            rows = self.fetch(name)
            fm = res["fields"]
            records[name] = [{k: _dig(row, src) for k, src in fm.items()} for row in rows]
            self.seen[name] = {"fields_found": sorted(rows[0].keys())[:60] if rows and isinstance(rows[0], dict) else [],
                               "always_empty": [k for k in fm if rows and all(r.get(k) in (None, "") for r in records[name])]}
            for rec in records[name]:
                if rec.get("ext_id") is not None:
                    rec["ext_id"] = str(rec["ext_id"])
                for k in ("tenant_ext_id", "property_ext_id", "invoice_ext_id"):
                    if rec.get(k) is not None:
                        rec[k] = str(rec[k])
                if isinstance(rec.get("email"), list):
                    rec["email"] = rec["email"][0] if rec["email"] else None
                if isinstance(rec.get("email"), str) and any(c in rec["email"] for c in ",; "):
                    rec["email"] = [e for e in re.split(r"[,; ]+", rec["email"]) if "@" in e][:1] or [None]
                    rec["email"] = rec["email"][0]
        return records
