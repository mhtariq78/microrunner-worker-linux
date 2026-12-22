"""Read-only grouped session provisioning plan, not a deployment or grant.

Verify every independent operator/qualifier signed scope against the exact
enrolled Worker/build before planning dedicated rootless containers and local
gateway/proof listeners. Never print admission credentials. A capacity failure
holds the group; a reviewed installer may later stage a separately sized set.
"""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec,spec_from_loader
import hashlib
import os
import socket
import subprocess
import json
from pathlib import Path
import re
import secrets
import shutil
import time
import sys
from dataclasses import dataclass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

loader=SourceFileLoader("mr_session_route_supervisor",str(Path(__file__).with_name("session-route-supervisor.py")))
spec=spec_from_loader(loader.name,loader);sup=module_from_spec(spec);sys.modules[spec.name]=sup;loader.exec_module(sup)
ROOT=Path("/var/lib/microrunner-session")
CONTROL_RESERVE_MIB=512
CONTROL_CPU_RESERVE_MILLI=250


@dataclass(frozen=True)
class Headroom:
    memory_available_mib:int
    allocatable_cpu_milli:int
    disk_free_bytes:int


def plan(raw,public,build,headroom,*,image_ready,port_available,now):
    if (type(raw) is not bytes or not 0<len(raw)<=65536 or type(public) is not bytes or len(public)!=32
        or type(build) is not str or not sup.signer.DIGEST.fullmatch(build)
        or type(headroom) is not Headroom or any(type(v) is not int or v<0 for v in vars(headroom).values())
        or not callable(image_ready) or not callable(port_available)):
        raise ValueError("Invalid exact local provisioning context")
    doc=json.loads(raw,object_pairs_hook=sup.health.unique)
    if (type(doc) is not dict or set(doc)!={"schema","operator","qualifier","kamaji","entries"}
        or type(doc["schema"]) is not int or doc["schema"]!=2 or type(doc["entries"]) is not list
        or not 1<=len(doc["entries"])<=13):
        raise ValueError("Expected one bounded Worker route group")
    routes=[];pins=set();hosts=set();services=set();ports=set();images=set();held=[]
    for item in doc["entries"]:
        if (type(item) is not dict or set(item)!={"record","admission","authorization","qualification","gateway_port","proof_port"}
            or type(item["record"]) is not dict or type(item["record"].get("route_id")) is not str
            or not sup.signer.ID.fullmatch(item["record"]["route_id"])):
            raise ValueError("Invalid route plan entry")
        rid=item["record"]["route_id"];gateway=item["gateway_port"];proof=item["proof_port"]
        for port in (gateway,proof):
            if type(port) is not int or not 1024<=port<=65535 or port in ports:raise ValueError("Duplicate or invalid local route port")
            ports.add(port)
        base=ROOT/rid
        # Reuse the actual Worker release verifier. Container ID/nonce here are
        # temporary plan placeholders; the stage installer must insert the
        # actual newly created container identity and random local nonce.
        trust={k:doc[k] for k in ("schema","operator","qualifier","kamaji")}
        trust.update({k:item[k] for k in ("record","admission","authorization","qualification")})
        trust.update(probe_port=proof,container="1"*64,config_dir=str(base/"config"),state_dir=str(base/"state"),
                     nonce="2"*32,cpu_milli=item["record"].get("cpu_milli"))
        pin,kamaji,_=sup.parse(sup.signer.canonical(trust),public,build,now)
        p=pin.route
        if p.route_id in pins or pin.hostname in hosts or p.service in services:
            raise ValueError("Duplicate route identity, origin or service")
        pins.add(p.route_id);hosts.add(pin.hostname);services.add(p.service);images.add(pin.image)
        if not port_available(gateway) or not port_available(proof):held.append("local_port_in_use:"+p.service)
        routes.append({"service":p.service,"profile":p.profile,"hostname":pin.hostname,"route_id":p.route_id,
                       "image":pin.image,"memory_mib":pin.memory_mib,"cpu_milli":pin.cpu_milli,"slots":p.slots,
                       "gateway_port":gateway,"proof_port":proof,"config_dir":pin.config_dir,"state_dir":pin.state_dir})
    for image in sorted(images):
        if image_ready(image) is not True:held.append("reviewed_image_not_preloaded:"+image)
    ram=sum(r["memory_mib"] for r in routes);cpu=sum(r["cpu_milli"] for r in routes)
    allocatable=max(0,headroom.memory_available_mib-CONTROL_RESERVE_MIB)
    if ram>allocatable:held.append("group_ram_exceeds_allocatable")
    if cpu>headroom.allocatable_cpu_milli:held.append("group_cpu_exceeds_allocatable")
    if headroom.disk_free_bytes<256*1024*1024:held.append("insufficient_private_state_disk")
    return {"schema":1,"dispatch_authority":False,"worker":hashlib.sha256(public).hexdigest()[:32],
            "build":build,"status":"PLAN_HELD" if held else "SIGNED_GROUP_PLAN_READY_NOT_STAGED",
            "required_memory_mib":ram,"allocatable_memory_mib":allocatable,"control_reserve_mib":CONTROL_RESERVE_MIB,
            "required_cpu_milli":cpu,"allocatable_cpu_milli":headroom.allocatable_cpu_milli,"control_cpu_reserve_milli":CONTROL_CPU_RESERVE_MILLI,
            "disk_free_bytes":headroom.disk_free_bytes,"routes":routes,"holds":held,
            "requires_actual_tunnel_origin_consent_and_capacity_recheck":True}


def main():
    # No CLI-supplied path/identity/image or write/apply mode.
    if os.geteuid()==0:raise ValueError("Run under the dedicated enrolled Worker account")
    uid=os.geteuid();seed=sup.read(sup.ENROLLED/"canary-ed25519.key",uid,32,secret=True)
    public=Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw();del seed
    build=hashlib.sha256(sup.read(sup.BIN,0,64*1024*1024)).hexdigest()
    raw=sup.read(sup.TRUST_DIR/"group-plan.json",0,65536,secret=True)
    cpu,_=sup.health.resources()
    values=[int(line.split()[1])//1024 for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemAvailable:")]
    if len(values)!=1 or not os.cpu_count():raise ValueError("Host resource measurements unavailable")
    headroom=Headroom(values[0],max(0,os.cpu_count()*1000*(100-cpu)//100-CONTROL_CPU_RESERVE_MILLI),shutil.disk_usage(ROOT).free)
    pod=("/usr/bin/podman","--remote=false")
    if subprocess.check_output((*pod,"info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}"),timeout=5,stderr=subprocess.DEVNULL).strip()!=b"true|v2":
        raise ValueError("Expected actual rootless cgroups v2")
    def image_ready(image):return subprocess.run((*pod,"image","exists",image),timeout=5,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
    def port_available(port):
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:s.bind(("127.0.0.1",port))
            return True
        except OSError:return False
    report=plan(raw,public,build,headroom,image_ready=image_ready,port_available=port_available,now=int(time.time()))
    print(json.dumps(report,sort_keys=True,separators=(",",":")))
    return int(report["status"]=="PLAN_HELD")

if __name__=="__main__":
    try:raise SystemExit(main())
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError,sup.InvalidSignature):raise SystemExit("Protected group plan unavailable or invalid") from None
