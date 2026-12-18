"""Every export button, end to end: mint the one-time link the app mints, then
download it the way the browser does (no Authorization header) and check a real
file comes back. Regression for Dec 18, 2026: exports did nothing on the web
because ReportsScreen gated the download behind Alert.alert buttons, which
are a no-op in the browser build — the tap never reached the server."""
import os
from datetime import date

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# type the app sends -> (filename suffix, content-type fragment, first bytes/text)
EXPORTS = {
    "rentRoll": (".csv", "text/csv", "Tenant,Email"),
    "income": (".csv", "text/csv", "Date,Tenant"),
    "lateFees": (".csv", "text/csv", "Date,Tenant"),
    "pdf": (".pdf", "application/pdf", "%PDF"),
    "bills": (".csv", "text/csv", "Building,Vendor"),
}


@pytest.mark.parametrize("kind", sorted(EXPORTS))
def test_every_export_downloads_a_real_file(client, auth, world, kind):
    suffix, ctype, head = EXPORTS[kind]
    body = {"type": kind}
    if kind == "income":
        body["month"] = date.today().strftime("%Y-%m")
    r = client.post("/reports/link", headers=auth.adminA, json=body)
    assert r.status_code == 200, r.get_data(as_text=True)
    url = r.get_json()["url"]

    dl = client.get(url)  # browser tab: no auth header, only the ?dl= token
    assert dl.status_code == 200, dl.get_data(as_text=True)
    assert ctype in dl.headers["Content-Type"]
    disposition = dl.headers.get("Content-Disposition", "")
    assert "attachment" in disposition and suffix in disposition, disposition
    assert head.encode() in dl.get_data()[:200]


def test_export_tap_is_not_gated_behind_web_noop_alert():
    """The browser build must download on tap: no Alert.alert confirm in the
    export path, and downloads go through the anchor-download helper (a popup
    opened after the async link request gets blocked by the browser)."""
    reports = open(os.path.join(ROOT, "mobile/screens/ReportsScreen.js")).read()
    bills = open(os.path.join(ROOT, "mobile/screens/BillsScreen.js")).read()
    helper = open(os.path.join(ROOT, "mobile/utils/download.js")).read()
    assert "Download Report" not in reports
    assert "openDownload" in reports and "openDownload" in bills
    assert "document.createElement('a')" in helper and "a.download" in helper
