#!/usr/bin/env python3
"""EstateCore on-site connector.

Runs on a PC/mini-box at the client's location. Reads events from the cameras / recorder on the
LOCAL network and pushes small events to EstateCore. Video stays on site.

Sources (enable in config.json):
  hikvision  : Hikvision/HikCentral-style devices via ISAPI /ISAPI/Event/notification/alertStream
  webhook    : local HTTP listener; point DW Spectrum / Axis / any VMS "HTTP request" action at
               http://<this-pc>:8099/event?camera=<id>&kind=<person|motion|intrusion|...>
  rtsp       : any RTSP/ONVIF camera: frame-difference motion, optional YOLO person/package logic
               (needs: pip install opencv-python ultralytics)

config.json example: see connector/config.example.json.   Status: Hikvision parsing and webhook
are unit-tested; real-device behaviour must be validated on site per vendor/firmware.
"""
import base64
import json
import logging
import queue
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import requests
from requests.auth import HTTPDigestAuth

log = logging.getLogger("connector")

# Hikvision eventType -> EstateCore kind
HIK_KIND = {
    "VMD": "motion", "linedetection": "intrusion", "fielddetection": "intrusion",
    "regionEntrance": "person", "regionExiting": "other", "PIR": "motion", "tamperdetection": "tamper",
    "shelteralarm": "tamper", "videoloss": "offline", "ANPR": "vehicle", "facedetection": "person",
    "objectLeft": "package_left", "objectRemoved": "package_removed",   # "abandoned/missing object" rules
}


def parse_hikvision_event(xml_text):
    """Parse one <EventNotificationAlert> XML document -> dict or None (ignores heartbeats/unknowns)."""
    xml_text = re.sub(r'\sxmlns="[^"]+"', "", xml_text, count=1)   # drop default namespace
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    etype = (root.findtext("eventType") or "").strip()
    if not etype or etype == "videoloss" and (root.findtext("eventState") or "") == "inactive":
        return None
    if (root.findtext("eventState") or "active") != "active":
        return None
    kind = HIK_KIND.get(etype)
    if not kind:
        return None
    channel = root.findtext("channelID") or root.findtext("dynChannelID") or "1"
    when = (root.findtext("dateTime") or "").strip()
    try:
        occurred = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except ValueError:
        occurred = datetime.now(timezone.utc).isoformat()
    return {"camera_id": f"ch{channel}", "kind": kind, "occurred_at": occurred,
            "event_id": f"hik-{channel}-{etype}-{when}"}


class Sink:
    """Sends events to EstateCore with a bounded retry queue so a network blip loses nothing."""

    def __init__(self, base_url, key):
        self.url, self.key = base_url.rstrip("/"), key
        self.q = queue.Queue(maxsize=5000)
        threading.Thread(target=self._worker, daemon=True).start()

    def push(self, event):
        try:
            self.q.put_nowait(event)
        except queue.Full:
            log.error("queue full, dropping event %s", event.get("kind"))

    def heartbeat(self, cameras):
        try:
            requests.post(f"{self.url}/camera/heartbeat", json={"cameras": cameras},
                          headers={"X-Connector-Key": self.key}, timeout=15)
        except requests.RequestException as e:
            log.warning("heartbeat failed: %s", e)

    def _worker(self):
        backoff = 1
        while True:
            ev = self.q.get()
            while True:
                try:
                    r = requests.post(f"{self.url}/camera/events", json=ev,
                                      headers={"X-Connector-Key": self.key}, timeout=20)
                    if r.status_code in (200, 201, 202) or 400 <= r.status_code < 500 and r.status_code != 429:
                        if r.status_code >= 400:
                            log.error("rejected (%s): %s", r.status_code, r.text[:200])
                        backoff = 1
                        break
                except requests.RequestException as e:
                    log.warning("send failed: %s", e)
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)


