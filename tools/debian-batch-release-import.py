#!/usr/bin/env python3
"""Import an independently pinned, signed v2 release into an inactive Debian Worker.

Public trust pins are *operator supplied*, never obtained from the signed envelope.
This imports only authorizations; it neither changes agreements nor starts a service.
"""
import argparse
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

TRUST=Path("/etc/microrunner/worker-batch-trust.json")
GRANTS=Path("/etc/microrunner/worker-batch-grants")
BIN=Path("/opt/microrunner/debian-release/bin/microrunner-debian-worker")
UNIT="microrunner-debian-batch.service"
ACCOUNT="mr-vps-preview"
PIN_FIELDS={"schema","worker","build","kamaji","operator","qualifier","approved_scopes"}
SCOPE_FIELDS={"service","variant","manifest","release","image","memory_mib","cpu_milli","seconds"}
REC_FIELDS={"schema","environment","worker","build","valid_from","expires_at","scopes"}
PACK_FIELDS={"record","authorization","qualification"}
SUPPORTED={"image-reducer","word-to-pdf","synthetic-render","data-analytics"}
MAX=32768
WINDOW=7*86400

def unique(pairs):
    obj=dict(pairs)
    if len(obj)!=len(pairs):raise ValueError("duplicate field")
    return obj

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")

def hexstr(val,n):
    return type(val) is str and re.fullmatch("[0-9a-f]{"+str(n)+"}",val) is not None

def word(val):
    return type(val) is str and re.fullmatch("[a-z][a-z0-9-]{0,63}",val) is not None

def scope(item):
    if (type(item) is not dict or set(item)!=SCOPE_FIELDS or not word(item["service"])
         or item["service"] not in SUPPORTED or not word(item["variant"])
         or item["service"]=="image-reducer" and item["variant"]!="still-image-to-png-v1"
         or item["service"]=="data-analytics" and item["variant"]!="closed-collection-summary-v1"
         or not hexstr(item["manifest"],64) or not hexstr(item["release"],64)
         or type(item["image"]) is not str or not item["image"].startswith("sha256:")
         or not hexstr(item["image"][7:],64)
         or any(type(item[n]) is not int for n in ("memory_mib","cpu_milli","seconds"))
         or not 32<=item["memory_mib"]<=4096 or not 100<=item["cpu_milli"]<=2000 or not 1<=item["seconds"]<=55):
        raise ValueError("unsupported scope")
    return item["service"],item["variant"],item["manifest"]

def verify(pins_raw,envelope_raw,now):
    if not 0<len(pins_raw)<=MAX or not 0<len(envelope_raw)<=MAX:raise ValueError("oversized release")
    pins=json.loads(pins_raw,object_pairs_hook=unique)
    if (type(pins) is not dict or set(pins)!=PIN_FIELDS or type(pins["schema"]) is not int or pins["schema"]!=2
        or not hexstr(pins["worker"],32) or not hexstr(pins["build"],64)):
        raise ValueError("local trust invalid")
    signers=[pins[k] for k in ("operator","qualifier","kamaji")]
    if (any(not hexstr(k,64) for k in signers) or len(set(signers))!=3
        or any(hashlib.sha256(bytes.fromhex(k)).hexdigest()[:32]==pins["worker"] for k in signers)):
        raise ValueError("signer roles not independent")
    approved=pins["approved_scopes"]
    if type(approved) is not list or not 1<=len(approved)<=32:raise ValueError("scope set length")
    keys=[scope(s) for s in approved]
    if keys!=sorted(keys) or len(set(keys))!=len(keys):raise ValueError("scope set not canonical")
    env=json.loads(envelope_raw,object_pairs_hook=unique)
    if type(env) is not dict or set(env)!=PACK_FIELDS or type(env["record"]) is not str:raise ValueError("invalid signed envelope")
    raw=env["record"].encode("ascii")
    if not 0<len(raw)<=24576:raise ValueError("record length")
    for key,field,domain in ((signers[0],"authorization",b"microrunner-worker-batch-release-authorization-v2\0"),
                              (signers[1],"qualification",b"microrunner-worker-batch-release-qualification-v2\0")):
        if not hexstr(env[field],128):raise ValueError("invalid signature")
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(bytes.fromhex(env[field]),domain+raw)
    rec=json.loads(raw,object_pairs_hook=unique)
    if (type(rec) is not dict or set(rec)!=REC_FIELDS or canonical(rec)!=raw
        or type(rec["schema"]) is not int or rec["schema"]!=2 or rec["environment"]!="live"
        or rec["worker"]!=pins["worker"] or rec["build"]!=pins["build"]
        or type(rec["valid_from"]) is not int or type(rec["expires_at"]) is not int
        or not 0<rec["valid_from"]<=now<now+60<rec["expires_at"]<=rec["valid_from"]+WINDOW
        or type(rec["scopes"]) is not list or [scope(s) for s in rec["scopes"]]!=keys
        or canonical(rec["scopes"])!=canonical(approved)):
        raise ValueError("release not equal to exact approved set or validity")
    return pins,env,rec

