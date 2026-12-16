# MicroRunner-Linux: build and rollout plan

## Scope
Use the existing Debian 13 amd64 image and the Linux Worker project on Home. The Debian graphical Worker is separate and has a recovery console. The Windows Worker invokes only the shared headless runner inside a compatible, already installed WSL 2 distro, not the Debian Worker or UI. Do not install WSL, overwrite the Debian baseline, or replace the live Windows Worker.

- Sources: console/ and docs/ in this project.
- Base image: VM-Reinstall-Worker-v2/private-setup-retry.iso (Debian 13 trixie amd64 netboot) and its existing ReinstallWorker.vmdk.
- Build artifacts: VM-Reinstall-Worker-v2/builds/MicroRunner-Linux/<version>/.
- Runtime scope: existing Standalone unchanged, add Linux Podman. Reserve Windows Containers for a later release.

## Build sequence and acceptance gates

1. **Image baseline and console:** inspect the original read-only. Build the keyboard-operated Rust console, no new desktop packages. Present real OS/CPU/RAM/cgroup, Podman discovery and KVM device observations. Keep unimplemented connection/agreement/jobs views explicitly disconnected. Build reproducibly with pinned Rust toolchain documented in build evidence, Cargo.lock and no new dependencies. Run offline unit tests, test navigation and EOF, record the binary checksum. Verify on Home WSL and the Debian derivative, leaving both originals untouched.
2. **Shared Worker core:** the Windows controller currently uses Windows-only DPAPI, platform metrics, process/connector controls and state paths. Extract the portable protocol, signed request types, job lifecycle and status projection behind platform adapters. Keep Windows API behavior and existing tests unchanged. Own durable state in a Linux-only service account. Give the UI a local typed control/status boundary; closing the UI must not stop the daemon.
3. **Podman qualification and Kamaji:** discover Linux/WSL environment, CPU architecture, available RAM/disk, rootless user namespaces and cgroup limits. Under the real Worker identity run a pinned disposable fixture, check isolation/limits, verify output and cleanup; detection alone is never readiness. Use versioned health evidence to trigger missing/stale tests once, then qualify services per runtime. Retest should replace only the matching service/runtime record. Kamaji requires fresh proof, valid lease, saved agreement and capacity; route least-loaded eligible Worker first and retain existing VPS fallback.
4. **Full service matrix:** inventory the catalog, build or reuse one versioned manifest and pinned image per service/variant, and test the actual customer path for every candidate. Static Site must keep publish/edit/republish, TTL, assigned origin and logs; no virtualization dependency. Tiny Linux stays a real VM and requires separate guest boot, isolation and lifecycle proof, including under WSL if available. Test media reachability and long-lived sessions separately. Exclude nonpassing variants with a reason rather than claiming capability or modifying their current route.
5. **Release and migration:** test old Workers/portals, opt-in, expired evidence, jobs, logs/receipts, reboot, interrupted jobs, and fallback. Ship one coordinated release with additive schema, Podman dispatch disabled by default, one activation and one rollback command. Verify the candidate locally before deploying; preserve existing credentials, sessions, leases, agreements, storage and origin assignments. Only enable services with verified receipts and explicit agreement.

## Current limits
The initial console is a local diagnostics UI, not an enrolled Worker or an enabled Podman runtime. The appliance tty1 unit remains a template until boot-tested under the dedicated account with tty2 recovery. No production changes are part of this build checkpoint.

## Graphical appliance (clarified)
Reuse the actual Windows V3 Vue/Tauri shell backed by Rust, not the older Slint prototype. Preserve its layout and style; replace only the OS-specific boundary and runtime pane. The terminal build is diagnostic/recovery only. Test fullscreen Tauri over a minimal graphical session, with an independent systemd daemon; WSLg is optional for opening the UI. Do not install a full desktop.

**Architecture update:** WSL is an execution environment of the existing Windows Worker, not its own enrolled Worker. Only the headless Podman runner and fixtures are shared. See [Shared Podman release plan](SHARED_PODMAN_ROADMAP.md).
