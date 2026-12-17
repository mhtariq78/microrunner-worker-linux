# Shared Podman release plan

## Three repositories, one runner
- **microrunner-worker-linux** owns the headless Linux Rust Podman runner and the shared versioned service qualification fixtures. MicroRunner-Linux on Debian has one runtime option, native Podman. It has a separate Kamaji identity and may use the V3-style appliance UI. Headless execution does not depend on the graphical build.
- **MicroRunner-Worker-Windows** keeps its current UI, identity, lease, agreement store and Standalone routes. WSL Runtime is a distinct option only when a configured existing WSL 2 distro and the shared Podman runner pass qualification. The existing Windows Worker invokes the runner silently and owns all Kamaji communication. No second enrollment, no Linux GUI, no automatic WSL install. Windows Containers remains planned, not enabled.
- **microrunner-worker-pi2w** is a later headless ARM64 target. Use that repository for image provisioning and ARM-specific tests, not a fork of the runner or another desktop. Never publish private auto-enrollment images or keys.

## Delivery gates
1. Commit the versioned runner probe and adoption docs in separate review branches. Use immutable release checksums per architecture when consuming the runner downstream. Do not store VM images, ISO files, generated browser diagnostics or credentials in Git.
2. Verify a single local Podman execution fixture in both real environments under dedicated rootless identities. Check digest/architecture, limits, lack of unintended network and host access, result and cleanup under cancellation. WSL presence or a successful podman info is never sufficient. Cache evidence by runner/host/fixture version; a retest replaces only the matching report.
3. Reuse the same service fixture definitions and pinned OCI variants on Debian, WSL and later ARM64. Qualification is per Worker, service, runtime and image version. A passing result exposes selection, not opt-in. Tiny Linux remains a real guest VM with separate hypervisor and isolation proof, not a container shell.
4. Wire Kamaji eligibility only after local and portal regressions pass. Existing Windows Standalone routes and saved agreements remain unchanged; stale or missing proof prevents new Podman assignments. Ship backwards-compatible server changes and one rollback path. No public routing changes during local scaffolding.

This replaces the earlier assumption that a separate Linux Worker/UI would enroll from WSL. The Debian graphical and boot verification work is separate from this runner. Do not resume the paused boot check as part of the probe.

After the Debian Worker release, the next runtime is [Virtualization (VMs)](MICRORUNNER_LINUX_BUILD_PLAN.md#next-addition-after-the-debian-worker-release-virtualization-vms), starting with a real Tiny Linux guest.
