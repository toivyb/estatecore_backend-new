# EstateCore

Property management platform: Flask API (`estatecore_backend/`) + React Native mobile app (`mobile/`),
with an on-site camera connector (`connector/`). A separate web frontend lives in `estatecore_frontend/`
(not part of the Flask deployment described here).

## What exists

| Area | Status |
|---|---|
| Auth (JWT), roles, per-organisation data isolation | Implemented, covered by tests |
| Properties, tenants, leases, invoices, maintenance (with photos) | Implemented |
| Rent payments: each client's own Stripe account (Connect, Stripe-managed risk) + platform fee; card checkout, saved card/bank autopay; cash/cheque/bank recorded by staff only | Implemented, tested (not run against live Stripe) |
| Dashboard, reports (CSV/PDF), notifications, broadcasts | Implemented |
| HOA: members, dues, assessments, violations/fines, notices/meetings, architectural requests | Implemented. Dues are recorded by an admin; no online HOA card payment yet |
| Camera events: connector push API, severity rules, admin notifications, offline detection | Implemented and tested server-side. Connector adapters (Hikvision, webhook, RTSP) are **not validated against real devices** |
| AI: rent-delay classifier, maintenance forecast, billing anomalies | Real scikit-learn models, trained on your data, only activated if they beat a baseline. Needs history (150+ resolved invoices etc.) |
| AI: lease score, asset health, utility forecast, renewal | Rule-based scoring, not machine learning |
| Gate access / LPR | Plate check per gate (each reader has its own key). Reads without a confidence never open. Overdue rent: alert + log by default; refusal only on garage/amenity gates the landlord opts in. The on-site connector does **not** pulse Hartmann doors yet (pilot only) |

## Not done / known limits

- No video storage or live view. Camera integration is event-only (snapshot + optional clip link).
- Package-theft and break-in alerts are rules on top of camera events (see `camera_routes.classify`), not a vision model run by this server.
- Utility forecast has no data source in this repo.
- Load, penetration and real-device testing have not been done. Treat as pre-production until you have run it with real data.
- Demo-credential files were removed from the working tree, but they remain in git history. Rotate any credential that was ever used outside a throwaway database, and create your first admin with `scripts/create_super_admin.py` (password from env/prompt, 12+ characters).

## Requirements

Python 3.11 or newer (CI runs 3.11 and 3.12), Node 20+ for the app build.

## Run locally

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt            # add requirements-ai.txt only for the optional vision extras
export FLASK_ENV=development
flask --app wsgi db upgrade                # or let the dev server create tables
python scripts/create_super_admin.py       # prompts for email + password (12+ chars)
python wsgi.py
```

Tests: `pip install pytest && python -m pytest tests -q`

## Production configuration (required env vars)

`FLASK_ENV=production`, `SECRET_KEY`, `JWT_SECRET_KEY` (same value for any sub-service that validates tokens),
`DATABASE_URL`, `CORS_ORIGINS`.

Payments (Stripe Connect — rent settles to each landlord's own Stripe account, never to yours):
`STRIPE_SECRET_KEY`, `STRIPE_CONNECT_WEBHOOK_SECRET` (endpoint `/payments/connect/webhook`, "Events on Connected accounts"),
`STRIPE_WEBHOOK_SECRET` (platform endpoint `/payments/webhook`; it never marks rent paid), optional `PLATFORM_FEE_PERCENT`.
A landlord must finish `POST /payments/connect/onboard` before tenants can pay by card; until `charges_enabled` the checkout returns 409.

LPR gate/plate endpoints: `LPR_API_KEY` is **required** and sent as the `X-LPR-Key` header; with no key set the endpoints refuse every request
(`LPR_ALLOW_INSECURE=1` opens them only when `FLASK_ENV=development`).

Sessions: access tokens last `ACCESS_TOKEN_MINUTES` (default 30); the app renews them with a rotating refresh token valid `REFRESH_TOKEN_DAYS` (default 30);
`/auth/logout` revokes both. Uploaded photos are only reachable through signed links that expire after `UPLOAD_URL_TTL` seconds (default 900).

Gate: `/access/check` requires `GATE_API_KEY` (header `X-Gate-Key`) or an admin login. Access is granted only to a tenant with an active lease
and no invoice overdue beyond `GATE_GRACE_DAYS` (default 5). Duplicate or unknown plates are denied.
Background jobs: only one process per host runs them (file-lock election). `RUN_SCHEDULER=0` disables them on a web-only host, `=1` forces them on a dedicated worker.
Run jobs on ONE host only if you scale out. `REDIS_URL` is required in production.
Photos: set `S3_BUCKET` (+ `S3_ENDPOINT_URL` for R2/B2, and AWS credentials) so uploads persist; otherwise they go to `UPLOAD_FOLDER` on local disk.
Email (password reset): `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM`, and `APP_URL` for the link. Five failed logins lock an account for 15 minutes.

Side by side with another platform (Rent Manager, AppFolio, ...): see `docs/INTEGRATIONS.md` (shadow mode + read-only mirror via CSV or API).

Mobile: set `EXPO_PUBLIC_API_URL` (see `mobile/.env.example`) before `expo start`/build — there is no default URL.
Recommended: `REDIS_URL` (shared rate limits), `UPLOAD_FOLDER` + `UPLOAD_BASE_URL` (persistent storage for photos),
`ML_MODEL_DIR` (persistent volume for trained models), `CAMERA_TZ` (default `America/New_York`),
`SENTRY_DSN`. The app refuses to start in production without the secrets above.

Run migrations on deploy: `flask --app wsgi db upgrade` (migration `0003` assigns all legacy rows to a
default organisation; split them across orgs afterwards if you host several).

## Camera integration

See `docs/CAMERA_INTEGRATION.md`.
