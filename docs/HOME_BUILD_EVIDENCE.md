# Home PC build evidence

- Base installer: Debian GNU/Linux 13 (trixie) amd64, netboot build 20250803+deb13u8. The VM disk was read-only inspected as MBR with an ext filesystem in partition 1. The source disk and ISO were not changed.
- Rust 1.100.1 Home build: offline locked compile passed. Five tests passed. Output is a stripped statically linked x86-64 Linux executable; it ran in both existing WSL 2 distributions. Detection is advisory; no service or runtime was qualified.
- V3 interface: the original graphical shell compiled with cached frontend packages. All 17 frontend regression tests passed. A headless smoke opened all 11 sections with the real Rust diagnostics snapshot, checked the read-only controls and saw zero external requests. The reusable build script was rerun end-to-end after fixing its WSL path handling.
- Native graphical host: Cargo resolved its Rust dependencies offline but cannot compile on Home as set up. The build stopped at GLib because pkg-config/development metadata is absent. WebKitGTK 4.1 and GTK 3 development metadata were also absent. No system package was installed.
- The screenshot and graphical-preview-verified are browser preview artifacts, not a running native app or an enrolled Worker. The Linux terminal preview was closed on request. The native Debian boot smoke is independent and uses only the offline disk copy.

## Dec 17: sole Podman execution lane
The console ELF from 700190e was also transferred byte-for-byte into the existing isolated Debian 13 WSL review image and launched as mrjob. The snapshot detected Podman and cgroup v2, listed one linux-podman lane, and reported 15 service candidates awaiting authenticated qualification. A hash-verified copy of the diagnostics ZIP was placed beside the Home VMware image; neither the guest disk nor live Windows runtime was changed.
