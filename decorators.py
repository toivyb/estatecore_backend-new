from functools import wraps
from flask import jsonify
from flask_jwt_extended import verify_jwt_in_request, get_jwt, get_jwt_identity

ADMIN_ROLES = {"super_admin", "property_manager", "property_admin"}


def require_roles(*roles):
    def wrapper(fn):
        @wraps(fn)
        def decorator(*args, **kwargs):
            verify_jwt_in_request()
            claims = get_jwt()
            if claims.get("role") not in roles:
                return jsonify({"msg": "forbidden"}), 403
            return fn(*args, **kwargs)
        return decorator
    return wrapper


# Convenience alias used by some route files
def admin_required(fn):
    """Require any admin role (super_admin, property_manager, property_admin)."""
    return require_roles(*ADMIN_ROLES)(fn)


def get_current_user():
    """Return the User row for the JWT caller, or abort 401."""
    from models import User
    uid = int(get_jwt_identity())
    user = User.query.get(uid)
    if not user:
        from flask import abort
        abort(401)
    return user


def org_scope(query, model, user):
    """
    Apply an org_id filter to *query* unless the caller is super_admin.

    Usage in a route:
        user = get_current_user()
        props = org_scope(Property.query, Property, user).all()
    """
    if user.role == "super_admin":
        return query          # platform-level: sees all orgs
    if user.org_id is None:
        # Non-super-admin with no org is an anomaly — return nothing
        return query.filter(False)
    return query.filter(model.org_id == user.org_id)


def ensure_org(user):
    """Return the caller's org_id, creating a personal organization on first write.

    The first admin is created without an organization; anything they create must belong to
    one, otherwise it would be invisible to everyone else. Only staff roles get one.
    """
    from extensions import db
    from models import Organization
    if user.org_id is None:
        org = Organization(name=f"{(user.name or user.email or 'My')} organization"[:120])
        db.session.add(org)
        db.session.flush()
        user.org_id = org.id
        db.session.commit()
    return user.org_id
