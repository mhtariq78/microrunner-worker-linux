# Enrollment Connection lifecycle review (23 Dec 2026)

Operator decision: one profile owned by existing Settings; retire duplicate Connection editor. Keep existing worker ID, valid enrollment/lease, service agreements, channel configuration and job dispatch intact. Kamaji Admin must retain its present Worker List with a per-row pending type badge and a single Connection & Lease modal, including new/relink/renewal approval. Technical signing evidence lives in Diagnostics.

## First compatible UI change
- Connection reads the private saved Settings snapshot, never writes the profile; only allow known public profile fields. Re-read on send; incomplete saved profile cannot start a request. Edit Profile opens the existing Settings pane.
- Native local Connection no longer shows the alternative duplicate legacy form. Current lease request fields remain until the integrated Kamaji modal supports authorization on first enrollment. Keep native/HTTPS privilege split; no approval controls on browser fallback.
- Pending approval checks continue on explicit transient busy/service-unavailable responses; no automatic retry of code, rejection, or expiry. This UI retry is a bridge, not the final daemon lifecycle.
- Local Node profile tests 3/3; isolated Vite build and headless native Connection smoke passed, including one Busy response followed by automatic accepted check-in, saved profile in Settings, no duplicate form and no external requests. No production guest/lease/credentials/policy changed.

## Next reviewed stages
1. Durable device-side background single-flight controller: preserve pending attempt, use normal broker, CAS state before commit, don't hold state lock during TLS. Persist the accepted credential atomically before heartbeat; reconnect automatically independent of UI.
2. Separate authorized lease expiry from transport credential expiry without invalidating existing IDs or extending a previous approved lease; migrate current old records exactly, sustain authenticated rotation inside approved duration. Expired authorization needs explicit decision, revoked denies. Existing old worker and new worker endpoints tested in parallel.
3. Unified Kamaji per-worker modal and pending badge on existing list; one owner-only revision-bound approval action; preserve separate workload qualification and agreement consent. Remove retired duplicate registration/lease panels only when replacement paths fully verified.
4. Windows equivalent single persisted profile; shared contract for Pi; closed UI, dropped responses, concurrent heartbeat, offline expiry, rejection, revocation and migration tests before live rollout.

Current live Debian test recovery was an expressly authorized one-time normal broker relink at boot, not a production workaround or new permanent permission. Keep its restored claim and current grant unchanged while reviewing.

## Background claim and heartbeat review
The approved local request is now handled with a snapshot under the existing protected state lock, TLS outside it, and compare-and-swap before any session/attempt write. A credential already issued for the matching identity is atomically saved before heartbeat; a lost heartbeat does not lose the credential. Heartbeat itself no longer holds the enrollment lock during HTTPS, and it refuses to report stale success if a credential changed. Existing sessions with no pending request are never replaced. The standard control service can finish a previously verified pending request independently of the desktop; its old-package fallback still uses the existing heartbeat path. No email, key creation, lease extension, grant, or approval is initiated by the daemon.
Local tests: 16 enrollment broker and 6 persistent control tests passed, covering contention, same-ID relink, response loss, stale CAS, no new identity and existing-session preservation. The actual preview VM uses a special legacy monitor; do not deploy the standard service until its exact live source is reconciled and its existing lease is preserved.
