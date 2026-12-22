# MicroRunner-Linux

First no-desktop Rust console build for the minimal Debian Worker. It runs on a virtual console or inside an existing WSL 2 terminal. It reads local Linux diagnostics and **does not enroll, dispatch, mutate agreements, run containers, or claim readiness**. The existing Rust Worker controller is compiled only on Windows; its portable contracts must be extracted deliberately before connecting this console to Kamaji.

## Build plan

1. Inspect the existing VM/ISO and preserve them. Keep release artifacts next to that image under builds.
2. Compile the small console without adding a display stack or package dependencies. Test keyboard navigation, detection and honest unconnected states.
3. Smoke-test the Linux binary independently. Validate the tty unit and first boot on a disposable Debian copy before considering installation.
4. Next, wire a separate Worker daemon to the shared Kamaji protocol and verified Podman adapter. Close the console without stopping that daemon. Qualification order remains runtime then service. Windows Containers are deferred.

From Linux: cargo test --locked && cargo build --locked --release.
Run microrunner-linux directly or use --page runtimes for a noninteractive status read. The systemd unit is a template for a dedicated Debian appliance, not for Windows or a production host. Its unprivileged microrunner account must exist. Keep tty2 login/recovery working before switching tty1; do not enable the console on an original or live image for a smoke test.

## First Debian REST build (read only)

Use `cargo test --locked` and `cargo build --locked --release`. Run `target/release/microrunner-linux serve-ui` as a normal Linux user. Visit `http://127.0.0.1:18798/` on the same host, or forward that exact loopback endpoint using an already-authorized SSH session. Use the numeric loopback address and port in the browser; other Host values are intentionally rejected. `ui` opens a single app-mode window when an existing Chromium and graphical user session are available. Otherwise it prints the loopback URL and SSH forwarding instructions. The on-demand minimal graphics session and setup actions are not yet included.

Run `python3 tests/rest_smoke.py target/release/microrunner-linux` to launch and stop a temporary local console for HTTP verification. The separate REST systemd unit is an uninstalled template for a dedicated host. No mutation, enrollment, daemon history or qualification is connected in this build; the text recovery path remains available.