def run_door_codes(cfg, sink):
    """Tenant door codes + Hartmann unlock pulses (config: "hartmann": {...}, optional "gate_keys": [...]).

    Polls EstateCore outbound-only. Codes are applied to Protector.Net and acked; a revoke deletes the
    panel user so a moved-out tenant's code stops working everywhere. Codes are never logged.
    """
    from hartmann import HartmannClient, HartmannError
    hcfg = cfg.get("hartmann") or {}
    client = None
    while True:
        try:
            if client is None:
                client = HartmannClient(hcfg)
            r = requests.get(f"{sink.url}/door-codes/commands", headers={"X-Connector-Key": sink.key}, timeout=20)
            if r.status_code == 401:
                log.error("door codes: connector key rejected by EstateCore")
                time.sleep(60)
                continue
            for cmd in (r.json() or {}).get("commands", []):
                ack = {"ok": False}
                try:
                    if cmd["action"] == "upsert":
                        uid = client.upsert_code(cmd["label"], cmd.get("tenant_name"), cmd["code"],
                                                 [d["door_id"] for d in cmd.get("doors", [])],
                                                 cmd.get("valid_from"), cmd.get("valid_until"),
                                                 cmd.get("external_user_id"))
                        ack = {"ok": True, "external_user_id": uid}
                    elif cmd["action"] == "revoke":
                        client.revoke_code(cmd["label"], cmd.get("external_user_id"))
                        ack = {"ok": True}
                    log.info("door code %s %s done", cmd["action"], cmd["label"])
                except HartmannError as e:
                    ack = {"ok": False, "error": str(e)[:300], "pin_conflict": bool(e.pin_conflict)}
                    log.warning("door code %s %s failed: %s", cmd["action"], cmd["label"], e)
                requests.post(f"{sink.url}/door-codes/commands/{cmd['id']}/ack", json=ack,
                              headers={"X-Connector-Key": sink.key}, timeout=20)
            # Remote unlock pulses queued per gate (X-Gate-Key each)
            for gate_key in cfg.get("gate_keys", []):
                gr = requests.get(f"{sink.url}/gates/commands", headers={"X-Gate-Key": gate_key}, timeout=15)
                for cmd in (gr.json() or {}).get("commands", []) if gr.ok else []:
                    ok, msg = False, ""
                    try:
                        client.pulse_door(cmd["door"])
                        ok = True
                    except (HartmannError, TypeError, ValueError) as e:
                        msg = str(e)[:300]
                    requests.post(f"{sink.url}/gates/commands/{cmd['id']}/ack", json={"ok": ok, "message": msg},
                                  headers={"X-Gate-Key": gate_key}, timeout=15)
        except Exception as e:  # keep the loop alive; EstateCore retries unacked commands
            log.warning("door code sync error: %s", e)
            client = None
        time.sleep(2)


def snapshot_b64(url, auth=None):
    try:
        r = requests.get(url, auth=auth, timeout=10)
        if r.ok and r.content[:3] == b"\xff\xd8\xff" and len(r.content) < 1_400_000:
            return base64.b64encode(r.content).decode()
    except requests.RequestException:
        pass
    return None


# ── Hikvision ISAPI alert stream ─────────────────────────────────────────────
def run_hikvision(cfg, sink):
    auth = HTTPDigestAuth(cfg["user"], cfg["password"])
    url = f"http://{cfg['host']}/ISAPI/Event/notification/alertStream"
    while True:
        try:
            with requests.get(url, auth=auth, stream=True, timeout=(10, 90)) as r:
                r.raise_for_status()
                buf = ""
                for chunk in r.iter_content(chunk_size=1024, decode_unicode=True):
                    buf += chunk if isinstance(chunk, str) else chunk.decode("utf-8", "ignore")
                    while "</EventNotificationAlert>" in buf:
                        doc, buf = buf.split("</EventNotificationAlert>", 1)
                        start = doc.find("<EventNotificationAlert")
                        if start < 0:
                            continue
                        ev = parse_hikvision_event(doc[start:] + "</EventNotificationAlert>")
                        if ev:
                            ch = ev["camera_id"].removeprefix("ch")
                            ev["camera_id"] = f"{cfg.get('name', cfg['host'])}-{ev['camera_id']}"
                            snap = snapshot_b64(f"http://{cfg['host']}/ISAPI/Streaming/channels/{ch}01/picture", auth)
                            if snap:
                                ev["snapshot_b64"] = snap
                            sink.push(ev)
        except requests.RequestException as e:
            log.warning("hikvision %s: %s (retrying)", cfg["host"], e)
            time.sleep(10)


