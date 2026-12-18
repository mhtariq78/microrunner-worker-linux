# Local Podman fixture package, v1

This separate Debian amd64 package contains a fixed local runner plus the exact previously used Excel and PNG test fixtures. It does not change the standalone Linux Rust runner, the customer image store, enrollment, jobs, agreements, signing, network routes, or public service eligibility. PDF, Static Hosting, and media signaling are explicitly `not_packaged` in v1. Real tracks, TURN, and public routing are outside this local batch.

Worker entry point after controlled provisioning: `/usr/libexec/microrunner-podman-local-batch` with no arguments, as the existing non-root `mrjob` account (UID/GID 10001) in the dedicated Debian distro. The existing systemd user manager must already be running. The app never starts a root process to set it up. An unready user manager, process identity or delegated cgroup stays blocked. The launcher uses a transient user service, capped at 110 seconds, 1 CPU, 384 MiB, zero swap and 96 PIDs; each container has tighter caps, an immutable pinned image and no network. Input and OCI assets are root-owned, pinned, offline and staged into unique private VFS stores. Cleanup failure precludes a pass.

Each invocation emits one bounded line of JSON, schema 1, with fixed runtime `linux-podman`, scope `local-fixtures`, and `qualified:false` unconditionally. Each service row includes its service, variant, result, and reason. `passed` means only an exact local fixture output match followed by cleanup. Never use this unsigned local evidence as Kamaji acceptance or a worker agreement.

To build (not install), pass the two existing approved OCI archives and PNG fixture:
```sh
sh runner/deploy/build-local-fixtures-deb.sh EXCEL_OCI PNG_OCI PNG_FIXTURE /absolute/new-output.deb
```

This package adds files only. It does not start systemd or WSL, change user-manager settings, add apt repositories, pull an image, or install any dependency. Verify the exact package SHA and script SHA before integrating in a target image. For the first positive test, use an approved isolated Debian WSL distro with delegated user cgroups. Invoke the exact production entry point twice as mrjob, check both output bytes match via the reported exact hashes, confirm no private fixture scratch names remain, and check the default and customer stores were untouched. Verify the wrong user, missing/damaged fixture, unavailable user manager, and timeout all fail closed. Do not promote a build based on a package-only test.
