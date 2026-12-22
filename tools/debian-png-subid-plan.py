#!/usr/bin/env python3
"""Plan or explicitly prepare only mr-vps-preview's nonoverlapping rootless sub-ID range.
No dispatch, enrollment, credentials, grants, or remote access changes.
"""
import argparse
import fcntl
import grp
import hashlib
import os
from pathlib import Path
import pwd
import shutil
import stat
import subprocess
import tempfile

USER = "mr-vps-preview"
PATHS = (Path("/etc/subuid"), Path("/etc/subgid"))
UNIT = "microrunner-debian-batch.service"
BUILD = "4196e86ea3ef726fa40d41f4688d44bc7d34fd8a396c7d16a42c2a1f25cf353a"
BIN = Path("/opt/microrunner/debian-release/bin/microrunner-debian-worker")
COUNT = 65536


def read_map(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError("unsafe subordinate-ID file")
    rows = []
    for line in path.read_text("ascii").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        owner, start, count = line.split(":")
        lo, length = int(start), int(count)
        if lo < 1 or length < 1 or lo + length > 2**32:
            raise ValueError("invalid subordinate-ID interval")
        rows.append((owner, lo, lo + length))
    return rows


def intersects(lo, hi, ranges):
    return any(a < hi and lo < b for a, b in ranges)


def plan(maps, uid, reserved, minimum, maximum):
    mine = [[(a, b) for owner, a, b in rows if owner in (USER, str(uid))] for rows in maps]
    others = [[(a, b) for owner, a, b in rows if owner not in (USER, str(uid))] for rows in maps]
    if any(mine):
        if all(len(v) == 1 and v[0][1] - v[0][0] >= COUNT and v[0][0] >= minimum
               and not intersects(*v[0], o + reserved) for v, o in zip(mine, others)):
            return None
        raise ValueError("partial, insufficient or overlapping existing mapping; manual review")
    blocked = others[0] + others[1] + reserved
    for lo in range(minimum, maximum - COUNT + 2, COUNT):
        if not intersects(lo, lo + COUNT, blocked):
            return lo, lo + COUNT - 1
    raise ValueError("no suitable free subordinate interval")


def check_install():
    if os.geteuid() != 0:
        raise ValueError("authenticated root maintenance required")
    if BIN.is_symlink() or not BIN.is_file() or hashlib.sha256(BIN.read_bytes()).hexdigest() != BUILD:
        raise ValueError("exact installed PNG review build required")
    status = subprocess.run(["systemctl", "is-enabled", UNIT], text=True, capture_output=True, check=False)
    if status.stdout.strip() != "disabled" or subprocess.run(["systemctl", "is-active", "--quiet", UNIT], check=False).returncode == 0:
        raise ValueError("batch service must be disabled/inactive")
    for name in ("worker-batch-trust.json", "worker-batch-grants"):
        p = Path("/etc/microrunner") / name
        if p.exists() or p.is_symlink():
            raise ValueError("authorization present; no setup change")
    account = pwd.getpwnam(USER)
    if not (0 < account.pw_uid < 60000 and 0 < account.pw_gid < 60000 and account.pw_shell == "/usr/sbin/nologin"):
        raise ValueError("unexpected service account")
    return account


def limits():
    fields = {}
    for line in Path("/etc/login.defs").read_text().splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) == 2 and parts[0] in {"SUB_UID_MIN", "SUB_UID_MAX", "SUB_GID_MIN", "SUB_GID_MAX"}:
            fields[parts[0]] = int(parts[1])
    return max(100000, fields.get("SUB_UID_MIN", 100000), fields.get("SUB_GID_MIN", 100000)), min(600100000, fields.get("SUB_UID_MAX", 600100000), fields.get("SUB_GID_MAX", 600100000))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="explicitly add only this account's verified interval")
    args = parser.parse_args()
    os.umask(0o077)
    account = check_install()
    with open("/run/lock/microrunner-png-subid.lock", "a", encoding="ascii") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        maps = [read_map(p) for p in PATHS]
        reserved = [(u.pw_uid, u.pw_uid + 1) for u in pwd.getpwall()] + [(g.gr_gid, g.gr_gid + 1) for g in grp.getgrall()]
        interval = plan(maps, account.pw_uid, reserved, *limits())
        if interval is None:
            print("PNG_SUBID_ALREADY_CONFIGURED")
            return
        lo, hi = interval
        print(f"PNG_SUBID_PLAN account={USER} range={lo}-{hi}")
        if not args.apply:
            return
        backup = Path(tempfile.mkdtemp(prefix="microrunner-png-subid.", dir="/var/backups"))
        for p in PATHS:
            shutil.copy2(p, backup / p.name)
        # usermod maintains shadow-utils locking; re-read all mappings after the scoped operation.
        check_install()
        if [read_map(p) for p in PATHS] != maps:
            raise ValueError("concurrent mapping change; refuse")
        subprocess.run(["/usr/sbin/usermod", "--add-subuids", f"{lo}-{hi}", "--add-subgids", f"{lo}-{hi}", USER], check=True)
        new_maps = [read_map(p) for p in PATHS]
        for old, new in zip(maps, new_maps):
            ours = [r for r in new if r[0] in (USER, str(account.pw_uid))]
            if len(ours) != 1 or ours[0][1:] != (lo, hi + 1) or sorted(r for r in new if r not in ours) != sorted(old):
                raise ValueError("post-change mapping verification failed; preserve backup for review")
        if plan(new_maps, account.pw_uid, reserved, *limits()) is not None:
            raise ValueError("post-change mapping missing")
        print("PNG_SUBID_READY; DISPATCH_UNCHANGED")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"PNG_SUBID_HELD: {exc}") from None
