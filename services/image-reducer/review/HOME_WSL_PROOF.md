# Home Image Reducer execution proof

The offline Linux release compiled with the Windows decoder's pinned source and dependency lock. Four Rust tests passed (strict command envelope and alpha, JPEG/WebP, oversized/animated PNG rejection, and output cap); the executable also matched the canonical 162-byte input fixture's expected 150-byte PNG and rejected invalid, oversized and unsupported commands.

The scratch amd64 image manifest was `sha256:6429f84e9fe367097654d9961191e647895843ea491555709618e20669b10708`. The same synthetic fixture matched the reference output again in rootless Podman on Home with an isolated VFS store and cgroup, private cgroup namespace, one CPU, 128 MiB, 32 processes, no network, non-root container UID, no added capabilities and read-only root. The store and cgroup were removed and the live Windows process ID was unchanged.

The synthetic PNG is the container proof. JPEG and WebP were checked by the Linux Rust tests, not as separate customer deliveries. No live eligibility, agreement, or dispatch was changed. The Home replay script is not a production launcher; use it only beside the verified review release and under the dedicated local test account.
