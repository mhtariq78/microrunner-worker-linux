"""Materialize one checked group into exact stopped rootless containers.

Explicit root staging only; never enables, starts, publishes or consents.
All route directories and unit names must be new. Failed partial staging stays
held and is reported; no customer state or preexisting container is deleted.
"""
import argparse,fcntl,hashlib,json,os,pwd,secrets,shutil,socket,stat,subprocess,sys,time
from pathlib import Path
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader,module_from_spec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

loader=SourceFileLoader("mr_group_plan",str(Path(__file__).with_name("session-route-group-plan.py")))
spec=spec_from_loader(loader.name,loader);group=module_from_spec(spec);sys.modules[spec.name]=group;loader.exec_module(group)
sup=group.sup
TRUST=sup.TRUST_DIR
ROOT=group.ROOT
UNIT=Path("/etc/systemd/system")
TOOLS=Path("/usr/share/microrunner/debian-release/tools")
ACCOUNT="mr-vps-preview"
HOME=Path("/var/lib/microrunner-batch-home")
POD="/usr/bin/podman"

def trusted_dir(path,uid,mode=None):
    s=path.lstat()
    if path.resolve(strict=True)!=path or not stat.S_ISDIR(s.st_mode) or s.st_uid!=uid or s.st_mode&0o022 or (mode is not None and stat.S_IMODE(s.st_mode)!=mode):
        raise ValueError("Unexpected protected directory: "+str(path))
    return s

def create_args(route,config,state):
    # Caller supplies a group.plan-verified route and fixed new directories.
    rid=route["route_id"]
    if not sup.signer.ID.fullmatch(rid) or not sup.health.IMAGE.fullmatch(route["image"]) or not 32<=route["memory_mib"]<=4096 or not 100<=route["cpu_milli"]<=2000:
        raise ValueError("Invalid checked route runtime")
    for p in (config,state):
        if not p.is_absolute() or ":" in str(p) or "\n" in str(p):raise ValueError("Unsafe dedicated mount")
    return ("create","--name","mr-route-"+rid,"--pull=never","--network=none","--userns=keep-id:uid=65532,gid=65532","--read-only","--cap-drop=ALL",
            "--security-opt=no-new-privileges",f"--memory={route['memory_mib']}m",f"--cpus={route['cpu_milli']/1000:.3f}","--pids-limit=64",
            "--user=65532:65532","-v",f"{config}:/run/microrunner/route:ro","-v",f"{state}:/run/microrunner/session-state:rw",route["image"])

def material(doc,item,route,public,nonce,cid,now):
    trust={k:doc[k] for k in ("schema","operator","qualifier","kamaji")}
    trust.update({k:item[k] for k in ("record","admission","authorization","qualification")})
    trust.update(container=cid,config_dir=route["config_dir"],state_dir=route["state_dir"],nonce=nonce,cpu_milli=route["cpu_milli"],probe_port=route["proof_port"])
    raw=sup.signer.canonical(trust)
    pin,kamaji,port=sup.parse(raw,public,item["record"]["build"],now)
    p=pin.route
    if p.route_id!=route["route_id"] or pin.hostname!=route["hostname"] or port!=route["proof_port"]:raise ValueError("Checked route changed")
    config={"schema":1,"pin":{"worker":p.worker,"build":p.build,"release":p.release,"route_id":p.route_id,"kind":sup.KIND[p.service],"hostname":pin.hostname,"admission":p.admission},
            "worker_public":public.hex(),"kamaji_public":kamaji,"nonce":nonce,"expires":p.expires,"slots":p.slots}
    gateway={"schema":1,"worker":p.worker,"build":p.build,"route_id":p.route_id,"hostname":pin.hostname,"listen_port":route["gateway_port"]}
    return raw,sup.signer.canonical(config),sup.signer.canonical(gateway)

