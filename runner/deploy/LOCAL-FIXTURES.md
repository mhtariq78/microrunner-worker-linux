# Local Podman fixture package

Installs a fixed local runner and offline amd64 fixtures for Excel, PNG Image Reducer, normalized Word-to-PDF, local Static Hosting publisher behavior and synthetic media signaling/control. Real tracks, TURN, and public routes are outside this package. It does not change the shared Linux runner installed elsewhere, customer image stores, enrollment, jobs, agreements, signing, or network routes.

Worker entry point after verified provisioning: `/usr/libexec/microrunner-podman-local-batch` as `mrjob` (UID/GID 10001), no arguments, in a dedicated Debian distribution whose systemd user manager has been provisioned once. The Worker must not escalate privileges, install packages, or start a user manager as root. The launcher uses transient user services and separate fixture-only stores. Its first group is capped at 110s, 1 CPU, 384 MiB, zero swap and 96 PIDs. PDF separately has a 300s preload scope at 768 MiB and a 65s conversion scope at 512 MiB, both 0.8 CPU, zero swap and 96 PIDs. Use a background deadline of 530 seconds when invoking the full suite. Never block heartbeat. A missing prerequisite remains blocked; an unrelated fixture failure does not rewrite a pass. No network connections leave the containers.

Each invocation emits one bounded line of JSON: schema 1, runtime `linux-podman`, scope `local-fixtures`, unsigned `qualified:false`, and typed service rows. `passed/exact_output_match` means only a local golden fixture match; `passed/fixed_checks_passed` means only pinned static/media control tests succeeded. Cleanup failure precludes a pass. Integration must retain the launcher hash, exact packaged asset digests, local timestamp, and distinguish local from Kamaji's accepted results.

Build (no installation or external image pulls):
```sh
sh runner/deploy/build-local-fixtures-deb.sh /absolute/reviewed/artifact-root /absolute/static-pdf-helper EXPECTED_HELPER_SHA256 /absolute/new-output.deb
```
Inputs are pinned according to the prior review batch's layout. The exact reviewed PDF helper is statically built from the repository with `RUSTFLAGS="-C target-feature=+crt-static" cargo build --locked --offline --release --manifest-path runner/Cargo.toml`. For a dependency lock, trust and record the exact source, Rust target and SHA. The final runner binds the helper and every mounted test source by its exact SHA, rejects extra Python fixture files, and never points at writable script directories.

For positive validation, install only into an approved scratch Debian WSL distribution with an existing dedicated mrjob user and delegated systemd user session. Verify the expected artifact and launcher SHA; cold-launch and warm-run the exact entry point. Assert all expected results, no profile changes, no staged scratch artifacts, and no default or customer-store writes. Package tests alone do not establish positive runtime execution. The full-run Linux Worker production target and signed dispatch need independent verification.


## Dec 18 isolated new-PC smoke

The exact launcher with SHA-256 `ed823b934dae34f70a07cefc75221c0a35af1bcc9fccfd95a74cdf24f2b2aba6` passed all five local tiers on a cold-started Debian 13 WSL 2 scratch distribution in 36.32 seconds. Excel, PNG and normalized PDF matched the golden fixtures. Static passed ten local publisher checks; media passed twelve synthetic control checks. No fixture scratch, ordinary Podman store or customer Podman store remained. The normal MicroRunner-Core distro was not changed. No customer jobs, consent, credentials or routing were involved.
