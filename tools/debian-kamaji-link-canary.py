#!/usr/bin/env python3
"""Debian Worker enrollment and connectivity check; never claims or runs a job."""
import argparse
import base64
from contextlib import contextmanager
import fcntl
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import re
import secrets
import ssl
import stat
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ORIGIN="67.227.96.2"
REQUEST_DOMAIN=b"microrunner-worker-operator-request-v1\0"
PAIR_DOMAIN=b"microrunner-worker-pair-v1\0"
E="/worker/v1/operator-enrollment/"
PATHS={E+"request",E+"verify",E+"status",E+"request-relink","/worker/v1/heartbeat"}
ID=re.compile(r"[0-9a-f]{32}\Z")
TOKEN=re.compile(r"[A-Za-z0-9_-]{43}\Z")
CODE=re.compile(r"[A-Z2-7]{26}\Z")
EMAIL=re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\Z")
LIMIT=4096

def unique(items):
    result={}
    for key,value in items:
        if key in result:raise ValueError("Duplicate JSON field")
        result[key]=value
    return result

def b64(b):return base64.b64encode(b).decode("ascii")
def is_match(r,v):return type(v) is str and r.fullmatch(v) is not None

class HTTPS:
    def __init__(self,origin=ORIGIN,port=443,*,ca=None):
        if origin!=ORIGIN and not (origin=="127.0.0.1" and ca is not None):
            raise ValueError("Unapproved Kamaji origin")
        if origin==ORIGIN and (port!=443 or ca is not None):
            raise ValueError("Use the system trust store for the approved VPS")
        self.origin,self.port=origin,port
        self.ssl=ssl.create_default_context(cafile=ca)
        self.ssl.minimum_version=ssl.TLSVersion.TLSv1_2

    def post(self,path,data,expected,token=None):
        if path not in PATHS or (token is not None and not is_match(TOKEN,token)):
            raise ValueError("Unapproved Kamaji request")
        body=json.dumps(data,separators=(",",":"),ensure_ascii=True).encode("ascii")
        if len(body)>LIMIT:raise ValueError("Oversized request")
        h={"Content-Type":"application/json","Accept":"application/json","Connection":"close"}
        if token is not None:h["Authorization"]="Bearer "+token
        c=http.client.HTTPSConnection(self.origin,self.port,context=self.ssl,timeout=7)
        try:
            c.request("POST",path,body=body,headers=h)
            response=c.getresponse()
            if response.status!=expected:
                raise ValueError("Kamaji rejected the request (HTTP "+str(response.status)+")")
            if response.getheader("Content-Type","").split(";")[0].strip()!="application/json":
                raise ValueError("Kamaji returned an unexpected response")
            raw=response.read(LIMIT+1)
            if len(raw)>LIMIT:raise ValueError("Kamaji response exceeded limit")
            result=json.loads(raw,object_pairs_hook=unique)
            if type(result) is not dict:raise ValueError("Kamaji returned invalid JSON")
            return result
        finally:c.close()

class State:
    def __init__(self,path):
        self.path=Path(path)
    @contextmanager
    def locked(self):
        if os.geteuid()==0:raise ValueError("Run as a dedicated standard Debian user")
        self.d=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY|os.O_CLOEXEC)
        fd=None
        try:
            m=os.fstat(self.d)
            if m.st_uid!=os.geteuid() or stat.S_IMODE(m.st_mode)!=0o700:
                raise ValueError("Enrollment directory must be user-owned with mode 0700")
            fd=os.open(".lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0o600,dir_fd=self.d)
            self.check_file(fd)
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield
        finally:
            if fd is not None:os.close(fd)
            os.close(self.d)
    def check_file(self,fd):
        m=os.fstat(fd)
        if not stat.S_ISREG(m.st_mode) or m.st_uid!=os.geteuid() or stat.S_IMODE(m.st_mode)!=0o600 or m.st_nlink!=1 or m.st_size>LIMIT:
            raise ValueError("Untrusted enrollment file")
    def read(self,name):
        try:
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=self.d)
        except FileNotFoundError:return None
        with os.fdopen(fd,"rb") as f:
            self.check_file(f.fileno())
            raw=f.read(LIMIT+1)
            if len(raw)>LIMIT:raise ValueError("Oversized enrollment file")
            return raw
    def save(self,name,body,*,replace=False):
        tmp=".pending-"+secrets.token_hex(16)
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=self.d)
        try:
            with os.fdopen(fd,"wb") as f:
                f.write(body);f.flush();os.fsync(f.fileno())
            if replace:
                self.read(name)
                os.replace(tmp,name,src_dir_fd=self.d,dst_dir_fd=self.d)
            else:
                os.link(tmp,name,src_dir_fd=self.d,dst_dir_fd=self.d,follow_symlinks=False)
            os.fsync(self.d)
        finally:
            try:os.unlink(tmp,dir_fd=self.d)
            except FileNotFoundError:pass
    def key(self,create=False):
        raw=self.read("canary-ed25519.key")
        if raw is None and create:
            k=Ed25519PrivateKey.generate()
            self.save("canary-ed25519.key",k.private_bytes_raw())
            return k
        if raw is None or len(raw)!=32:raise ValueError("Enrollment identity is not available")
        return Ed25519PrivateKey.from_private_bytes(raw)
    def session(self):
        raw=self.read("enrollment.json")
        if raw is None:return {}
        obj=json.loads(raw,object_pairs_hook=unique)
        if (type(obj) is not dict or not set(obj)<={"worker_id","pending","credential"}
            or not is_match(ID,obj.get("worker_id"))
            or any(not is_match(TOKEN,v) for k,v in obj.items() if k!="worker_id")):
            raise ValueError("Invalid private enrollment record")
        return obj
    def set_session(self,obj):
        self.save("enrollment.json",json.dumps(obj,separators=(",",":")).encode(),replace=True)

