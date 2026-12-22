"""Read-only signed grouped route capacity evidence for an enrolled Worker.

No route grant, consent, listener, image load, service start or tunnel change.
The operator supplies one fresh unpredictable nonce. The enrolled identity
signs actual observed capacity; protected release qualification stays separate.
"""
import argparse,hashlib,json,os,pwd,shutil,socket,stat,subprocess,time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

DOMAIN=b"microrunner-grouped-route-capacity-v1\0"
IMAGE_IDS=(
"sha256:ff027031d8f01d574be7cbd55e2ae2e6c282dc4d37b16088a7bcc32f33734a0f",
"sha256:600cc961b7bd6563d83c9acaf1f123a11fcf2db9b688bcacaba199e67a42261a",
"sha256:c86a410ee397241ed534a02935e3e0947fd45d740326500977b3b301ca7ffba8",
)
ACCOUNT="mr-vps-preview"
HOME=Path("/var/lib/microrunner-batch-home")
ROOT=Path("/var/lib/microrunner-session")
TRUST=Path("/etc/microrunner/session-routes")
BIN=Path("/opt/microrunner/debian-release/bin/microrunner-debian-worker")
KEY=Path("/var/lib/mr-vps-preview/canary-ed25519.key")
PORTS=range(19080,19106)
CONTROL_RAM=512
CONTROL_CPU=250

def can(value):return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
def digest(raw):return hashlib.sha256(raw).hexdigest()
def hexstr(v,n):return type(v) is str and len(v)==n and all(c in "0123456789abcdef" for c in v)

def read(path,uid,cap,private=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=uid or s.st_nlink!=1 or s.st_mode&0o022 or private and stat.S_IMODE(s.st_mode)!=0o600 or not 0<s.st_size<=cap:raise ValueError("Untrusted exact Worker file")
        raw=f.read(cap+1)
        if len(raw)>cap:raise ValueError("Oversized exact Worker file")
        return raw

def safe_dir(p,uid,mode=None,gid=None):
    try:
        if p.resolve(strict=True)!=p:return False
        s=p.stat()
        return stat.S_ISDIR(s.st_mode) and s.st_uid==uid and not s.st_mode&0o022 and (mode is None or stat.S_IMODE(s.st_mode)==mode) and (gid is None or s.st_gid==gid)
    except OSError:return False

def cpu_ram():
    def cpu():
        p=Path("/proc/stat").read_text().splitlines()[0].split()
        if p[0]!="cpu" or len(p)<8:raise ValueError("CPU accounting missing")
        v=list(map(int,p[1:9]));return sum(v),v[3]+v[4]
    a,b=cpu();time.sleep(.25);c,d=cpu()
    if not c>a or not 0<=d-b<=c-a:raise ValueError("CPU accounting unreliable")
    percent=(100*((c-a)-(d-b)))//(c-a)
    vals=[int(x.split()[1])//1024 for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable:")]
    cores=os.cpu_count()
    if len(vals)!=1 or not cores or not 0<=vals[0]<=4194304:raise ValueError("RAM accounting unavailable")
    return percent,vals[0],cores

def port_available(port):
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:s.bind(("127.0.0.1",port))
        return True
    except OSError:return False

def make_report(key,build,nonce,now,*,ram,cpu,cores,disk,driver,rootless,ready,ports,dirs_ready,reservations):
    public=key.public_key().public_bytes_raw()
    if (not hexstr(build,64) or not hexstr(nonce,32) or type(now) is not int or now<=0 or
        any(type(x) is not int or x<0 for x in (ram,cpu,cores,disk,reservations)) or cpu>100 or not 1<=cores<=4096 or
        driver not in ("overlay","vfs","unavailable") or type(rootless) is not bool or type(dirs_ready) is not bool or
        type(ready) is not list or len(set(ready))!=len(ready) or not set(ready)<=set(IMAGE_IDS) or
        type(ports) is not list or len(set(ports))!=len(ports) or not set(ports)<=set(PORTS)):
        raise ValueError("Invalid actual capacity evidence")
    facts={"schema":1,"worker":digest(public)[:32],"build":build,"nonce":nonce,"observed":now,
           "memory_available_mib":ram,"cpu_percent":cpu,"logical_cpus":cores,"disk_free_bytes":disk,
           "control_ram_reserve_mib":CONTROL_RAM,"control_cpu_reserve_milli":CONTROL_CPU,"rootless_cgroup_v2":rootless,
           "storage_driver":driver,"ready_images":sorted(ready),"available_ports":sorted(ports),
           "protected_dirs_ready":dirs_ready,"existing_route_reservations":reservations}
    return {"facts":facts,"signature":key.sign(DOMAIN+can(facts)).hex()}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--nonce",required=True);a=p.parse_args()
    if os.geteuid()!=0 or not hexstr(a.nonce,32):raise ValueError("Authenticated root and exact operator nonce required")
    account=pwd.getpwnam(ACCOUNT);uid,gid=account.pw_uid,account.pw_gid
    if not uid or not gid or not safe_dir(HOME,uid,0o700):raise ValueError("Unreviewed dedicated runtime")
    key=Ed25519PrivateKey.from_private_bytes(read(KEY,uid,32,True))
    build=digest(read(BIN,0,64*1024*1024));rt=Path(f"/run/user/{uid}")
    ready=[];driver="unavailable";rootless=False
    if safe_dir(rt,uid,0o700):
        pod=("/usr/sbin/runuser","-u",ACCOUNT,"--","/usr/bin/env","-i",f"HOME={HOME}",f"XDG_RUNTIME_DIR={rt}","PATH=/usr/bin:/bin","/usr/bin/podman","--remote=false")
        try:
            v=subprocess.check_output((*pod,"info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}|{{.Store.GraphDriverName}}"),timeout=10,stderr=subprocess.DEVNULL).decode().strip().split("|")
            if len(v)==3 and v[:2]==["true","v2"] and v[2] in ("overlay","vfs"):
                rootless=True;driver=v[2]
                for image in IMAGE_IDS:
                    result=subprocess.run((*pod,"image","exists",image),timeout=10,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    if result.returncode==0:
                        actual=subprocess.check_output((*pod,"image","inspect","--format","{{.Id}}",image),timeout=10,stderr=subprocess.DEVNULL).decode().strip()
                        if actual.removeprefix("sha256:")==image[7:]:ready.append(image)
        except (OSError,subprocess.SubprocessError,UnicodeError):rootless=False;ready=[];driver="unavailable"
    dirs=safe_dir(ROOT,0,0o750,gid) and safe_dir(TRUST,0,0o750,gid)
    # Any existing route reservation holds initial-stage expansion. Never read
    # trust contents or admission credentials for this capacity observation.
    reservations=len(list(TRUST.glob("*.trust.json"))) if dirs else 0
    if dirs:reservations=max(reservations,len(list(ROOT.glob("[a-f0-9]"*32))))
    # An unexpected existing directory with wrong ownership is a hold, not
    # equivalent to an absent directory that the operator can prepare.
    if not dirs and (os.path.lexists(ROOT) or os.path.lexists(TRUST)):reservations=max(1,reservations)
    cpu,ram,cores=cpu_ram();disk=shutil.disk_usage(ROOT if dirs else HOME).free
    print(can(make_report(key,build,a.nonce,int(time.time()),ram=ram,cpu=cpu,cores=cores,disk=disk,driver=driver,rootless=rootless,
          ready=ready,ports=[x for x in PORTS if port_available(x)],dirs_ready=dirs,reservations=reservations)).decode())
if __name__=="__main__":
    try:main()
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):raise SystemExit("Grouped capacity evidence held") from None

