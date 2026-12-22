# Debian V2 batch release: 22 December 2026

## Verified install and scope

- Kamaji review commit `7f3f65e154526664a7598f5cf857f242f4fed658` was installed by the VPS operator at 17:39 PKT; `KAMAJI_BATCH_V2_INSTALLED_RELEASE_OFF`, rollback snapshot preserved. No other scope was installed or opted in.
- Native Debian 13 AMD64 package `microrunner-debian-batch_0.1.1~batchreleasev2r1_amd64.deb`, package SHA-256 `a6d80fd8e061350bca858b9fb363c7b7e83a940a55de5fea16f3a9e0826e52d3`, binary `6e3d0b61f6e205595d48a58fabcc655304749dc0350064f0030ffbb1a2b18f6b`. Full pre-upgrade guest disk rollback verified before headless upgrade. The actual native release reproduced 150-byte rootless PNG fixture output SHA-256 `471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3`. `BATCH_V2_NATIVE_PACKAGE_AND_PNG_PROOF_PASS_DISPATCH_OFF` was observed.
- The independent qualification and VPS operator authorization were verified for precisely one existing opted-in scope, `image-reducer / still-image-to-png-v1`, with resource bounds 128 MiB, 1000 milli-CPU, 20 s. The enrollment and current release scope remain mandatory for every claim. The operator authorized a bounded seven-day release from 22 December 17:42:46 PKT to 29 December 17:42:46 PKT. No new signer private keys or raw credentials are in Git.
- Worker importer `6b891ca85cc9bf08130913945a4202580bbc364e` verified 11 cross-language signature/scope tests. The native import did not activate the service. The explicit activation validated existing agreement, started the batch unit, observed accepted signed V2 readiness and then enabled the unit for restarts. `PNG_V2_DURABLE_SIGNED_POLL_ACCEPTED EXPIRES=1798548166`. A persistent expiry timer stops the exact expired release without affecting control or a newer release. Legacy dispatch remains off, control stays independent.

## Public portal proof

A normal customer session began at HTTP 200, active session confirmed, and one synthetic PNG job (input SHA-256 `a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254`) was submitted at epoch 1797943708. Returned HTTP 200 image/png, 150 bytes, exact output hash as above at 1797943713 (5 seconds). Native signed poll verified. **Verified executor attribution:** the VPS operator returned the read-only native job/execution ledger join at 17:51 PKT: executor podman:0bc2bfc750b3b857d130a51e66597a65, service image-reducer, identical input/output hashes, outcome success, verified 1, finished 1797943713. This is real native Debian Podman, not VPS fallback. This complements the independently verified initial 15-minute pilot in DEBIAN_PNG_LIVE_PILOT_20261222.md.

## Other normal Portal tests (not Worker attribution)

- Synthetic Render: session start HTTP 200, sample creation HTTP 201, PDF 599 bytes, exact SHA-256 d456cbd5a432821223c1b7ff01e3bcdf49884adbeb614d72e250fb5a8abf3895; Imprint signature and payload/receipt hash matched. Existing fixture-replay path; NOT a native Worker receipt.
- Word-to-PDF: normal sample HTTP 200, PDF 21627 bytes, SHA-256 4f1dbefabe98b8abbd409ebf7895734c80405eac73564d66072459acde3ad8de, 3 seconds. pdfinfo verified one PDF 1.7 page. Existing conversion path; NOT a native Worker receipt.

## Remaining scope

Other eligible connected Workers remain candidates under the same rules. The remaining services need exact active service adapters, per-service resource/OCI proofs, and Portal-to-Worker receipts. Public launch pages alone are not execution evidence. Excel remains excluded at operator direction. Session services require separate signed session lifecycles and public route health. No general authorization, deployment of unqualified workloads, or 24-service completion claim.
