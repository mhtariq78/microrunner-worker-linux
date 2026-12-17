# Reuse the Headless Runner on Debian

Use the *same static Linux artifact and SHA-256* qualified on the matching WSL architecture. From a Debian-family build host with dpkg-deb and binutils, call:

    sh runner/deploy/build-deb.sh /path/to/microrunner-podman EXPECTED_SHA256 0.1.1 amd64 /path/to/microrunner-podman_0.1.1_amd64.deb

The version and trusted SHA-256 come from the reviewed runner release; they are not discovered from the untrusted input. The package uses Debian’s `/usr/libexec/microrunner-podman` path, but does not create a user, change permissions on the host, enroll, enable a service, set up container storage, or start Podman. Package construction needs neither root nor network. Do not install it into the already-live VPS. The native Debian Worker uses a separate enrollment; WSL continues to use the Windows Worker's identity.

Installation is not qualification. Exercise the rootless runtime and each approved service under the actual Debian Worker identity. Cgroup delegation and user namespaces must pass on that host. Record the runner, image, fixture and machine evidence before allowing Kamaji to route anything. Do not copy the private Home WSL rehearsal bootstrap to Debian.
