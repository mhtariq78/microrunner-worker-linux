"""Worker session host measurements: no customer jobs, no production changes.

The trusted local supervisor supplies the pinned container identity, exact image,
root-owned route configuration, and the actual authorized relay probe. Never
sign when container isolation, measured resources or verified TLS origin fail.
"""
from dataclasses import dataclass
from http.client import HTTPSConnection
import json,os,re,secrets,ssl,stat,subprocess,time
from pathlib import Path
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec,spec_from_loader
import sys

# Reuse the existing reviewed signing wire, not a second private-key format.
loader=SourceFileLoader("mr_session_route_signer",str(Path(__file__).with_name("session-route-proof-worker.py")))
spec=spec_from_loader(loader.name,loader);signer=module_from_spec(spec);sys.modules[spec.name]=signer;loader.exec_module(signer)

HOST=re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.microrunner\.top")
IMAGE=re.compile(r"sha256:[a-f0-9]{64}")
CID=re.compile(r"[a-f0-9]{64}")

@dataclass(frozen=True)
class RuntimePin:
    route:object
    hostname:str
    container:str
    image:str
    memory_mib:int
    cpu_milli:int
    local_nonce:str
    config_dir:str
    state_dir:str


def unique(pairs):
    d=dict(pairs)
    if len(d)!=len(pairs):raise ValueError("duplicate field")
    return d


def assert_runtime(pin,raw,*,running=True):
    """Require the exact running rootless network-none constrained container.

    No mutable tag or service request can choose a container here.
    """
    doc=json.loads(raw,object_pairs_hook=unique)
    if type(doc) is not list or len(doc)!=1:raise ValueError("Missing exact container")
    c=doc[0];h=c["HostConfig"];cfg=c["Config"];state=c["State"]
    image=c["Image"]
    if type(image) is str and not image.startswith("sha256:"):image="sha256:"+image
    if (c["Id"]!=pin.container or image!=pin.image or state["Running"] is not running or state.get("Paused") is not False
        or h["NetworkMode"]!="none" or h["ReadonlyRootfs"] is not True or h["Privileged"] is not False
        or cfg["User"]!="65532:65532" or type(h["Memory"]) is not int or not 0<h["Memory"]<=pin.memory_mib*1024*1024
        or type(h["PidsLimit"]) is not int or not 0<h["PidsLimit"]<=128 or h.get("CapAdd") not in (None,[])
        or not {"no-new-privileges"}.intersection({x.split(":",1)[0] for x in (h.get("SecurityOpt") or [])})
        or type(h.get("CpuQuota")) is not int or type(h.get("CpuPeriod")) is not int or h["CpuPeriod"]<=0 or not 0<h["CpuQuota"]/(h["CpuPeriod"])*1000<=pin.cpu_milli):
        raise ValueError("Session container is not exactly isolated and bounded")
    dropped=set(h.get("CapDrop") or [])
    defaults={"CAP_CHOWN","CAP_DAC_OVERRIDE","CAP_FOWNER","CAP_FSETID","CAP_KILL","CAP_NET_BIND_SERVICE","CAP_SETFCAP","CAP_SETGID","CAP_SETPCAP","CAP_SETUID","CAP_SYS_CHROOT"}
    if not ("ALL" in dropped or "CAP_ALL" in dropped or defaults<=dropped) or c.get("EffectiveCaps") not in (None,[]):raise ValueError("Unexpected effective capabilities")
    mounts=c.get("Mounts")
    if type(mounts) is not list or len(mounts)!=2:raise ValueError("Unexpected session mounts")
    expected={"/run/microrunner/route":(pin.config_dir,False),"/run/microrunner/session-state":(pin.state_dir,True)}
    for m in mounts:
        if type(m) is not dict or m.get("Type")!="bind" or m.get("Destination") not in expected or (m.get("Source"),m.get("RW"))!=expected.pop(m.get("Destination")):raise ValueError("Unapproved session mount")
    if expected:raise ValueError("Missing protected mount")
    if h.get("Devices") not in (None,[]) or h.get("PidMode") in ("host",) or h.get("IpcMode") in ("host",):raise ValueError("Unexpected host access")


