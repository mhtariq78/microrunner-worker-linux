# Shared headless Podman runner

This Linux-native Rust binary is the canonical Podman adapter for all three Worker repos. Windows uses it only through the existing Worker launching into a selected WSL 2 distro, Debian uses it locally, and an ARM64 build is planned for Pi. No UI, device enrollment, saved agreements, customer data, arbitrary command execution, job dispatch, network listener, or fallback to rootful Podman lives here.

Build: cargo test --locked --offline && cargo build --release --locked --offline. Runtime: microrunner-podman probe.

Probe v1 uses one noninteractive, bounded local Podman info call as a non-root user. It reports blocked or available_unverified, always qualified=false. Passing a read-only probe is not runtime qualification; no image is pulled, no containers are run, and no agreement or server state is changed. Install path reserved for future validated packaging: /usr/local/libexec/microrunner-podman.

Next gate: a separately reviewed, pinned offline Linux OCI fixture must prove rootless run, resource/network policy and cleanup under the actual Worker identity on each host before the Worker can offer the runtime. Then run the same per-service fixtures through each host independently.
