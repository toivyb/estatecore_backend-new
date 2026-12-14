"""Authentication blueprint.

Single login endpoint using flask_jwt_extended (consistent with routes.py and decorators.py).
Returns { "access_token": "..." } on success.
"""
import os
from datetime import datetime, timedelta, timezone

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from flask import Blueprint, request, jsonify
from flask_jwt_extended import (create_access_token, create_refresh_token, decode_token, get_jwt,
                                get_jwt_identity, jwt_required)
from extensions import db
from models import User, RevokedToken, LoginAttempt

auth_bp = Blueprint("auth", __name__)

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
RESET_TTL_SECONDS = 3600
MIN_PASSWORD_LEN = 12


def _reset_serializer():
    from flask import current_app
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="estatecore-pw-reset")


def _pw_fingerprint(user):
    return (user.password_hash or "")[-16:]   # changes when the password changes => a reset link works once


def _valid_new_password(pw):
    if not isinstance(pw, str) or len(pw) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters"
    return None


def _issue_tokens(user):
    claims = {"role": user.role, "tv": user.token_version or 0}   # role + session version are re-checked on every request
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

    # Per-account lockout: 5 failures in 15 minutes locks that email for the rest of the window,
    # whichever IP the tries come from (the 10/min IP limiter alone does not stop a slow guesser).
    window = datetime.utcnow() - timedelta(minutes=LOCKOUT_MINUTES)
    recent = LoginAttempt.query.filter(LoginAttempt.email == email.lower(), LoginAttempt.created_at >= window)
    ok_row = recent.filter_by(success=True).order_by(LoginAttempt.created_at.desc()).first()
    since = recent.filter(LoginAttempt.created_at > ok_row.created_at) if ok_row else recent   # count failures after the last success
    fails = since.filter_by(success=False).order_by(LoginAttempt.created_at.asc()).all()
    if len(fails) >= MAX_FAILED_LOGINS:
        retry = max(int((fails[0].created_at + timedelta(minutes=LOCKOUT_MINUTES) - datetime.utcnow()).total_seconds()), 1)
        resp = jsonify({"error": "Too many failed attempts. Try again later or reset your password.", "code": "ACCOUNT_LOCKED"})
        resp.status_code, resp.headers["Retry-After"] = 429, str(retry)
        return resp

    user = User.query.filter_by(email=email).first()
    ok = bool(user and user.is_active is not False and user.check_password(password))
    from client_ip import client_ip
    db.session.add(LoginAttempt(email=email.lower(), ip=client_ip(), success=ok))
    db.session.commit()
    if not ok:
        return jsonify({"error": "Invalid credentials"}), 401

    access, refresh = _issue_tokens(user)
    return jsonify({
        "access_token": access,
        "refresh_token": refresh,
        "token": access,            # backwards compat alias
        "user": _user_dict(user),
    })


# ── Sign in with Google ───────────────────────────────────────────────────────
# The app shows Google's button; Google hands the browser a signed ID token, which we check here against Google's
# public keys and our OAuth client ID. Only people who already have an EstateCore login (same email) get in:
# Google proves who they are, EstateCore still decides whether they may enter.
GOOGLE_CERTS = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
_google_keys = None


def verify_google_credential(credential, client_id):
    """Return the verified claims of a Google ID token, or raise ValueError with a plain reason."""
    import jwt
    global _google_keys
    if _google_keys is None:
        _google_keys = jwt.PyJWKClient(GOOGLE_CERTS, cache_keys=True, lifespan=3600, timeout=10)
    try:
        key = _google_keys.get_signing_key_from_jwt(credential)
        claims = jwt.decode(credential, key.key, algorithms=["RS256"], audience=client_id,
                            options={"require": ["exp", "iat", "aud", "iss", "sub"]}, leeway=30)
    except jwt.PyJWKClientError:
        raise ValueError("Couldn't reach Google to check the sign-in. Try again in a moment.")
    except (jwt.InvalidTokenError, jwt.PyJWTError, ValueError, TypeError):
        raise ValueError("Google sign-in couldn't be verified. Try again.")
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("Google sign-in couldn't be verified. Try again.")
    if not claims.get("email") or claims.get("email_verified") is not True:
        raise ValueError("That Google account has no verified email address.")
    return claims


@auth_bp.route("/auth/config", methods=["GET"])
def auth_config():
    """Public: which sign-in options the login screen should show."""
    import platform_config
    return jsonify({"google_client_id": platform_config.get("GOOGLE_CLIENT_ID") or None,
                    "signup_open": platform_config.get_yes("SIGNUP_OPEN")})


# Roles whose first Google sign-in may link the account by its (Google-verified) email. Everyone else links Google
# from inside the app, signed in with their password.
GOOGLE_AUTO_LINK_ROLES = ("tenant",)


@auth_bp.route("/auth/google/link", methods=["POST"])
@jwt_required()
def google_link():
    """Tie this login to a Google account (signed in with the password, so it's really them)."""
    import platform_config
    user = User.query.get(int(get_jwt_identity()))
    client_id = platform_config.get("GOOGLE_CLIENT_ID")
    if not user or not client_id:
        return jsonify({"error": "Google sign-in isn't set up on this server"}), 503
    data = request.get_json(silent=True) or {}
    if not user.check_password(data.get("password") or ""):
        return jsonify({"error": "Enter your password to turn on Google sign-in", "code": "PASSWORD_REQUIRED"}), 403
    try:
        claims = verify_google_credential(data.get("credential") or "", client_id)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    sub = str(claims.get("sub") or "")
    other = User.query.filter(User.google_sub == sub, User.id != user.id).first() if sub else None
    if not sub or other:
        return jsonify({"error": "That Google account is already used by another login"}), 409
    user.google_sub = sub
    from audit import audit
    audit(user, "auth.google_linked", "user", user.id, google_email=claims.get("email"))
    db.session.commit()
    return jsonify({"ok": True, "google_email": claims.get("email")})