def units(rid,cid,uid,relay):
    if not sup.signer.ID.fullmatch(rid) or not sup.health.CID.fullmatch(cid) or type(uid) is not int or uid<=0:raise ValueError("Invalid exact service identity")
    base="microrunner-session-"+rid
    # The two listeners require the exact running container. Stopping the
    # container stops both listeners; neither unit installs a boot target.
    common=f"User={ACCOUNT}\nEnvironment=HOME={HOME}\nEnvironment=XDG_RUNTIME_DIR=/run/user/{uid}\nUMask=0077\n"
    dep=f"Requires=user@{uid}.service\nAfter=user@{uid}.service\n"
    container=f"[Unit]\nDescription=MicroRunner private route container {rid}\n{dep}[Service]\nType=simple\n{common}Delegate=yes\nExecStart=/usr/bin/python3 -B {TOOLS/"session-route-container-start.py"} --route-id {rid}\nExecStop={POD} --remote=false stop --time=5 {cid}\nTimeoutStopSec=20\n"
    def side(name,script,extra=""):
        return (f"[Unit]\nDescription=MicroRunner {name} {rid}\nBindsTo={base}-container.service\nAfter={base}-container.service\n{dep}"
                f"[Service]\nType=simple\n{common}ExecStart=/usr/bin/python3 -B {TOOLS/script} --route-id {rid}{extra}\nRestart=on-failure\nRestartSec=5\n")
    return {base+"-container.service":container,base+"-gateway.service":side("origin gateway","session-route-origin-gateway.py"),
            base+"-supervisor.service":side("health supervisor","session-route-supervisor.py"," --reviewed-relay-health" if relay else "")}

def emit(p,raw,uid,gid,mode):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as f:
        os.fchown(f.fileno(),uid,gid);os.fchmod(f.fileno(),mode);f.write(raw);f.flush();os.fsync(f.fileno())

