# Shared runner checkpoint (Home)

Three offline Rust tests passed; a static amd64 release and verified SHA256SUMS were saved under the existing image's builds/MicroRunner-Linux/shared-podman-v0.1.0 directory. The exact binary printed blocked/podman_binary_not_found in the existing Ubuntu WSL distro, and blocked/rootless_worker_required in MicroRunner-Core. These were expected negative cases, not qualified environments. No image was pulled, no container was started, and no live Worker or Kamaji setting was changed.