def request(key,email,now,net):
    email=email.strip().lower()
    if not is_match(EMAIL,email) or len(email)>254:raise ValueError("Invalid operator email")
    pb=key.public_key().public_bytes_raw()
    public=b64(pb)
    message=REQUEST_DOMAIN+b"\0".join(x.encode("ascii") for x in (public,email,str(now)))
    response=net.post(E+"request",{"public_key":public,"email":email,"timestamp":now,"signature":b64(key.sign(message))},202)
    ident=hashlib.sha256(pb).hexdigest()[:32]
    if response.get("worker_id")!=ident or response.get("state")!="awaiting_code":
        raise ValueError("Kamaji returned an unexpected enrollment state")
    return ident

def verify(key,code,net):
    code=code.strip().upper()
    if not is_match(CODE,code):raise ValueError("Invalid verification code format")
    ident=hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:32]
    signature=b64(key.sign(PAIR_DOMAIN+ident.encode()+b"\0"+code.encode()))
    data=net.post(E+"verify",{"id":ident,"code":code,"signature":signature},200)
    token=data.get("pending_token")
    if data.get("worker_id")!=ident or data.get("state")!="pending_approval" or not is_match(TOKEN,token):
        raise ValueError("Kamaji did not issue a pending review token")
    return {"worker_id":ident,"pending":token}

def request_relink(key,email,now,pending,net):
    if not is_match(EMAIL,email) or not is_match(TOKEN,pending):
        raise ValueError("Invalid same-device relink input")
    ident=hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:32]
    commitment=hashlib.sha256(pending.encode("ascii")).hexdigest()
    message=b"microrunner-worker-relink-v2\0"+b"\0".join(x.encode("ascii") for x in (ident,email,str(now),commitment))
    r=net.post(E+"request-relink",{"worker_id":ident,"email":email,"timestamp":now,
               "commitment":commitment,"signature":b64(key.sign(message))},202)
    if r.get("worker_id")!=ident or r.get("state") not in ("pending_approval","approved"):
        raise ValueError("Kamaji did not confirm the relink request")
    return r["state"]


def approval(session,net):
    token=session.get("pending")
    if not is_match(TOKEN,token):raise ValueError("Nothing is pending operator approval")
    data=net.post(E+"status",{},200,token)
    if data.get("worker_id")!=session.get("worker_id"):raise ValueError("Enrollment identity mismatch")
    state=data.get("state")
    if state in ("pending_approval","rejected"):return state,None
    credential=data.get("credential")
    if state!="checking" or not is_match(TOKEN,credential):raise ValueError("Kamaji did not issue a Worker credential")
    return state,{"worker_id":session["worker_id"],"credential":credential}

def heartbeat(session,net):
    credential=session.get("credential")
    if not is_match(TOKEN,credential):raise ValueError("Operator approval is required before check-in")
    data=net.post("/worker/v1/heartbeat",{"arch":"amd64","runtime_ok":False},200,credential)
    if data.get("state") not in ("checking","ready"):
        raise ValueError("Kamaji did not confirm check-in")
    return data["state"]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=["request","verify","status","check-in"])
    p.add_argument("private_directory",type=Path)
    p.add_argument("--operator-confirms-live-link",action="store_true")
    args=p.parse_args()
    if not args.operator_confirms_live_link or platform.system()!="Linux" or platform.machine()!="x86_64":
        p.exit(2,"Requires explicit approval, a Debian AMD64 worker and a private enrollment directory.\n")
    if not os.isatty(0) and args.mode in ("request","verify"):
        p.exit(2,"Use the local terminal for the operator email or verification code.\n")
    directory=State(args.private_directory)
    try:
        with directory.locked():
            state=directory.session()
            net=HTTPS()
            if args.mode=="request":
                if state:raise ValueError("An enrollment already exists")
                ident=request(directory.key(create=True),input("Operator email: "),int(time.time()),net)
                directory.set_session({"worker_id":ident})
                print("Code requested for Worker "+ident+".")
            elif args.mode=="verify":
                if not state or set(state)!={"worker_id"}:raise ValueError("Expected a requested enrollment")
                updated=verify(directory.key(),getpass.getpass("Verification code: "),net)
                if updated["worker_id"]!=state["worker_id"]:raise ValueError("Identity mismatch")
                directory.set_session(updated)
                print("Pending approval in Kamaji Admin: "+updated["worker_id"]+".")
            elif args.mode=="status":
                current,update=approval(state,net)
                if update is not None:directory.set_session(update)
                print("Kamaji enrollment: "+current+".")
            else:
                current=heartbeat(state,net)
                print("Kamaji check-in: "+current+". Runtime not qualified. Dispatch off.")
    except (OSError,ValueError,RecursionError,http.client.HTTPException) as exc:
        # Avoid echoing credential, passphrase, URL or response bodies.
        msg=str(exc) if type(exc) is ValueError else "Protected enrollment or TLS check failed"
        p.exit(1,msg+"\n")

if __name__=="__main__":main()
