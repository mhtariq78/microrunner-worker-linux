#!/usr/bin/env python3
"""Read-only Debian Worker UI upgrade baseline; no credential contents or state changes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

UI_UNITS = (
    "microrunner-worker-ui-https.service",
    "microrunner-tauri-ui.service",
    "microrunner-tauri-ui-install.service",
    "microrunner-kamaji-enroll.socket",
    "microrunner-kamaji-enroll@.service",
    "microrunner-kamaji-enroll-native.socket",
    "microrunner-ui-evidence.service",
    "microrunner-remote-admin.socket",
    "microrunner-ssh-recovery.service",
    "microrunner-debian-batch.service",
    "microrunner-debian-control.service",
)
PUBLIC_FILES = (
    "/usr/local/bin/microrunner",
    "/opt/microrunner/tauri-ui-v1/microrunner-linux-desktop",
    "/opt/microrunner/tauri-ui-v1/launch.sh",
    "/opt/microrunner/debian-release/bin/microrunner-debian-worker",
    "/usr/libexec/microrunner/kamaji-ui-enroll.py",
    "/usr/libexec/microrunner/debian-kamaji-link-canary.py",
    "/usr/libexec/microrunner/debian-worker-control.py",
    "/usr/libexec/microrunner/debian-batch-release-import.py",
    "/etc/microrunner/https-ui/tls.crt",
    "/etc/microrunner/https-ui/operator-ca.pem",
    "/usr/sbin/sshd",
    "/usr/bin/ssh-keygen",
)
METADATA_ONLY = (
    "/etc/microrunner/https-ui/gateway.env",
    "/etc/microrunner/https-ui/tls.key",
    "/etc/microrunner/https-ui/operator-pins",
    "/etc/microrunner/https-ui/managed-admin-devices.json",
    "/etc/microrunner/worker-batch-trust.json",
    "/etc/microrunner/worker-batch-grants/batch-release-v2.json",
    "/var/lib/mr-vps-preview",
    "/var/lib/microrunner/production-enrollment",
    "/etc/microrunner/ssh-recovery",
    "/run/sshd",
)
ASSETS = ("/opt/microrunner/https-ui/dist", "/opt/microrunner/tauri-ui-v1/dist")
HEX = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[a-zA-Z0-9_.@/-]+")
CAP = 160 * 1024 * 1024
UNIT_DIRS = ("/etc/systemd/system/", "/run/systemd/system/", "/usr/local/lib/systemd/system/", "/usr/lib/systemd/system/", "/lib/systemd/system/")

def stable_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()

def file_info(path, *, contents=False, max_size=CAP):
    path = Path(path)
    try:
        s = path.lstat()
    except FileNotFoundError:
        return {"state": "absent"}
    out = {"uid": s.st_uid, "gid": s.st_gid, "mode": format(stat.S_IMODE(s.st_mode), "04o")}
    if stat.S_ISLNK(s.st_mode):
        return dict(out, state="symlink")
    if stat.S_ISDIR(s.st_mode):
        return dict(out, state="directory")
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        return dict(out, state="unexpected")
    out.update(state="regular", bytes=s.st_size)
    if contents:
        # Do not follow links or hash files from mutable/non-root paths.
        if s.st_uid != 0 or s.st_mode & 0o022 or path.resolve(strict=True) != path or not 0 < s.st_size <= max_size:
            return dict(out, state="unreviewed")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            a = os.fstat(f.fileno())
            if (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns) != (a.st_dev, a.st_ino, a.st_size, a.st_mtime_ns):
                raise ValueError("Public file changed during preflight")
            out["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
            b = os.fstat(f.fileno())
            if (a.st_size, a.st_mtime_ns, a.st_ctime_ns) != (b.st_size, b.st_mtime_ns, b.st_ctime_ns):
                raise ValueError("Public file changed during hash")
    return out

def asset_tree(path):
    path = Path(path)
    info = file_info(path)
    if info.get("state") != "directory":
        return info
    if info["uid"] != 0 or int(info["mode"], 8) & 0o022 or path.resolve(strict=True) != path:
        return dict(info, state="unreviewed")
    files = {}
    total = 0
    for entry in sorted(path.rglob("*")):
        rel = entry.relative_to(path).as_posix()
        if not NAME.fullmatch(rel) or len(files) >= 512:
            raise ValueError("Unexpected UI asset closure")
        got = file_info(entry, contents=True, max_size=32 * 1024 * 1024)
        if got["state"] == "directory":
            if got["uid"] != 0 or int(got["mode"], 8) & 0o022:
                raise ValueError("Unprotected asset directory")
            continue
        if got["state"] != "regular" or "sha256" not in got:
            raise ValueError("Unprotected UI asset")
        total += got["bytes"]
        if total > CAP:
            raise ValueError("Asset closure exceeds limit")
        files[rel] = got["sha256"]
    return dict(info, files=len(files), bytes=total, sha256=stable_digest(files))

def unit_path(path):
    # Paths originate from systemd, but only known unit directories are accepted.
    if not path.startswith(UNIT_DIRS) or not NAME.fullmatch(path) or ".." in Path(path).parts:
        return {"state": "unreviewed"}
    real = Path(path).resolve(strict=True)
    if not str(real).startswith(UNIT_DIRS):
        return {"state": "unreviewed"}
    return file_info(real, contents=True, max_size=1024 * 1024)

def unit_info(name):
    if "@." in name:
        # A template has no running instance and systemctl show rejects it.
        # Capture each available protected template/drop-in without invoking it.
        candidates = {}
        for prefix in UNIT_DIRS:
            path = Path(prefix) / name
            if path.exists() or path.is_symlink():
                candidates[str(path)] = unit_path(str(path))
            for item in sorted((Path(prefix) / (name + ".d")).glob("*.conf")):
                candidates[str(item)] = unit_path(str(item))
        return {"config": {"load": "template" if candidates else "not-found", "files": candidates},
                "current": {"state": "template" if candidates else "absent"}}
    props = ("LoadState", "ActiveState", "SubState", "User", "Group", "DynamicUser",
             "FragmentPath", "DropInPaths", "ExecStart", "MainPID")
    q = subprocess.run(["/usr/bin/systemctl", "show", name, "--no-pager",
                        *["--property=" + p for p in props]], check=False, capture_output=True,
                        text=True, timeout=8)
    lines = dict(line.split("=", 1) for line in q.stdout.splitlines() if "=" in line)
    if q.returncode and lines.get("LoadState") != "not-found":
        raise ValueError("Unit query failed: " + name)
    if lines.get("LoadState") == "not-found":
        return {"config": {"load": "not-found"}, "current": {"state": "absent"}}
    frag = lines.get("FragmentPath", "")
    drops = lines.get("DropInPaths", "").split()
    config = {"load": lines.get("LoadState"), "user": lines.get("User"), "group": lines.get("Group"),
              "dynamic": lines.get("DynamicUser"), "unit": unit_path(frag) if frag else {"state": "absent"},
              "dropins": {Path(p).name: unit_path(p) for p in drops},
              "execstart_sha256": stable_digest(lines.get("ExecStart", "").split(" ; start_time=")[0])}
    # No Environment, command arguments, credentials, logs, or process environment printed.
    return {"config": config, "current": {"state": lines.get("ActiveState"), "substate": lines.get("SubState")}}

def verify_bundle(root, expected):
    if not HEX.fullmatch(expected):
        raise ValueError("Invalid reviewed manifest digest")
    root = Path(root).resolve(strict=True)
    manifest = root / "SHA256SUMS"
    info = file_info(manifest, contents=True, max_size=131072)
    if info.get("sha256") != expected:
        raise ValueError("Review manifest does not match")
    listed = {}
    total = 0
    for line in manifest.read_text("ascii").splitlines():
        sha, sep, rel = line.partition("  ./")
        if not sep or not HEX.fullmatch(sha) or not NAME.fullmatch(rel) or rel.startswith("/") or ".." in Path(rel).parts or rel in listed:
            raise ValueError("Invalid reviewed manifest path")
        got = file_info(root / rel, contents=True)
        if got.get("sha256") != sha:
            raise ValueError("Reviewed artifact mismatch: " + rel)
        total += got["bytes"]
        if total > CAP or len(listed) >= 256:
            raise ValueError("Oversized review package")
        listed[rel] = sha
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_symlink() or p.is_file()}
    if actual != {*listed, "SHA256SUMS"}:
        raise ValueError("Unexpected reviewed package contents")
    required = {"microrunner", "microrunner-linux-desktop", "dist/index.html", "BUILD_IDENTITY"}
    if not required <= set(listed):
        raise ValueError("Incomplete review package")
    return {"manifest": expected, "files": len(listed), "bytes": total}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", type=Path)
    p.add_argument("--manifest-sha256")
    args = p.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Run this read-only preflight as root on the Debian Worker.")
    if bool(args.bundle) != bool(args.manifest_sha256):
        p.error("Both bundle and manifest digest are required together.")
    units = {u: unit_info(u) for u in UI_UNITS}
    baseline = {
        "files": {s: file_info(s, contents=True) for s in PUBLIC_FILES},
        "protected_metadata": {s: {k:v for k,v in file_info(s).items() if k != "bytes"} for s in METADATA_ONLY},
        "assets": {s: asset_tree(s) for s in ASSETS},
        "units": {k:v["config"] for k,v in units.items()},
    }
    result = {"schema": 1, "checked_at": int(time.time()), "baseline": baseline,
              "baseline_sha256": stable_digest(baseline),
              "units_current": {k:v["current"] for k,v in units.items()},
              "bundle": verify_bundle(args.bundle, args.manifest_sha256) if args.bundle else None,
              "changed": False}
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))

if __name__ == "__main__":
    main()
