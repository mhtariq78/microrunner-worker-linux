# Synthetic Render (fixed fixture)
 
The Rust worker recipe is scoped to the only approved input of TaskRunner
commit 7f87ef1ff8d6e87c45f6b9f38496c13d6b9a89a3: a JSON object with
`"fixture":"synthetic-v1"`. The reference implementation is `FixtureRenderer`
in `deploy/vps-live/taskrunner-core/source/src/lib.rs`. Output is the
unaltered canonical `fixtures/synthetic.pdf` (Git blob
`99c0b4c856bcb338fdfee039f79f7be8876faee8`) on stdout. This is a byte replay,
not a portable PDF renderer for custom input. Kamaji owns the rental, job
lease, result retrieval, Imprint and signing; no credential belongs here.

Build and test from the existing reviewed cache:
`cargo test --locked --offline`; `cargo build --release --locked --offline`.
The isolated runtime should have no network, writable root, or privileges.
A local fixture pass does not qualify this worker for Kamaji or customer routing.
