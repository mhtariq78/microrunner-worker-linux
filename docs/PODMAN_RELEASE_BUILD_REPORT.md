# MicroRunner Podman release-candidate build report
**17 December 2026 · Home PC · Windows/WSL2 and Debian amd64**

**Decision: verified review candidate; hold customer activation.** The Windows Worker to Debian WSL path is proven locally with fresh, signed Excel output. The reusable Linux runner has been built and packaged, but the standalone Debian Worker has not been installed or tested on a native Debian host. Nothing was deployed to Kamaji or routed to customers in these checks.

## What was built

- **Shared Linux runner:** statically linked `microrunner-podman` **0.1.5**, built offline from Linux review source `63a1866`. The default build exposes the probe and exact Excel/PDF qualification fixtures, not job dispatch or the test-only output bridge.
- **Debian amd64 package:** `microrunner-podman_0.1.5_amd64.deb`. Two timestamp-pinned package builds were byte-identical; the extracted binary matched the standalone binary exactly. The 649,516-byte package contains only the runner and package metadata, with no install hooks. It depends on Podman and was **not installed**. Only the artifact under `MicroRunner-Linux-Podman-0.1.5-Release-Review/verified-fixed/` is the verified package. Earlier packaging attempts are not release artifacts.
- **Windows/WSL:** Windows remains the enrolled Worker and keeps its UI and identity. The test client used the Debian review distro's own bounded systemd scope with rootless Podman. The signed rehearsal used a separate, pinned fixture-only binary; it was not the default 0.1.5 binary or the live Windows Worker.
- **Kamaji:** integrated review source `130b8a8`; standalone synthetic HTTP peer `143bd4c`. The review keeps a single claim fence across Native, Podman and VPS, and verifies signed claims, outcomes, and receipts. The protected deployment remains off. The actual offline precheck returned `activation_ready: false` with missing startup, consent, trust and operational evidence; its unit tests passing did not clear those gates.

## Verification

| Area | Observed result | What this does not prove |
| --- | --- | --- |
| Data-to-Excel | The binary extracted from the **0.1.5** package passed the exact XLSX fixture in Debian WSL. Separately, Windows → Debian WSL → local Kamaji signed result and owner download passed in **6.34 s** under a **20 s** lease. | Real customer dispatch or native Debian hosting |
| Word-to-PDF | The binary extracted from the **0.1.5** package passed the pinned reference PDF under 80% CPU, 512 MiB, no swap, no network and a read-only root. Cold image preloading took roughly four minutes, outside the conversion scope. | Full Word layout compatibility or public delivery |
| Image Reducer | Earlier Debian WSL run matched the canonical PNG output after a cold boot. | Signed customer job or every input variant on this runtime |
| Static Hosting | Earlier Debian WSL run passed **10** pinned-image checks: publishing, JPEG republish, expiry, state and isolation among them. | Public tunnel/origin readiness or customer traffic |
| Local regressions | **7** shared Rust runner tests, **9** Windows signature/binding tests, **82** Kamaji regressions, and **5** offline rollout precheck unit tests passed. The signed loopback test ran separately. | An approved production rollout |
| Home coexistence | The existing Windows Worker and Cloudflare process IDs were independently checked and unchanged during the build. Temporary test scope, files and stores were removed. | A new production availability or performance measurement |

**Scope:** The four fixture-tested services above are not a claim about the full catalog. Other services still need their own runtime-qualified evidence and customer transport. Tiny Linux for real guest VMs is not a Podman shell; Virtualization is deferred until after the native Debian Worker release. Windows Containers are deferred and Pi ARM64 was not built or validated here.

## What still gates a live rollout

1. **Finish Home's protected Excel path first:** wire the reviewed startup and consent workflow through the real Windows Worker and Kamaji, without reenrolling WSL. Pin the independently approved server, Worker and qualifier trust; use current runtime-first qualification and explicit Podman agreement. Verify one protected one-shot claim, durable ownership, receipt and cleanup with public routing still off.
2. **Prove the native Debian Worker separately:** use the same package bytes, a separate enrollment and rootless service identity. Test boot and restart, the package installation path, runtime limits and one protected signed job. A Debian userspace inside WSL is not a substitute for this.
3. **Enable only proven, opted-in services:** preserve current Standalone and VPS behavior, and use a single assignment across lanes. Verify customer-facing output, executor attribution and rollback before enlarging the service set. Do not fall back to another executor after an ambiguous claim.

## Artifact verification

- Debian package SHA-256: `0e8c95f4975e5c00900e69eb7dc35acb14653c5ae25310cbf05a7a16ed84c61f`
- Extracted/default runner SHA-256: `7581aaae680fec503dee2bf118c64035c18c0d23702437605e935a07dd1cc1ff`
- Debian 13.8 WSL review rootfs SHA-256: `0e463f524206e0ba5b93bd2b98d0720e3be8f37e7aa693e01b10fbcd9c5f888a`
- Signed Excel XLSX SHA-256: `4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb`

See [Home Debian WSL evidence](HOME_DEBIAN_WSL_BOOT_PROOF.md) and the [Linux build plan](MICRORUNNER_LINUX_BUILD_PLAN.md). The build and report are local review artifacts, not a published GitHub release.
