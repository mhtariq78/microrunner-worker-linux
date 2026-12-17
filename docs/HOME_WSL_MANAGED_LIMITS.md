# Home WSL managed resource limits (review)

Home has two WSL 2 distros and they do not have equivalent CPU resource controls.

- Dedicated MicroRunner-Core is the existing Alpine Podman environment. PID 1 is WSL init. The kernel lists `cpu`, but at this check the root only delegated `memory pids`. Previous controlled tests saw CPU delegated and verified exact service outputs. Four attempts on the later state stopped before creating a scope. This explains the current qualification blocker, not the earlier intermittent PDF exit.
- Existing Ubuntu boots systemd and reported CPU, memory and PID delegation on the same Home PC. Podman, Crun, Conmon and the UID/GID mapping helpers are not installed there. This demonstrates a candidate managed host, not a qualified runtime or a reason to change the user's default distro.

Preferred durable route: a dedicated, pinned Debian WSL build (or a proven managed supervisor for the existing standalone Core) with no global WSL changes and no per-job tampering at the cgroup root. In the systemd design, give the dedicated Worker unit or transient scope only the required controllers via `Delegate=cpu memory pids`. Use a separate management leaf, cap the Worker subtree and each job, and verify the real cgroup files before executing. Keep the Windows Worker as the sole enrolled identity. Native Debian should use the same Linux binary and a managed, narrowly delegated rootless scope under its independent Worker enrollment. This needs native verification, not just an available Podman binary.

Confirm cold boot and repeatability before enabling customer acceptance. If any required controller is missing, keep the lane unavailable and do not claim a job. Do not disable limits, use rootful Podman, toggle the shared root to pass a test, overwrite the existing Core, or change public selection. A full runtime installation or existing distro configuration change is not part of this review.

Primary references: [Microsoft WSL systemd](https://learn.microsoft.com/en-us/windows/wsl/systemd), [systemd cgroup delegation](https://systemd.io/CGROUP_DELEGATION/), [Podman run CPU limits](https://docs.podman.io/en/latest/markdown/podman-run.1.html).

A temporary systemd unit in Home Ubuntu passed the non-root delegation test: parent 50% CPU / 128 MiB / 64 tasks and delegated child 25% CPU / 64 MiB / 16 tasks, then the unit cgroup disappeared. The companion smoke script uses the existing Ubuntu test identity, a systemd-created manager subgroup, and disables ExecStart argument expansion. It changes only that temporary subtree; it does not install Podman or change MicroRunner-Core. This proves a managed scope works on this machine, not that production Podman can run in Ubuntu yet.
