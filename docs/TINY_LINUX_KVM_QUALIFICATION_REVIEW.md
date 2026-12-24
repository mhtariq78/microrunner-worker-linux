# Tiny Linux KVM runtime – first isolated qualification review

## Intent and scope

Tiny Linux is a real VM, not the public browser-only Linux Playground, a Podman
container, or Static Web Hosting. The Linux Worker will use QEMU with KVM only:
a failed KVM initialization never silently falls back to TCG. The existing
Windows Worker reviewed Tiny Core 17 x86 pins (kernel and initrd, from
staged/home-qualified/worker-core/src/home-hosting-manifest.test.json) are reused
for this **offline qualification candidate only**. They are not a production
Linux authorization. No package installation, live Worker, enrollment, agreement,
dispatch, tunnel, customer route, or existing package has been modified.

The local runner uses a fixed protected artifact directory, exact pinned sizes
and SHA256, unprivileged identity, protected QEMU binary, KVM API probe, a
single guest lock, host capacity and disk checks, fixed argument array, no
NIC/disk/host exports, no display/monitor, sandbox options, bounded 75-second
serial stream, challenge/response and process group cleanup. Serial evidence
must be independently generated inside the guest (a command echo is not proof).
There is no customer input or customer workload. The current fixed dedicated
host 8 GiB profile remains unchanged until measurements justify a reviewed
replacement. Candidate memory sweep: 128, 192, 256, 384, 512 MiB. Minimum
candidate is not a measured requirement; headroom includes Worker reserve,
guest RAM and QEMU overhead. No 3D. Static Hosting has its own independent
routing and qualification lifecycle.

## Gates before any real run

- Linux dedicated runtime account with actual /dev/kvm access; no root/permission
  bypass. QEMU must be sourced from the signed distro repository or a verified
  compatible portable bundle, with security updates and all required libraries.
- Exact Tiny Core artifact bytes must be reviewed from the existing pins and
  checked in a private protected directory. One-off test must run with a
  per-guest cgroup memory/CPU/PID cap, no new network interfaces/listeners,
  no live job conflicts, and storage budget under the dedicated volume.
- Validate the normal boot, exact release identity, shell challenge, no NIC,
  observed peak RAM/CPU and timeout cleanup. Repeat at the lowest passing
  allocation and with overload/failed boot; report observed measurements,
  not a guessed minimum. A cgroup memory cap must include measured QEMU overhead.
- Then implement persistent reservation/lease management, separate network
  policy (internet-only, no LAN, explicit route), authenticated per-session
  serial console, deadline/stop/restart, disk quotas/persistent session if
  explicitly allowed, signed Kamaji worker capability and agreement, and
  end-to-end Portal job receipt. Do not enable live dispatch merely because
  the local probe passes. Existing UI should show blocked/unverified until
  the real approved runtime emits evidence.

References: https://www.qemu.org/docs/master/system/invocation.html
and https://www.qemu.org/docs/master/system/security.html . The QEMU
security documentation distinguishes KVM virtualization from TCG emulation
and calls for host-side resource boundaries. No internet-facing QEMU monitor.

## December 24 pinned-image inspection

Both upstream artifacts were downloaded into private temporary Windows staging
and matched the exact historical manifest pins: 6,115,840-byte kernel and
14,122,569-byte compressed initrd. Inspection of the pinned initrd (no execution)
confirmed TinyCore **17.1**, normal BusyBox rcS startup and a tty1-only inittab.
The runner adds a deterministic gzip/newc overlay replacing exactly the
reviewed tty1 entry with an isolated serial shell, preserving normal init.
The isolated serial challenge verifies exact release, absence of any NIC besides
loopback, and a fresh nonce. The 128 MiB review unit has a strict 384 MiB memory
ceiling, no swap, one CPU quota, 64-task ceiling, private network, limited
/dev/kvm access and control-group cleanup. It has no Install section and remains
uninstalled. The probe rejects direct unbounded execution and records real
cgroup memory peak, elapsed time and image/serial SHA256 only.

The Home Linux WSL test environment has a KVM device but the existing
unprivileged account cannot open it; QEMU system binary is absent. No package
or permission alteration was made. A real KVM boot remains pending the dedicated
Debian runtime and compatible trusted QEMU. Synthetic lifecycle tests are
explicitly not guest execution.
## Actual Home VMware virtualization baseline, December 24

Read-only checks of the existing Debian VM showed 2 GiB RAM, 2 vCPUs, no configured vhv.enable entry, VMware Workstation 17.0.0 build 20800274, monitor mode ULM, Hyper-V detected, and WHP in the VMware log. Windows HypervisorPresent=True and VirtualizationBasedSecurityStatus=2 (running). The Debian root console verified /dev/kvm absent and qemu-system-x86_64 absent. More RAM alone does not expose nested virtualization. Do not disable security or WSL2 or reboot the existing Home host merely for this test. Seek a separate authorized KVM-capable lab for the actual pinned offline boot; keep Static Hosting and the live Worker unchanged. No host settings changed.
