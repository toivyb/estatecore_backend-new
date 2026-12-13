"""Private file serving via short-lived signed URLs.

Files are stored under UPLOAD_FOLDER and referenced in the database by a relative path
(/uploads/<kind>/...). API responses never expose that path directly: they return
signed_url(path), a link carrying an HMAC token that expires (UPLOAD_URL_TTL seconds, default 900).
Only callers who passed the normal authenticated, org-scoped list/detail endpoints ever receive a
token, and a leaked link stops working when it expires.
"""
import os

from flask import Blueprint, abort, current_app, request, send_from_directory
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

uploads_bp = Blueprint("uploads", __name__)
_PREFIX = "/uploads/"


MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "10")) * 1024 * 1024     # start-up value; see max_upload_bytes()


def max_upload_bytes():
    """Largest upload allowed right now (Server settings in the app, else .env, else 10 MB)."""
    import platform_config as pc
    if pc.source("MAX_UPLOAD_MB") == "app":
        return pc.get_int("MAX_UPLOAD_MB") * 1024 * 1024
    return MAX_UPLOAD_BYTES

_SIGNATURES = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"), (b"GIF87a", ".gif"), (b"GIF89a", ".gif"))


def sniff_image(data):
    """Return the file extension for a real JPEG/PNG/GIF/WebP, judged by CONTENT (never the filename)."""
    for sig, ext in _SIGNATURES:
        if data.startswith(sig):
            return ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def sniff_document(data):
    """'.pdf' for a real PDF, or the image extension for a scan/photo of a signed page; None if neither."""
    if data[:5] == b"%PDF-":
        return ".pdf"
    return sniff_image(data)


_CTYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}


def _s3():
    """Lazy S3-compatible client (AWS S3, Cloudflare R2, Backblaze B2...) when S3_BUCKET is set."""
    bucket = os.environ.get("S3_BUCKET")
    if not bucket:
        return None, None
    import boto3
    kw = {}
    if os.environ.get("S3_ENDPOINT_URL"):
        kw["endpoint_url"] = os.environ["S3_ENDPOINT_URL"]
    return boto3.client("s3", **kw), bucket


def save_bytes(rel, data):
    """Persist bytes under the relative path `rel` (e.g. 'maintenance/3_ab.jpg') on disk or in S3."""
    client, bucket = _s3()
    if client:
        client.put_object(Bucket=bucket, Key=rel, Body=data, ContentType=_CTYPES.get("." + rel.rsplit(".", 1)[-1], "application/octet-stream"))
        return
    path = os.path.join(upload_root(), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def upload_root():
    return os.environ.get("UPLOAD_FOLDER", os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads"))


def _ttl():
    return int(os.environ.get("UPLOAD_URL_TTL", "900"))


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="estatecore-upload")


def relative_path(stored):
    """'https://api/uploads/camera/1/a.jpg' or '/uploads/camera/1/a.jpg' -> 'camera/1/a.jpg' (else None)."""
    if not stored:
        return None
    idx = stored.find(_PREFIX)
    return stored[idx + len(_PREFIX):] if idx != -1 else None


def signed_url(stored):
    """Signed, expiring URL for one of our files; external URLs pass through; None stays None."""
    rel = relative_path(stored)
    if rel is None:
        return stored
    base = os.environ.get("UPLOAD_BASE_URL", "").rstrip("/")
    return f"{base}{_PREFIX}{rel}?t={_serializer().dumps(rel)}"


def stored_path(kind, *parts):
    return _PREFIX + "/".join((kind,) + parts)


def is_internal(url):
    return bool(url) and _PREFIX in url


@uploads_bp.route("/uploads/<path:filename>")
def serve_upload(filename):
    token = request.args.get("t", "")
    try:
        rel = _serializer().loads(token, max_age=_ttl())
    except (BadSignature, SignatureExpired):
        abort(403)
    if rel != filename:
        abort(403)
    client, bucket = _s3()
    if client:  # private bucket: hand the browser a 60-second presigned link
        from flask import redirect
        return redirect(client.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": filename}, ExpiresIn=60))
    resp = send_from_directory(upload_root(), filename)
    resp.headers["Cache-Control"] = "private, max-age=300"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp
