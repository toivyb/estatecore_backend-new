"""On-site connector Hartmann client against a mocked Protector.Net (no panel needed)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "connector"))
import hartmann  # noqa: E402


class FakePanel(hartmann.HartmannClient):
    def __init__(self):
        self.partition_id = 1
        self._group_cache = {}
        self.users = {}
        self.next = 100
        self.pin_taken = False

    def _list(self, path, params=None):
        if path == "/api/doors":
            return [{"Id": 6, "Name": "Front"}]
        if path == "/api/AccessPrivilegeGroups":
            return [{"Id": 9, "Name": "EstateCore - Front"}]
        if path.endswith("/Readers"):
            return [{"Id": 1}]
        if path == "/api/Users":
            return list(self.users.values())
        if path == "/api/SecurityLevels":
            return [{"Id": 1}]
        return []

    def _request(self, method, path, json=None, params=None):
        if method == "POST" and path == "/api/Users":
            self.next += 1
            u = {"Id": self.next, "FirstName": json["FirstName"]}
            self.users[self.next] = u
            return u
        if method == "GET" and path.startswith("/api/Users/"):
            uid = int(path.split("/")[-1])
            if uid in self.users:
                return self.users[uid]
            raise hartmann.HartmannError("not found", status=404)
        if method == "POST" and path.endswith("/Credentials"):
            if self.pin_taken:
                raise hartmann.HartmannError("duplicate PIN", status=400)
            assert json["CredentialType"] == "PinOnly" and json["PinNumber"] == 7391
            return {}
        if method == "DELETE":
            self.users.pop(int(path.split("/")[-1]), None)
            return {}
        return {}


def test_upsert_conflict_revoke_and_safety():
    c = FakePanel()
    uid = c.upsert_code("EC-5", "Tenant A", "7391", [6], "2026-12-18T00:00:00Z", None)
    assert uid == "101"
    c.pin_taken = True
    try:
        c.upsert_code("EC-6", "Tenant B", "7391", [6], None, None)
        raise AssertionError("expected pin conflict")
    except hartmann.HartmannError as e:
        assert e.pin_conflict
    assert 102 not in c.users                      # half-created user cleaned up
    c.revoke_code("EC-5", uid)
    assert 101 not in c.users
    c.revoke_code("EC-5", uid)                     # idempotent
    try:
        c._delete_user({"Id": 1, "FirstName": "Staff"})
        raise AssertionError("expected refusal")
    except hartmann.HartmannError:
        pass
