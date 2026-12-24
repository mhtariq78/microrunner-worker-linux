#!/usr/bin/env python3
"""Local-only Tiny Core 17 qualification. Never authorizes a customer session."""
from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import os
import platform
import pwd
import re
import secrets
import selectors
import signal
import stat
import subprocess
import tempfile
import time
from pathlib import Path

KERNEL = ("vmlinuz", 6115840, "ca30b6d7c0a279841c3237acd1d47705a7d392b186f0f7e80ff5d0dcca5dbfa1")
INITRD = ("core.gz", 14122569, "59b6c67a532340a8432fa6aeb3f3af62ade95d69ba8d2557f54468bae241a750")
IMAGE_ROOT = Path("/var/lib/microrunner/virtualization/images/tiny-core-17-x86")
RUN_ROOT = Path("/var/lib/microrunner/virtualization/run")
QEMU = Path("/usr/bin/qemu-system-x86_64")
MEMORY_RESERVE_MIB = 512
QEMU_OVERHEAD_MIB = 256
DISK_RESERVE_MIB = 2048
RAM_CANDIDATES = (128, 192, 256, 384, 512)
TIMEOUT = 75
MAX_SERIAL = 1024 * 1024


def protected(path: Path, *, directory: bool = False, owner: int = 0):
    info = path.lstat()
    if path.resolve(strict=True) != path or info.st_uid != owner or info.st_mode & 0o022:
        raise ValueError("Untrusted path")
    wanted = stat.S_ISDIR if directory else stat.S_ISREG
    if not wanted(info.st_mode):
        raise ValueError("Incorrect file type")
    if not directory and info.st_nlink != 1:
        raise ValueError("Unexpected file link")
    return info


def verified_image(root: Path = IMAGE_ROOT):
    for ancestor in (root, *root.parents):
        protected(ancestor, directory=True)
    out = []
    for name, size, digest in (KERNEL, INITRD):
        path = root / name
        info = protected(path)
        if info.st_size != size:
            raise ValueError("Unexpected image size")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC), "rb") as stream:
            current = os.fstat(stream.fileno())
            if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
                raise ValueError("Image changed")
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("Image digest mismatch")
        out.append(path)
    return tuple(out)


def cpio_member(name: str, mode: int, data: bytes, ino: int) -> bytes:
    path = name.encode("ascii") + b"\0"
    fields = (ino, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(path), 0)
    header = b"070701" + b"".join(f"{value:08x}".encode("ascii") for value in fields)
    head = header + path
    return head + b"\0" * (-len(head) % 4) + data + b"\0" * (-len(data) % 4)


def inittab_from_pinned_initrd(raw: bytes) -> bytes:
    # Read the upstream archive in memory. Never unpack arbitrary paths.
    content = gzip.decompress(raw)
    if len(content) > 32 * 1024 * 1024:
        raise ValueError("Unexpected expanded initrd")
    pos = 0
    while pos + 110 <= len(content):
        header = content[pos:pos + 110]
        if header[:6] != b"070701":
            break
        fields = [int(header[6 + j * 8:14 + j * 8], 16) for j in range(13)]
        size, name_size = fields[6], fields[11]
        if not 1 <= name_size <= 4096:
            raise ValueError("Invalid initrd member")
        name = content[pos + 110:pos + 110 + name_size].rstrip(b"\0")
        start = (pos + 110 + name_size + 3) & ~3
        if start + size > len(content):
            raise ValueError("Truncated initrd member")
        if name == b"etc/inittab":
            if not stat.S_ISREG(fields[1]) or size > 4096:
                raise ValueError("Invalid inittab")
            return content[start:start + size]
        if name == b"TRAILER!!!":
            break
        pos = (start + size + 3) & ~3
    raise ValueError("Pinned inittab not found")


def derived_initrd(raw: bytes) -> bytes:
    # The reviewed upstream starts tty1 only. Add a private serial shell by
    # replacing that exact line, without changing normal Tiny Core startup.
    inittab = inittab_from_pinned_initrd(raw)
    old = b"tty1::respawn:/sbin/getty -nl /sbin/autologin 38400 tty1\n"
    new = b"ttyS0::respawn:/bin/sh -i\n"
    if inittab.count(old) != 1 or b"ttyS0::" in inittab:
        raise ValueError("Unreviewed serial boot configuration")
    overlay = cpio_member("etc/inittab", stat.S_IFREG | 0o644, inittab.replace(old, new), 1)
    overlay += cpio_member("TRAILER!!!", 0, b"", 2)
    return raw + gzip.compress(overlay, mtime=0)


