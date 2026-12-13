"""Authentication blueprint.

Single login endpoint using flask_jwt_extended (consistent with routes.py and decorators.py).
Returns { "access_token": "..." } on success.
"""
from datetime import datetime, timezone

from flask import Blueprint, request, jsonify
from flask_jwt_extended import (create_access_token, create_refresh_token, decode_token, get_jwt,
                                get_jwt_identity, jwt_required)
from extensions import db
from models import User, RevokedToken

auth_bp = Blueprint("auth", __name__)


def _issue_tokens(user):
    claims = {"role": user.role}   # decorators.py reads the role from the token
    return (create_access_token(identity=str(user.id), additional_claims=claims),
            create_refresh_token(identity=str(user.id), additional_claims=claims))


def _revoke(jti, token_type, exp):
    if jti and not RevokedToken.query.filter_by(jti=jti).first():
        db.session.add(RevokedToken(jti=jti, token_type=token_type,
                                    expires_at=datetime.fromtimestamp(exp, tz=timezone.utc).replace(tzinfo=None)))


def _purge_expired():
    RevokedToken.query.filter(RevokedToken.expires_at < datetime.utcnow()).delete()


def _user_dict(user):
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role}


@auth_bp.route("/auth/login", methods=["POST"])
def login():
    # Rate limiting (10/min per IP) is applied to this view in create_app().
    data = request.get_json() or {}
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Invalid credentials"}), 401

    access, refresh = _issue_tokens(user)
    return jsonify({
        "access_token": access,
        "refresh_token": refresh,
        "token": access,            # backwards compat alias
        "user": _user_dict(user),
    })


@auth_bp.route("/auth/refresh", methods=["POST"])
@jwt_required(refresh=True)
def refresh():
    """Exchange a refresh token for a new access + refresh pair (rotation: the old one is revoked).
    The role is re-read from the database, so demotions take effect at the next refresh."""
    claims = get_jwt()
    user = User.query.get(int(get_jwt_identity()))
    if not user:
        return jsonify({"error": "User not found"}), 401
    _revoke(claims["jti"], "refresh", claims["exp"])
    _purge_expired()
    access, new_refresh = _issue_tokens(user)
    db.session.commit()
    return jsonify({"access_token": access, "refresh_token": new_refresh, "token": access, "user": _user_dict(user)})


@auth_bp.route("/auth/logout", methods=["POST"])
@jwt_required()
def logout():
    """Revoke the presented access token and, if supplied, the refresh token ({"refresh_token": "..."})."""
    claims = get_jwt()
    _revoke(claims["jti"], "access", claims["exp"])
    supplied = (request.get_json(silent=True) or {}).get("refresh_token")
    if supplied:
        try:
            rt = decode_token(supplied)
            if rt.get("type") == "refresh" and rt.get("sub") == claims.get("sub"):
                _revoke(rt["jti"], "refresh", rt["exp"])
        except Exception:
            pass  # an invalid/expired refresh token needs no revoking
    db.session.commit()
    return jsonify({"msg": "Logged out"})


@auth_bp.route("/auth/me", methods=["GET"])
@jwt_required()
def me():
    user_id = get_jwt_identity()
    user = User.query.get(int(user_id))
    if not user:
        return jsonify({"error": "User not found"}), 404
    return jsonify({
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
    })
