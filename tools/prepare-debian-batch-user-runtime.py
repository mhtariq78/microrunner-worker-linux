#!/usr/bin/env python3
"""Default-off preparation of the exact account's systemd user manager dependency."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import pwd
import stat
import subprocess
import tempfile

UNIT="microrunner-debian-batch.service"
ACCOUNT="mr-vps-preview"
ROOT=Path("/etc/systemd/system")
UNIT_DIR=ROOT/(UNIT+".d")
DROP=UNIT_DIR/"10-user-runtime.conf"
BIN=Path("/opt/microrunner/debian-release/bin/microrunner-debian-worker")
BUILD="4196e86ea3ef726fa40d41f4688d44bc7d34fd8a396c7d16a42c2a1f25cf353a"
UNIT_FILE=Path("/usr/lib/systemd/system")/UNIT
AUTH=(Path("/etc/microrunner/worker-batch-trust.json"),Path("/etc/microrunner/worker-batch-grants"))


def unit_text(uid):
    if type(uid) is not int or not 1<=uid<2**32-1:
        raise ValueError("Require non-root numeric service account UID")
    dependency=f"user@{uid}.service"
    return f"[Unit]\nRequires={dependency}\nAfter={dependency}\n".encode("ascii")


def command(*argv,checked=True):
    result=subprocess.run(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          text=True,timeout=15,check=checked)
    return result.returncode,result.stdout.strip()


def trusted(path, directory=False):
    if path.resolve(strict=True)!=path:
        raise ValueError("Unexpected symlink")
    s=path.stat()
    kind=stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:
        raise ValueError("Unsafe root-owned runtime dependency path: "+str(path))
    return s


def assert_disabled():
    if command("systemctl","is-enabled",UNIT,checked=False)[1]!="disabled":
        raise RuntimeError("Batch service must remain disabled")
    if command("systemctl","is-active",UNIT,checked=False)[1]!="inactive":
        raise RuntimeError("Batch service must remain inactive")
    if any(os.path.lexists(p) for p in AUTH):
        raise RuntimeError("Prepare before installing authorization")


def plan():
    if os.geteuid()!=0:
        raise RuntimeError("Use authenticated guest root maintenance")
    assert_disabled()
    trusted(BIN)
    if sha256(BIN.read_bytes()).hexdigest()!=BUILD:
        raise ValueError("Unexpected reviewed Worker build")
    account=pwd.getpwnam(ACCOUNT)
    if account.pw_uid==0 or account.pw_gid==0 or account.pw_shell!="/usr/sbin/nologin":
        raise ValueError("Unexpected service account")
    trusted(UNIT_FILE)
    if f"User={ACCOUNT}" not in UNIT_FILE.read_text().splitlines():
        raise ValueError("Unexpected installed batch service account")
    for parent in (ROOT,*ROOT.parents):
        trusted(parent,directory=True)
    if os.path.lexists(UNIT_DIR):
        trusted(UNIT_DIR,directory=True)
    raw=unit_text(account.pw_uid)
    if os.path.lexists(DROP):
        trusted(DROP)
        if DROP.read_bytes()!=raw:
            raise ValueError("Existing runtime drop-in differs; no update made")
    return account.pw_uid,raw


def apply():
    uid,raw=plan()
    if not os.path.lexists(UNIT_DIR):
        UNIT_DIR.mkdir(mode=0o755)
    trusted(UNIT_DIR,directory=True)
    created=False
    if not os.path.lexists(DROP):
        fd,name=tempfile.mkstemp(prefix=".runtime-",dir=UNIT_DIR)
        stage=Path(name)
        try:
            with os.fdopen(fd,"wb") as file:
                file.write(raw)
                file.flush()
                os.fchmod(file.fileno(),0o644)
                os.fsync(file.fileno())
            os.link(stage,DROP)
            created=True
        finally:
            stage.unlink(missing_ok=True)
    try:
        assert_disabled()
        if DROP.read_bytes()!=raw:
            raise ValueError("Runtime dependency checksum mismatch")
        command("systemctl","daemon-reload")
        dependency=f"user@{uid}.service"
        for prop in ("Requires","After"):
            if dependency not in command("systemctl","show",UNIT,"-p",prop,"--value")[1].split():
                raise RuntimeError("Runtime dependency did not load")
        assert_disabled()
    except Exception:
        if created and DROP.read_bytes()==raw:
            DROP.unlink()
            command("systemctl","daemon-reload")
        raise
    print(f"PNG_BATCH_USER_RUNTIME_READY UID={uid}; DISPATCH_UNCHANGED")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply",action="store_true",help="Install dependency only; never starts or enables batch service")
    a=p.parse_args()
    try:
        if a.apply:
            apply()
        else:
            uid,raw=plan()
            print(f"PNG_BATCH_USER_RUNTIME_PLAN UID={uid}")
            print(raw.decode("ascii"),end="")
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        p.error(str(exc))