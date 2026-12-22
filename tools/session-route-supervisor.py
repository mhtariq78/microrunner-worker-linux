"""Default-off host-side session proof supervisor for an already staged route.

This does not start a container, issue agreement consent, configure Cloudflare,
install software, or create keys. It requires independently signed release trust,
exact existing Worker identity and root-owned explicit local route consent for
publishing health to the container. Public probe remains separately guarded.
"""
import argparse,hashlib,json,os,re,signal,stat,subprocess,threading,time
from pathlib import Path
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec,spec_from_loader
from http.server import ThreadingHTTPServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey,Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
import sys
loader=SourceFileLoader("mr_session_route_health",str(Path(__file__).with_name("session-route-host-health.py")))
spec=spec_from_loader(loader.name,loader);health=module_from_spec(spec);sys.modules[spec.name]=health;loader.exec_module(health)
signer=health.signer
DOMAIN=b"microrunner-session-release-v2\0"
TRUST_DIR=Path("/etc/microrunner/session-routes")
ENROLLED=Path("/var/lib/mr-vps-preview")
BIN=Path("/opt/microrunner/debian-release/bin/microrunner-debian-worker")
FIELDS={"worker","build","release","image","route_id","service","profile","hostname","admission_sha256","valid_from","authorization_until","memory_mib","cpu_milli","slots"}
SIG=re.compile(r"[a-f0-9]{128}")
KIND={"text-chat":"text","multimedia-messaging":"multimedia","voice-call":"voice","video-call":"video","group-text-chat":"group-text","group-multimedia-chat":"group-multimedia","group-voice-call":"group-voice","group-video-call":"group-video","one-to-one-meetup":"meetup","group-meetup":"group-meetup","screen-share":"screen-share","whiteboard":"whiteboard","web-hosting-service-static":"static"}


def read(path,owner,limit,secret=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=owner or s.st_nlink!=1 or s.st_mode&0o022 or (secret and s.st_mode&0o077) or not 0<s.st_size<=limit:raise ValueError("Untrusted protected session file")
        raw=os.read(fd,limit+1)
        if not 0<len(raw)<=limit:raise ValueError("Invalid session file size")
        return raw
    finally:os.close(fd)


def parse(raw,worker_public,local_build,now):
    data=json.loads(raw,object_pairs_hook=health.unique)
    if (type(data) is not dict or set(data)!={"schema","operator","qualifier","kamaji","record","admission","authorization","qualification","container","config_dir","state_dir","nonce","cpu_milli","probe_port"}
      or type(data["schema"]) is not int or data["schema"]!=2 or any(type(data[x]) is not str or not signer.DIGEST.fullmatch(data[x]) for x in ("operator","qualifier","kamaji"))
      or len({data["operator"],data["qualifier"],data["kamaji"],worker_public.hex()})!=4 or any(type(data[x]) is not str or not SIG.fullmatch(data[x]) for x in ("authorization","qualification"))):raise ValueError("Invalid protected route trust")
    d=data["record"]
    if (type(d) is not dict or set(d)!=FIELDS or d.get("worker")!=hashlib.sha256(worker_public).hexdigest()[:32] or d.get("build")!=local_build
        or type(d.get("valid_from")) is not int or type(d.get("authorization_until")) is not int or not 0<d["valid_from"]<=now<d["authorization_until"]<=d["valid_from"]+604800
        or type(data["admission"]) is not str or not signer.ADMISSION.fullmatch(data["admission"]) or hashlib.sha256(data["admission"].encode()).hexdigest()!=d["admission_sha256"]
        or type(d["image"]) is not str or not health.IMAGE.fullmatch(d["image"]) or signer.ROUTES.get(d["service"])!=d["profile"]
        or type(d["route_id"]) is not str or not signer.ID.fullmatch(d["route_id"]) or type(d["hostname"]) is not str or not health.HOST.fullmatch(d["hostname"])
        or type(d["memory_mib"]) is not int or not 32<=d["memory_mib"]<=4096 or type(d["slots"]) is not int or not 1<=d["slots"]<=1024):raise ValueError("Exact Worker/image release not authorized")
    if d["service"]=="whiteboard" and d["slots"]>4:raise ValueError("Whiteboard slot limit")
    if d["service"]=="web-hosting-service-static" and (d["slots"]>100 or not signer.DIGEST.fullmatch(data["admission"])):raise ValueError("Static scope limit")
    expected=hashlib.sha256(signer.canonical({k:d[k] for k in ("image","service","profile")})).hexdigest()
    if d["release"]!=expected:raise ValueError("Foreign image release")
    for role,field in (("operator","authorization"),("qualifier","qualification")):
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(data[role])).verify(bytes.fromhex(data[field]),DOMAIN+role.encode()+b"\0"+signer.canonical(d))
    if (type(data["container"]) is not str or not health.CID.fullmatch(data["container"]) or type(data["nonce"]) is not str or not signer.ID.fullmatch(data["nonce"]) or data["nonce"]=="0"*32
        or type(d["cpu_milli"]) is not int or not 100<=d["cpu_milli"]<=2000 or data["cpu_milli"]!=d["cpu_milli"] or type(data["probe_port"]) is not int or not 1024<=data["probe_port"]<=65535):raise ValueError("Invalid local route runtime settings")
    for field in ("state_dir","config_dir"):
        if type(data[field]) is not str or not data[field].startswith("/var/lib/microrunner-session/") or ".." in Path(data[field]).parts:raise ValueError("Invalid dedicated route path")
    if data["state_dir"]==data["config_dir"]:raise ValueError("Distinct route directories required")
    pin=signer.LocalPin(d["worker"],d["build"],d["release"],d["route_id"],d["service"],d["profile"],data["admission"],d["authorization_until"],d["slots"])
    return health.RuntimePin(pin,d["hostname"],data["container"],d["image"],d["memory_mib"],data["cpu_milli"],data["nonce"],data["config_dir"],data["state_dir"]),data["kamaji"],data["probe_port"]


