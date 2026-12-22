#!/usr/bin/env python3
"""Install native consent helpers, without granting or starting workloads."""
import argparse
import ast
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import tempfile

ASSETS=Path("/opt/microrunner/png-consent-review")
BROKER=Path("/usr/libexec/microrunner/kamaji-ui-enroll.py")
CLI=Path("/usr/libexec/microrunner/debian-png-agreement.py")
UNIT="microrunner-debian-batch.service"
AUTH=(Path("/etc/microrunner/worker-batch-trust.json"),Path("/etc/microrunner/worker-batch-grants"))
OLD="102dbbe414cac67620870378bb8b334235897139959a99c106d1829fab8002f7"
PINS={'kamaji-ui-enroll.py': '381cf98b2de5dd5a274ce93a969f6ec1878afe29ab60766704942628445f92e0', 'debian-png-agreement.py': 'aac91065b19c1e8321a7c33bdc95d0524f6b6b119af372db723c67af059e9ef1', 'prepare-debian-batch-user-runtime.py': '46ad8a67e500f3e60e8abfbf0d48f7ec98e6fab464f5c3a7b1f7d0f37601c64d'}

def digest(raw):return hashlib.sha256(raw).hexdigest()

def safe(path,directory=False):
    if path.resolve(strict=True)!=path:raise ValueError("Unsafe symbolic path")
    s=path.stat();kind=stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:raise ValueError("Unsafe root-owned path: "+str(path))
    return s

def read(path):
    safe(path)
    b=path.read_bytes()
    if len(b)>256*1024:raise ValueError("File too large")
    return b

def run(*argv):return subprocess.run(argv,check=True,timeout=30)

def installed_state():
    before=read(BROKER);h=digest(before)
    if h not in (OLD,PINS[BROKER.name]):raise ValueError("Unreviewed installed broker SHA256="+h)
    if os.path.lexists(CLI) and digest(read(CLI))!=PINS[CLI.name]:raise ValueError("Existing PNG CLI differs")
    return before

def validate():
    if os.geteuid()!=0:raise RuntimeError("Use authenticated guest root maintenance")
    for d in (ASSETS,*ASSETS.parents,BROKER.parent,*BROKER.parent.parents):safe(d,True)
    for n,h in PINS.items():
        content=read(ASSETS/n)
        if digest(content)!=h:raise ValueError("Asset checksum mismatch: "+n)
        ast.parse(content,filename=n)
    if any(os.path.lexists(a) for a in AUTH):raise RuntimeError("Prepare before grant installation")
    before=installed_state()
    run("/usr/bin/python3","-I","-B",str(ASSETS/"prepare-debian-batch-user-runtime.py"))
    return before

def write(path,data,mode,uid=0,gid=0):
    fd,name=tempfile.mkstemp(prefix=".png-consent-",dir=path.parent);tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);f.flush();os.fchmod(f.fileno(),mode);os.fchown(f.fileno(),uid,gid);os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def install():
    before=validate()
    backup=Path(tempfile.mkdtemp(prefix="microrunner-png-consent.",dir="/var/backups"))
    (backup/BROKER.name).write_bytes(before)
    if digest((backup/BROKER.name).read_bytes())!=digest(before):raise RuntimeError("Unverified broker backup")
    s=safe(BROKER);prior_cli=os.path.lexists(CLI)
    run("/usr/bin/python3","-I","-B",str(ASSETS/"prepare-debian-batch-user-runtime.py"),"--apply")
    try:
        write(BROKER,read(ASSETS/BROKER.name),stat.S_IMODE(s.st_mode),s.st_uid,s.st_gid)
        if not prior_cli:write(CLI,read(ASSETS/CLI.name),0o755)
        if digest(read(BROKER))!=PINS[BROKER.name] or digest(read(CLI))!=PINS[CLI.name]:raise RuntimeError("Consent helper checksum mismatch")
    except Exception:
        write(BROKER,before,stat.S_IMODE(s.st_mode),s.st_uid,s.st_gid)
        if not prior_cli and os.path.lexists(CLI) and digest(read(CLI))==PINS[CLI.name]:CLI.unlink()
        raise
    print("PNG_NATIVE_CONSENT_HELPERS_INSTALLED_DISABLED; NO_AGREEMENT_OR_GRANT_CHANGED",flush=True)
    print("BROKER_ROLLBACK",backup,flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--apply",action="store_true");a=p.parse_args()
    if a.apply:install()
    else:validate();print("PNG_NATIVE_CONSENT_PLAN_PASS_DISPATCH_OFF")
