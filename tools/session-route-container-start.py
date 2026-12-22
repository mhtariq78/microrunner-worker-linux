"""Start only the exact protected, currently signed stopped session container."""
import argparse,hashlib,json,os,subprocess,sys,time
from pathlib import Path
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader,module_from_spec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
loader=SourceFileLoader("mr_session_start_supervisor",str(Path(__file__).with_name("session-route-supervisor.py")))
spec=spec_from_loader(loader.name,loader);sup=module_from_spec(spec);sys.modules[spec.name]=sup;loader.exec_module(sup)

def validate_config(raw,pin,public,kamaji):
    p=pin.route
    expected={"schema":1,"pin":{"worker":p.worker,"build":p.build,"release":p.release,"route_id":p.route_id,"kind":sup.KIND[p.service],"hostname":pin.hostname,"admission":p.admission},"worker_public":public.hex(),"kamaji_public":kamaji,"nonce":pin.local_nonce,"expires":p.expires,"slots":p.slots}
    if json.loads(raw,object_pairs_hook=sup.health.unique)!=expected:raise ValueError("Container config mismatched")

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("--route-id",required=True);rid=a.parse_args().route_id
    uid=os.geteuid()
    if not uid or not sup.signer.ID.fullmatch(rid):raise ValueError("Dedicated Worker account and exact route required")
    trust=sup.TRUST_DIR/(rid+".trust.json");raw=sup.read(trust,0,16384)
    seed=sup.read(sup.ENROLLED/"canary-ed25519.key",uid,32,secret=True)
    public=Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw();del seed
    build=hashlib.sha256(sup.read(sup.BIN,0,64*1024*1024)).hexdigest()
    pin,kamaji,_=sup.parse(raw,public,build,int(time.time()))
    if pin.route.route_id!=rid:raise ValueError("Foreign route")
    validate_config(sup.read(Path(pin.config_dir)/"config.json",uid,4096,secret=True),pin,public,kamaji)
    pod=("/usr/bin/podman","--remote=false")
    def read(*args):return subprocess.check_output((*pod,*args),timeout=10,stderr=subprocess.DEVNULL)
    if read("info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}").strip()!=b"true|v2":raise ValueError("Rootless cgroups unavailable")
    sup.health.assert_runtime(pin,read("container","inspect",pin.container),running=False)
    # Drop stale health before bringing up the exact signed local runtime;
    # supervisor may publish new measurements only after independent consent.
    sup.health.hold_local(Path(pin.config_dir)/"health.json")
    if sup.read(trust,0,16384)!=raw or int(time.time())>=pin.route.expires:raise ValueError("Trust changed")
    os.execv(pod[0],(*pod,"start","--attach",pin.container))

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError,sup.InvalidSignature):raise SystemExit("Protected exact route start held") from None

