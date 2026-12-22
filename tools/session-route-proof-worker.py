"""Worker-side session route challenge response (transport-neutral).

Call only from a locally protected proof endpoint whose route adapter verifies
local process/cgroup, connector and relay health. The endpoint must obtain the
signing key from the dedicated Worker identity, never from a container or caller.
No listener, configuration write, or customer workload is started here.
"""
from dataclasses import dataclass,field
import hashlib,hmac,json,re
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
DOMAIN=b"microrunner-session-route-proof-v2\0"
ID=re.compile(r"[a-f0-9]{32}")
DIGEST=re.compile(r"[a-f0-9]{64}")
ADMISSION=re.compile(r"[A-Za-z0-9_-]{64}")
ROUTES={
 "text-chat":"debian-text:/text","multimedia-messaging":"debian-stream:/multimedia",
 "voice-call":"debian-voice:/voice","video-call":"debian-av:/video",
 "group-text-chat":"debian-stream:/group-text","group-multimedia-chat":"debian-stream:/group-multimedia",
 "group-voice-call":"debian-stream:/group-voice","group-video-call":"debian-stream:/group-video",
 "one-to-one-meetup":"debian-stream:/meetup","group-meetup":"debian-stream:/group-meetup","screen-share":"debian-stream:/screen-share",
 "whiteboard":"debian-board:/whiteboard","web-hosting-service-static":"debian-static:/internal/v1/sites"}
RELAY={"voice-call","video-call","group-voice-call","group-video-call","one-to-one-meetup","group-meetup","screen-share"}

@dataclass(frozen=True)
class LocalPin:
    worker:str;build:str;release:str;route_id:str;service:str;profile:str
    admission:str=field(repr=False)
    expires:int=0
    slots:int=0

@dataclass(frozen=True)
class LocalHealth:
    observed:int;free_slots:int;active_sessions:int;cpu_percent:int;ram_available_mib:int
    rootless:bool;route_ok:bool;relay_ok:bool

def canonical(v):return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")

def sign_probe(pin,auth,nonce,health,key,now):
    if (type(pin) is not LocalPin or type(now) is not int or type(pin.expires) is not int or not 0<now<pin.expires
        or type(pin.slots) is not int or not 1<=pin.slots<=1024
        or not isinstance(key,Ed25519PrivateKey) or ROUTES.get(pin.service)!=pin.profile
        or any(type(x) is not str or not rg.fullmatch(x) for x,rg in (
          (pin.worker,ID),(pin.build,DIGEST),(pin.release,DIGEST),(pin.route_id,ID),(pin.admission,ADMISSION),(nonce,ID)))
        or type(auth) is not str or not ADMISSION.fullmatch(auth) or not hmac.compare_digest(pin.admission,auth)
        or hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:32]!=pin.worker):
        raise ValueError("unapproved Worker route challenge")
    if (type(health) is not LocalHealth or any(type(getattr(health,k)) is not int for k in (
        "observed","free_slots","active_sessions","cpu_percent","ram_available_mib"))
        or not 0<=now-health.observed<15 or not 0<=health.active_sessions<=pin.slots
        or not 0<=health.free_slots<=pin.slots-health.active_sessions
        or not 0<=health.cpu_percent<=100 or not 0<=health.ram_available_mib<=4_194_304
        or health.rootless is not True or health.route_ok is not True
        or type(health.relay_ok) is not bool or pin.service in RELAY and health.relay_ok is not True):
        raise ValueError("local route health cannot be proved")
    facts={k:getattr(pin,k) for k in ("worker","build","release","route_id","service","profile")}
    facts["nonce"]=nonce
    facts.update({k:getattr(health,k) for k in ("observed","free_slots","active_sessions","cpu_percent","ram_available_mib","rootless","route_ok","relay_ok")})
    return canonical({"facts":facts,"signature":key.sign(DOMAIN+canonical(facts)).hex()})

# The proof HTTP adapter is read-only. A launcher must bind it to a protected
# loopback origin and route it through the configured authenticated tunnel.
def make_probe_handler(resolve,host_for,health_for,key,clock):
    from http.server import BaseHTTPRequestHandler
    import ipaddress
    if not all(callable(x) for x in (resolve,host_for,health_for,clock)):
        raise ValueError("missing local protected providers")
    class Handler(BaseHTTPRequestHandler):
        protocol_version="HTTP/1.0"
        def log_message(self,*args):pass
        def setup(self):
            super().setup();self.connection.settimeout(4)
        def reply(self,status,raw=b"{}"):
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            try:self.wfile.write(raw)
            except OSError:pass
        def do_POST(self):
            try:
                if self.path!="/internal/v2/session-route-proof" or not ipaddress.ip_address(self.client_address[0]).is_loopback:
                    return self.reply(404)
                h=self.headers;lengths=h.get_all("Content-Length",[])
                if (h.get_all("Content-Type",[])!=["application/json"] or h.get_all("Transfer-Encoding",[]) or
                    len(lengths)!=1 or not re.fullmatch("[1-9][0-9]{0,2}",lengths[0]) or int(lengths[0])>512):
                    return self.reply(403)
                raw=self.rfile.read(int(lengths[0]))
                if len(raw)!=int(lengths[0]):return self.reply(403)
                def unique(pairs):
                    d=dict(pairs)
                    if len(d)!=len(pairs):raise ValueError("duplicate probe field")
                    return d
                x=json.loads(raw,object_pairs_hook=unique)
                if type(x) is not dict or set(x)!={"nonce","route_id","service"} or type(x["route_id"]) is not str or not ID.fullmatch(x["route_id"]):return self.reply(403)
                pin=resolve(x["route_id"],x["service"])
                if type(pin) is not LocalPin or h.get_all("Host",[])!=[host_for(pin)]:return self.reply(403)
                auth=h.get_all("X-MicroRunner-Admission",[])
                if len(auth)!=1 or not ADMISSION.fullmatch(auth[0]) or not hmac.compare_digest(pin.admission,auth[0]):return self.reply(403)
                proof=sign_probe(pin,auth[0],x["nonce"],health_for(pin),key,int(clock()))
                self.reply(200,proof)
            except (OSError,ValueError,TypeError,KeyError,AttributeError):self.reply(403)
        def do_GET(self):self.reply(404)
        def do_HEAD(self):
            self.send_response(404);self.send_header("Content-Length","0");self.end_headers()
    return Handler
