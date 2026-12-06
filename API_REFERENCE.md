# EstateCore API Reference

Base URL: `https://your-app.onrender.com`

All protected routes require: `Authorization: Bearer <token>`

---

## Authentication

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/auth/login` | None | Login → returns `access_token` |
| GET | `/auth/me` | ✅ | Current user profile |

**Login body:**
```json
{ "email": "user@example.com", "password": "password" }
```
**Login response:**
```json
{ "access_token": "...", "token": "...", "user": { "id": 1, "name": "...", "email": "...", "role": "..." } }
```

---

## Gate Access

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/access/check` | None | Check plate → grant/deny gate |
| GET | `/access-logs` | ✅ | Last 50 access log entries |
| POST | `/access-logs/simulate` | ✅ | Insert a fake log (testing) |
| POST | `/relay/unlock` | ✅ | Manually trigger gate relay |
| GET | `/me` | ✅ | Current user (alias for /auth/me) |

---

## Payments

| Method | Endpoint | Auth | Roles | Description |
|--------|----------|------|-------|-------------|
| GET | `/payments/invoices` | ✅ | all | List invoices (tenant: own only) |
| POST | `/payments/create-checkout-session` | ✅ | all | Create Stripe payment link |
| POST | `/payments/webhook` | None (Stripe sig) | — | Stripe webhook receiver |
| POST | `/payments/record-cash` | ✅ | admin/manager | Record offline cash payment |

---

## AI Endpoints

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/api/ai/lease-score` | ✅ | Score a lease applicant |
| POST | `/api/ai/lease-renewal-suggestion` | ✅ | AI lease renewal recommendation |

**Lease score body:**
```json
{ "income": 75000, "credit_score": 720, "history": "no issues" }
```

---

## Audit

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| POST | `/api/audit/ensure-client-folders/<id>` | ✅ | Create client folder structure |
| POST | `/api/audit/log-feature` | ✅ | Log feature usage event |
| POST | `/api/audit/recompute/<client_id>` | ✅ | Recompute usage analytics |

---

## LPR Events (separate service on port 5001)

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/api/lpr_events` | None | List recent LPR events |
| POST | `/api/lpr_events` | X-LPR-Key | Camera posts plate events |
| GET | `/api/lpr_events/csv` | None | Export events as CSV |

---

## Roles

| Role | Access |
|------|--------|
| `super_admin` | Everything |
| `property_manager` | Properties, tenants, maintenance, payments |
| `property_admin` | Same as manager |
| `tenant` | Own invoices, own maintenance requests |

---

## Health Check

`GET /health` → `{ "status": "ok", "db": true }` — no auth required
