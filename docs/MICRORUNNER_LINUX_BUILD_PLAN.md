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
4. **Full service matrix:** inventory the catalog, build or reuse one versioned manifest and pinned image per service/variant, and test the actual customer path for every candidate. Static Site must keep publish/edit/republish, TTL, assigned origin and logs; no virtualization dependency. Tiny Linux stays on its existing route and is excluded from Podman qualification; see the post-release Virtualization section below. Test media reachability and long-lived sessions separately. Exclude nonpassing variants with a reason rather than claiming capability or modifying their current route.
5. **Release and migration:** test old Workers/portals, opt-in, expired evidence, jobs, logs/receipts, reboot, interrupted jobs, and fallback. Ship one coordinated release with additive schema, Podman dispatch disabled by default, one activation and one rollback command. Verify the candidate locally before deploying; preserve existing credentials, sessions, leases, agreements, storage and origin assignments. Only enable services with verified receipts and explicit agreement.

## Current limits
The initial console is a local diagnostics UI, not an enrolled Worker or an enabled Podman runtime. The appliance tty1 unit remains a template until boot-tested under the dedicated account with tty2 recovery. No production changes are part of this build checkpoint.

## Graphical appliance (clarified)
Reuse the actual Windows V3 Vue/Tauri shell backed by Rust, not the older Slint prototype. Preserve its layout and style; replace only the OS-specific boundary and runtime pane. The terminal build is diagnostic/recovery only. Test fullscreen Tauri over a minimal graphical session, with an independent systemd daemon; WSLg is optional for opening the UI. Do not install a full desktop.

**Architecture update:** WSL is an execution environment of the existing Windows Worker, not its own enrolled Worker. Only the headless Podman runner and fixtures are shared. See [Shared Podman release plan](SHARED_PODMAN_ROADMAP.md).

## Next addition after the Debian Worker release: Virtualization (VMs)

Add a separate **Virtualization (VMs)** runtime alongside, not inside, Standalone, Podman, or Windows Containers. Start with **Tiny Linux as a real guest** and preserve its existing routes; full VM templates come later and must qualify separately. This is not a Debian Worker release gate. Static Hosting has no VM dependency.

- **Detect, don't enable.** On Windows, report Intel VT-x or AMD-V and firmware evidence where available, then check the actual Hyper-V management backend under the Worker account. A running hypervisor or WSL 2 is not sufficient. On Linux, check whether the Worker can open and use KVM, not just see the device; if already inside a VM, qualify nested virtualization separately. Do not change firmware, enable host features, or reboot during discovery.
- **Qualify the exact service.** On a host with a usable backend, boot one pinned Tiny Linux guest. Verify the real guest console, CPU/RAM/disk limits, guest network isolation from the host and LAN, intended ingress path, expiry and teardown. Record the Worker, backend, architecture, guest template/digest, test time and reason for any failure. Do not fall back to a container shell or emulation and call it a VM.
- **Offer only after proof.** Show detected, blocked (with the reason), and qualified as different states. Only a fresh verified service/template result should make it selectable in the Worker agreement. Kamaji dispatch additionally requires a saved opt-in, valid lease and capacity. Missing or stale proof excludes only that VM lane; existing services and routes stay unchanged.

References: [Microsoft Hyper-V host requirements](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/host-hardware-requirements), [Linux KVM API](https://docs.kernel.org/virt/kvm/api.html), [nested virtualization](https://learn.microsoft.com/en-us/virtualization/hyper-v-on-windows/user-guide/nested-virtualization).
