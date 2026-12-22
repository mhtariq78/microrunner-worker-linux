"""Build a reproducible default-off Debian AMD64 multi-service batch Worker review package."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

PACKAGE = "microrunner-debian-batch"
VERSION = "0.1.1~batchreleasev2r1"
EPOCH = 1766275200
NAME = f"{PACKAGE}_{VERSION}_amd64.deb"
BIN = "opt/microrunner/debian-release/bin/microrunner-debian-worker"
SERVICE = "usr/lib/systemd/system/microrunner-debian-batch.service"
UNIT = """[Unit]
Description=MicroRunner Debian Kamaji batch worker
After=network-online.target microrunner-debian-control.service
Wants=network-online.target
ConditionPathExists=/etc/microrunner/worker-batch-trust.json

[Service]
Type=simple
User=mr-vps-preview
ExecStart=/opt/microrunner/debian-release/bin/microrunner-debian-worker serve-admitted-batch
Restart=on-failure
RestartSec=10
UMask=0077
StateDirectory=microrunner-batch-home microrunner-batch-custody
StateDirectoryMode=0700

[Install]
WantedBy=multi-user.target
"""


def command(*argv):
    return subprocess.check_output(argv, text=True, stderr=subprocess.STDOUT,
                                   env=os.environ | {"LC_ALL": "C", "SOURCE_DATE_EPOCH": str(EPOCH)})


def emit(root, name, body, mode):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    with path.open("xb") as f:
        f.write(body)
    path.chmod(mode)


def package(binary, expected, out):
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or binary.is_symlink() or not binary.is_file():
        raise ValueError("Require a regular, digest-pinned binary")
    if not 0 < binary.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("Unexpected binary size")
    if out.name != NAME or out.exists() or out.is_symlink():
        raise ValueError("Require new output named " + NAME)
    installed = binary.read_bytes()
    if hashlib.sha256(installed).hexdigest() != expected:
        raise ValueError("Worker binary digest mismatch")
    header = command("readelf", "-hW", str(binary))
    if not re.search(r"^\s*Class:\s+ELF64\s*$", header, re.M) or not re.search(
        r"^\s*Machine:\s+Advanced Micro Devices X86-64\s*$", header, re.M
    ):
        raise ValueError("Debian AMD64 ELF64 binary required")
    dynamic = command("readelf", "-dW", str(binary))
    needed = set(re.findall(r"\(NEEDED\).*?\[([^]]+)\]", dynamic))
    libs = {"libc.so.6", "libgcc_s.so.1", "ld-linux-x86-64.so.2", "libm.so.6",
            "libpthread.so.0", "libdl.so.2", "librt.so.1"}
    if not needed or needed - libs:
        raise ValueError("Unexpected Worker dynamic-library closure")
    versions = command("readelf", "-VW", str(binary))
    glibc = max((tuple(map(int, v.split("."))) for v in re.findall(r"\bGLIBC_(2\.\d+(?:\.\d+)?)\b", versions)),
                default=None)
    if glibc is None or glibc > (2, 41):
        raise ValueError("Binary not verified against Debian 13 glibc")
    abi = ".".join(map(str, glibc))
    deps = f"libc6 (>= {abi}), podman, ca-certificates" + (", libgcc-s1" if "libgcc_s.so.1" in needed else "")
    control = f"""Package: {PACKAGE}
Version: {VERSION}
Architecture: amd64
Maintainer: MicroRunner Lab <lab@microrunner.invalid>
Section: utils
Priority: optional
Depends: {deps}
Description: MicroRunner Debian batch Worker, multi-service release-set review
 Contains the default-off Rust worker and its guarded unit only.
 Excludes credentials, images, authorization, and production readiness.
"""
    with tempfile.TemporaryDirectory(prefix="mr-batch-v2-package-") as private:
        parent = Path(private)
        root = parent / "pkg"
        root.mkdir(mode=0o755)
        emit(root, BIN, installed, 0o755)
        emit(root, SERVICE, UNIT.encode("ascii"), 0o644)
        emit(root, "DEBIAN/control", control.encode("ascii"), 0o644)
        emit(root, f"usr/share/doc/{PACKAGE}/BUILD-SHA256", (expected + "\n").encode("ascii"), 0o644)
        for path in [root, *root.rglob("*")]:
            if path.is_dir():
                path.chmod(0o755)
            os.utime(path, (EPOCH, EPOCH), follow_symlinks=False)
        artifact = parent / NAME
        command("dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(root), str(artifact))
        contents = command("dpkg-deb", "--contents", str(artifact))
        if not all(("./" + p) in contents for p in (BIN, SERVICE)):
            raise ValueError("Package round-trip content mismatch")
        with out.open("xb") as f:
            data = artifact.read_bytes()
            f.write(data)
    return hashlib.sha256(data).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--binary-sha256", required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    try:
        print(package(a.binary, a.binary_sha256, a.output))
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()