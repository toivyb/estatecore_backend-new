import io
import time

from itsdangerous import URLSafeTimedSerializer


def _upload(client, auth, rid, who="adminA"):
    data = {"photo": (io.BytesIO(b"\xff\xd8\xff\xe0fakejpeg"), "leak.jpg")}
    return client.post(f"/maintenance/{rid}/photos", headers=getattr(auth, who), data=data, content_type="multipart/form-data")


def test_uploads_require_valid_signed_token(client, auth, world):
    r = _upload(client, auth, world["A"]["req"])
    assert r.status_code == 201
    url = r.get_json()["photo_url"]
    assert "?t=" in url
    path = url.split("?")[0]
    assert client.get(path).status_code == 403                      # no token
    assert client.get(path + "?t=garbage").status_code == 403       # bad token
    assert client.get(url).status_code == 200                       # signed link works
    # a valid token for a DIFFERENT file does not unlock this one
    other = URLSafeTimedSerializer(client.application.config["SECRET_KEY"], salt="estatecore-upload").dumps("maintenance/other.jpg")
    assert client.get(path + "?t=" + other).status_code == 403


def test_signed_link_expires(client, auth, world, monkeypatch):
    url = _upload(client, auth, world["A"]["req"]).get_json()["photo_url"]
    monkeypatch.setenv("UPLOAD_URL_TTL", "1")
    time.sleep(2.1)
    assert client.get(url).status_code == 403


def test_list_endpoints_return_signed_urls_only_to_own_org(client, auth, world):
    _upload(client, auth, world["A"]["req"])
    mine = client.get("/maintenance", headers=auth.adminA).get_json()
    item = next(i for i in mine if i["id"] == world["A"]["req"])
    assert "?t=" in item["photo_url"]
    assert all(i["id"] != world["A"]["req"] for i in client.get("/maintenance", headers=auth.adminB).get_json())
    assert _upload(client, auth, world["A"]["req"], who="adminB").status_code in (403, 404)


def test_client_cannot_point_photo_url_at_private_files(client, auth, world):
    A = world["A"]
    r = client.post("/maintenance", headers=auth.adminA, json={
        "property_id": A["prop"], "tenant_id": A["tenant"], "title": "x", "photo_url": "/uploads/camera/2/secret.jpg"})
    assert r.status_code == 201 and r.get_json()["photo_url"] is None
    ok = client.post("/maintenance", headers=auth.adminA, json={
        "property_id": A["prop"], "tenant_id": A["tenant"], "title": "y", "photo_url": "https://example.com/a.jpg"})
    assert ok.get_json()["photo_url"] == "https://example.com/a.jpg"
