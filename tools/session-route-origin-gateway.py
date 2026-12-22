"""Bounded default-off loopback gateway for one admitted session route.

A separately reviewed tunnel may target only this loopback HTTP listener. The
exact root-owned route trust is read by the launcher; no public listener,
credential creation, tunnel config or job admission authority is added here.
"""
import argparse
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
import stat
import threading
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec,spec_from_loader
import sys

loader=SourceFileLoader("mr_session_route_supervisor",str(Path(__file__).with_name("session-route-supervisor.py")))
spec=spec_from_loader(loader.name,loader);sup=module_from_spec(spec);sys.modules[spec.name]=sup;loader.exec_module(sup)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
MAX_BODY=4194304
PROOF="/internal/v2/session-route-proof"
REQUEST_HEADERS=("Content-Type","Authorization","X-Meeting-Client","X-Group-Client","X-Meetup-Client","X-MicroRunner-Admission","X-MicroRunner-Session-Assignment","Origin","Host")
RESPONSE_HEADERS=("Content-Type","Content-Disposition","Cache-Control","X-Content-Type-Options")
PATH=re.compile(r"/[a-zA-Z0-9_./-]{0,511}(?:\?after=[0-9]{1,9})?")
WHITEBOARD=re.compile(r"/api/whiteboard/(?:create|join|state|action|close)(?:\?since=(?:-1|[0-9]{1,7}))?")


STATIC=re.compile(r"/internal/v1/sites/[a-f0-9]{32}(?:/index\.html|/site\.css)?")
STATIC_CREATE=re.compile(r"/internal/v1/sites/[a-f0-9]{32}")

class UnixHTTP(http.client.HTTPConnection):
    def __init__(self,path):
        self.socket_path=str(path)
        super().__init__("127.0.0.1",timeout=8)
    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)


def protected_socket(path):
    p=Path(path)
    if not p.is_absolute() or p.resolve(strict=True)!=p or p.name!="origin.sock":
        raise ValueError("Exact private origin socket required")
    s=p.lstat();d=p.parent.lstat()
    if (not stat.S_ISSOCK(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600
        or not stat.S_ISDIR(d.st_mode) or d.st_uid!=os.geteuid() or stat.S_IMODE(d.st_mode)!=0o700):
        raise ValueError("Unprotected origin socket")
    return p


class Bounded(ThreadingHTTPServer):
    daemon_threads=True;block_on_close=False;request_queue_size=8
    def __init__(self,*args):self.slots=threading.BoundedSemaphore(4);super().__init__(*args)
    def process_request(self,request,peer):
        if not self.slots.acquire(blocking=False):return self.shutdown_request(request)
        try:super().process_request(request,peer)
        except BaseException:self.slots.release();raise
    def process_request_thread(self,request,peer):
        try:super().process_request_thread(request,peer)
        finally:self.slots.release()


def handler(pin,proof_port,current,*,unix_factory=UnixHTTP,tcp_factory=http.client.HTTPConnection):
    """pin already independently verified by the existing supervisor parser."""
    class Gateway(BaseHTTPRequestHandler):
        protocol_version="HTTP/1.0"
        def log_message(self,*args):pass
        def setup(self):super().setup();self.connection.settimeout(8)
        def denied(self,status):
            self.send_response(status);self.send_header("Content-Length","0");self.send_header("Cache-Control","no-store");self.end_headers()
        def forward(self):
            connection=None
            try:
                if self.client_address[0]!="127.0.0.1" or not current():return self.denied(503)
                is_board=getattr(pin.route,"service",None)=="whiteboard"
                is_static=getattr(pin.route,"service",None)=="web-hosting-service-static"
                valid_path=(self.path in (PROOF,"/internal/v2/session-origin-probe") or STATIC.fullmatch(self.path)) if is_static else (self.path in (PROOF,"/internal/v2/session-origin-probe") or WHITEBOARD.fullmatch(self.path)) if is_board else PATH.fullmatch(self.path)
                if not valid_path or "//" in self.path or ".." in self.path or self.path.startswith("/internal/") and self.path not in (PROOF,"/internal/v2/session-origin-probe") and not (is_static and STATIC.fullmatch(self.path)):
                    return self.denied(404)
                if self.headers.get_all("Host",[])!=[pin.hostname] or self.headers.get_all("Transfer-Encoding",[]):
                    return self.denied(403)
                a=self.headers.get_all("X-MicroRunner-Admission",[])
                if len(a)!=1 or not hmac.compare_digest(a[0],pin.route.admission):return self.denied(403)
                headers={}
                for name in REQUEST_HEADERS+(("X-Whiteboard-Client","X-MicroRunner-Board-Owner") if is_board else ("X-MicroRunner-Static-Assignment",) if is_static else ()):
                    vals=self.headers.get_all(name,[])
                    if len(vals)>1 or vals and (len(vals[0])>4096 or any(ord(c)<32 or ord(c)>126 for c in vals[0])):
                        return self.denied(400)
                    if vals:headers[name]=vals[0]
                lengths=self.headers.get_all("Content-Length",[])
                if self.command=="POST":
                    if len(lengths)!=1 or not re.fullmatch(r"0|[1-9][0-9]{0,6}",lengths[0]) or int(lengths[0])>MAX_BODY:
                        return self.denied(400)
                    body=self.rfile.read(int(lengths[0]))
                    if len(body)!=int(lengths[0]):return self.denied(400)
                elif (self.command in ("GET","HEAD") or is_static and self.command=="DELETE" and STATIC_CREATE.fullmatch(self.path)) and lengths in ([],["0"]):body=None
                else:return self.denied(405)
                if self.path==PROOF:
                    if self.command!="POST" or body is None or len(body)>512:return self.denied(403)
                    connection=tcp_factory("127.0.0.1",proof_port,timeout=5)
                else:
                    connection=unix_factory(protected_socket(Path(pin.state_dir)/"origin.sock"))
                connection.request(self.command,self.path,body=body,headers=headers)
                response=connection.getresponse()
                raw=response.read(MAX_BODY+1)
                if len(raw)>MAX_BODY or not current():return self.denied(503)
                if response.status not in (200,201,204,400,401,403,404,405,409,410,413,415,429,500,502,503):
                    return self.denied(502)
                selected={}
                for name in RESPONSE_HEADERS:
                    vals=response.headers.get_all(name,[])
                    if len(vals)>1 or vals and (len(vals[0])>4096 or any(ord(c)<32 or ord(c)>126 for c in vals[0])):
                        return self.denied(502)
                    if vals:selected[name]=vals[0]
                self.send_response(response.status)
                for name,value in selected.items():self.send_header(name,value)
                if "Cache-Control" not in selected:self.send_header("Cache-Control","no-store")
                self.send_header("Content-Length",str(len(raw)));self.end_headers()
                if self.command!="HEAD":self.wfile.write(raw)
            except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException):self.denied(503)
            finally:
                if connection is not None:connection.close()
        do_GET=forward;do_HEAD=forward;do_POST=forward;do_DELETE=forward
    return Gateway


