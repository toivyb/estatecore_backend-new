"""Config-driven read-only REST adapter with presets for Rent Manager and AppFolio's Stack API.

IMPORTANT: the presets are best-effort and UNVERIFIED against live accounts (both vendors keep their
field-level docs behind a login or partner agreement). Every path and field mapping can be overridden in
the connection's config, and `test_connection` plus a dry run show exactly what came back before anything
is written. CSV import is the dependable path until a preset has been validated on a real tenant account.
"""
import requests

PRESETS = {
    "rentmanager": {
        "help": "Rent Manager 12 Web API. config: company (subdomain), username, password, location_id. "
                "Create a dedicated read-only API user in Rent Manager first.",
        "required": ["company", "username", "password", "location_id"],
        "base_url": "https://{company}.api.rentmanager.com",
        "auth": "rm12",
        "page": {"size_param": "pagesize", "page_param": "pagenumber", "size": 500},
        "resources": {
            "properties": {"path": "/Properties", "fields": {"ext_id": "PropertyID", "name": "Name", "address": "Address1", "units": "UnitCount"}},
            "tenants": {"path": "/Tenants", "fields": {"ext_id": "TenantID", "name": "Name", "email": "Email"}},
        },
    },
    "appfolio": {
        "help": "AppFolio Stack API (partner-gated: AppFolio must approve your integration). "
                "config: base_url, client_id, client_secret, token_url.",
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


def _dig(obj, path):
    for part in str(path).split("."):
        if isinstance(obj, dict):
            obj = obj.get(part)
        else:
            return None
    return obj


def build_config(provider, cfg):
    preset = PRESETS[provider]
    merged = {**preset, **{k: v for k, v in cfg.items() if v not in (None, "")}}
    merged["resources"] = {**preset["resources"], **(cfg.get("resources") or {})}
    for name, res in list(merged["resources"].items()):
        base = preset["resources"].get(name, {})
        merged["resources"][name] = {**base, **res, "fields": {**base.get("fields", {}), **res.get("fields", {})}}
    merged["page"] = {**preset["page"], **(cfg.get("page") or {})}
    if "{company}" in merged.get("base_url", ""):
        merged["base_url"] = merged["base_url"].format(company=cfg.get("company", ""))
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

    def fetch(self, name):
        res = self.cfg["resources"][name]
        page_cfg, out = self.cfg["page"], []
        for page in range(1, MAX_PAGES + 1):
            r = self.s.get(self.base + res["path"], timeout=TIMEOUT,
                           params={page_cfg["size_param"]: page_cfg["size"], page_cfg["page_param"]: page})
            r.raise_for_status()
            body = r.json()
            items = _dig(body, res["items_key"]) if res.get("items_key") else body
            if isinstance(items, dict):
                items = items.get("data") or items.get("results") or items.get("items") or []
            items = items or []
            out += items
            if len(items) < page_cfg["size"]:
                break
        return out

    def fetch_all(self):
        """-> {entity: [normalized dict]} using each resource's field map (dotted paths allowed)."""
        self._login()
        records = {}
        for name, res in self.cfg["resources"].items():
            rows = self.fetch(name)
            fm = res["fields"]
            records[name] = [{k: _dig(row, src) for k, src in fm.items()} for row in rows]
            for rec in records[name]:
                if rec.get("ext_id") is not None:
                    rec["ext_id"] = str(rec["ext_id"])
                for k in ("tenant_ext_id", "property_ext_id", "invoice_ext_id"):
                    if rec.get(k) is not None:
                        rec[k] = str(rec[k])
        return records
