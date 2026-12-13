# Camera integration

Video never leaves the client's site. A small **connector** runs on a PC at each location, reads events from
the cameras/recorder on the local network, and pushes events to EstateCore.

## Setup per location

1. As an admin, `POST /camera/connectors {"property_id": N, "name": "Lobby PC"}`. The response contains
   `api_key` **once**; only a hash is stored. Revoke with `DELETE /camera/connectors/<id>`.
2. Copy `connector/config.example.json` to `config.json` on the client PC, fill in the key, server URL and sources.
3. `pip install requests` (plus `opencv-python ultralytics` for the `rtsp` person detector) and run
   `python connector/estate_connector.py config.json` (install as a service/scheduled task).
4. Cameras auto-register on first event. In the app/API, set each camera's `zone_type`
   (`package_area`, `entrance`, `perimeter`, `general`) and a friendly name/location via `PATCH /camera/cameras/<id>`.

## Sources

| Source | How | Notes |
|---|---|---|
| `hikvision` | ISAPI alertStream (digest auth) | Maps VMD, line/field detection, tamper, video loss, object left/removed. Parser unit-tested on sample XML; verify per firmware |
| `webhook` | Local HTTP listener | Point DW Spectrum / Axis / other VMS "HTTP request" actions at `http://<pc>:8099/event?camera=<id>&kind=<kind>&token=<t>` |
| `rtsp` | Any RTSP/ONVIF camera | Frame-difference motion; optional YOLO person detection. Needs CPU/GPU on the PC |

## Event API (connector key in `X-Connector-Key`)

`POST /camera/events` `{camera_id, kind, confidence?, occurred_at?, snapshot_b64? (JPEG <=1.5MB), clip_url?, event_id?}`
`POST /camera/heartbeat` `{cameras: [{camera_id, online}]}` (cameras silent for 10 minutes are flagged offline).

`kind`: person, vehicle, motion, intrusion, package_left, package_removed, tamper, offline, online, other.

## Severity rules (`camera_routes.classify`)

- High: intrusion, tamper, package_removed ("possible theft, review the clip"), person after hours in a package area, entrance or perimeter.
- Medium: person after hours elsewhere, vehicle at perimeter after hours, camera offline.
- Low: everything else (stored, no notification). After hours = 22:00-06:00 in `CAMERA_TZ`.
- High and medium events notify the organisation's admins.

## Honest limits

- `package_removed` / `package_left` need a recorder or camera that emits them (some "abandoned/missing object" rules do), or custom logic in the connector. A removed package is **not** proof of theft: the resident may have collected it.
- Expect tuning per camera to control false alarms. Broken-property detection is not implemented.
