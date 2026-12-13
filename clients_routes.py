"""Clients (customer organisations) for the platform operator.

A client is an Organization. Only the platform admin can list or add clients; each client has an account owner
(role 'super_admin') who then sees only that client's own data. The operator can add and edit a client's
properties and tenants by passing client_id to the normal /properties and /tenants endpoints.
"""
from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from audit import audit
from decorators import get_current_user, require_roles
from extensions import db
from models import Lease, Organization, Property, Unit, User

clients_bp = Blueprint("clients", __name__)


def _owner_dict(u):
    return {"id": u.id, "name": u.name, "email": u.email, "is_active": u.is_active is not False}


def _summary(org):
    owners = User.query.filter_by(org_id=org.id, role="super_admin").order_by(User.id).all()
    return {"id": org.id, "name": org.name, "operating_mode": org.operating_mode or "primary",
            "created_at": org.created_at.isoformat() if org.created_at else None,
            "properties": Property.query.filter_by(org_id=org.id).count(),
            "tenants": User.query.filter_by(org_id=org.id, role="tenant").count(),
            "owners": [_owner_dict(o) for o in owners]}


@clients_bp.route("/clients", methods=["GET"])
@jwt_required()
@require_roles("platform_admin")
def list_clients():
    return jsonify([_summary(o) for o in Organization.query.order_by(Organization.name).all()])


@clients_bp.route("/clients", methods=["POST"])
@jwt_required()
@require_roles("platform_admin")
def create_client():
    me = get_current_user()
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Client name is required"}), 400
    owner_email = (data.get("owner_email") or "").strip().lower()
    owner_name = (data.get("owner_name") or "").strip() or name
    owner_password = data.get("owner_password") or ""
    if owner_email:
        if "@" not in owner_email:
            return jsonify({"error": "Owner email is not valid"}), 400
        if len(owner_password) < 12:
            return jsonify({"error": "Owner password must be at least 12 characters"}), 400
        if User.query.filter(db.func.lower(User.email) == owner_email).first():
            return jsonify({"error": "That email already has a login", "code": "EMAIL_TAKEN"}), 409
    org = Organization(name=name[:120])
    db.session.add(org)
    db.session.flush()
    if owner_email:
        owner = User(name=owner_name[:120], email=owner_email, role="super_admin", org_id=org.id, is_active=True)
        owner.set_password(owner_password)
        db.session.add(owner)
    audit(me, "client.create", "organization", org.id, org_id=org.id, name=name)
    db.session.commit()
    return jsonify(_summary(org)), 201


@clients_bp.route("/clients/<int:cid>", methods=["GET"])
@jwt_required()
@require_roles("platform_admin")
def get_client(cid):
    org = Organization.query.get_or_404(cid)
    props = Property.query.filter_by(org_id=cid).order_by(Property.name).all()
    tenants = User.query.filter_by(org_id=cid, role="tenant").order_by(User.name).all()
    leases = {}
    for l in Lease.query.filter(Lease.org_id == cid, Lease.status.in_(["active", "pending_signature"])).order_by(Lease.id).all():
        leases[l.tenant_id] = l
    pname = {p.id: p.name for p in props}
    from rent_status import tenant_rent_summary
    out_tenants = []
    for t in tenants:
        l = leases.get(t.id)
        r = tenant_rent_summary(t.id)
        out_tenants.append({"id": t.id, "name": t.name, "email": t.email, "phone": t.phone,
                            "property_id": l.property_id if l else None,
                            "property_name": pname.get(l.property_id) if l else None,
                            "unit_number": l.unit_number if l else None,
                            "monthly_rent": l.monthly_rent if l else None,
                            "lease_status": l.status if l else None,
                            "rent_status": r["rent_status"], "balance": r["balance"]})
    out_props = []
    for p in props:
        inside = [t for t in out_tenants if t["property_id"] == p.id]
        inside.sort(key=lambda t: (0, int(t["unit_number"])) if (t["unit_number"] or "").isdigit() else (1, t["unit_number"] or ""))
        out_props.append({"id": p.id, "name": p.name, "address": p.address, "units": p.units,
                          "occupied": sum(1 for t in inside if t["lease_status"] == "active"),
                          "reserved": sum(1 for t in inside if t["lease_status"] == "pending_signature"),
                          "tenants": inside})
    unplaced = [t for t in out_tenants if t["property_id"] is None]
    return jsonify({**_summary(org), "property_list": out_props, "tenant_list": out_tenants,
                    "unassigned_tenants": unplaced})


@clients_bp.route("/clients/<int:cid>", methods=["PUT", "PATCH"])
@jwt_required()
@require_roles("platform_admin")
def update_client(cid):
    me = get_current_user()
    org = Organization.query.get_or_404(cid)
    data = request.get_json() or {}
    if "name" in data:
        name = (data["name"] or "").strip()
        if not name:
            return jsonify({"error": "Client name can't be empty"}), 400
        org.name = name[:120]
    if data.get("owner_password"):
        if len(data["owner_password"]) < 12:
            return jsonify({"error": "Owner password must be at least 12 characters"}), 400
        owner = User.query.filter_by(org_id=cid, role="super_admin").order_by(User.id).first()
        if not owner:
            return jsonify({"error": "This client has no owner login yet"}), 404
        owner.set_password(data["owner_password"])
        owner.token_version = (owner.token_version or 0) + 1          # signs the owner out everywhere
        audit(me, "client.owner_password_reset", "user", owner.id, org_id=cid)
    audit(me, "client.update", "organization", cid, org_id=cid)
    db.session.commit()
    return jsonify(_summary(org))