def opted_in(raw,pin):
    try:
        d=json.loads(raw,object_pairs_hook=health.unique)
        if type(d) is not dict or set(d)!={"schema","worker","build","release","route_id","service","revision","enabled"}:return False
        p=pin.route
        return type(d["schema"]) is int and d["schema"]==1 and d["enabled"] is True and type(d["revision"]) is int and 0<d["revision"]<2**53 and all(d[x]==getattr(p,x) for x in ("worker","build","release","route_id","service"))
    except (ValueError,TypeError,KeyError):return False


class BoundedProbeServer(ThreadingHTTPServer):
    daemon_threads=True
    block_on_close=False
    request_queue_size=8
    def __init__(self,*args):self.limit=threading.BoundedSemaphore(16);super().__init__(*args)
    def process_request(self,request,peer):
        if not self.limit.acquire(blocking=False):return self.shutdown_request(request)
        try:super().process_request(request,peer)
        except BaseException:self.limit.release();raise
    def process_request_thread(self,request,peer):
        try:super().process_request_thread(request,peer)
        finally:self.limit.release()


def configured_relay(pin,kamaji,key,uid):
    """Explicit protected candidate only; reuse fresh endpoint measurements.

    Installer must independently review actual relay address/range, provision
    the dedicated 0700 cache, and mount the authenticated ticket issuer.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    import ipaddress
    loader=SourceFileLoader("mr_session_relay_cache",str(Path(__file__).with_name("session-relay-cache.py")))
    spec=spec_from_loader(loader.name,loader);cache=module_from_spec(spec);sys.modules[spec.name]=cache;loader.exec_module(cache)
    policy=TRUST_DIR/"relay-health.json"
    original=read(policy,0,8192);doc=json.loads(original,object_pairs_hook=health.unique)
    route=pin.route
    if (type(doc) is not dict or set(doc)!={"schema","worker","build","kamaji","endpoints"}
        or type(doc["schema"]) is not int or doc["schema"]!=1 or doc["worker"]!=route.worker
        or doc["build"]!=route.build or doc["kamaji"]!=kamaji or type(doc["endpoints"]) is not dict
        or not set(doc["endpoints"])<={"3478","3480"}):raise ValueError("Unreviewed protected relay endpoint policy")
    port=cache.ticket.RELAY_PORTS.get(route.service)
    d=doc["endpoints"].get(str(port))
    if (type(d) is not dict or set(d)!={"address","port","relayed_ip","low_port","high_port"}
        or type(d["port"]) is not int or d["port"]!=port or type(d["low_port"]) is not int
        or type(d["high_port"]) is not int or not 1024<=d["low_port"]<=d["high_port"]<=65535
        or any(type(d[x]) is not str or str(ipaddress.IPv4Address(d[x]))!=d[x] for x in ("address","relayed_ip"))):raise ValueError("Exact reviewed relay address and port range required")
    endpoint=cache.ticket.turn.Endpoint(**d)
    def request(current,challenge):
        # Enrollment is existing protected host state. Read on each request to
        # accommodate normal credential rotation; never store it in the cache.
        enrollment=json.loads(read(ENROLLED/"enrollment.json",uid,4096,secret=True),object_pairs_hook=health.unique)
        if (type(enrollment) is not dict or set(enrollment)!={"worker_id","credential"}
            or enrollment["worker_id"]!=route.worker):raise ValueError("Foreign enrollment")
        return cache.ticket.RelayHTTPS(key,enrollment["credential"])(current,challenge)
    shared=cache.SharedRelayHealth(Path("/var/lib/microrunner-session/relay-health"),endpoint,Ed25519PublicKey.from_public_bytes(bytes.fromhex(kamaji)),request)
    def measured(current):
        try:
            return current==pin and read(policy,0,8192)==original and shared(current) is True
        except (OSError,ValueError):return False
    return measured

def run(route_id,*,relay_probe=None,reviewed_relay=False):
    if type(route_id) is not str or not signer.ID.fullmatch(route_id):raise ValueError("Invalid route identity")
    trust=TRUST_DIR/(route_id+".trust.json");consent_file=TRUST_DIR/(route_id+".consent.json")
    uid=os.geteuid()
    if not uid:raise ValueError("Dedicated nonroot Worker account required")
    # Read the exact existing enrolled key in process, not the bearer credential,
    # and never copy or print the seed. Same account/ownership as batch signer.
    seed=read(ENROLLED/"canary-ed25519.key",uid,32,secret=True)
    key=Ed25519PrivateKey.from_private_bytes(seed);del seed
    public=key.public_key().public_bytes_raw()
    build_hash=hashlib.sha256(read(BIN,0,64*1024*1024)).hexdigest()
    pin,kamaji,port=parse(read(trust,0,16384),public,build_hash,int(time.time()))
    if pin.route.route_id!=route_id:raise ValueError("Foreign service route trust")
    if reviewed_relay is True and relay_probe is None and pin.route.service in signer.RELAY:
        relay_probe=configured_relay(pin,kamaji,key,uid)
    # Mounted config must describe exactly this protected route, without key.
    p=pin.route
    expected={"schema":1,"pin":{"worker":p.worker,"build":p.build,"release":p.release,"route_id":p.route_id,"kind":KIND[p.service],"hostname":pin.hostname,"admission":p.admission},"worker_public":public.hex(),"kamaji_public":kamaji,"nonce":pin.local_nonce,"expires":p.expires,"slots":p.slots}
    config=Path(pin.config_dir)/"config.json"
    if json.loads(read(config,uid,4096,secret=True),object_pairs_hook=health.unique)!=expected:raise ValueError("Container pin mismatch")
    latest=[None];lock=threading.RLock();stop=threading.Event()
    def current():
        try:return parse(read(trust,0,16384),public,build_hash,int(time.time()))==(pin,kamaji,port)
        except (OSError,ValueError,InvalidSignature,TypeError,KeyError):return False
    def resolve(r,s):return p if current() and (r,s)==(p.route_id,p.service) else None
    def measured(_):
        with lock:h=latest[0]
        if h is None or not current() or not 0<=int(time.time())-h.observed<15:raise ValueError("No current measured health")
        return h
    handler=signer.make_probe_handler(resolve,lambda _:pin.hostname,measured,key,time.time)
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stop.set())
    with BoundedProbeServer(("127.0.0.1",port),handler) as server:
        t=threading.Thread(target=server.serve_forever,kwargs={"poll_interval":.2},daemon=True);t.start()
        try:
            while not stop.is_set() and current():
                try:
                    h=health.measured(pin,relay_probe)
                    with lock:latest[0]=h
                    try:consent=opted_in(read(consent_file,0,4096),pin)
                    except (OSError,ValueError):consent=False
                    if consent:health.publish_local(pin,h,key,Path(pin.config_dir)/"health.json",int(time.time()))
                    else:health.hold_local(Path(pin.config_dir)/"health.json")
                except (OSError,ValueError,InvalidSignature,TypeError,KeyError,subprocess.SubprocessError,RuntimeError):
                    with lock:latest[0]=None
                    try:health.hold_local(Path(pin.config_dir)/"health.json")
                    except (OSError,ValueError):pass
                stop.wait(5)
        finally:
            try:health.hold_local(Path(pin.config_dir)/"health.json")
            finally:server.shutdown();t.join(2)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route-id",required=True)
    parser.add_argument("--reviewed-relay-health",action="store_true")
    args=parser.parse_args()
    run(args.route_id,reviewed_relay=args.reviewed_relay_health)