@auth_bp.route("/auth/google/unlink", methods=["POST"])
@jwt_required()
def google_unlink():
    user = User.query.get(int(get_jwt_identity()))
    user.google_sub = None
    from audit import audit
    audit(user, "auth.google_unlinked", "user", user.id)
    db.session.commit()
    return jsonify({"ok": True})


@auth_bp.route("/auth/google", methods=["POST"])
def google_login():
    # Rate limited like /auth/login (see create_app).
    import platform_config
    from client_ip import client_ip
    client_id = platform_config.get("GOOGLE_CLIENT_ID")
    if not client_id:
        return jsonify({"error": "Google sign-in isn't set up on this server", "code": "GOOGLE_OFF"}), 503
    credential = (request.get_json(silent=True) or {}).get("credential") or ""
    if not credential or len(credential) > 8000:
        return jsonify({"error": "Missing Google sign-in"}), 400
    generic = {"error": "Google sign-in didn't work for this account. Sign in with your email and password, then turn on "
                        "Google sign-in under Change password.", "code": "GOOGLE_NOT_LINKED"}
    try:
        claims = verify_google_credential(credential, client_id)
    except ValueError as e:
        return jsonify({"error": str(e), "code": "GOOGLE_INVALID"}), 401
    email, sub = claims["email"].strip().lower(), str(claims.get("sub") or "")
    if not sub:
        return jsonify(generic), 403
    # The Google account (its permanent id), not just the email, decides who this is: an email that was mistyped,
    # or that Google gave to someone else later, never opens somebody's account.
    user = User.query.filter_by(google_sub=sub).first()
    if user is None:
        user = User.query.filter(db.func.lower(User.email) == email).first()
        if user is not None and (user.google_sub or user.role not in GOOGLE_AUTO_LINK_ROLES):
            # Staff logins (and anything already tied to another Google account) must be linked by their owner while
            # signed in with the password first.
            user = None
        elif user is not None:
            user.google_sub = sub                 # a tenant's first Google sign-in with their verified email
    if not user or user.is_active is False:
        db.session.add(LoginAttempt(email=email, ip=client_ip(), success=False))
        db.session.commit()
        return jsonify(generic), 403            # the same answer whether or not an account exists
    db.session.add(LoginAttempt(email=email, ip=client_ip(), success=True))
    from audit import audit
    audit(user, "auth.google_login", "user", user.id)
    db.session.commit()
    access, refresh_token = _issue_tokens(user)
    return jsonify({"access_token": access, "refresh_token": refresh_token, "token": access, "user": _user_dict(user)})


@auth_bp.route("/auth/refresh", methods=["POST"])
@jwt_required(refresh=True)
def refresh():
    """Exchange a refresh token for a new access + refresh pair (rotation: the old one is revoked).
    The role is re-read from the database, so demotions take effect at the next refresh."""
    claims = get_jwt()
    user = User.query.get(int(get_jwt_identity()))
    if not user or user.is_active is False:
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
        "google_linked": bool(user.google_sub),
    })


@auth_bp.route("/auth/forgot-password", methods=["POST"])
def forgot_password():
    """Always answers 200 so it cannot be used to discover which emails have accounts."""
    from mailer import send_mail
    email = ((request.get_json(silent=True) or {}).get("email") or "").strip()
    user = User.query.filter_by(email=email).first() if email else None
    if user:
        token = _reset_serializer().dumps({"uid": user.id, "fp": _pw_fingerprint(user)})
        base = __import__("platform_config").base_url()
        send_mail(user.email, "Reset your EstateCore password",
                  f"Use this link within 1 hour to choose a new password:\n\n{base}/reset-password?token={token}\n\n"
                  "If you did not ask for this, ignore this email.", org_id=user.org_id)
    return jsonify({"msg": "If that email has an account, a reset link has been sent."})


@auth_bp.route("/auth/reset-password", methods=["POST"])
def reset_password():
    data = request.get_json(silent=True) or {}
    problem = _valid_new_password(data.get("new_password"))
    if problem:
        return jsonify({"error": problem}), 400
    try:
        payload = _reset_serializer().loads(data.get("token") or "", max_age=RESET_TTL_SECONDS)
    except (BadSignature, SignatureExpired):
        return jsonify({"error": "Reset link is invalid or expired"}), 400
    user = User.query.get(payload.get("uid"))
    if not user or payload.get("fp") != _pw_fingerprint(user):
        return jsonify({"error": "Reset link is invalid or expired"}), 400   # already used
    user.set_password(data["new_password"])
    user.token_version = (user.token_version or 0) + 1                    # every existing session and refresh token dies
    LoginAttempt.query.filter_by(email=user.email.lower()).delete()       # lift any lockout
    db.session.commit()
    return jsonify({"msg": "Password updated. Please log in."})


@auth_bp.route("/auth/change-password", methods=["POST"])
@jwt_required()
def change_password():
    data = request.get_json(silent=True) or {}
    user = User.query.get(int(get_jwt_identity()))
    if not user or not user.check_password(data.get("current_password") or ""):
        return jsonify({"error": "Current password is incorrect"}), 403
    problem = _valid_new_password(data.get("new_password"))
    if problem:
        return jsonify({"error": problem}), 400
    user.set_password(data["new_password"])
    user.token_version = (user.token_version or 0) + 1         # signs out every device, not just this one
    _revoke(get_jwt()["jti"], "access", get_jwt()["exp"])
    db.session.commit()
    return jsonify({"msg": "Password changed. Please log in again."})