# ── Generic webhook listener (DW Spectrum, Axis, others) ─────────────────────
def make_webhook_handler(sink, token):
    class H(BaseHTTPRequestHandler):
        def _handle(self):
            q = parse_qs(urlparse(self.path).query)
            if token and q.get("token", [""])[0] != token:
                self.send_response(403); self.end_headers(); return
            cam, kind = q.get("camera", [""])[0], q.get("kind", ["motion"])[0]
            if not cam:
                self.send_response(400); self.end_headers(); return
            sink.push({"camera_id": cam, "kind": kind, "camera_name": q.get("name", [None])[0],
                       "event_id": q.get("id", [None])[0]})
            self.send_response(202); self.end_headers()
        do_GET = do_POST = _handle

        def log_message(self, *a):
            pass
    return H


# ── RTSP: motion (+ optional YOLO person) ────────────────────────────────────
def run_rtsp(cfg, sink):
    import cv2
    model = None
    if cfg.get("detect_person"):
        from ultralytics import YOLO
        model = YOLO(cfg.get("model", "yolov8n.pt"))
    cooldown, last = cfg.get("cooldown_seconds", 60), 0
    cam_id = cfg["camera_id"]
    while True:
        cap = cv2.VideoCapture(cfg["url"])
        prev = None
        while cap.isOpened():
            ok, frame = cap.read()
            if not ok:
                break
            for _ in range(cfg.get("skip_frames", 9)):   # analyse ~2-3 fps from a 25 fps stream
                cap.grab()
            gray = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame, (640, 360)), cv2.COLOR_BGR2GRAY), (21, 21), 0)
            moved = False
            if prev is not None:
                diff = cv2.threshold(cv2.absdiff(prev, gray), 25, 255, cv2.THRESH_BINARY)[1]
                moved = (diff > 0).mean() > cfg.get("motion_ratio", 0.01)
            prev = gray
            if moved and time.time() - last > cooldown:
                kind, conf = "motion", None
                if model:
                    res = model(frame, verbose=False)[0]
                    persons = [float(b.conf) for b in res.boxes if int(b.cls) == 0]
                    if persons:
                        kind, conf = "person", max(persons)
                    elif cfg.get("ignore_non_person"):
                        continue
                ok2, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                sink.push({"camera_id": cam_id, "kind": kind, "confidence": conf,
                           "snapshot_b64": base64.b64encode(jpg.tobytes()).decode() if ok2 else None})
                last = time.time()
        cap.release()
        time.sleep(5)


def main(path="config.json"):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = json.load(open(path))
    sink = Sink(cfg["server_url"], cfg["connector_key"])
    if cfg.get("hartmann"):
        threading.Thread(target=run_door_codes, args=(cfg, sink), daemon=True).start()
        log.info("door code sync on (Hartmann Protector.Net)")
    for src in cfg.get("sources", []):
        t = src["type"]
        if t == "hikvision":
            threading.Thread(target=run_hikvision, args=(src, sink), daemon=True).start()
        elif t == "rtsp":
            threading.Thread(target=run_rtsp, args=(src, sink), daemon=True).start()
        elif t == "webhook":
            srv = HTTPServer((src.get("bind", "0.0.0.0"), src.get("port", 8099)), make_webhook_handler(sink, src.get("token", "")))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            log.info("webhook listening on :%s", src.get("port", 8099))
    cams = cfg.get("heartbeat_cameras", [])
    while True:
        if cams:
            sink.heartbeat([{"camera_id": c, "online": True} for c in cams])
        time.sleep(120)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "config.json")
