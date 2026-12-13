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
    resp = send_from_directory(upload_root(), filename)
    resp.headers["Cache-Control"] = "private, max-age=300"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp
