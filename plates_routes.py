"""License-plate integration: LPR software/cameras report plates here, EstateCore decides and triggers the door.

Plate sources (your FTP/LPR app, a camera's own ANPR, anything that can POST JSON) authenticate with the
gate's device key (X-Gate-Key). Admins manage guest/vendor and blocked plates per property.
"""
import os
from datetime import datetime

from flask import Blueprint, request, jsonify, abort
from flask_jwt_extended import jwt_required

from access_logic import process_plate, norm_plate, decide
from decorators import admin_required, get_current_user, org_scope
from extensions import db
from gates_routes import _gate_from_key
from models import Property, PlateEntry, PlateRead, User, Lease

plates_bp = Blueprint("plates", __name__)


def _confidence_pct(c):
    try:
        c = float(c)
    except (TypeError, ValueError):
        return None
    return c * 100 if c <= 1.0 else c        # accept 0-1 or 0-100


@plates_bp.route("/lpr/read", methods=["POST"])
def lpr_read():
    """Body: {plate, confidence?, camera?, image_url?}. Header: X-Gate-Key (the gate this camera watches).
    Reads below LPR_MIN_CONFIDENCE (default 70%) are logged but never open anything."""
    gate = _gate_from_key()
    if not gate:
        return jsonify({"access": "denied", "reason": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    plate = norm_plate(data.get("plate"))
    if not plate:
        return jsonify({"access": "denied", "reason": "Plate missing"}), 400
    pct = _confidence_pct(data.get("confidence"))
    minimum = float(os.environ.get("LPR_MIN_CONFIDENCE", "70"))
    if pct is not None and pct < minimum:
        db.session.add(PlateRead(org_id=gate.org_id, property_id=gate.property_id, gate_id=gate.id, plate=plate,
                                 confidence=pct, camera=(data.get("camera") or "")[:120] or None,
                                 decision="denied", reason="Low confidence", opened=False))
        db.session.commit()
        return jsonify({"access": "denied", "reason": "Low confidence read", "opened": False}), 200
    body, code = process_plate(plate, gate=gate, confidence=pct, camera=data.get("camera"), image_url=data.get("image_url"),
                               record_read=True)
    return jsonify(body), code


@plates_bp.route("/lpr/plates", methods=["GET"])
def lpr_plates():
    """For edge devices/software that want to decide locally: the plates that would be let in right now, and the blocked ones."""
    gate = _gate_from_key()
    if not gate:
        return jsonify({"error": "Unauthorized"}), 401
    allow, block = set(), set()
    tenants = User.query.filter(User.role == "tenant", User.org_id == gate.org_id).all()
    for t in tenants:
        pl = norm_plate(t.plate)
        if pl and decide(pl, gate=gate).granted:
            allow.add(pl)
    for e in PlateEntry.query.filter_by(property_id=gate.property_id).all():
        if e.valid_until is None or e.valid_until >= datetime.utcnow():
            (allow if e.kind == "allow" else block).add(e.plate)
    allow -= block
    return jsonify({"gate": gate.name, "allow": sorted(allow), "block": sorted(block)})


def _entry_dict(e):
    return {"id": e.id, "property_id": e.property_id, "plate": e.plate, "label": e.label, "kind": e.kind,
            "valid_until": e.valid_until.isoformat() if e.valid_until else None}


@plates_bp.route("/properties/<int:pid>/plates", methods=["GET"])
@jwt_required()
@admin_required
def list_entries(pid):
    user = get_current_user()
    org_scope(Property.query, Property, user).filter_by(id=pid).first_or_404()
    tenants = []
    leases = Lease.query.filter_by(property_id=pid, is_active=True).all()
    for l in leases:
        t = User.query.get(l.tenant_id)
        if t and t.plate:
            tenants.append({"tenant_id": t.id, "name": t.name, "plate": norm_plate(t.plate), "unit_number": l.unit_number})
    entries = PlateEntry.query.filter_by(property_id=pid).order_by(PlateEntry.kind, PlateEntry.plate).all()
    return jsonify({"tenants": tenants, "entries": [_entry_dict(e) for e in entries]})


@plates_bp.route("/properties/<int:pid>/plates", methods=["POST"])
@jwt_required()
@admin_required
def add_entry(pid):
    """Body: {plate, kind: allow|block, label?, valid_until?: ISO date/time}"""
    user = get_current_user()
    prop = org_scope(Property.query, Property, user).filter_by(id=pid).first_or_404()
    data = request.get_json() or {}
    plate = norm_plate(data.get("plate"))
    if len(plate) < 2:
        return jsonify({"error": "Enter the plate number"}), 400
    kind = data.get("kind") or "allow"
    if kind not in ("allow", "block"):
        return jsonify({"error": "kind must be allow or block"}), 400
    valid_until = None
    if data.get("valid_until"):
        try:
            valid_until = datetime.fromisoformat(str(data["valid_until"]).replace("Z", ""))
        except ValueError:
            return jsonify({"error": "valid_until must be a date like 2027-01-31"}), 400
    existing = PlateEntry.query.filter_by(property_id=pid, plate=plate).first()
    if existing:                                   # re-adding switches the kind/label/expiry instead of failing
        existing.kind, existing.label, existing.valid_until = kind, (data.get("label") or "")[:120] or None, valid_until
        e = existing
    else:
        e = PlateEntry(org_id=prop.org_id, property_id=pid, plate=plate, kind=kind,
                       label=(data.get("label") or "")[:120] or None, valid_until=valid_until)
        db.session.add(e)
    db.session.commit()
    return jsonify(_entry_dict(e)), 201


@plates_bp.route("/plates/<int:eid>", methods=["DELETE"])
@jwt_required()
@admin_required
def delete_entry(eid):
    e = org_scope(PlateEntry.query, PlateEntry, get_current_user()).filter_by(id=eid).first() or abort(404)
    db.session.delete(e)
    db.session.commit()
    return jsonify({"msg": "Removed"})


@plates_bp.route("/lpr/reads", methods=["GET"])
@jwt_required()
@admin_required
def list_reads():
    q = org_scope(PlateRead.query, PlateRead, get_current_user())
    if request.args.get("property_id", type=int):
        q = q.filter_by(property_id=request.args.get("property_id", type=int))
    rows = q.order_by(PlateRead.id.desc()).limit(min(request.args.get("limit", 50, type=int), 200)).all()
    return jsonify([{"id": r.id, "plate": r.plate, "decision": r.decision, "reason": r.reason, "opened": r.opened,
                     "confidence": r.confidence, "camera": r.camera, "gate_id": r.gate_id, "property_id": r.property_id,
                     "read_at": r.read_at.isoformat() + "Z"} for r in rows])