def constrained_cgroup(memory_mib):
    # Require the exact reviewed on-demand unit; direct CLI execution is not a
    # substitute for the resource/namespace protections in its unit file.
    lines = Path("/proc/self/cgroup").read_text().splitlines()
    expected = "/system.slice/microrunner-tiny-linux-qualification-review.service"
    if "0::" + expected not in lines:
        raise PermissionError("Use the reviewed bounded qualification unit")
    root = Path("/sys/fs/cgroup" + expected)
    def value(name):
        return (root / name).read_text().strip()
    if (not 0 < int(value("memory.max")) <= (memory_mib + QEMU_OVERHEAD_MIB) * (1 << 20)
            or value("memory.swap.max") != "0"
            or not 0 < int(value("pids.max")) <= 64):
        raise PermissionError("Qualification cgroup limits not enforced")
    quota, period = (int(x) for x in value("cpu.max").split())
    if not 0 < quota <= period:
        raise PermissionError("Qualification CPU limit not enforced")
    return root

def memory_available():
    with open("/proc/meminfo", encoding="ascii") as f:
        for line in f:
            match = re.fullmatch(r"MemAvailable:\s+(\d+) kB\s*", line)
            if match:
                return int(match.group(1)) // 1024
    raise ValueError("Memory availability unknown")


def capacity_ok(memory_mib, threads, available_mib, free_mib):
    # A single guest vCPU plus at least one CPU for the Worker.
    return (type(memory_mib) is int and memory_mib in RAM_CANDIDATES
            and type(threads) is int and threads >= 2
            and type(available_mib) is int
            and available_mib >= memory_mib + QEMU_OVERHEAD_MIB + MEMORY_RESERVE_MIB
            and type(free_mib) is int and free_mib >= DISK_RESERVE_MIB)


def kvm_api():
    if platform.machine() != "x86_64":
        return False
    try:
        info = os.lstat("/dev/kvm")
        if not stat.S_ISCHR(info.st_mode):
            return False
        fd = os.open("/dev/kvm", os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            return fcntl.ioctl(fd, 0xae00, 0) == 12
        finally:
            os.close(fd)
    except OSError:
        return False


def command(qemu, kernel, initrd, memory_mib):
    if type(memory_mib) is not int or memory_mib not in RAM_CANDIDATES:
        raise ValueError("Unsupported test memory")
    return [str(qemu), "-machine", "q35,accel=kvm,dump-guest-core=off",
            "-cpu", "host", "-smp", "1", "-m", str(memory_mib),
            "-nodefaults", "-display", "none", "-monitor", "none",
            "-serial", "stdio", "-nic", "none", "-no-reboot", "-no-shutdown",
            "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
            "-kernel", str(kernel), "-initrd", str(initrd),
            "-append", "quiet console=ttyS0,115200n8 text noswap"]


def challenge_line(nonce):
    if not re.fullmatch("[a-f0-9]{32}", nonce):
        raise ValueError("Bad challenge")
    # Split the token in the sent text: terminal echo itself cannot match
    # the exact output line. Verify actual Tiny Core identity and no NIC.
    a, b = nonce[:16], nonce[16:]
    return ("grep -qx 'ID=tinycore' /etc/os-release && grep -qx 'VERSION_ID=17.1' /etc/os-release "
            "&& test \"$(ls /sys/class/net)\" = lo "
            "&& printf 'MR_TINY_%s%s_OK\\n' '" + a + "' '" + b + "'\n").encode("ascii")


def proof_seen(buffer, nonce):
    marker = ("MR_TINY_" + nonce + "_OK").encode("ascii")
    return marker in buffer.replace(b"\r", b"").split(b"\n")


def probe_guest(argv, nonce, *, timeout=TIMEOUT, spawn=subprocess.Popen):
    """Run one bounded disposable guest and always reap its process group."""
    started = time.monotonic()
    process = spawn(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, start_new_session=True,
                    env={"PATH": "/usr/bin:/bin", "LANG": "C", "HOME": "/nonexistent"},
                    cwd="/", close_fds=True)
    serial = bytearray()
    next_send = started + 2
    result = False
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while time.monotonic() - started < timeout:
                if process.poll() is not None:
                    break
                if time.monotonic() >= next_send:
                    try:
                        process.stdin.write(b"\n" + challenge_line(nonce))
                        process.stdin.flush()
                    except (BrokenPipeError, OSError):
                        break
                    next_send = time.monotonic() + 3
                for key, _ in selector.select(timeout=0.2):
                    chunk = os.read(key.fileobj.fileno(), 4096)
                    if not chunk:
                        break
                    serial.extend(chunk)
                    if len(serial) > MAX_SERIAL:
                        raise RuntimeError("Serial output limit exceeded")
                if proof_seen(serial, nonce):
                    result = True
                    break
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=3)
        process.wait(timeout=1)
        process.stdin.close()
        process.stdout.close()
    return {"boot_proof": result, "cleanup_confirmed": process.poll() is not None,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "serial_sha256": hashlib.sha256(serial).hexdigest(),
            "serial_bytes": len(serial)}