def origin(pin,*,context=None):
    if not HOST.fullmatch(pin.hostname):raise ValueError("Wrong public origin")
    if context is None:context=ssl.create_default_context()
    if not isinstance(context,ssl.SSLContext) or context.verify_mode!=ssl.CERT_REQUIRED or not context.check_hostname:raise ValueError("TLS verification required")
    nonce=secrets.token_hex(16);p=pin.route
    conn=HTTPSConnection(pin.hostname,443,timeout=5,context=context)
    try:
        conn.request("POST","/internal/v2/session-origin-probe",body=signer.canonical({"nonce":nonce}),headers={"Origin":"https://"+pin.hostname,"Content-Type":"application/json","X-MicroRunner-Admission":p.admission,"Connection":"close"})
        r=conn.getresponse();raw=r.read(2049)
        if r.status!=200 or len(raw)>2048 or r.getheader("Content-Type","").split(";",1)[0]!="application/json":raise ValueError("Origin proof held")
        d=json.loads(raw,object_pairs_hook=unique)
        expected={k:getattr(p,k) for k in ("worker","build","release","route_id","service","profile")};expected["nonce"]=nonce
        if type(d) is not dict or set(d)!=set(expected)|{"active_sessions","free_slots"} or any(d[k]!=v for k,v in expected.items()):raise ValueError("Foreign origin")
        active,free=d["active_sessions"],d["free_slots"]
        if type(active) is not int or type(free) is not int or not 0<=active<=p.slots or not 0<=free<=p.slots-active:raise ValueError("Invalid measured capacity")
        return active,free
    finally:conn.close()


def resources():
    def cpu():
        row=Path("/proc/stat").read_text().splitlines()[0].split()
        if row[0]!="cpu" or len(row)<8:raise ValueError("CPU accounting missing")
        v=list(map(int,row[1:9]));return sum(v),v[3]+v[4]
    total,idle=cpu();time.sleep(.2);after,free=cpu()
    if after<=total or not 0<=free-idle<=after-total:raise ValueError("Unreliable CPU accounting")
    percent=(100*((after-total)-(free-idle)))//(after-total)
    lines=Path("/proc/meminfo").read_text().splitlines();m=[int(x.split()[1])//1024 for x in lines if x.startswith("MemAvailable:")]
    if len(m)!=1 or not 0<=m[0]<=4_194_304:raise ValueError("Memory accounting missing")
    # Hold a conservative local control/batch reserve before sharing session headroom.
    return percent,max(0,m[0]-512)


def measured(pin,relay_probe,*,probe=origin,clock=time.time):
    if (type(pin) is not RuntimePin or not IMAGE.fullmatch(pin.image) or not CID.fullmatch(pin.container)
      or not HOST.fullmatch(pin.hostname) or not signer.ID.fullmatch(pin.local_nonce) or type(pin.memory_mib) is not int or not 32<=pin.memory_mib<=4096
      or type(pin.cpu_milli) is not int or not 100<=pin.cpu_milli<=2000 or os.geteuid()==0):raise ValueError("Protected nonroot runtime pin required")
    for directory in (pin.config_dir,pin.state_dir):
        d=Path(directory)
        if not d.is_absolute() or d.resolve(strict=True)!=d or not d.is_dir() or d.stat().st_uid!=os.geteuid() or stat.S_IMODE(d.stat().st_mode)!=0o700:raise ValueError("Unprotected session directory")
    pod=("/usr/bin/podman","--remote=false")
    def run(*args):return subprocess.check_output((*pod,*args),timeout=5,stderr=subprocess.DEVNULL)
    if run("info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}").strip()!=b"true|v2":raise ValueError("Rootless cgroups unavailable")
    assert_runtime(pin,run("container","inspect",pin.container))
    active,free=probe(pin)
    relay=relay_probe(pin) is True if pin.route.service in signer.RELAY and callable(relay_probe) else False
    if pin.route.service in signer.RELAY and relay is not True:raise ValueError("Functional relay probe held")
    percent,ram=resources()
    assert_runtime(pin,run("container","inspect",pin.container)) # recheck after external measurement
    return signer.LocalHealth(int(clock()),free,active,percent,ram,True,True,relay)


def write_local(raw,path):
    """Atomically replace only the local proof file, not configuration or keys."""
    p=Path(path);parent=p.parent
    if p.name!="health.json" or not p.is_absolute() or parent.resolve(strict=True)!=parent or parent.stat().st_uid!=os.geteuid() or stat.S_IMODE(parent.stat().st_mode)!=0o700:raise ValueError("Unprotected proof directory")
    if os.path.lexists(p) and (p.is_symlink() or not p.is_file() or p.stat().st_uid!=os.geteuid()):raise ValueError("Unprotected prior proof")
    temp=parent/(".health-"+secrets.token_hex(8))
    fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(temp,p)
    finally:temp.unlink(missing_ok=True)


def publish_local(pin,health,key,path,now):
    raw=signer.sign_probe(pin.route,pin.route.admission,pin.local_nonce,health,key,now)
    write_local(raw,path)


def hold_local(path):
    write_local(b'{"held":true}',path)