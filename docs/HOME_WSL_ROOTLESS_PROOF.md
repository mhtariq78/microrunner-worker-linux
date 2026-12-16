# Home WSL rootless Podman proof

Home's existing MicroRunner-Core Alpine WSL 2 distro, Podman 6.2.1 amd64, ran the fixture under its dedicated unprivileged Worker account. The previous probe used Podman's JSON cgroup field name as a Go template name. Podman 6.2.1's HostInfo Go field is CgroupsVersion. The version 0.1.1 probe now returns available_unverified for the local rootless cgroup-v2 runtime.

The first container attempt stopped because the default WSL process had no delegated cgroup. A second attempt passed in a temporary Worker-only subtree; the parent was capped at 256 MiB/96 processes, and no global cgroup controllers were changed. The scratch image contained only the static Rust fixture. It used a local image ID and --pull=never. The fixture checked UID 65532, zero effective capabilities, no-new-privileges, network isolation, read-only root, exact 64 MiB memory limit and exact 32-process limit. Container, image and temporary subtree cleanup verified. No customer workload, live agreement, Windows Worker, or Kamaji state was changed.

Not ready for dispatch: persistent, repeatable cgroup delegation across WSL restarts and Windows launcher integration are still needed. After those, qualify each service separately. This receipt is lab-only; the probe continues to emit qualified=false.

## Local artifact hashes

684d96e95e298b65f46fe5ab3f9bc4665ca499d1a0793eeaf62877d5d9a0e09f  microrunner-podman
9a5a459aed0fba016221d2f088b9f3ccaa5ca99dd7814c6bf631300108782b61  rootless-fixture.tar
