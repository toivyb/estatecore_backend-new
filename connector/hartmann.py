"""Hartmann Protector.Net client for the EstateCore on-site connector.

Adapted from the SpaceCore connector's protectornet.js (same API, proven at Snyder):
  POST /auth -> ss-id session cookie; per-door Access Privilege Group "EstateCore - <door>";
  POST /api/Users (StartedOn/ExpiresOn = lease window, panel-enforced) + PinOnly credential;
  PUT user into each door's group; DELETE /api/Users/{id}?forceDelete=true on move-out.

Safety rails: this client only ever creates, changes or deletes panel users whose first name starts
with "EC-" (created by EstateCore). Staff/owner users are never touched. The Protector.Net password
lives only in config.json on this computer; it never goes to EstateCore. Codes are never logged.

Certificate: Protector.Net usually has a self-signed certificate. Set protectornet_cert_sha256 in
config (the fingerprint shown by Protector.Net / your browser) and the connector pins it: any other
certificate is refused before the password is sent.
"""
import hashlib
import logging
import os
import ssl
import tempfile
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

log = logging.getLogger("connector.hartmann")
LABEL_PREFIX = "EC-"


class HartmannError(Exception):
    def __init__(self, msg, status=None, pin_conflict=False):
        super().__init__(msg)
        self.status = status
        self.pin_conflict = pin_conflict


def _hartmann_utc(iso):
    """ISO timestamp from EstateCore -> Protector.Net's UTC format (None stays None)."""
    if not iso:
        return None
    dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pinned_verify(base_url, sha256_hex):
    """Verify the server certificate matches the pinned SHA-256; return a CA bundle path for requests."""
    u = urlparse(base_url)
    host, port = u.hostname, u.port or 443
    pem = ssl.get_server_certificate((host, port), timeout=10)   # handshake only; nothing secret sent
    der = ssl.PEM_cert_to_DER_cert(pem)
    got = hashlib.sha256(der).hexdigest()
    want = str(sha256_hex).replace(":", "").replace(" ", "").lower()
    if got != want:
        raise HartmannError("Protector.Net presented a DIFFERENT certificate from the one pinned in "
                            "config.json. If its certificate was renewed, update protectornet_cert_sha256; "
                            "otherwise someone may be intercepting the connection.")
    fd, path = tempfile.mkstemp(prefix="estatecore-protectornet-", suffix=".pem")
    with os.fdopen(fd, "w") as f:
        f.write(pem)
    return path


