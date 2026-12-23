#!/usr/bin/env python3
'''Dedicated paired-browser command broker; native local socket remains unchanged.

Only a dedicated local HTTPS gateway uid may submit the server-derived mTLS
fingerprint. Root-controlled per-connection credential copies define its role.
No browser credentials, new identity, job dispatch or OS operations cross here.
'''
import json
import http.client
import os
from pathlib import Path
import re
import runpy
import socket
import stat
import struct
import time
import pwd
import sys

MAX=4096
HEX=re.compile(r"[a-f0-9]{64}")
GATEWAY_USER="mr-worker-web"
CONFIGS={"preview":("/opt/mr-vps-preview/debian-kamaji-link-canary.py","/var/lib/mr-vps-preview","mr-vps-preview"),
         "standard":("/usr/libexec/microrunner/debian-kamaji-link-canary.py","/var/lib/microrunner/production-enrollment","microrunner-worker")}
NATIVE=Path("/usr/libexec/microrunner/kamaji-ui-enroll.py")

def unique(items):
    obj=dict(items)
    if len(obj)!=len(items):raise ValueError("Duplicate field")
    return obj

def read_wire(sock,expected_uid):
    peer=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
    if expected_uid==0 or peer[1]!=expected_uid:raise PermissionError("Unexpected gateway peer")
    sock.settimeout(3);raw=bytearray()
    while len(raw)<=MAX and b"\n" not in raw:
        chunk=sock.recv(min(512,MAX+1-len(raw)))
        if not chunk:break
        raw.extend(chunk)
    if len(raw)>MAX or not raw.endswith(b"\n") or raw.count(b"\n")!=1:raise ValueError("Invalid wire")
    return json.loads(raw,object_pairs_hook=unique)

def credential(root,name):
    p=root/name
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid not in (0,os.geteuid()) or st.st_mode&0o022 or not 0<st.st_size<=65536:
            raise ValueError("Invalid service credential")
        raw=f.read(65537)
        if len(raw)!=st.st_size:raise ValueError("Credential changed")
        return raw

def role_for(pin,devices_raw,pins_raw,now):
    if type(pin) is not str or not HEX.fullmatch(pin):return "denied"
    pins=pins_raw.decode("ascii").splitlines()
    if not 1<=len(pins)<=16 or len(set(pins))!=len(pins) or any(not HEX.fullmatch(p) for p in pins):raise ValueError("Invalid pin set")
    if pin not in pins:return "denied"
    dev=json.loads(devices_raw,object_pairs_hook=unique)
    if type(dev) is not dict or len(dev)>64:raise ValueError("Invalid registry")
    for k,v in dev.items():
        if (not HEX.fullmatch(k) or type(v) is not dict or set(v) not in ({"created","expires","state"},{"created","expires","state","role"})
            or v.get("role","viewer") not in ("viewer","admin") or v["state"] not in ("active","revoked")
            or any(type(v[x]) is not int for x in ("created","expires")) or not 0<v["created"]<v["expires"]
            or (k in pins)!=(v["state"]=="active")):raise ValueError("Registry and pin set disagree")
    row=dev.get(pin)
    if row is None:return "viewer"
    if row["state"]!="active" or not row["created"]<=now<row["expires"]:return "denied"
    return row.get("role","viewer")

def scope(command):
    if type(command) is not dict:return False
    action=command.get("action")
    # Capability is handled locally. Reuse native process for the remaining
    # narrowly reviewed commands. No caller may supply its own identity for lease.
    if action in ("capabilities","status","agreements","check-relink"):
        return set(command)=={"action"}
    if action=="relink":
        email=command.get("email")
        return set(command)=={"action","email"} and type(email) is str and 1<=len(email)<=254
    if action=="lease":
        lease=command.get("lease")
        return set(command)=={"action","lease"} and type(lease) is dict and lease.get("action") in ("status","request","refresh")
    if action=="agreement-save-set":
        # Native implementation rechecks exact enrolled identity/revision and
        # allowed batch service IDs before changing anything.
        return set(command)=={"action","worker","enable","disable","revision"}
    return False

def handle(envelope,devices_raw,pins_raw,now,invoke):
    if type(envelope) is not dict or set(envelope)!={"pin","command"}:raise ValueError("Invalid envelope")
    role=role_for(envelope["pin"],devices_raw,pins_raw,now)
    command=envelope["command"]
    if not scope(command):raise PermissionError("Operation unavailable")
    if command["action"]=="capabilities":return {"role":role,"can_manage":role=="admin"}
    if role!="admin":raise PermissionError("Explicit Admin pairing required")
    return invoke(command)

def protected(path):
    s=path.lstat()
    return path.resolve(strict=True)==path and stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022

def main():
    with socket.socket(fileno=os.dup(0)) as sock:
        try:
            if len(sys.argv)!=2:raise ValueError("Invalid configuration")
            tool,state,user=CONFIGS[sys.argv[1]]
            if os.geteuid()!=pwd.getpwnam(user).pw_uid or os.geteuid()==0:raise PermissionError("Unexpected service uid")
            envelope=read_wire(sock,pwd.getpwnam(GATEWAY_USER).pw_uid)
            root=Path(os.environ["CREDENTIALS_DIRECTORY"])
            devices=credential(root,"devices.json")
            pins=credential(root,"operator-pins")
            def invoke(command):
                if not protected(NATIVE) or not protected(Path(tool)):raise ValueError("Untrusted source")
                module=runpy.run_path(str(NATIVE))
                api=runpy.run_path(tool)
                d=api["State"](state)
                try:
                    # These functions use the existing signed same-identity
                    # state lock/CAS. Never call process(request), which may
                    # create a new identity or fall back to verification email.
                    if command["action"]=="relink":
                        result=module["prepare_relink_request"](api,d,{"email":command["email"]},lambda:int(time.time()))
                        return result if result is not None else module["response"]("not_linked")
                    if command["action"]=="check-relink":
                        return module["claim_pending"](api,d,existing_only=True)
                    return module["process"](api,d,command)
                except module["Refused"] as exc:return module["response"](exc.state)
            result=handle(envelope,devices,pins,int(time.time()),invoke)
        except PermissionError:result={"state":"remote_admin_required"}
        except BlockingIOError:result={"state":"busy"}
        except (ValueError,OSError,KeyError,IndexError,TypeError,RecursionError,ImportError,http.client.HTTPException):result={"state":"service_unavailable"}
        try:
            encoded=json.dumps(result,ensure_ascii=True,separators=(",",":")).encode()+b"\n"
            if len(encoded)>81920:encoded=b'{"state":"service_unavailable"}\n'
            sock.settimeout(2);sock.sendall(encoded)
        except OSError:pass

if __name__=="__main__":main()
