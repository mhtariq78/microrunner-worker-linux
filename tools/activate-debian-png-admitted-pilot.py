#!/usr/bin/env python3
"""One approved, expiring PNG grant on this exact Debian Preview; no persistent enable."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import tempfile
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

BASE=Path("/opt/microrunner/png-consent-review")
TRUST=Path("/etc/microrunner/worker-batch-trust.json")
GRANTS=Path("/etc/microrunner/worker-batch-grants")
UNIT="microrunner-debian-batch.service"
GRANT_ID="image-reducer-png"
CLI="/usr/libexec/microrunner/debian-png-agreement.py"
BIN=Path("/opt/microrunner/debian-release/bin/microrunner-debian-worker")
WORKER="0bc2bfc750b3b857d130a51e66597a65"
BUILD="4196e86ea3ef726fa40d41f4688d44bc7d34fd8a396c7d16a42c2a1f25cf353a"
IMAGE="sha256:9bd4ce77401f225d48451800898109602086cbce57258f6d62a04c326fe65730"
MANIFEST="8bcf1b2abb6c7df1747c5a8a6bde40d0b8d7e3a8b962a02d8d0051af79cc0f5a"
RELEASE="9ddf4bbba5262538eb71b10cec3f72d834a1a77ac4f3cba4d6004456efc0df66"
FIELDS={"schema":1,"environment":"live","worker":WORKER,"build":BUILD,"service":"image-reducer","variant":"still-image-to-png-v1","manifest":MANIFEST,"release":RELEASE,"image":IMAGE,"memory_mib":128,"cpu_milli":1000,"seconds":20}

def unique(pairs):
    data=dict(pairs)
    if len(data)!=len(pairs):raise ValueError("Duplicate grant field")
    return data

def canonical(data):return json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")

def valid_hex(value,n):return type(value) is str and re.fullmatch(r"[0-9a-f]{"+str(n)+r"}",value) is not None

def checked_bundle(raw,now):
    data=json.loads(raw,object_pairs_hook=unique)
    if set(data)!={"operator","qualifier","kamaji","grant"}:raise ValueError("Unexpected grant package")
    keys=[data[k] for k in ("operator","qualifier","kamaji")]
    if not all(valid_hex(k,64) for k in keys) or len(set(keys))!=3 or any(hashlib.sha256(bytes.fromhex(k)).hexdigest()[:32]==WORKER for k in keys):raise ValueError("Signers must be independent of Worker and one another")
    grant=data["grant"]
    if type(grant) is not dict or set(grant)!={"record","authorization","qualification"} or type(grant["record"]) is not str:raise ValueError("Invalid grant")
    record=grant["record"].encode("ascii");r=json.loads(record,object_pairs_hook=unique)
    if set(r)!=set(FIELDS)|{"valid_from","expires_at"} or canonical(r)!=record or any(type(r[k]) is not type(v) or r[k]!=v for k,v in FIELDS.items()):raise ValueError("Grant scope differs from reviewed PNG pilot")
    if type(r["valid_from"]) is not int or type(r["expires_at"]) is not int or not 0<r["valid_from"]<=now<now+60<r["expires_at"]<=r["valid_from"]+900:raise ValueError("Grant missing or too close to expiry")
    for key,field,domain in ((keys[0],"authorization",b"microrunner-worker-batch-authorization-v1\0"),(keys[1],"qualification",b"microrunner-worker-batch-qualification-v1\0")):
        if not valid_hex(grant[field],128):raise ValueError("Invalid grant signature format")
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(bytes.fromhex(grant[field]),domain+record)
    trust={"schema":1,"worker":WORKER,"build":BUILD,"kamaji":keys[2],"operator":keys[0],"qualifier":keys[1],"grants":[GRANT_ID]}
    return r,grant,trust

def run(*argv,timeout=30):return subprocess.run(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout,check=True).stdout.strip()

def secure(path,directory=False):
    if path.resolve(strict=True)!=path:raise ValueError("Unexpected symlink")
    s=path.stat();kind=stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:raise ValueError("Unsafe root-owned path: "+str(path))

def atomic_new(path,data,mode):
    fd,name=tempfile.mkstemp(prefix=".png-grant-",dir=path.parent);tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
        os.link(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def create_grant_directory(path, gid):
    """Public signed records readable by the dedicated Worker, never writable by it."""
    if type(gid) is not int or gid<0:
        raise ValueError("Invalid grant group")
    path.mkdir(mode=0o700)
    owner=os.geteuid()
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        if os.fstat(fd).st_uid!=owner:
            raise RuntimeError("Unexpected grant directory owner")
        os.fchown(fd,owner,gid)
        # systemd UMask=0077 otherwise reduces mkdir(0755) to mode 0700.
        os.fchmod(fd,0o750)
        m=os.fstat(fd)
        if m.st_uid!=owner or m.st_gid!=gid or stat.S_IMODE(m.st_mode)!=0o750:
            raise RuntimeError("Grant directory permissions not verified")
    finally:
        os.close(fd)

def status(*args):
    out=run("runuser","-u","mr-admin","--","/usr/bin/python3","-I","-B",CLI,*args)
    m=re.fullmatch(r"PNG_AGREEMENT_REVISION=([0-9]+) ELIGIBLE=(True|False) AGREED=(True|False)",out)
    if not m:raise RuntimeError("Native agreement result unavailable")
    return int(m[1]),m[2]=="True",m[3]=="True"

def wait_batch_poll():
    """Only a current invocation's accepted signed poll establishes readiness."""
    invocation=run("systemctl","show",UNIT,"--property=InvocationID","--value")
    if not re.fullmatch("[0-9a-f]{32}",invocation) or invocation=="0"*32:
        print("PNG_BATCH_READINESS_INVOCATION_HELD",flush=True);raise RuntimeError("Native batch invocation unavailable")
    end=time.monotonic()+80
    while time.monotonic()<end:
        if run("systemctl","show",UNIT,"--property=InvocationID","--value")!=invocation:
            print("PNG_BATCH_READINESS_RESTARTED",flush=True);raise RuntimeError("Native batch restarted before accepted poll")
        log=run("journalctl","--boot","--no-pager","-o","cat","_SYSTEMD_INVOCATION_ID="+invocation,timeout=10)
        lines=log.splitlines()
        if any(line in ("KAMAJI_BATCH Ok(Idle)","KAMAJI_BATCH Ok(Accepted)") for line in lines):
            print("KAMAJI_BATCH_SIGNED_POLL_ACCEPTED",flush=True)
            return
        if any(line.startswith(("KAMAJI_BATCH_HELD:","KAMAJI_BATCH_GRANT_HELD ")) for line in lines):
            print("PNG_BATCH_READINESS_GRANT_HELD",flush=True);raise RuntimeError("Native batch rejected reviewed grant")
        time.sleep(3)
    print("PNG_BATCH_READINESS_TIME_LIMIT",flush=True);raise RuntimeError("Native batch signed poll not accepted within readiness window")

