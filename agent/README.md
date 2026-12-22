# Debian Worker control-plane lab

This is a Linux control-process prototype, not an installed daemon or a production client. It uses only the exact loopback offline Kamaji endpoint and the fixture CA. It uses a disposable in-memory enrollment identity, requires an observed pending state, and accepts check-in only while Kamaji reports `checking`. It always reports `runtime_ok: false` and has no job, tunnel, agreement, lease renewal, customer or runtime operations.

The test-only fixture approval creates the same one-pending-worker marker used in the existing isolated Windows lab. It is not a real administrator approval path. Use the existing `agent/Cargo.lock` with `cargo test --locked --offline`, then run `tools/run-debian-control-lab.py` with the debug binary to capture both client and server success markers. Never use a live identity, a production API or a copied real database.

The offline enrollment and read-only status handoff were proved in the disconnected native Debian VM. Persistent protected local identity, approved production enrollment configuration, long-running lifecycle, independent qualification and dispatch remain open. Keep Raspberry Pi on hold until the full Debian gate is met.

## Native job protocol integration boundary
The existing Kamaji review modules already define a separate Podman claim route and Linux build admission. The matching Debian claim reader is test-only for now: it validates a closed payload against pinned service, release, manifest, Worker, build, readiness nonce, deadline, source bytes and Kamaji signature. It does not claim jobs or launch OCI, and it cannot grant production readiness. Keep the real broker, actual runner and artifact receipt in one fresh offline test before promoting a service. Start with PNG; add the remaining service paths only after this boundary is proved with exact policy and replay behavior.

- Exact interoperability check: pinned Python handler commit 901e69b9a251ceb1bc09d85b3d99b641a8f303f8 emitted a claim with ephemeral keys. The handler denied the wrong build and the repeated poll. The Rust reader accepted the unchanged claim and rejected the foreign public-key pin. This fixture uses synthetic placement and is not itself a portal or OCI test.
