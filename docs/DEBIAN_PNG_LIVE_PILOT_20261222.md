# Debian native PNG pilot — 2026-12-22

## Scope and status

This is the existing enrolled Debian 13 amd64 preview Worker. Its rootless Podman runner was admitted only for the independently signed `image-reducer / still-image-to-png-v1` release during a fifteen-minute pilot. This is not a general live release, an Excel qualification, or permission to run other services. The control heartbeat remains independent and the legacy dispatch flag remains off. The batch unit is stopped at the signed grant expiry (17:11:08 PKT).

- Worker binary SHA-256: `4196e86ea3ef726fa40d41f4688d44bc7d34fd8a396c7d16a42c2a1f25cf353a`.
- OCI image: `sha256:9bd4ce77401f225d48451800898109602086cbce57258f6d62a04c326fe65730`.
- Exact grant envelope record: `535d38efb4d1b248fab15a4fa5a78de5e2a3d1fbaa88c27bb26657db0987e606` (public digest only); authorization window 16:56:08–17:11:08 PKT.
- Resource scope: 128 MiB, 1000 milli-CPU, 20 seconds. Separate operator and qualifier signatures verified; no private keys in this repository.

## Actual failure evidence and fixes

1. The read-only grant retrieval initially held at boot when the heartbeat held the enrollment lock. The corrected helper retries only designated pre-stage transient failure categories. The real Debian probe emitted `PNG_FETCH_RETRY_STATE_BUSY` followed by `PNG_AUTHENTICATED_GRANT_READ_PASS_NO_CURRENT_GRANT` (commit `cb39a1e`).
2. The persistent journal revealed `KAMAJI_BATCH_HELD: No signed live batch grants`. Python wrote `image-reducer-png.json` into the trust grant name list, even though Rust validates a basename then appends `.json`. The fixed helper uses the same basename for the list and file path, and waits for an accepted poll in the exact current systemd invocation (commit `fca64a4`).
3. The next actual journal emitted `KAMAJI_BATCH_GRANT_HELD image-reducer-png`, and the archived grant directory was mode 0700 despite mkdir(0755), caused by UMask=0077. The corrected helper explicitly sets root ownership and the dedicated Worker group, mode 0750; the Worker has traverse/read but no write access. The current signature was reused only after the VPS confirmed zero accepted signed polls and zero active jobs, and the actual journal proved the rejection. No new signature or authority was fabricated (commit `02935de`).

Latest regression checks: 9 grant-delivery tests and 3 wait-window tests passed. Existing public signer checks, artifact checks and expiry constraints remain in effect.

## Live proof

Actual headless guest serial output at roughly 17:00 PKT:

- `KAMAJI_BATCH_SIGNED_POLL_ACCEPTED` (current invocation journal verified actual accepted signed job poll).
- `PNG_NATIVE_PILOT_STARTED ... AGREEMENT_REV=1 EXPIRES=1797941468`.

One synthetic job was submitted through the ordinary public Portal (no private canary header), at epoch `1797940880`, 17:01:20 PKT. Portal start HTTP 200, active guest session, image reduction HTTP 200, MIME `image/png`, 150 output bytes.

- Synthetic input SHA-256: `a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254`.
- Returned output SHA-256: `471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3`, exactly matching the prior native fixture proof.
- **Executor attribution confirmed:** read-only Kamaji ledger join, 17:07:16 PKT, returned `podman:0bc2bfc750b3b857d130a51e66597a65`, `image-reducer`, both exact hashes above, outcome `success`, verified `1`, finished epoch `1797940884` (17:01:24 PKT). Four seconds from submitted epoch to verified completion. This is native Debian Podman, not VPS fallback.

## Public entry points (read-only, 17:05–17:07 PKT)

All 23 ordinary non-Excel public `/run/<service>/` launch pages returned HTTP 200: Word-to-PDF, Envelope Signing, Synthetic Render, Image Reducer, Form Collector, Survey, Voting, Secret Ballot, Analytics, Text Chat, Voice Call, Video Call, Multimedia Messaging, One-to-One Meetup, Group Text Chat, Group Multimedia Chat, Group Voice Call, Group Video Call, Group Meetup, Screen Share, Whiteboard, Webhook Inbox and Maintenance Status.

Static Hosting is a separate workspace: its live availability endpoint returned `schema=1`, `available=true`, workspace `/static-hosting/workspace/`; that workspace returned HTTP 200. Thus 24 public launch entry points are reachable. This is only route availability, not 24 completed jobs. Register a Worker is setup rather than a customer workload; Tiny Linux needs a separate virtualization-qualified host and Docker Labs is planned. Their ordinary `/run` routes returned HTTP 404. Data-to-Excel remains parked at the operator's direction.

## Next steps

- The first live PNG handoff is fully verified. Preserve this exact evidence; the expiring pilot is not a permanent release.
- Generalize the release/admission workflow so every exact qualified Worker, runtime, service and variant can be reviewed as a batch and operate without repeated manual signatures during an authorized release window. Keep independently controlled operator authorization and qualification, opt-in, resource checks, short job leases, revocation and stale-heartbeat holds.
- Roll out and live-test other eligible services, with Excel parked and unsupported routes/virtualization explicitly held. No preference for Debian over a better-qualified available Worker.
