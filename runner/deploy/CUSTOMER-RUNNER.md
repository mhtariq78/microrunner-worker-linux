# Podman customer runner

The shared runner now has a bounded stdin/stdout customer path for the
existing typed XLSX export and PNG-output Image Reducer contracts. The
launcher is the enrolled Windows Worker or Linux controller; do not expose
the runner as a public listener. The runner does not hold signing keys.

Usage: customer-run SERVICE VARIANT MANIFEST RELEASE LEASE_UNTIL.
The first four fields must match the single exact root-owned local policy
row. LEASE_UNTIL is absolute Unix seconds. A caller cannot provide a
runtime, command, mount flag or image name. The policy format is one
whitespace-delimited row per approved service and variant, with:

SERVICE VARIANT MANIFEST_SHA256 RELEASE_SHA256 sha256:LOCAL_IMAGE_ID

Install the policy only after release approval under
/etc/microrunner/customer-images.v1, root-owned with no group or other writes.
Do not put an example policy into a default image. Image content must
already exist locally; no pulls. Execution uses the dedicated rootless
mrjob account (UID 10001) and a private /run/user/10001 and /home/mrjob.
The service uses Debian's root-owned /usr/bin/crun and a separate VFS image
store at /home/mrjob/containers-customer. Preload only verified OCI images
into that store through the dedicated rootless account, not the host store.
A valid delegated cgroup with CPU, memory, and PID controls is required by
the Podman run flags. Podman failure never becomes a successful result.

This change does not authorize or qualify live traffic. Word-to-PDF still
uses its separate fixed qualification path. Static Hosting and persistent
media are session services, not this stdin/stdout job interface.

## Home verification, Dec 17, 2026

The statically linked build ran both pinned synthetic inputs inside actual
rootless Podman containers in the isolated Debian WSL review distro. The
Image Reducer PNG SHA-256 was
471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3;
the XLSX SHA-256 was
4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb.
The lab policy and transient input/output files were removed. This used a
transient systemd service running as mrjob, not the Windows production
Worker's user service; the user bus and installed production runner still
need separate verification and provisioning before Windows activation.

The same exact PNG and XLSX were then verified through the dedicated mrjob
systemd user service (Delegate=cpu memory pids) in the isolated Home Debian
WSL distro. The original Core distro was unchanged.
