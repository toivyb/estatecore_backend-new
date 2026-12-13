# Plate reading → door control

EstateCore does not need to read the plate itself. Your LPR software (the FTP/camera app, a camera's own ANPR, anything that can send an HTTP request) reports each plate it reads, and EstateCore decides and opens the door.

```
camera → LPR software ──POST /lpr/read──▶ EstateCore ──queued unlock──▶ on-site connector ──▶ Hartmann panel (door buzzes)
                                              │
                                              └─ or ──HTTP call──▶ relay/controller URL
```

## 1. In the app
1. **Gate Access → Manage gates → + Add.** Pick the property, name the door, choose how it opens (Hartmann panel via the on-site connector, a controller URL, or log-only). Turn on *Open automatically when a plate is approved*.
2. Copy the **device key** shown once (`gk_…`). Each gate has its own key, so a camera can only ever act for its own property.
3. **Gate Access → Plates**: add guests/vendors (let in, optional end date) and blocked plates. Tenant plates come from their profile.

## 2. Make your LPR software call EstateCore
For every plate it reads:

```
POST https://<your-estatecore>/lpr/read
X-Gate-Key: gk_...
Content-Type: application/json

{"plate": "ABC1234", "confidence": 0.97, "camera": "gate-cam-1", "image_url": "https://..."}
```

Response: `{"access": "granted", "opened": true}` or `{"access": "denied", "reason": "Unpaid rent"}`.

Decision order: **blocked plate → tenant** (unique plate, active lease at *this* property, rent not overdue beyond `GATE_GRACE_DAYS`) **→ guest/vendor list**. Anything else is denied.

Safety rules built in:
- reads below `LPR_MIN_CONFIDENCE` (default 70%, accepts 0–1 or 0–100) are logged and never open anything;
- the same plate seen again within `GATE_DEBOUNCE_SECONDS` (default 15) doesn't pulse the door twice;
- a queued unlock the connector doesn't collect within 60 seconds is dropped, so a door never opens late;
- a blocked plate raises a notification to your admins.

`GET /lpr/plates` (same key) returns the plates currently allowed/blocked if you'd rather let the edge device decide locally.

## 3. Hartmann panels (on-site connector)
A panel on a client's network can't be reached from the cloud. The connector at that property polls:

```
GET  /gates/commands            (X-Gate-Key)  → {"commands": [{"id": 7, "panel": "Panel 1", "door": "3", "pulse_seconds": 3}]}
POST /gates/commands/7/ack      (X-Gate-Key)  {"ok": true}   or   {"ok": false, "message": "panel offline"}
```

and performs the Hartmann/Protector.Net door pulse locally. **That last step is the part that talks to Hartmann; reuse the one your SpaceCore connector already has.** EstateCore only queues, expires, logs and reports.

Not verified against real hardware yet: no Hartmann panel, camera or LPR feed was available while building this.
