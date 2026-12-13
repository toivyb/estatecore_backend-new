"""
Standalone LPR (License Plate Recognition) event receiver.

This runs as a separate process alongside the main EstateCore API.
LPR cameras POST events to this service which stores them and
triggers gate access decisions.

Deploy separately on Render as a second web service if needed,
or run on the same server on a different port (e.g. PORT=5001).
"""
import sys
import os
import csv
import secrets
from io import StringIO
from datetime import datetime

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from extensions import db
from models import LPREvent
from config import Config

app = Flask(__name__)
app.config.from_object(Config)

# LPR service needs its own shared secret for camera auth
LPR_API_KEY = os.environ.get("LPR_API_KEY", "")

if not LPR_API_KEY:
    print("WARNING: LPR_API_KEY is not set; all LPR endpoints will reject requests until it is.")

db.init_app(app)
CORS(app)

with app.app_context():
    db.create_all()


def _check_lpr_key():
    """API-key check for every LPR endpoint. FAILS CLOSED: with no LPR_API_KEY configured nothing
    is accepted (set LPR_ALLOW_INSECURE=1 to run an open service locally, never in production).
    The key is read from the X-LPR-Key header; ?api_key= is accepted only if LPR_ALLOW_QUERY_KEY=1
    (for cameras that cannot set headers) because URLs end up in logs."""
    import hmac
    if not LPR_API_KEY:
        return os.environ.get("LPR_ALLOW_INSECURE") == "1" and os.environ.get("FLASK_ENV") == "development"
    supplied = request.headers.get("X-LPR-Key", "")
    if not supplied and os.environ.get("LPR_ALLOW_QUERY_KEY") == "1":
        supplied = request.args.get("api_key", "")
    return hmac.compare_digest(supplied.encode(), LPR_API_KEY.encode())


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "lpr"})


@app.route("/api/lpr_events", methods=["GET"])
def get_lpr_events():
    if not _check_lpr_key():
        return jsonify({"error": "Unauthorized — missing or invalid X-LPR-Key header"}), 401
    limit = min(int(request.args.get("limit", 200)), 1000)
    events = LPREvent.query.order_by(LPREvent.timestamp.desc()).limit(limit).all()
    return jsonify([{
        "id": ev.id,
        "timestamp": ev.timestamp.strftime("%Y-%m-%d %H:%M:%S") if ev.timestamp else None,
        "plate": ev.plate,
        "camera": ev.camera,
        "confidence": ev.confidence,
        "image_url": ev.image_url,
        "notes": ev.notes,
    } for ev in events])


@app.route("/api/lpr_events/csv", methods=["GET"])
def export_lpr_events_csv():
    if not _check_lpr_key():
        return jsonify({"error": "Unauthorized — missing or invalid X-LPR-Key header"}), 401
    events = LPREvent.query.order_by(LPREvent.timestamp.desc()).limit(1000).all()
    si = StringIO()
    writer = csv.writer(si)
    writer.writerow(["ID", "Timestamp", "Plate", "Camera", "Confidence", "Image URL", "Notes"])
    for ev in events:
        writer.writerow([
            ev.id,
            ev.timestamp.strftime("%Y-%m-%d %H:%M:%S") if ev.timestamp else "",
            ev.plate, ev.camera, ev.confidence, ev.image_url, ev.notes,
        ])
    si.seek(0)
    return send_file(
        si,
        mimetype="text/csv",
        as_attachment=True,
        download_name="lpr_events.csv",
    )


@app.route("/api/lpr_events", methods=["POST"])
def add_lpr_event():
    if not _check_lpr_key():
        return jsonify({"error": "Unauthorized — missing or invalid X-LPR-Key header"}), 401

    data = request.get_json() or {}
    if not data.get("plate"):
        return jsonify({"error": "plate is required"}), 400

    ts = data.get("timestamp")
    try:
        timestamp = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S") if ts else datetime.utcnow()
    except ValueError:
        timestamp = datetime.utcnow()

    event = LPREvent(
        timestamp=timestamp,
        plate=data["plate"].upper().strip(),
        camera=data.get("camera"),
        confidence=data.get("confidence"),
        image_url=data.get("image_url"),
        notes=data.get("notes"),
    )
    db.session.add(event)
    db.session.commit()
    return jsonify({"success": True, "id": event.id}), 201


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    app.run(debug=False, host="0.0.0.0", port=port)
