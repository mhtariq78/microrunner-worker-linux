#!/usr/bin/env python3
"""Guarded, viewer-only trial. Activation requires reviewed live baseline and external mTLS proof."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time

VIEWER = "microrunner-worker-ui-https.service"
WATCH = ("microrunner-debian-batch.service", "microrunner-debian-control.service")
RUNTIME = Path("/run/microrunner-ui-trial")
DROPIN = Path("/etc/systemd/system") / (VIEWER+".d") / "50-microrunner-versioned-viewer.conf"
BASE = Path("/opt/microrunner")
HEX = re.compile(r"[a-f0-9]{64}")
NONCE = re.compile(r"[a-f0-9]{16}")
OLD = "/usr/local/bin/microrunner serve-https ${MR_WORKER_HTTPS_BIND} ${MR_WORKER_HTTPS_HOSTNAME} /opt/microrunner/https-ui/dist %d/tls.crt %d/tls.key %d/operator-ca.pem %d/operator-pins"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def protected(p, directory):
    p=Path(p)
    s=p.lstat()
    kind=stat.S_ISDIR if directory else stat.S_ISREG
    if p.resolve(strict=True) != p or not kind(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:
        raise ValueError("Unprotected trial component")
    if not directory and s.st_nlink!=1:
        raise ValueError("Unexpected trial file links")
    return p

def system(*args, capture=False):
    return subprocess.run(["/usr/bin/systemctl",*args],capture_output=capture,
                          text=True,check=True,timeout=25).stdout

def properties(unit):
    q=subprocess.run(["/usr/bin/systemctl","show",unit,"--no-pager","-p","LoadState","-p","ActiveState","-p","MainPID","-p","ExecStart"],
                     check=False,capture_output=True,text=True,timeout=10)
    fields=dict(line.split("=",1) for line in q.stdout.splitlines() if "=" in line)
    if q.returncode and fields.get("LoadState")!="not-found":
        raise ValueError("Unit query failed: "+unit)
    return fields

def watchers():
    out={}
    for unit in WATCH:
        data=properties(unit)
        if data.get("ActiveState")=="active":
            pid=int(data.get("MainPID","0"))
            if pid<=1:raise ValueError("Running Worker component has no PID")
            out[unit]=pid
    return out

def live_viewer(expected):
    data=properties(VIEWER)
    if data.get("ActiveState")!="active":
        raise ValueError("Existing Worker viewer is not active")
    pid=int(data.get("MainPID","0"))
    if pid<=1 or Path(f"/proc/{pid}/exe").resolve(strict=True)!=Path(expected):
        raise ValueError("Unexpected Worker viewer executable")
    return data

def old_viewer():
    data=live_viewer("/usr/local/bin/microrunner")
    raw=data.get("ExecStart","")
    match=re.search(r"(?:^|; )argv\[\]=([^;]+?)\s*;",raw)
    if not match or match.group(1).strip()!=OLD.replace("%d","/run/credentials/"+VIEWER):
        raise ValueError("Existing viewer command differs; inspect actual baseline")
    return data

def expected_dropin(bundle):
    return ("[Service]\nExecStart=\nExecStart="+str(bundle/"microrunner")
            +" serve-https ${MR_WORKER_HTTPS_BIND} ${MR_WORKER_HTTPS_HOSTNAME} "
            +str(bundle/"dist")+" %d/tls.crt %d/tls.key %d/operator-ca.pem %d/operator-pins\n").encode()

def timer_name(nonce):
    if not NONCE.fullmatch(nonce):raise ValueError("Invalid trial identity")
    return "microrunner-ui-rollback-"+nonce

@contextmanager
def locked():
    if not RUNTIME.exists():
        RUNTIME.mkdir(mode=0o700)
    protected(RUNTIME,True)
    if stat.S_IMODE(RUNTIME.stat().st_mode)!=0o700:raise ValueError("Unprotected trial state")
    lock=RUNTIME/"lock"
    fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    with os.fdopen(fd,"rb") as f:
        if os.fstat(f.fileno()).st_uid!=0 or os.fstat(f.fileno()).st_mode&0o077:raise ValueError("Unprotected trial lock")
        fcntl.flock(f,fcntl.LOCK_EX)
        yield

def state_path(nonce):
    timer_name(nonce)
    return RUNTIME/(nonce+".json")

def load(nonce):
    path=state_path(nonce)
    if not path.exists():return None
    protected(path,False)
    if path.stat().st_size>8192:raise ValueError("Invalid trial state")
    s=json.loads(path.read_text("ascii"))
    if s.get("nonce")!=nonce:raise ValueError("Invalid trial state identity")
    return s

def save(s):
    fd,tmp=tempfile.mkstemp(prefix=".pending-",dir=RUNTIME)
    try:
        with os.fdopen(fd,"w",encoding="ascii") as out:
            json.dump(s,out,sort_keys=True,separators=(",",":"))
            out.flush();os.fsync(out.fileno())
        os.replace(tmp,state_path(s["nonce"]))
    finally:
        try:os.unlink(tmp)
        except FileNotFoundError:pass

def write_dropin(raw):
    if not DROPIN.parent.exists():DROPIN.parent.mkdir(mode=0o755)
    protected(DROPIN.parent,True)
    fd,tmp=tempfile.mkstemp(prefix=".mr-ui-dropin-",dir=DROPIN.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw);f.flush();os.fchmod(f.fileno(),0o644);os.fsync(f.fileno())
        # Link publishes only the complete file and refuses an existing target.
        os.link(tmp,DROPIN,follow_symlinks=False)
    finally:
        os.unlink(tmp)

def rollback(s):
    if s["status"] in ("confirmed","rolled-back"):return
    if DROPIN.exists() or DROPIN.is_symlink():
        protected(DROPIN,False)
        if sha(DROPIN.read_bytes())!=s["dropin"]:
            raise ValueError("Trial drop-in changed; refusing to remove another update")
        DROPIN.unlink()
        system("daemon-reload")
        system("restart",VIEWER)
        live_viewer("/usr/local/bin/microrunner")
    elif s["status"]=="active":
        # A restart may have succeeded just before an operator removed the
        # drop-in. Never silently report rollback if the old executable differs.
        system("daemon-reload")
        system("restart",VIEWER)
        live_viewer("/usr/local/bin/microrunner")
    s["status"]="rolled-back"
    save(s)

def arm_rollback(nonce,helper):
    subprocess.run(["/usr/bin/systemd-run","--quiet","--unit="+timer_name(nonce),
                    "--on-active=180s","--timer-property=AccuracySec=1s",
                    "/usr/bin/python3","-I","-B",str(helper),"--rollback",nonce],
                   check=True,timeout=15)

def reviewed_baseline():
    # No mutable module lookup when invoked by systemd timer. The companion
    # must live beside the reviewed, root-protected activation helper.
    path=protected(Path(__file__).resolve().with_name("preflight_debian_shared_ui.py"),False)
    sys.path.insert(0,str(path.parent))
    import preflight_debian_shared_ui as p
    units={u:p.unit_info(u) for u in p.UI_UNITS}
    data={"files":{s:p.file_info(s,contents=True) for s in p.PUBLIC_FILES},
          "protected_metadata":{s:{k:v for k,v in p.file_info(s).items() if k!="bytes"} for s in p.METADATA_ONLY},
          "assets":{s:p.asset_tree(s) for s in p.ASSETS},
          "units":{k:v["config"] for k,v in units.items()}}
    return p,p.stable_digest(data)

def begin(expected,manifest,helper):
    for path in RUNTIME.glob("*.json"):
        old=load(path.stem)
        if old and old["status"] in ("armed","active"):
            raise ValueError("Earlier viewer trial still pending or needs rollback")
    p,baseline=reviewed_baseline()
    if baseline!=expected:raise ValueError("Actual Worker baseline changed; do not activate")
    release=BASE/("ui-release-"+manifest[:16])
    bundle=protected(protected(release,True)/"bundle",True)
    p.verify_bundle(bundle,manifest)
    raw=expected_dropin(bundle)
    if protected(release/"proposed-viewer.conf",False).read_bytes()!=raw:raise ValueError("Staged viewer plan differs")
    if DROPIN.exists() or DROPIN.is_symlink():raise ValueError("Existing viewer override; do not replace")
    old_viewer()
    watching=watchers()
    if not watching:raise ValueError("No running Worker control/batch process to preserve")
    nonce=secrets.token_hex(8)
    s={"nonce":nonce,"status":"armed","dropin":sha(raw),"bundle":str(bundle),"watch":watching,
       "html":sha((bundle/"dist/index.html").read_bytes()),"expires":int(time.time())+170}
    save(s)
    try:
        arm_rollback(nonce,helper)
    except BaseException:
        s["status"]="rolled-back";save(s);raise
    try:
        write_dropin(raw)
        s["status"]="active"
        save(s)
        system("daemon-reload")
        system("restart",VIEWER)
        live_viewer(bundle/"microrunner")
        if watchers()!=watching:raise ValueError("Worker component PID changed during trial")
        return {"status":"trial-awaiting-authenticated-https-check","nonce":nonce,"expected_html_sha256":s["html"],"expires":s["expires"]}
    except BaseException:
        rollback(s)
        raise

def confirm(nonce,html):
    s=load(nonce)
    if not s or s["status"]!="active" or int(time.time())>=s["expires"]:
        raise ValueError("No current trial to confirm")
    if html!=s["html"]:raise ValueError("Independent mTLS HTML digest differs; leave rollback armed")
    if sha(protected(DROPIN,False).read_bytes())!=s["dropin"]:raise ValueError("Trial drop-in differs")
    live_viewer(Path(s["bundle"])/"microrunner")
    if watchers()!=s["watch"]:raise ValueError("Worker process changed; leave rollback armed")
    s["status"]="confirmed";save(s)
    # The timer can race this call, but its locked rollback sees confirmed.
    system("stop",timer_name(nonce)+".timer")
    return {"status":"viewer-activated","worker_processes_unchanged":True}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--begin",action="store_true")
    group.add_argument("--confirm",metavar="NONCE")
    group.add_argument("--rollback",metavar="NONCE")
    p.add_argument("--baseline-sha256")
    p.add_argument("--manifest-sha256")
    p.add_argument("--verified-html-sha256",help="Digest measured independently through pre-existing authenticated mTLS")
    a=p.parse_args()
    if os.geteuid()!=0:raise SystemExit("Run reviewed activation helper as root")
    helper=protected(Path(__file__).resolve(strict=True),False)
    protected(helper.parent,True)
    with locked():
        if a.begin:
            if not HEX.fullmatch(a.baseline_sha256 or "") or not HEX.fullmatch(a.manifest_sha256 or ""):
                p.error("Both reviewed baseline and manifest SHA256 required")
            print(json.dumps(begin(a.baseline_sha256,a.manifest_sha256,helper),sort_keys=True))
        elif a.confirm:
            if not HEX.fullmatch(a.verified_html_sha256 or ""):p.error("Independent HTTPS HTML digest required")
            print(json.dumps(confirm(a.confirm,a.verified_html_sha256),sort_keys=True))
        else:
            s=load(a.rollback)
            if s:rollback(s)
            print("VIEWER_ROLLBACK_CHECKED")
if __name__=="__main__":
    main()
