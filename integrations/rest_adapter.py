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
import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

import requests

PRESETS = {
    "rentmanager": {
        "help": "Rent Manager 12 Web API. config: company (your subdomain in company.api.rentmanager.com), username, "
                "password, location_id. Create a dedicated read-only API user in Rent Manager first.",
        "required": ["company", "username", "password", "location_id"],
        "base_url": "https://{company}.api.rentmanager.com",
        "hosts": [".api.rentmanager.com"],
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
        "hosts": [".appfolio.com"],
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
        "hosts": [".appfolio.com"],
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
MAX_RESPONSE_BYTES = 25 * 1024 * 1024
# What a connection's own settings may change in a vendor preset: credentials and the names of fields, never where
# requests go (host, login method, paths are fixed by the preset).
PRESET_CONFIG_KEYS = {"company", "database", "username", "password", "location_id", "client_id", "client_secret",
                      "token_url", "base_url", "token"}
_resolve = socket.getaddrinfo


def check_url(url, hosts=None):
    """Refuse anything but https to a public internet address (and, for vendor presets, the vendor's own domain).
    Stops a connection being pointed at this server, the office network or a cloud metadata address."""
    u = urlsplit(str(url))
    if u.scheme != "https" or not u.hostname or u.username or u.password:
        raise ValueError("Addresses must be plain https://host/... links")
    host = u.hostname.lower().rstrip(".")
    if hosts and not any(host.endswith(h) or host == h.lstrip(".") for h in hosts):
        raise ValueError(f"{host} isn't an address of this provider")
    try:
        infos = _resolve(host, u.port or 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise ValueError(f"Couldn't find {host}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise ValueError(f"{host} points to a private or local address, which isn't allowed")
    return url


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
    if provider != "rest":
        # A preset's destination is fixed: only credentials and field names come from the connection's settings.
        own = {k: v for k, v in cfg.items() if k in PRESET_CONFIG_KEYS and v not in (None, "")}
        if "base_url" in preset:
            own.pop("base_url", None)
        res_over = {name: {"fields": (r or {}).get("fields") or {}} for name, r in (cfg.get("resources") or {}).items()
                    if name in preset["resources"] and isinstance(r, dict)}
        merged = {**preset, **own}
    else:
        merged = {**preset, **{k: v for k, v in cfg.items() if v not in (None, "")}}
        res_over = cfg.get("resources") or {}
    merged["resources"] = {**preset["resources"], **res_over}
    for name, res in list(merged["resources"].items()):
        base = preset["resources"].get(name, {})
        merged["resources"][name] = {**base, **res, "fields": {**base.get("fields", {}), **(res.get("fields") or {})}}
        path = str(merged["resources"][name].get("path") or "")
        if not path.startswith("/") or "@" in path or "//" in path or "\\" in path:
            raise ValueError(f"resource {name}: path must start with / and stay on the same site")
    merged["page"] = {**preset["page"], **((cfg.get("page") or {}) if provider == "rest" else {})}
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
        self.s.trust_env = False                     # no proxies or .netrc credentials picked up from the server
        self.base = self.cfg["base_url"].rstrip("/")
        if not self.base.startswith("https://"):
            raise ValueError("base_url must be https://")
        self.hosts = self.cfg.get("hosts")
        if self.hosts:
            host = (urlsplit(self.base).hostname or "").lower()
            if not any(host.endswith(h) for h in self.hosts):
                raise ValueError(f"{host} isn't an address of this provider")
        self.base_host = (urlsplit(self.base).hostname or "").lower()
        check_url(self.base, self.hosts)

    def _call(self, method, url, **kw):
        """One request: checked destination, no redirects, size-capped body. Returns (response, parsed JSON or text)."""
        check_url(url, self.hosts)
        r = self.s.request(method, url, timeout=TIMEOUT, allow_redirects=False, stream=True, **kw)
        if 300 <= getattr(r, "status_code", 200) < 400:
            raise ValueError("The other system answered with a redirect, which isn't followed")
        r.raise_for_status()
        if hasattr(r, "iter_content"):
            buf = bytearray()
            for chunk in r.iter_content(65536):
                buf += chunk
                if len(buf) > MAX_RESPONSE_BYTES:
                    raise ValueError("The other system sent more data than allowed in one answer")
            raw = bytes(buf).decode(getattr(r, "encoding", None) or "utf-8", "replace")
            try:
                return r, json.loads(raw)
            except ValueError:
                return r, raw
        return r, r.json()

    def _login(self):
        c, kind = self.cfg, self.cfg.get("auth")
        if kind == "rm12":
            _, body = self._call("POST", f"{self.base}/Authentication/AuthorizeUser",
                                 json={"Username": c["username"], "Password": c["password"], "LocationID": c["location_id"]})
            token = body if isinstance(body, str) else str(body)
            self.s.headers["X-RM12Api-ApiToken"] = token.strip().strip('"')
        elif kind == "oauth_cc":
            # the client secret only ever goes to an https address on the provider's own domain
            _, body = self._call("POST", c["token_url"], data={"grant_type": "client_credentials",
                                                               "client_id": c["client_id"], "client_secret": c["client_secret"]})
            self.s.headers["Authorization"] = f"Bearer {body['access_token']}"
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
                _, body = self._call(method, url, json=body_json) if method == "POST" else \
                    self._call(method, url, params=res.get("params"))
                out += self._items(res, body)
                nxt = body.get(page_cfg.get("next_key", "next_page_url")) if isinstance(body, dict) else None
                if not nxt:
                    break
                if (urlsplit(str(nxt)).hostname or "").lower() != self.base_host:
                    # our login goes with every request: never to a different site than the one we connected to
                    raise ValueError("The next page is on a different site, so it wasn't fetched")
                url, body_json = nxt, {}                       # next pages are fetched with no filters
            return out
        for page in range(1, MAX_PAGES + 1):
            params = {**(res.get("params") or {}), page_cfg["size_param"]: page_cfg["size"], page_cfg["page_param"]: page}
            _, body = self._call("GET", url, params=params)
            items = self._items(res, body)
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
