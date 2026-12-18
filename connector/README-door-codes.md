# Tenant door codes (Hartmann Protector.Net)

Same idea as SpaceCore's connector, inside the EstateCore connector: outbound HTTPS only, no port
forwarding, and the Protector.Net password never leaves the building.

## How it works
1. Tenant picks their own **4-digit** code in EstateCore (admin can also set/reset one per lease).
   Codes can't start with 0 (Hartmann stores PINs as numbers) or be trivial (1234, 1111, …), and no
   two live codes in the same building can match.
2. EstateCore queues an upsert. This connector polls `/door-codes/commands` with the property's
   connector key, creates the `EC-<id>` user in Protector.Net with that PIN on **every Hartmann door
   configured for the property** in EstateCore, lease window as StartedOn/ExpiresOn, and acks.
3. Changing the code replaces the panel user, so the old PIN stops working in the same operation.
   A tenant must re-enter their account password to change it; changes are rate-limited.
4. **Move-out stops the code everywhere**: ending/cancelling/replacing the lease, deactivating the
   tenant login, or the lease end date passing queues a revoke; the connector deletes the `EC-` panel
   user. Revokes retry with backoff until acked — they never expire. The panel also enforces the
   lease-end expiry on its own.
5. If the PIN is already held by a panel user EstateCore doesn't own (e.g. staff), the code is marked
   `conflict` and the tenant is asked to choose another. The connector only ever touches `EC-` users.

Remote unlock pulses work too: put each Hartmann gate's `gk_…` key in `gate_keys`.

## Setup at the building
1. In EstateCore: property → add each Hartmann door as a gate (controller type `hartmann`, door =
   Protector.Net door id) and create a connector for the property (camera connectors screen) to get
   the `ec_…` key. One property = one Protector.Net partition.
2. On the building PC (ideally the Protector.Net server): copy `connector/`, fill `config.json`
   (see `config.example.json` → `hartmann`): Protector.Net URL (usually `https://localhost:11001`),
   a dedicated System Administrator account, partition id, and the certificate SHA-256 fingerprint
   (pinning: a different certificate is refused). `pip install requests`, run
   `python estate_connector.py config.json`.
3. Set a test tenant code and watch it go `pending → active`; try it at the door (keypad: 4 digits,
   plus `#` if the reader needs it — same as SpaceCore/Snyder). Then end the test lease and confirm
   the code stops working. **Warn the client before testing on a real door.**

## Security notes
- The code is stored encrypted in EstateCore, never returned by the API, emailed or logged; it is sent
  only to that property's connector over HTTPS when it must be programmed.
- Protect `config.json` (Protector.Net password + connector keys): admin-only file permissions.
- Not yet validated against a live panel from this codebase — the API calls mirror SpaceCore's
  connector, which is live at Snyder. Pilot on one panel before rolling out.
