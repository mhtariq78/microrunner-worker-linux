#!/usr/bin/env python3
"""Real loopback TCP-to-private Unix / proof gateway test, no live credentials."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader,module_from_spec
import http.client
import json
import os
from pathlib import Path
import socketserver
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest

loader=SourceFileLoader("mr_session_route_origin_gateway",str(Path(__file__).with_name("session-route-origin-gateway.py")))
spec=spec_from_loader(loader.name,loader);gw=module_from_spec(spec);sys.modules[spec.name]=gw;loader.exec_module(gw)

class Backend(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.0"
    def log_message(self,*_):pass
    def forward(self):
        raw=self.rfile.read(int(self.headers.get("Content-Length","0")))
        result=json.dumps({"backend":self.server.label,"path":self.path,"method":self.command,
                           "host":self.headers.get("Host"),"admission":self.headers.get("X-MicroRunner-Admission"),
                           "body":raw.decode()}).encode()
        self.send_response(302 if self.path=="/redirect" else 200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(result)));self.send_header("Set-Cookie","fixture-private=never-forward")
        self.end_headers()
        if self.command!="HEAD":self.wfile.write(result)
    do_POST=forward;do_GET=forward;do_HEAD=forward

class Unix(socketserver.UnixStreamServer):pass

class Gateway(unittest.TestCase):
    def test_real_routing_and_fail_closed(self):
        self.assertNotEqual(os.geteuid(),0)
        with TemporaryDirectory() as temp:
            p=Path(temp);path=p/"origin.sock"
            with Unix(str(path),Backend) as origin, ThreadingHTTPServer(("127.0.0.1",0),Backend) as proof:
                origin.label="origin";proof.label="proof";path.chmod(0o600)
                live=[True]
                pin=SimpleNamespace(hostname="fixture.microrunner.top",route=SimpleNamespace(admission="a"*64),state_dir=str(p))
                with gw.Bounded(("127.0.0.1",0),gw.handler(pin,proof.server_address[1],lambda:live[0])) as gateway:
                    threads=[Thread(target=s.serve_forever,daemon=True) for s in (origin,proof,gateway)]
                    for t in threads:t.start()
                    def call(path,body=None,host=pin.hostname,auth=pin.route.admission,extra=None):
                        headers={"Host":host,"X-MicroRunner-Admission":auth,"Content-Type":"application/json","Origin":"https://"+pin.hostname}
                        headers.update(extra or {})
                        with closing(http.client.HTTPConnection("127.0.0.1",gateway.server_address[1],timeout=3)) as conn:
                            conn.request("POST" if body is not None else "GET",path,body=body,headers=headers)
                            r=conn.getresponse();return r.status,r.read(),r.getheader("Set-Cookie")
                    try:
                        status,raw,cookie=call("/api/group/create",b"{}")
                        self.assertEqual(status,200);self.assertIsNone(cookie);doc=json.loads(raw)
                        self.assertEqual((doc["backend"],doc["host"],doc["admission"],doc["body"]),("origin",pin.hostname,pin.route.admission,"{}"))
                        self.assertEqual(json.loads(call("/internal/v2/session-route-proof",b"{}")[1])["backend"],"proof")
                        self.assertEqual(json.loads(call("/internal/v2/session-origin-probe",b"{}")[1])["backend"],"origin")
                        self.assertEqual(json.loads(call("/api/group/events?after=1")[1])["path"],"/api/group/events?after=1")
                        self.assertEqual(call("/api/group/create",b"{}",host="foreign.example")[0],403)
                        self.assertEqual(call("/api/group/create",b"{}",auth="b"*64)[0],403)
                        self.assertEqual(call("/internal/unknown",b"{}")[0],404)
                        self.assertEqual(call("/redirect")[0],502)
                        path.chmod(0o666);self.assertEqual(call("/api/group/session")[0],503)
                        path.chmod(0o600);live[0]=False
                        self.assertEqual(call("/api/group/session")[0],503)
                    finally:
                        for s in (gateway,proof,origin):s.shutdown()
                        for t in threads:t.join(2)

if __name__=="__main__":unittest.main()
