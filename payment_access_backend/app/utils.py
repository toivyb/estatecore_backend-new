"""
Auth utilities for the payment-access sub-app.
SECURITY FIX: Removed X-User-Email header trust.
All auth now goes through JWT (flask_jwt_extended), same as the main app.
"""
from functools import wraps
from flask import jsonify
from flask_jwt_extended import verify_jwt_in_request, get_jwt


def require_roles(*roles):
    """Decorator: JWT must be valid AND the role claim must be in `roles`."""
    def wrapper(fn):
        @wraps(fn)
        def decorated(*args, **kwargs):
            verify_jwt_in_request()
            claims = get_jwt()
            if claims.get("role") not in roles:
                return jsonify({"error": "Forbidden"}), 403
            return fn(*args, **kwargs)
        return decorated
    return wrapper
