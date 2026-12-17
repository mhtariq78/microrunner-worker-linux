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
A valid delegated cgroup with CPU, memory, and PID controls is required by
the Podman run flags. Podman failure never becomes a successful result.

This change does not authorize or qualify live traffic. Word-to-PDF still
uses its separate fixed qualification path. Static Hosting and persistent
media are session services, not this stdin/stdout job interface.