class HartmannClient:
    def __init__(self, cfg):
        self.base = str(cfg.get("protectornet_url") or "").rstrip("/")
        self.username = cfg.get("protectornet_user") or ""
        self.password = cfg.get("protectornet_password") or ""
        self.partition_id = int(cfg["protectornet_partition_id"]) if cfg.get("protectornet_partition_id") else None
        if not self.base or not self.username or not self.password:
            raise HartmannError("protectornet_url / protectornet_user / protectornet_password not set in config.json")
        if self.base.startswith("http://") and not cfg.get("protectornet_allow_http"):
            raise HartmannError("Protector.Net address must be https:// (set protectornet_allow_http only on a "
                                "trusted LAN with no https available)")
        self.verify = True
        if self.base.startswith("https://") and cfg.get("protectornet_cert_sha256"):
            self.verify = _pinned_verify(self.base, cfg["protectornet_cert_sha256"])
        self.session = requests.Session()
        self._cookie = None
        self._group_cache = {}

    # ── transport ──────────────────────────────────────────────────────────
    def _login(self):
        try:
            r = self.session.post(f"{self.base}/auth", json={"Username": self.username, "Password": self.password},
                                  timeout=15, verify=self.verify)
        except requests.RequestException as e:
            raise HartmannError(f"Cannot reach Protector.Net: {type(e).__name__}")
        if r.status_code in (401, 403):
            raise HartmannError("Protector.Net rejected the username/password", status=r.status_code)
        if not r.ok:
            raise HartmannError(f"Protector.Net login failed (HTTP {r.status_code})", status=r.status_code)
        cookie = r.cookies.get("ss-id")
        if not cookie:
            try:
                cookie = (r.json() or {}).get("SessionId")
            except ValueError:
                cookie = None
        if not cookie:
            raise HartmannError("Protector.Net login succeeded but returned no session")
        self._cookie = cookie
        return cookie

    def _request(self, method, path, json=None, params=None):
        cookie = self._cookie or self._login()
        for attempt in (1, 2):
            try:
                r = self.session.request(method, self.base + path, json=json, params=params, timeout=20,
                                         verify=self.verify, headers={"Cookie": f"ss-id={cookie}",
                                                                       "Accept": "application/json"})
            except requests.RequestException as e:
                raise HartmannError(f"Cannot reach Protector.Net: {type(e).__name__}")
            if r.status_code == 401 and attempt == 1:
                cookie = self._login()
                continue
            break
        if not r.ok:
            msg = ""
            try:
                body = r.json()
                msg = str(body.get("Message") or body.get("message") or "")[:200]
            except ValueError:
                msg = r.text[:200]
            raise HartmannError(f"{method} {path} failed (HTTP {r.status_code}){': ' + msg if msg else ''}",
                                status=r.status_code)
        try:
            return r.json()
        except ValueError:
            return None

    def _list(self, path, params=None):
        body = self._request("GET", path, params={"PageNumber": 1, "PerPage": 500, **(params or {})})
        if isinstance(body, dict):
            return body.get("Results") or []
        return body if isinstance(body, list) else []

    # ── discovery / groups ─────────────────────────────────────────────────
    def list_doors(self):
        return [{"id": int(d["Id"]), "name": str(d.get("Name") or "")}
                for d in self._list("/api/doors", {"PartitionId": self.partition_id}) if d.get("Id") is not None]

    def _always_tz_id(self):
        for z in self._list("/api/UserTimeZones", {"PerPage": 100}):
            if any(x in str(z.get("Name") or "").lower()
                   for x in ("always", "24/7", "all day", "anytime", "no restriction")):
                return z["Id"]
        return 2

    def _ensure_door_group(self, door_id, door_name):
        if not self.partition_id:
            raise HartmannError("protectornet_partition_id is not set in config.json")
        if door_id in self._group_cache:
            return self._group_cache[door_id]
        name = f"EstateCore - {door_name or 'Door ' + str(door_id)}"[:60]
        groups = self._list("/api/AccessPrivilegeGroups", {"PartitionId": self.partition_id})
        apg = next((g for g in groups if g.get("Name") == name), None)
        if not apg:
            holidays = self._list("/api/UserHolidayGroups", {"PerPage": 100})
            if not holidays:
                raise HartmannError("No holiday group found on Protector.Net; create one there first")
            created = self._request("POST", "/api/AccessPrivilegeGroups", json={
                "GroupType": "Local", "Name": name, "Description": "Created by EstateCore for tenant door codes",
                "HolidayTimeZoneGroupId": holidays[0]["Id"], "PartitionId": self.partition_id})
            if not created or not created.get("Id"):
                raise HartmannError("Protector.Net did not return an access group id")
            apg = {"Id": created["Id"]}
        assigned = self._list(f"/api/AccessPrivilegeGroups/{apg['Id']}/Readers")
        if not assigned:
            readers = [r for r in self._list(f"/api/AccessPrivilegeGroups/AvailableReaders/{self.partition_id}")
                       if int(r.get("DoorId") or 0) == int(door_id)]
            if not readers:
                raise HartmannError(f"Door {door_id} has no readers in this partition")
            tz = self._always_tz_id()
            for r in readers:
                self._request("PUT", f"/api/AccessPrivilegeGroups/{apg['Id']}/Readers/{r['Id']}/{tz}", json={})
        self._group_cache[door_id] = apg["Id"]
        return apg["Id"]

    # ── panel users (EC- only) ─────────────────────────────────────────────
    def _find_user(self, label, external_user_id=None):
        if external_user_id:
            try:
                u = self._request("GET", f"/api/Users/{external_user_id}")
            except HartmannError as e:
                if e.status != 404:
                    raise
                u = None
            if u and str(u.get("FirstName") or "").strip() == label:
                return u
            if u:
                raise HartmannError(f"Panel user #{external_user_id} is not {label}; refusing to touch it")
        for u in self._list("/api/Users", {"PartitionId": self.partition_id}):
            if str(u.get("FirstName") or "").strip() == label:
                return u
        return None

    def _delete_user(self, user):
        label = str(user.get("FirstName") or "")
        if not label.startswith(LABEL_PREFIX):
            raise HartmannError(f"Refusing to delete panel user {label!r}: not created by EstateCore")
        try:
            self._request("DELETE", f"/api/Users/{user['Id']}", params={"forceDelete": "true"})
        except HartmannError as e:
            if e.status == 404:
                return
            try:
                self._request("GET", f"/api/Users/{user['Id']}")
            except HartmannError as ge:
                if ge.status == 404:
                    return
            raise

    def upsert_code(self, label, tenant_name, code, door_ids, valid_from, valid_until, external_user_id=None):
        """Put the tenant's code on every listed door. Replaces any previous EC user for this code, so a
        changed code's old PIN stops working in the same operation. Returns the panel user id."""
        if not label.startswith(LABEL_PREFIX):
            raise HartmannError("Bad label")
        if not door_ids:
            raise HartmannError("No Hartmann doors are configured for this property in EstateCore")
        doors = {d["id"]: d["name"] for d in self.list_doors()}
        apg_ids = [self._ensure_door_group(int(d), doors.get(int(d))) for d in door_ids]
        old = self._find_user(label, external_user_id)
        if old:
            self._delete_user(old)
        security_level = 1
        try:
            levels = self._list("/api/SecurityLevels", {"PerPage": 100})
            if levels:
                security_level = levels[0]["Id"]
        except HartmannError:
            pass
        user = self._request("POST", "/api/Users", json={
            "FirstName": label[:60], "LastName": (tenant_name or "Tenant")[:60],
            "SecurityLevelId": security_level, "Partitions": [self.partition_id], "AccessGroups": [],
            "IsMaster": False, "IsSupervisor": False, "IsSecurity": False,
            "FirstCardInEnabled": False, "HandicapOpener": False, "CanTripleSwipe": False,
            "StartedOn": _hartmann_utc(valid_from) or _hartmann_utc(datetime.now(timezone.utc).isoformat()),
            "ExpiresOn": _hartmann_utc(valid_until) or "2099-12-31T23:59:59Z",
        })
        user_id = (user or {}).get("Id")
        if not user_id:
            raise HartmannError("Protector.Net did not return a user id")
        check = self._request("GET", f"/api/Users/{user_id}")
        if not check or str(check.get("FirstName") or "").strip() != label:
            raise HartmannError("Protector.Net answered with a different user than the one just created; "
                                "nothing was given to that user")
        try:
            self._request("POST", f"/api/Users/{user_id}/Credentials", json={
                "Name": f"PIN-{label}"[:60], "CredentialType": "PinOnly", "SiteCode": 0, "CardNumber": 0,
                "PinNumber": int(code)})
        except HartmannError as e:
            self._delete_user({"Id": user_id, "FirstName": label})
            if e.status and 400 <= e.status < 500:
                # Protector.Net rejects a PIN another panel user already holds.
                raise HartmannError("That PIN is already used on the panel", status=e.status, pin_conflict=True)
            raise
        try:
            for apg in apg_ids:
                self._request("PUT", f"/api/AccessPrivilegeGroups/{apg}/Users/{user_id}", json={})
        except HartmannError:
            self._delete_user({"Id": user_id, "FirstName": label})
            raise
        return str(user_id)

    def revoke_code(self, label, external_user_id=None):
        """Remove the EC user so the code stops working everywhere. Missing user = already revoked."""
        if not label.startswith(LABEL_PREFIX):
            raise HartmannError("Bad label")
        user = self._find_user(label, external_user_id)
        if user:
            self._delete_user(user)

    def pulse_door(self, door_id):
        self._request("POST", "/api/PanelCommands/PulseDoor", json={"DoorIds": [int(door_id)]})
