# Staged native HTTPS enrollment IPC (schema 1)

Only the packaged native main window registers these four commands. The shared
browser pane does not mount this UI or call a REST proxy. Current native
commands intentionally report unavailable/deny; no broker or CA is activated.

- `https_admin_enrollment_status()` → `{schema:1,state:"unavailable"}` or
  `{schema:1,state:"ready",worker_id,can_manage,devices:[{fingerprint,valid_until,state}]}`.
  Fingerprints are lowercase SHA-256 hex; validity is Unix seconds. Device
  states are active, expired, or revoked.
- `https_admin_review_csr({command:{worker_id,public_csr_pem}})` →
  `{schema:1,worker_id,csr_fingerprint,review_nonce}`.
- `https_admin_approve_csr({command:{worker_id,csr_fingerprint,review_nonce}})` →
  `{schema:1,worker_id,csr_fingerprint,certificate_fingerprint,public_certificate_pem}`.
- `https_admin_revoke_device({command:{worker_id,certificate_fingerprint}})` →
  `{schema:1,worker_id,certificate_fingerprint,state:"revoked"}`.

Broker integration gate: OS-authenticated worker-console transport and an
explicit current Debian administrator authorization must both be checked by the
broker, never inferred from kiosk mode, window label, client arguments, or
frontend state. The broker must derive Worker ID locally, verify the CSR proof
of possession with a vetted library and enforce the management CA's enrollment
policy. The broker must store the reviewed public CSR and issue a fresh
32-byte review nonce bound to the exact Worker ID, verified CSR fingerprint,
GUI peer/OS session, and administrator authorization session. Approval must
atomically consume that nonce once with a short expiry and reject any mismatch
or expired authorization. Revocation must require equivalent current local
authorization and operate only on the exact displayed Worker/device. Native
approval requires an explicit confirmation after review; errors never imply
issuance or revocation. Never transport a device key, CA key, password, or
local authorization credential through Vue/JSON IPC or the HTTPS fallback.
Verify revocation is reflected in the live gateway before promotion.

The isolated decision rehearsal in console/deploy/lab_https_enrollment_decisions.py
verifies PKCS#10 proof of possession and commits a single approval to a temporary
private SQLite journal. It does not issue a certificate or return an issuance
receipt. Its injected local-authorization callback is an internal test seam, not
an available Debian administrator authentication mechanism. The gateway still
reads trusted leaf pins at startup; enabling actual issue/revoke requires a
verified privileged authorization adapter, dedicated signer, and fail-closed
activation/revocation reconciliation, none of which this lab installs.