def main():
    if os.geteuid()!=0:raise RuntimeError("Use approved guest maintenance")
    for d in (BASE,*BASE.parents,TRUST.parent,*TRUST.parent.parents):secure(d,True)
    package=BASE/"grant-package.json";secure(package)
    raw=package.read_bytes();r,grant,trust=checked_bundle(raw,int(time.time()))
    if os.path.lexists(TRUST) or os.path.lexists(GRANTS):raise RuntimeError("Existing grant or trust requires review")
    secure(BIN)
    if hashlib.sha256(BIN.read_bytes()).hexdigest()!=BUILD:raise ValueError("Reviewed executable changed")
    # Reuse actual native fixture proof; verify current image/rootless account without rerunning fixture.
    run("/usr/bin/python3","-I","-B",str(BASE/"install-debian-png-native-consent.py"),"--apply",timeout=60)
    account=pwd.getpwnam("mr-vps-preview")
    uid=account.pw_uid
    if uid==0 or account.pw_gid==0:raise RuntimeError("Wrong runtime account")
    run("systemctl","start",f"user@{uid}.service")
    cmd=("runuser","-u","mr-vps-preview","--","env","-i","HOME=/var/lib/microrunner-batch-home",f"XDG_RUNTIME_DIR=/run/user/{uid}","PATH=/usr/bin:/bin","/usr/bin/podman","--remote=false")
    if run(*cmd,"info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}")!="true|v2":raise RuntimeError("Runtime not rootless cgroups v2")
    image=run(*cmd,"image","inspect","--format","{{.Id}}",IMAGE)
    if image.removeprefix("sha256:")!=IMAGE.removeprefix("sha256:"):raise RuntimeError("Pinned image unavailable")
    # Wait only for read-only agreement readiness. The user's explicit PNG pilot selection is applied once.
    end=time.monotonic()+45
    while True:
        try:
            rev,eligible,agreed=status()
            if eligible:break
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):pass
        if time.monotonic()>=end:raise RuntimeError("Native agreement not eligible; dispatch stays off")
        time.sleep(3)
    checked_bundle(raw,int(time.time()))
    new_grant=GRANTS/(GRANT_ID+".json");changed=False
    try:
        create_grant_directory(GRANTS,account.pw_gid)
        atomic_new(new_grant,canonical(grant)+b"\n",0o644)
        atomic_new(TRUST,canonical(trust)+b"\n",0o644)
        if not agreed:
            final,ok,selected=status("--opt-in","--revision",str(rev))
            if not ok or not selected:raise RuntimeError("Explicit agreement not confirmed")
            changed=True
        else:final=rev
        checked_bundle(raw,int(time.time()))
        remaining=r["expires_at"]-int(time.time())
        # Stop this one temporary service no later than grant expiry, keep control daemon alive.
        run("systemd-run",f"--unit=microrunner-png-grant-stop-{r['expires_at']}",f"--on-active={remaining}s","--collect","/usr/bin/systemctl","stop",UNIT)
        run("systemctl","start",UNIT)
        run("systemctl","is-active",UNIT)
        wait_batch_poll()
        print(f"PNG_NATIVE_PILOT_STARTED WORKER={WORKER} AGREEMENT_REV={final} EXPIRES={r['expires_at']}; PORTAL_RESULT_PENDING",flush=True)
    except Exception:
        subprocess.run(["systemctl","stop",UNIT],check=False,timeout=30)
        if changed:
            try:
                current,_,selected=status()
                if selected:status("--withdraw","--revision",str(current))
            except Exception:print("PNG_AGREEMENT_WITHDRAWAL_UNVERIFIED",flush=True)
        if TRUST.is_file() and TRUST.read_bytes()==canonical(trust)+b"\n":TRUST.unlink()
        if new_grant.is_file() and new_grant.read_bytes()==canonical(grant)+b"\n":new_grant.unlink()
        if GRANTS.is_dir() and not any(GRANTS.iterdir()):GRANTS.rmdir()
        raise

if __name__=="__main__":main()
