from functools import wraps
from flask import jsonify
from flask_jwt_extended import verify_jwt_in_request, get_jwt, get_jwt_identity

ADMIN_ROLES = {"platform_admin", "super_admin", "property_manager", "property_admin"}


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
    if not user or user.is_active is False:        # deactivated logins stop working immediately
        from flask import abort
        abort(401)
    return user


MANAGER_ROLES = {"property_manager", "property_admin"}


def allowed_property_ids(user):
    """None = the user may see every property of their organisation; otherwise the list of property ids."""
    if user.role in ("platform_admin", "super_admin") or getattr(user, "all_properties", True) is not False:
        return None
    from models import UserProperty
    return [r.property_id for r in UserProperty.query.filter_by(user_id=user.id).all()]


def visible_property_ids(user):
    """Ids of every property this user may see (org + per-user limits). Empty list = none."""
    from models import Property
    q = Property.query
    if user.role != "platform_admin":
        if not user.org_id:
            return []
        q = q.filter(Property.org_id == user.org_id)
    ids = [p.id for p in q.all()]
    allowed = allowed_property_ids(user)
    return ids if allowed is None else [i for i in ids if i in set(allowed)]


def org_scope(query, model, user):
    """
    Apply an org_id filter to *query* unless the caller is super_admin.

    Usage in a route:
        user = get_current_user()
        props = org_scope(Property.query, Property, user).all()
    """
    if user.role == "platform_admin":
        return query          # platform-level: sees all orgs
    if user.org_id is None:
        # Non-super-admin with no org is an anomaly — return nothing
        return query.filter(False)
    if user.role == "maintenance":               # maintenance logins only see their own jobs (/staff/me/jobs)
        return query.filter(False)
    query = query.filter(model.org_id == user.org_id)
    allowed = allowed_property_ids(user)
    if allowed is not None:                      # a manager limited to certain properties
        from models import Property, User, Lease
        if model is Property:
            query = query.filter(Property.id.in_(allowed))
        elif hasattr(model, "property_id"):
            query = query.filter(model.property_id.in_(allowed))
        elif model is User:                      # tenants: only those living (or reserved) in allowed properties
            tenant_ids = db_session_query_tenants(allowed)
            query = query.filter(User.id.in_(tenant_ids))
    return query


def db_session_query_tenants(property_ids):
    from extensions import db
    from models import Lease
    return db.session.query(Lease.tenant_id).filter(Lease.property_id.in_(property_ids or [-1]),
                                                    Lease.status.in_(["active", "pending_signature"]))


def same_org(user, org_id):
    """True only when the record belongs to the caller's own organisation (the platform admin sees all).
    Deny by default: a caller without an organisation, or a record without one, never matches."""
    if user.role == "platform_admin":
        return True
    return user.org_id is not None and org_id is not None and org_id == user.org_id


def require_property_access(user, property_id):
    """404 unless this user may see that property (used where code fetches a property by id directly)."""
    from flask import abort
    if property_id is None or int(property_id) not in set(visible_property_ids(user)):
        abort(404)


def ensure_org(user, personal=False):
    """Return the caller's org_id, creating a personal organization on first write.

    The platform operator is the exception: once there are clients they must pick one (client_id), so a forgotten
    client_id can't quietly create a stray organization. `personal=True` is for the operator's own settings
    (their e-mail / WhatsApp, used by clients that have none), which do live in an organization of their own.

    The first admin is created without an organization; anything they create must belong to
    one, otherwise it would be invisible to everyone else. Only staff roles get one.
    """
    from extensions import db
    from models import Organization
    if user.org_id is None:
        from flask import abort, jsonify, make_response
        if user.role == "platform_admin" and not personal and Organization.query.count() > 0:
            # once there are clients, the operator works inside one of them: a forgotten client_id must not quietly
            # create a stray organization of their own (only on a brand-new install does the first operator get one)
            abort(make_response(jsonify({"error": "Pick the client this is for", "code": "CLIENT_REQUIRED"}), 400))
        if user.role not in ADMIN_ROLES:
            abort(make_response(jsonify({"error": "Your login isn't part of an organization", "code": "NO_ORG"}), 403))
        org = Organization(name=f"{(user.name or user.email or 'My')} organization"[:120])
        db.session.add(org)
        db.session.flush()
        user.org_id = org.id
        db.session.commit()
    return user.org_id


def acting_org(user, data=None):
    """Organisation a create-call writes into. The platform admin picks a client with client_id; everyone else
    writes into their own organisation."""
    from flask import abort, request
    if user.role == "platform_admin":
        cid = (data or {}).get("client_id") or request.args.get("client_id")
        if cid:
            from models import Organization
            if not str(cid).isdigit() or not Organization.query.get(int(cid)):
                abort(404)
            return int(cid)
    return ensure_org(user)