def provision(root,route,doc,item,public,uid,gid,pod,now):
    """Create exactly one STOPPED private rootless container; no public start."""
    rid=route["route_id"];base=root/rid;config=base/"config";state=base/"state"
    if any(os.path.lexists(p) for p in (base,TRUST/(rid+".trust.json"),TRUST/(rid+".gateway.json"),TRUST/(rid+".consent.json"))):raise ValueError("Existing route; no replacement")
    # Root owns parent, Worker owns only exact private children.
    base.mkdir(mode=0o750);os.chown(base,0,gid);base.chmod(0o750)
    for directory in (config,state):
        directory.mkdir(mode=0o700)
    nonce=secrets.token_hex(16)
    _,raw_config,_=material(doc,item,route,public,nonce,"1"*64,now)
    emit(config/"config.json",raw_config,uid,gid,0o600)
    emit(config/"health.json",b'{"held":true}',uid,gid,0o600)
    if sup.KIND[route["service"]] in ("meetup","group-meetup"):
        # Local child only: no public certs/keys or enrollment key copied.
        subprocess.run(("/usr/bin/openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","8","-subj","/CN=localhost","-addext","subjectAltName=IP:127.0.0.1","-keyout",str(config/"child.key"),"-out",str(config/"child.crt")),check=True,timeout=15,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for path in (config/"child.key",config/"child.crt"):
            os.chown(path,uid,gid);path.chmod(0o600)
        emit(config/"child-ca.pem",(config/"child.crt").read_bytes(),uid,gid,0o600)
    for directory in (config,state):os.chown(directory,uid,gid)
    cid=pod(*create_args(route,config,state)).decode().strip().splitlines()[-1]
    if not sup.health.CID.fullmatch(cid):raise ValueError("Unexpected container identity")
    try:
        actual=json.loads(pod("container","inspect",cid))
        if len(actual)!=1 or actual[0]["Id"]!=cid or actual[0]["State"]["Running"] is not False:raise ValueError("Expected stopped exact container")
        raw,_,gateway=material(doc,item,route,public,nonce,cid,int(time.time()))
        checked,_,_=sup.parse(raw,public,item['record']['build'],int(time.time()))
        sup.health.assert_runtime(checked,sup.signer.canonical(actual),running=False)
        emit(TRUST/(rid+".trust.json"),raw,0,gid,0o640)
        emit(TRUST/(rid+".gateway.json"),gateway,0,gid,0o640)
        for name,body in units(rid,cid,uid,route["service"] in sup.signer.RELAY).items():
            emit(UNIT/name,body.encode("ascii"),0,0,0o644)
    except BaseException:
        # Only remove the newly created exact stopped ID; never touch others.
        try:pod("rm",cid)
        except Exception:pass
        raise
    return cid

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--stage-reviewed-sha256",help="Explicitly stage exact protected signed group; no start or enable")
    a=p.parse_args()
    if os.geteuid()!=0:raise ValueError("Authenticated local root maintenance required")
    account=pwd.getpwnam(ACCOUNT);uid,gid=account.pw_uid,account.pw_gid
    if not uid or not gid or account.pw_shell!="/usr/sbin/nologin":raise ValueError("Unexpected dedicated Worker account")
    for path in (TRUST,ROOT): 
        d=trusted_dir(path,0,0o750)
        if d.st_gid!=gid:raise ValueError("Expected dedicated group access")
    for path in (UNIT,TOOLS):trusted_dir(path,0)
    trusted_dir(HOME,uid,0o700);trusted_dir(Path(f"/run/user/{uid}"),uid,0o700)
    if a.stage_reviewed_sha256 is not None:
        lock=os.open(TRUST/".stage.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        ls=os.fstat(lock)
        if not stat.S_ISREG(ls.st_mode) or ls.st_uid!=0 or ls.st_nlink!=1 or stat.S_IMODE(ls.st_mode)!=0o600:raise ValueError("Invalid staging lock")
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    path=TRUST/"group-plan.json";raw=sup.read(path,0,65536,secret=True);digest=hashlib.sha256(raw).hexdigest()
    seed=sup.read(sup.ENROLLED/"canary-ed25519.key",uid,32,secret=True)
    public=Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw();del seed
    build=hashlib.sha256(sup.read(sup.BIN,0,64*1024*1024)).hexdigest()
    def pod(*args):
        return subprocess.check_output(("/usr/sbin/runuser","-u",ACCOUNT,"--","/usr/bin/env","-i",f"HOME={HOME}",f"XDG_RUNTIME_DIR=/run/user/{uid}","PATH=/usr/bin:/bin",POD,"--remote=false",*args),timeout=40,stderr=subprocess.DEVNULL)
    if pod("info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}").strip()!=b"true|v2":raise ValueError("Rootless cgroups unavailable")
    def image_ready(image):
        try:pod("image","exists",image);return True
        except subprocess.CalledProcessError:return False
    def port_available(port):
        try:
            with socket.socket() as s:s.bind(("127.0.0.1",port))
            return True
        except OSError:return False
    cpu,ram=sup.health.resources()
    h=group.Headroom(ram+group.CONTROL_RESERVE_MIB,max(0,os.cpu_count()*1000*(100-cpu)//100-group.CONTROL_CPU_RESERVE_MILLI),shutil.disk_usage(ROOT).free)
    report=group.plan(raw,public,build,h,image_ready=image_ready,port_available=port_available,now=int(time.time()))
    if a.stage_reviewed_sha256 is None:
        print(json.dumps({"group_sha256":digest,**report},sort_keys=True));return int(bool(report["holds"]))
    if a.stage_reviewed_sha256!=digest or report["holds"]:raise ValueError("Exact group is changed or held")
    # Existing staged route reservations require grouped reconciliation first.
    if any(TRUST.glob('*.trust.json')) or any(ROOT.glob('[a-f0-9]'*32)):
        raise ValueError('Existing route reservations; reconcile before adding a group')
    # Check every path and exact container name before creating anything.
    for r in report["routes"]:
        rid=r["route_id"]
        paths=(ROOT/rid,TRUST/(rid+".trust.json"),TRUST/(rid+".gateway.json"),TRUST/(rid+".consent.json"),*(UNIT/n for n in units(rid,"1"*64,uid,False)))
        if any(os.path.lexists(x) for x in paths):raise ValueError("Existing route; no replacement")
        try:pod("container","exists","mr-route-"+rid)
        except subprocess.CalledProcessError as exc:
            if exc.returncode!=1:raise
        else:raise ValueError("Existing route container")
    doc=json.loads(raw,object_pairs_hook=sup.health.unique)
    if sup.read(path,0,65536,secret=True)!=raw:raise ValueError("Protected group changed")
    for route,item in zip(report["routes"],doc["entries"],strict=True):
        cid=provision(ROOT,route,doc,item,public,uid,gid,pod,int(time.time()))
        print("ROUTE_STAGED_NOT_STARTED",route["service"],route["route_id"],cid,flush=True)
    # No daemon-reload or systemctl start; explicit reviewed next step required.
    print("GROUP_STAGED_NO_DISPATCH_NO_CONSENT")
    return 0

if __name__=="__main__":
    try:raise SystemExit(main())
    except (OSError,ValueError,TypeError,KeyError,IndexError,subprocess.SubprocessError,sup.InvalidSignature):raise SystemExit("Protected route group held; any new partial stage is stopped, never activated") from None

