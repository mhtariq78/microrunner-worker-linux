#!/usr/bin/env python3
"""Qualify an independently reviewed group of deterministic OCI recipes in one pass.

Default is read-only plan. Explicit local admin --qualify requires batch stopped,
root-owned exact assets, native rootless runtime, reserved resource headroom.
It NEVER creates trust, agreements, release signatures or starts dispatch.
"""
import argparse,hashlib,json,os
from pathlib import Path
import pwd,re,runpy,secrets,selectors,shutil,stat,subprocess,time
WORD=runpy.run_path(str(Path(__file__).with_name("word-sample-pdf-fingerprint.py")))

FIELDS={"service","variant","manifest","release","image","archive","archive_sha256","fixture","fixture_sha256",
        "output_sha256","memory_mib","cpu_milli","seconds"}
SUPPORTED={("image-reducer","still-image-to-png-v1"):["--decode"],
           ("synthetic-render","synthetic-v1"):[],
           ("data-analytics","closed-collection-summary-v1"):[],
           ("word-to-pdf","built-in-sample-to-pdf-v1"):[]}
HEX=re.compile("[a-f0-9]{64}")
FILE=re.compile("[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}")
ACCOUNT="mr-vps-preview"
HOME=Path("/var/lib/microrunner-batch-home")
UNIT="microrunner-debian-batch.service"
BIN=Path("/opt/microrunner/debian-release/bin/microrunner-debian-worker")
WORKER_ID=re.compile("[a-f0-9]{32}")

def unique(pairs):
    d=dict(pairs)
    if len(d)!=len(pairs):raise ValueError("duplicate field")
    return d

def parse(raw):
    if type(raw) is not bytes or not 0<len(raw)<=32768:raise ValueError("manifest length")
    obj=json.loads(raw,object_pairs_hook=unique)
    if type(obj) is not dict or set(obj)!={"schema","worker","build","recipes"} or type(obj["schema"]) is not int or obj["schema"]!=1:
        raise ValueError("wrong manifest")
    if type(obj["worker"]) is not str or not WORKER_ID.fullmatch(obj["worker"]) or type(obj["build"]) is not str or not HEX.fullmatch(obj["build"]):raise ValueError("missing exact Worker/build")
    rows=obj["recipes"]
    if type(rows) is not list or not 1<=len(rows)<=len(SUPPORTED):raise ValueError("recipe count")
    seen=set()
    for r in rows:
        if type(r) is not dict or set(r) not in (FIELDS,FIELDS|{"output_mode"}):raise ValueError("wrong fields")
        if type(r["service"]) is not str or type(r["variant"]) is not str:raise ValueError("invalid scope")
        key=r["service"],r["variant"]
        if key not in SUPPORTED or key in seen:raise ValueError("unsupported or duplicate deterministic scope")
        seen.add(key)
        is_word=key==("word-to-pdf","built-in-sample-to-pdf-v1")
        if is_word:
            if r.get("output_mode")!=WORD["MODE"] or r["fixture_sha256"]!=WORD["INPUT_SHA"] or type(r["memory_mib"]) is not int or r["memory_mib"]<512:raise ValueError("Word exact sample and fingerprint mode required")
        elif "output_mode" in r:raise ValueError("Unexpected output mode")
        if (type(r["image"]) is not str or not r["image"].startswith("sha256:") or not HEX.fullmatch(r["image"][7:])
            or any(type(r[k]) is not str or not HEX.fullmatch(r[k]) for k in ("manifest","release","archive_sha256","fixture_sha256","output_sha256"))
            or any(type(r[k]) is not str or not FILE.fullmatch(r[k]) or r[k] in (".","..") for k in ("archive","fixture"))
            or any(type(r[k]) is not int for k in ("memory_mib","cpu_milli","seconds"))
            or not 32<=r["memory_mib"]<=4096 or not 100<=r["cpu_milli"]<=2000 or not 1<=r["seconds"]<=55):
            raise ValueError("invalid image, asset, or limits")
    return rows