def qualify(memory_mib):
    if os.geteuid() == 0:
        raise PermissionError("Run as dedicated unprivileged VM runtime account")
    if pwd.getpwnam('mr-virtualization').pw_uid != os.geteuid():
        raise PermissionError('Dedicated VM runtime identity required')
    cgroup = constrained_cgroup(memory_mib)
    protected(QEMU)
    kernel, initrd = verified_image()
    protected(RUN_ROOT, directory=True, owner=os.geteuid())
    if not kvm_api():
        raise RuntimeError("KVM unavailable for this runtime; no software fallback")
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(RUN_ROOT / "qualify.lock", flags, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or info.st_mode & 0o077):
            raise PermissionError("Unsafe runtime lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        disk = os.statvfs(RUN_ROOT)
        free = disk.f_bavail * disk.f_frsize // (1 << 20)
        if disk.f_flag & os.ST_RDONLY or not capacity_ok(memory_mib, len(os.sched_getaffinity(0)),
                                                        memory_available(), free):
            raise RuntimeError("Insufficient measured host headroom")
        with tempfile.TemporaryDirectory(prefix="tiny-qualify-", dir=RUN_ROOT) as scratch:
            derived = Path(scratch) / "serial-initrd.gz"
            # Only an ephemeral overlay of the exact verified upstream bytes.
            raw = initrd.read_bytes()
            if len(raw) != INITRD[1] or hashlib.sha256(raw).hexdigest() != INITRD[2]:
                raise ValueError("Initrd changed after verification")
            boot_image = derived_initrd(raw)
            derived.write_bytes(boot_image)
            derived_hash = hashlib.sha256(boot_image).hexdigest()
            outcome = probe_guest(command(QEMU, kernel, derived, memory_mib), secrets.token_hex(16))
        peak_mib = (int((cgroup / "memory.peak").read_text().strip()) + (1 << 20) - 1) // (1 << 20)
        return {"schema": 1, "scope": "local-offline-tiny-core-17-x86",
                "acceleration": "kvm-only", "guest_ram_mib": memory_mib, "guest_vcpu": 1,
                "kernel_sha256": KERNEL[2], "initrd_sha256": INITRD[2],
                "derived_initrd_sha256": derived_hash, "cgroup_peak_mib": peak_mib,
                "disk_attached": False, "network_attached": False, **outcome,
                "service_qualified": False, "dispatch_enabled": False}
    finally:
        os.close(fd)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--qualify-local", action="store_true", required=True)
    p.add_argument("--memory-mib", type=int, choices=RAM_CANDIDATES, required=True)
    args = p.parse_args()
    try:
        result = qualify(args.memory_mib)
        print(json.dumps(result, sort_keys=True))
        return 0 if result["boot_proof"] and result["cleanup_confirmed"] else 1
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"schema": 1, "boot_proof": False, "service_qualified": False,
                          "dispatch_enabled": False, "reason": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
