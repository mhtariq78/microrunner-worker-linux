#!/usr/bin/env python3
"""Stage an independently versioned Worker UI package without restarting or changing Worker authority."""
import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile

from preflight_debian_shared_ui import HEX, verify_bundle

BASE = Path("/opt/microrunner")

def protected_dir(path):
    path = Path(path)
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o022 or path.resolve(strict=True) != path:
        raise ValueError("Unprotected release directory")
    return path

def copy_review_bundle(source, target):
    # verify_bundle has already checked a closed, bounded set. Every file is
    # checked again from its copied, protected destination before publication.
    target.mkdir(mode=0o755)
    for raw in (source / "SHA256SUMS").read_text("ascii").splitlines():
        rel = raw.partition("  ./")[2]
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        with (source / rel).open("rb") as inp, dst.open("xb") as out:
            shutil.copyfileobj(inp, out, 1024 * 1024)
            out.flush()
            os.fsync(out.fileno())
        dst.chmod(0o755 if rel in ("microrunner", "microrunner-linux-desktop") else 0o644)
    shutil.copyfile(source / "SHA256SUMS", target / "SHA256SUMS")
    (target / "SHA256SUMS").chmod(0o644)
    # Explicit modes matter when the operator uses a restrictive root umask.
    for folder in [target, *(p for p in target.rglob("*") if p.is_dir())]:
        folder.chmod(0o755)

def native_launcher(bundle_path):
    # Identical physical-service user, Xorg seat and no TCP listener. Only the
    # immutable executable path differs. The actual systemd unit is not changed.
    if " " in str(bundle_path) or not str(bundle_path).startswith("/"):
        raise ValueError("Unsafe versioned release path")
    src = (bundle_path / "staged/microrunner-tauri-launch.sh").read_text("utf-8")
    old = "/opt/microrunner/tauri-ui-v1/microrunner-linux-desktop"
    if src.count(old) != 1 or not src.startswith("#!/bin/bash\n"):
        raise ValueError("Unrecognized physical native launcher")
    return src.replace(old, str(bundle_path / "microrunner-linux-desktop"))

def viewer_dropin(bundle):
    """Proposed, not installed. Preserves existing mTLS credential paths."""
    return ("[Service]\nExecStart=\nExecStart=" + str(bundle / "microrunner")
            + " serve-https ${MR_WORKER_HTTPS_BIND} ${MR_WORKER_HTTPS_HOSTNAME} "
            + str(bundle / "dist")
            + " %d/tls.crt %d/tls.key %d/operator-ca.pem %d/operator-pins\n")

def stage(source, expected, base=BASE):
    base = protected_dir(base)
    source = protected_dir(Path(source).resolve(strict=True))
    summary = verify_bundle(source, expected)
    release = base / ("ui-release-" + expected[:16])
    bundle = release / "bundle"
    if release.exists() or release.is_symlink():
        protected_dir(release)
        verify_bundle(protected_dir(bundle), expected)
        if set(p.name for p in release.iterdir()) != {"bundle", "native-launch.sh", "proposed-viewer.conf", "proposed-native.conf"}:
            raise ValueError("Unexpected versioned release contents")
        # Idempotence only if the generated plans and native launcher are intact.
        expected_text = {
            "native-launch.sh": native_launcher(bundle),
            "proposed-viewer.conf": viewer_dropin(bundle),
            "proposed-native.conf": "[Service]\nExecStart=\nExecStart=" + str(release/"native-launch.sh") + "\n",
        }
        for name, raw in expected_text.items():
            p = release / name
            m = p.lstat()
            if not stat.S_ISREG(m.st_mode) or m.st_uid != 0 or m.st_mode & 0o022 or p.read_text("utf-8") != raw:
                raise ValueError("Unexpected staged release plan")
        return dict(summary, release=str(release), reused=True)
    temporary = Path(tempfile.mkdtemp(prefix=".ui-release-stage-", dir=base))
    try:
        copy_review_bundle(source, temporary/"bundle")
        verify_bundle(temporary/"bundle", expected)
        # Generate launch script using final path, while reading verified source.
        native = native_launcher(temporary/"bundle").replace(str(temporary/"bundle"), str(bundle))
        files = {
            "native-launch.sh": (native, 0o755),
            "proposed-viewer.conf": (viewer_dropin(bundle), 0o644),
            "proposed-native.conf": ("[Service]\nExecStart=\nExecStart=" + str(release/"native-launch.sh") + "\n", 0o644),
        }
        for name, (raw, mode) in files.items():
            p = temporary / name
            with p.open("x", encoding="utf-8", newline="\n") as out:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            p.chmod(mode)
        temporary.chmod(0o755)
        # Never replace a previously published release. Serialize staging via
        # exclusive directory creation at this exact target.
        release.mkdir(mode=0o700)
        try:
            for item in temporary.iterdir():
                item.rename(release/item.name)
            verify_bundle(release/"bundle", expected)
            release.chmod(0o755)
        except BaseException:
            # Leave an incomplete root-only release for inspection, never make
            # it available or recursively remove a computed production path.
            raise
        return dict(summary, release=str(release), reused=False)
    finally:
        # Only an empty, privately generated staging directory is removed.
        try:
            temporary.rmdir()
        except OSError:
            pass

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", required=True, type=Path)
    p.add_argument("--manifest-sha256", required=True)
    p.add_argument("--stage-only", action="store_true", help="Explicitly stage files, never activate services")
    a = p.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Run as root on the reviewed Debian Worker.")
    if not HEX.fullmatch(a.manifest_sha256):
        p.error("manifest SHA256 must be 64 lower-case hex characters")
    if not a.stage_only:
        print(json.dumps({"status":"verified-only", **verify_bundle(a.bundle, a.manifest_sha256)}))
        return
    result = stage(a.bundle, a.manifest_sha256)
    print(json.dumps({"status": "staged-not-active", "services_changed": False, **result}, sort_keys=True))

if __name__ == "__main__":
    main()