def secure(p,directory=False):
    if p.resolve(strict=True)!=p:raise ValueError("unsafe asset path")
    s=p.stat()
    if not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)) or s.st_uid!=0 or s.st_mode&0o022:
        raise ValueError("untrusted asset owner")
    return s

def pin(path,expected,limit):
    s=secure(path)
    if not 0<s.st_size<=limit:raise ValueError("asset size")
    with path.open("rb") as f:h=hashlib.file_digest(f,"sha256").hexdigest()
    if h!=expected:raise ValueError("asset hash")
    return s.st_size

def run(*cmd,timeout=45):
    return subprocess.run(cmd,check=True,timeout=timeout,capture_output=True,text=True).stdout.strip()

def mem_available():
    for l in Path("/proc/meminfo").read_text().splitlines():
        if l.startswith("MemAvailable:"):return int(l.split()[1])//1024
    raise RuntimeError("missing headroom")

def stopped():
    return subprocess.run(("systemctl","is-active",UNIT),capture_output=True,text=True,timeout=5).stdout.strip()=="inactive"

def bounded(command,fixture,deadline):
    # File stdin and nonblocking stdout; the output bound applies before buffering.
    with fixture.open("rb") as stream:
        with subprocess.Popen(command,stdin=stream,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
            try:
                with selectors.DefaultSelector() as sel:
                    sel.register(p.stdout,selectors.EVENT_READ)
                    data=bytearray();end=time.monotonic()+deadline
                    while True:
                        remaining=end-time.monotonic()
                        if remaining<=0:raise TimeoutError("fixture time limit")
                        if not sel.select(remaining):raise TimeoutError("fixture time limit")
                        chunk=os.read(p.stdout.fileno(),65536)
                        if not chunk:break
                        if len(data)+len(chunk)>4_000_000:raise ValueError("fixture output too large")
                        data.extend(chunk)
                    if p.wait(timeout=max(.1,end-time.monotonic()))!=0:raise RuntimeError("fixture failed")
                    return bytes(data)
            finally:
                if p.poll() is None:p.kill();p.wait()

def runtime_args(pod,name,r):
    word=r["service"]=="word-to-pdf" and r["variant"]=="built-in-sample-to-pdf-v1"
    return (*pod,"run","--name",name,"--rm","--pull=never","--interactive","--network=none","--read-only",
            "--cap-drop=ALL","--security-opt=no-new-privileges","--pids-limit=64","--user=65534:65534" if word else "--user=65532:65532",
            "--log-driver=none","--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777" if word else "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=32m","--ulimit=nofile=256:256",
            f'--memory={r["memory_mib"]}m',f'--memory-swap={r["memory_mib"]}m',f'--cpus={r["cpu_milli"]/1000:.3f}',
            f'--timeout={r["seconds"]}',r["image"],*SUPPORTED[(r["service"],r["variant"])])

def capacity_requirements(size,r):
    # Actual Word cold import used 1.4 GiB peak in the isolated review.
    # Reserve a further control/batch margin; do not start it on the 2GiB canary.
    extra=2048 if r["service"]=="word-to-pdf" else 0
    return (3*size+128*1024*1024,max(extra,r["memory_mib"]+512,2*((size+1048575)//1048576)+512))

def output_fingerprint(r,out):
    actual=hashlib.sha256(out).hexdigest()
    checked=WORD["fingerprint"](out) if r.get("output_mode")==WORD["MODE"] else actual
    if checked!=r["output_sha256"]:raise RuntimeError("fixture result mismatch")
    return (actual,checked)

def qualify(paths,rows,worker,build):
    if not stopped():raise RuntimeError("batch workload active; no qualification starts")
    secure(BIN)
    with BIN.open("rb") as f:
        if hashlib.file_digest(f,"sha256").hexdigest()!=build:raise RuntimeError("different Worker build")
    observed=json.loads(run("runuser","-u","mr-admin","--","/usr/bin/python3","-I","-B","/usr/libexec/microrunner/debian-batch-agreements.py","--expected-worker",worker,timeout=30))
    if observed.get("worker")!=worker:raise RuntimeError("different enrolled Worker")
    account=pwd.getpwnam(ACCOUNT)
    if not account.pw_uid or not account.pw_gid or HOME.resolve(strict=True)!=HOME or HOME.stat().st_uid!=account.pw_uid:
        raise RuntimeError("wrong dedicated Worker runtime account")
    run("systemctl","start",f"user@{account.pw_uid}.service")
    rt=Path(f"/run/user/{account.pw_uid}")
    if rt.resolve(strict=True)!=rt or rt.stat().st_uid!=account.pw_uid or stat.S_IMODE(rt.stat().st_mode)!=0o700:raise RuntimeError("wrong runtime directory")
    pod=("runuser","-u",ACCOUNT,"--","env","-i","HOME="+str(HOME),"XDG_RUNTIME_DIR="+str(rt),
         "PATH=/usr/bin:/bin","/usr/bin/podman","--remote=false")
    if run(*pod,"info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}")!="true|v2":
        raise RuntimeError("rootless cgroups unavailable")
    report=[]
    for r,(archive,fixture,size) in zip(rows,paths):
        result={"service":r["service"],"variant":r["variant"],"image":r["image"],"manifest":r["manifest"],"release":r["release"],"result":"held"}
        name="mr-qual-"+secrets.token_hex(8)
        try:
            if not stopped():raise RuntimeError("batch changed")
            if r["service"]=="word-to-pdf" and run(*pod,"info","--format","{{.Store.GraphDriverName}}")!="overlay":raise RuntimeError("Word requires reviewed overlay storage; actual vfs cold launch exceeded deadline")
            if mem_available()<r["memory_mib"]+512:raise RuntimeError("memory headroom")
            present=subprocess.run((*pod,"image","exists",r["image"]),timeout=10,capture_output=True)
            if present.returncode==1:
                disk,ram=capacity_requirements(size,r)
                if shutil.disk_usage(HOME).free<disk:raise RuntimeError("disk headroom")
                if mem_available()<ram:raise RuntimeError("preload memory headroom")
                run(*pod,"load","-i",str(archive),timeout=420 if r["service"]=="word-to-pdf" else 100)
            elif present.returncode!=0:raise RuntimeError("image inspection unavailable")
            actual=run(*pod,"image","inspect","--format","{{.Id}}",r["image"])
            if actual.removeprefix("sha256:")!=r["image"][7:]:raise RuntimeError("image pin mismatch")
            if mem_available()<r["memory_mib"]+512 or not stopped():raise RuntimeError("headroom changed")
            args=runtime_args(pod,name,r)
            out=bounded(args,fixture,r["seconds"]+5)
            actual,checked=output_fingerprint(r,out)
            if subprocess.run((*pod,"container","exists",name),capture_output=True,timeout=10).returncode!=1:
                raise RuntimeError("fixture cleanup unconfirmed")
            result.update(result="passed",output_sha256=actual,bytes=len(out))
            if r.get("output_mode"):result.update(output_mode=r["output_mode"],normalized_sha256=checked)
        except Exception as exc:
            result["reason"]=str(exc) if type(exc) is RuntimeError else type(exc).__name__
            subprocess.run((*pod,"rm","-f","--ignore",name),capture_output=True,timeout=15)
        report.append(result)
    if not stopped():raise RuntimeError("batch state changed")
    return report

def word_preload_check():
    # Read only live host readiness. Do not stop batch, load images, change
    # state, start user manager, or read credentials into an output.
    account=pwd.getpwnam(ACCOUNT)
    if not account.pw_uid or HOME.resolve(strict=True)!=HOME or HOME.stat().st_uid!=account.pw_uid:raise ValueError("Unreviewed runtime account")
    secure(BIN)
    with BIN.open("rb") as f:build=hashlib.file_digest(f,"sha256").hexdigest()
    archive_size=208172544
    disk,ram=capacity_requirements(archive_size,{"service":"word-to-pdf","memory_mib":512})
    rt=Path(f"/run/user/{account.pw_uid}")
    present=None;driver=None
    if rt.is_dir() and rt.resolve(strict=True)==rt and rt.stat().st_uid==account.pw_uid and stat.S_IMODE(rt.stat().st_mode)==0o700:
        pod=("runuser","-u",ACCOUNT,"--","env","-i","HOME="+str(HOME),"XDG_RUNTIME_DIR="+str(rt),"PATH=/usr/bin:/bin","/usr/bin/podman","--remote=false")
        status=subprocess.run((*pod,"image","exists","sha256:215b0ad56141727b1e9535d174d9a63a29b3bf94f8d40c2f627d60b78b26ef91"),timeout=10,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode
        if status in (0,1):present=status==0
        try:driver=run(*pod,"info","--format","{{.Store.GraphDriverName}}",timeout=10)
        except (OSError,subprocess.SubprocessError):pass
    free=shutil.disk_usage(HOME).free;memory=mem_available()
    result={"scope":"word-sample-capacity-read-only","build":build,"image_present":present,"storage_driver":driver,"free_bytes":free,"memory_available_mib":memory,
            "cold_free_bytes_after_archive_copy_required":disk,"cold_free_bytes_before_archive_copy_required":disk+archive_size,
            "cold_memory_available_mib_required":ram,"warm_memory_available_mib_required":1024,"batch_stopped":stopped(),
            "capacity_ready":driver=="overlay" and (present is True and memory>=1024 or present is False and free>=disk+archive_size and memory>=ram),
            "dispatch_authority":False}
    print(json.dumps(result,separators=(",",":"),sort_keys=True))
    return int(not result["capacity_ready"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",type=Path)
    p.add_argument("--word-preload-check",action="store_true")
    p.add_argument("--qualify",action="store_true")
    a=p.parse_args()
    if os.geteuid()!=0:p.exit(2,"Use authenticated local root.\n")
    try:
        if a.word_preload_check:
            if a.manifest is not None or a.qualify:raise ValueError("Capacity check is read-only")
            return word_preload_check()
        if a.manifest is None:raise ValueError("Manifest required")
        for parent in a.manifest.parents:secure(parent,True)
        if secure(a.manifest).st_size>32768:raise ValueError("manifest length")
        raw=a.manifest.read_bytes();rows=parse(raw);identity=json.loads(raw,object_pairs_hook=unique)
        paths=[]
        for r in rows:
            archive=a.manifest.parent/r["archive"];fixture=a.manifest.parent/r["fixture"]
            size=pin(archive,r["archive_sha256"],(256 if r["service"]=="word-to-pdf" else 128)*1024**2)
            pin(fixture,r["fixture_sha256"],4_000_000)
            paths.append((archive,fixture,size))
        if a.qualify:
            report=qualify(paths,rows,identity["worker"],identity["build"])
            print(json.dumps({"scope":"native-qualification","authorization":"unchanged","worker":identity["worker"],"build":identity["build"],"results":report},separators=(",",":")))
            if any(r["result"]!="passed" for r in report):return 1
        else:
            print(json.dumps({"scope":"review-only-plan","authorization":"unchanged","services":[r["service"] for r in rows]}))
        return 0
    except (OSError,ValueError,TypeError,RuntimeError,subprocess.SubprocessError):
        p.exit(2,"COMBINED_BATCH_QUALIFICATION_HELD; no dispatch or grant change.\n")

if __name__=="__main__":raise SystemExit(main())
