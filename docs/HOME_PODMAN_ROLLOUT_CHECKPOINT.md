# Home Podman rollout checkpoint (December 17, 2026)

This is an isolated review, not a live rollout. The existing Windows Worker and tunnel were not restarted. The Windows Worker keeps its enrollment and requests Podman work through a separate authenticated protocol; the headless runner never enrolls from WSL. Debian reuses the same Linux runner but needs its own enrollment and rootless runtime proof.

| Service | Verified on Home | Remaining to route customers |
| --- | --- | --- |
| Data-to-Excel | Rootless Podman output matched Kamaji's existing workbook hash exactly; image store and job cgroup removed. | Authenticated Podman lease/client, shared assignment fence, consent and signed receipt. |
| Image Reducer | Rootless Podman matched the canonical reference PNG. JPEG/WebP decoder tests passed in the Linux build. | Runtime/service evidence and provenance through the new customer transport; exercise all input types against the host acceptance contract. |
| Word-to-PDF | Pinned rootless image ran through the shared runner, exact normalized PDF matched, bounded file-backed I/O and cleanup verified. | Bind new runner hash to the separately approved private fixture wire; collect the real private receipt, then wire the public converter seam. |
| Static Hosting | Real local publisher/portal contract checked for HTML/CSS, republish, expiry and revoke. | Verified Linux image with image dependency, persistent origin/custody and tunnel test. Current Kamaji publisher still requires Standalone. |
| Other stateful services | Identified as separate service hosting/session work, not stateless job variants. | Use per-service origin and session contracts, preserving current data custody and fallback. Real Tiny Linux is a VM lane, not a Podman shell. |

The PDF-tested `microrunner-podman` v0.1.2 SHA-256 is `82a14d485e82e29bd9eed1d8f209f93ab7116fd75c5dc7aeae58d5e4553c2c23`. The extracted Debian amd64 review package binary was checked byte-for-byte against this Home WSL artifact; it was not installed or boot-tested. The package alone does not enable readiness. Rebuild the same package recipe for the final accepted runner version once the common wire and service fixtures are ready.

The integrated Kamaji review passed 38 combined tests (private PDF receipt, Podman Excel eligibility and signed lease vectors, existing Native catalog/dispatch/runtime/portal/history). The new selector is default-off and does not mount a route. Keep the existing Native/VPS fence authoritative until a new transport can prove it preserves exclusive custody across all routes; no unsigned or fixture-only result can opt a Worker in or accept customer work.

The exact portable runner was installed at the standard path in Home's dedicated MicroRunner-Core WSL 2 distro. The native Windows advisory probe found it under the existing rootless account and still reported available-unverified; no customer qualification or Worker restart occurred. Independent Linux/Python and native Win64 test harnesses agreed on 28 signed Excel lease vectors (one valid, 27 rejected); this transport is still unmounted.
