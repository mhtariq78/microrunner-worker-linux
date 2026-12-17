# Word-to-PDF pinned qualification fixture

`microrunner-podman qualify word-to-pdf` runs only the bundled synthetic DOCX through the existing reviewed one-shot converter image. No user input or runtime image arguments are accepted. The exact locally loaded OCI image is pinned and checked as Linux amd64; the runner never pulls or imports it. The normalized PDF is compared byte-for-byte to the fixture reference after masking only known LibreOffice generated timestamps, checksum, and trailer ID. The same invocation operates on Linux/WSL and native Debian (with the same delegated scope and image).

The command must run as an existing unprivileged Worker inside a dedicated cgroup named `mr-word-pdf-check-<label>`. Its supervisor must configure 0.8 CPU, 512 MiB memory, zero swap, and 96 PIDs; the runner will not create, modify, or broaden cgroups. The reviewed test image also verifies those effective limits, read-only root/input, UID/GID 65534, no capabilities or privilege gains, and loopback-only networking before calling the real converter. The supervisor remains responsible for draining and verifying its entire cgroup on cancellation. WSL with no CPU delegation is blocked, not treated as a successful qualification.

The machine-readable report always states `qualified:false`, including `state:fixture_passed`, since this is local diagnostic evidence rather than an authenticated Kamaji qualification or dispatch interface. An enrollment/consent check, exact release and Worker-bound proof, proper cleanup ownership, and independent Debian verification are still required before public routing.

The fixture files were obtained from the existing reviewed converter test; no customer document is included. Input SHA-256: `9ed0ae72222cbaa1731e838a0ccb247395869c05c890481102cba2232c03ad14`. Reference SHA-256: `eeeb4d907d7b1d035d619f718ec8d77d769f1613ff61791cb27c8a6771056f07`.

Podman input and output are opened inside a fresh UID-owned runtime directory. The child file-size limit bounds converter output during rendering; the runner reads back from the original open output inode, not a new pathname lookup. Nonblocking or timed-out paths cannot produce a passing report.

## Redacted failure stages

A review result distinguishes missing host scope from sandbox guard, Podman start/wait, and converter failures. The in-container guard assigns separate exit codes for the unprivileged identity, network, capability/no-new-privileges, read-only mounts, CPU, memory, swap, and PID proofs. The launcher reads at most 8 KiB of its owner-only, file-size-limited diagnostic stream; it emits only fixed reason codes and removes the private diagnostic file. No provider text, document data, or local path is returned.

Do not change global WSL controller state to make the fixture pass. Refuse a scope when any required controller is absent, then run the exact pinned fixture only under a correctly provisioned dedicated scope. A blocked attempt is never evidence of runtime, Worker, or service readiness.
