# Running EstateCore side by side with Rent Manager, AppFolio and others

The client keeps their current platform. EstateCore mirrors its data **read-only, one way**; nothing is ever written
back, so there is no risk to the live books. Re-running an import or sync updates existing rows (matched by the other
platform's ids) and never duplicates.

## 1. Switch the organization to shadow mode

`PUT /integrations/mode {"mode": "shadow"}`

In shadow mode EstateCore will not apply late fees, create invoices, record payments, or take card payments
(each returns 409 `SHADOW_MODE`). Reads, reports, AI insights, camera/security and the maintenance views all work.
Flip to `primary` when the client decides to move over.

## 2. Bring the data in

| Path | Works today | Notes |
|---|---|---|
| **CSV / exports** (any platform) | Yes, tested | Upload an exported rent roll in one file, or entity files. Header names are matched by synonym (`Lease From`, `Start Date`, `lease_start` all work). Add `dry_run=true` to preview, `column_map` JSON to override. |
| **Rent Manager Web API** | Preset written, **not tested against a live account** | Customers create their own scoped API user. Field-level docs sit behind a Rent Manager login, so default paths/fields may need overriding in the connection config. |
| **AppFolio Stack API** | Preset written, **not tested** | Access is partner-gated (AppFolio approval; reportedly a unit minimum). Until then use AppFolio's report exports + CSV import. |
| **Any other REST API** (Rentvine, Rentec, Buildium...) | Generic adapter | Supply `base_url`, auth, `resources` with paths and field maps. https only. |

Always run `POST /integrations/<id>/test` first: it logs in, pulls one page per resource and writes nothing.

### CSV quick start
```
curl -H "Authorization: Bearer $TOKEN" -F file=@rent_roll.csv -F source=appfolio -F dry_run=true \
     $API/integrations/import/rent-roll          # preview
curl ... (without dry_run)                        # import
curl ... -F file=@tenants.csv  $API/integrations/import/tenants
# also: properties, leases, invoices, payments, maintenance
```
Order matters for entity files: properties, tenants, leases, then invoices/payments/maintenance (they link by the
other platform's ids). Use the same `source` value each time so ids resolve.

### Scheduled sync (API connections)
`POST /integrations/connect {"provider": "rentmanager", "config": {...}, "sync_minutes": 60}` (15 minutes minimum).
A background job syncs due connections; `GET /integrations/runs` shows results and errors. Credentials are encrypted
at rest (`INTEGRATION_ENC_KEY`, a Fernet key; otherwise derived from `SECRET_KEY`).

## What the mirror does and does not do
- Imported tenants have **no login** (placeholder email, no password) until you invite them, so nobody is contacted by accident.
- A tenant whose email already belongs to another account is imported with a placeholder email, never merged.
- Deleted/ended records upstream are not deleted here; ended leases are marked inactive on the next sync that reports them.
- It is a snapshot sync, not real time: freshness equals the sync interval (or the last CSV).
- Ledgers, owner statements, documents and vendors are not mirrored.
