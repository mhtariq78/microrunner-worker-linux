"""One protected fresh relay health measurement per Worker/build/endpoint.

The existing supervisor still checks each independent signed route, public TLS
origin, consent and resource headroom. Only shared network relay connectivity is
cached, for less than ten seconds, not customer placement or qualification.
"""
from dataclasses import asdict
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec,spec_from_loader
import fcntl
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile
import time
import json
import http.client
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

loader=SourceFileLoader("mr_session_relay_ticket",str(Path(__file__).with_name("session-relay-ticket.py")))
spec=spec_from_loader(loader.name,loader)
ticket=module_from_spec(spec);sys.modules[spec.name]=ticket;loader.exec_module(ticket)
TTL=10
HEX=re.compile(r"[a-f0-9]{64}")


class SharedRelayHealth:
    def __init__(self, directory, endpoint, kamaji, request,*,clock=time.time,measure=ticket.turn.probe):
        self.directory=Path(directory);self.endpoint=endpoint;self.kamaji=kamaji;self.request=request;self.clock=clock;self.measure=measure
        if type(endpoint) is not ticket.turn.Endpoint or not isinstance(kamaji,Ed25519PublicKey) or not callable(request):
            raise ValueError("Missing protected relay authority")
        self.check_dir()

    def check_dir(self):
        p=self.directory
        if not p.is_absolute() or p.resolve(strict=True)!=p:
            raise ValueError("Protected relay cache directory required")
        s=p.lstat()
        if os.geteuid()==0 or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o700 or not stat.S_ISDIR(s.st_mode):
            raise ValueError("Protected nonroot relay cache required")

    def identity(self,pin):
        if (not re.fullmatch(r"[a-f0-9]{32}",pin.worker) or not HEX.fullmatch(pin.build)
            or ticket.RELAY_PORTS.get(pin.service)!=self.endpoint.port):
            raise ValueError("Wrong route relay endpoint")
        record={"worker":pin.worker,"build":pin.build,"endpoint":asdict(self.endpoint),
                "kamaji":self.kamaji.public_bytes_raw().hex()}
        return hashlib.sha256(ticket.canonical(record)).hexdigest()

    def checked_file(self,fd,limit):
        s=os.fstat(fd)
        if (not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600
            or s.st_nlink!=1 or s.st_size>limit):
            raise ValueError("Unprotected relay cache file")
        return s

    def fresh(self,path,identity,now):
        try:
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            try:self.checked_file(fd,512);raw=os.read(fd,513)
            finally:os.close(fd)
            record=json.loads(raw,object_pairs_hook=ticket.unique)
            return (type(record) is dict and set(record)=={"identity","observed","valid_until"}
                    and record["identity"]==identity and type(record["observed"]) is int
                    and type(record["valid_until"]) is int and 0<=now-record["observed"]<TTL
                    and now<record["valid_until"]<=record["observed"]+TTL)
        except (OSError,ValueError,TypeError,KeyError):return False

    def publish(self,path,record):
        self.check_dir()
        fd,name=tempfile.mkstemp(prefix=".relay-",dir=self.directory)
        try:
            with os.fdopen(fd,"wb") as f:
                f.write(ticket.canonical(record));f.flush();os.fchmod(f.fileno(),0o600)
            os.replace(name,path)
        finally:
            try:Path(name).unlink()
            except FileNotFoundError:pass

    def __call__(self,runtime_pin):
        try:
            self.check_dir()
            pin=runtime_pin.route;now=int(self.clock());identity=self.identity(pin)
            if not now<pin.expires:return False
            path=self.directory/(identity+".json")
            if self.fresh(path,identity,now):return True
            lockpath=self.directory/(identity+".lock")
            fd=os.open(lockpath,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
            try:
                self.checked_file(fd,0)
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:return self.fresh(path,identity,int(self.clock()))
                now=int(self.clock())
                if not now<pin.expires:return False
                if self.fresh(path,identity,now):return True
                challenge=secrets.token_hex(16)
                raw=self.request(pin,challenge)
                pair=ticket.validate(raw,pin,challenge,self.endpoint,self.kamaji,int(self.clock()))
                if self.measure(self.endpoint,pair) is not True:return False
                observed=int(self.clock());end=min(observed+TTL,pin.expires,*(c.expires for c in pair))
                if end<=observed:return False
                self.publish(path,{"identity":identity,"observed":observed,"valid_until":end})
                return True
            finally:os.close(fd)
        except (OSError,http.client.HTTPException,ValueError,TypeError,KeyError,AttributeError,InvalidSignature):
            return False
