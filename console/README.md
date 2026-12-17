# MicroRunner-Linux

First no-desktop Rust console build for the minimal Debian Worker. It runs on a virtual console or inside an existing WSL 2 terminal. It reads local Linux diagnostics and **does not enroll, dispatch, mutate agreements, run containers, or claim readiness**. The existing Rust Worker controller is compiled only on Windows; its portable contracts must be extracted deliberately before connecting this console to Kamaji.

## Build plan

1. Inspect the existing VM/ISO and preserve them. Keep release artifacts next to that image under builds.
2. Compile the small console without adding a display stack or package dependencies. Test keyboard navigation, detection and honest unconnected states.
3. Smoke-test the Linux binary independently. Validate the tty unit and first boot on a disposable Debian copy before considering installation.
4. Next, wire a separate Worker daemon to the shared Kamaji protocol and verified Podman adapter. Close the console without stopping that daemon. Qualification order remains runtime then service. Windows Containers are deferred.

From Linux: cargo test --locked && cargo build --locked --release.
Run microrunner-linux directly, use --page runtimes for a noninteractive status read, or use --snapshot-json runtime for the same single Podman lane in JSON. Per-service qualification is unknown without authenticated Kamaji results. The listed candidates document reviewed fixture coverage, not routing or enrollment. The systemd unit is a template for a dedicated Debian appliance, not for Windows or a production host. Its unprivileged microrunner account must exist. Keep tty2 login/recovery working before switching tty1; do not enable the console on an original or live image for a smoke test.