def secure(path,directory=False):
    if path.resolve(strict=True)!=path:raise ValueError("unsafe path")
    s=path.stat()
    if not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)) or s.st_uid!=0 or s.st_mode&0o022:
        raise ValueError("untrusted root-owned path")
    return s

def read(path):
    for p in path.parents:secure(p,True)
    if secure(path).st_size>MAX:raise ValueError("oversized input")
    return path.read_bytes()

def run(*args):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=15).stdout.strip()

def off():
    a=subprocess.run(("systemctl","is-active",UNIT),capture_output=True,text=True,timeout=5)
    b=subprocess.run(("systemctl","is-enabled",UNIT),capture_output=True,text=True,timeout=5)
    if a.stdout.strip()!="inactive" or b.stdout.strip()!="disabled":raise RuntimeError("batch must remain disabled and inactive")

def write_new(path,content,gid,mode):
    fd,name=tempfile.mkstemp(prefix=".batch-v2-",dir=path.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(content);f.flush();os.fchown(f.fileno(),0,gid);os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
        os.link(tmp,path,follow_symlinks=False)
    finally:tmp.unlink(missing_ok=True)

def install(pins,env,rec):
    off()
    for p in TRUST.parents:secure(p,True)
    secure(BIN)
    if hashlib.sha256(BIN.read_bytes()).hexdigest()!=pins["build"]:raise RuntimeError("installed build changed")
    account=pwd.getpwnam(ACCOUNT)
    if account.pw_uid==0 or account.pw_gid==0:raise RuntimeError("wrong Worker account")
    # Check the existing rootless runtime and every locally pinned image before import.
    command=("runuser","-u",ACCOUNT,"--","env","-i","HOME=/var/lib/microrunner-batch-home",
             f"XDG_RUNTIME_DIR=/run/user/{account.pw_uid}","PATH=/usr/bin:/bin","/usr/bin/podman","--remote=false")
    if run(*command,"info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}")!="true|v2":
        raise RuntimeError("rootless cgroups unavailable")
    for s in rec["scopes"]:
        actual=run(*command,"image","inspect","--format","{{.Id}}",s["image"])
        if actual.removeprefix("sha256:")!=s["image"][7:]:raise RuntimeError("pinned image absent")
    verify(canonical(pins),canonical(env),int(time.time()))
    if any(os.path.lexists(p) for p in (TRUST,GRANTS)):raise RuntimeError("existing trust or grants require explicit reconciliation")
    target=GRANTS/"batch-release-v2.json"
    trusted=canonical(pins)+b"\n";signed=canonical(env)+b"\n"
    GRANTS.mkdir(mode=0o700)
    fd=os.open(GRANTS,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fchown(fd,0,account.pw_gid);os.fchmod(fd,0o750)
        st=os.fstat(fd)
        if (st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode))!=(0,account.pw_gid,0o750):raise RuntimeError("unsafe grants directory")
        write_new(target,signed,account.pw_gid,0o640)
        os.fsync(fd)
        # Trust is the final commit point; the service remains inactive even after import.
        write_new(TRUST,trusted,account.pw_gid,0o640)
        off()
    except Exception:
        if TRUST.is_file() and TRUST.read_bytes()==trusted:TRUST.unlink()
        if target.is_file() and target.read_bytes()==signed:target.unlink()
        if not any(GRANTS.iterdir()):GRANTS.rmdir()
        raise
    finally:os.close(fd)
    print("BATCH_V2_RELEASE_IMPORTED_DISPATCH_OFF",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pins",required=True,type=Path,help="Separate locally approved trust anchors and exact scopes")
    p.add_argument("--envelope",required=True,type=Path,help="Signed public release envelope")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    if os.geteuid()!=0:p.exit(2,"Use local root maintenance.\n")
    try:
        pins,env,rec=verify(read(a.pins),read(a.envelope),int(time.time()))
        if a.apply:install(pins,env,rec)
        else:print("BATCH_V2_RELEASE_VERIFIED_NO_WRITE",len(rec["scopes"]),rec["expires_at"])
    except Exception:
        p.exit(2,"BATCH_V2_RELEASE_IMPORT_HELD; no activation attempted.\n")

if __name__=="__main__":main()
