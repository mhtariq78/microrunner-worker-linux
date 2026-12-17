# Home WSL execution receipt (review)

The synthetic `fixture.json` was run using the exact amd64 OCI archive from this review. The script verified the fixture and archive SHA-256 before loading only into a disposable VFS store. It started Podman as UID 10001, with a separate manager/container cgroup, 128 MiB memory, a 32-process limit, one CPU, read-only root, no network, no added capabilities, private cgroup namespace, and UID 65532 inside the container.

The container's stdout matched the existing Kamaji workbook SHA-256 exactly: `4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb`. The output, temporary store and cgroup were removed, and the existing Windows Worker PID did not change. This is local execution proof, not a Kamaji-signed receipt or customer dispatch.

`home-wsl-smoke.sh` is Home-only, synthetic, and requires the dedicated review account and pre-delegated controllers. Its copy must live beside the reviewed OCI archive in the release-stage directory named in the script. Do not install it as the service launcher or enable additional global cgroup controllers for it.