def main():
    import time
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--route-id",required=True);args=parser.parse_args()
    route_id=args.route_id
    if not sup.signer.ID.fullmatch(route_id) or os.geteuid()==0:raise ValueError("Dedicated Worker route required")
    trust=sup.TRUST_DIR/(route_id+".trust.json")
    endpoint=sup.TRUST_DIR/(route_id+".gateway.json")
    raw=sup.read(trust,0,16384);config_raw=sup.read(endpoint,0,4096)
    seed=sup.read(sup.ENROLLED/"canary-ed25519.key",os.geteuid(),32,secret=True)
    public=Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw();del seed
    build=hashlib.sha256(sup.read(sup.BIN,0,64*1024*1024)).hexdigest()
    pin,_,proof_port=sup.parse(raw,public,build,int(time.time()))
    d=json.loads(config_raw,object_pairs_hook=sup.health.unique)
    if (type(d) is not dict or set(d)!={"schema","worker","build","route_id","hostname","listen_port"}
        or type(d["schema"]) is not int or d["schema"]!=1 or pin.route.route_id!=route_id
        or d["worker"]!=pin.route.worker or d["build"]!=pin.route.build or d["route_id"]!=route_id
        or d["hostname"]!=pin.hostname or type(d["listen_port"]) is not int or not 1024<=d["listen_port"]<=65535
        or d["listen_port"]==proof_port):raise ValueError("Foreign protected gateway configuration")
    def current():
        try:return int(time.time())<pin.route.expires and sup.read(trust,0,16384)==raw and sup.read(endpoint,0,4096)==config_raw
        except (OSError,ValueError):return False
    with Bounded(("127.0.0.1",d["listen_port"]),handler(pin,proof_port,current)) as server:
        server.serve_forever(poll_interval=.2)

if __name__=="__main__":main()
