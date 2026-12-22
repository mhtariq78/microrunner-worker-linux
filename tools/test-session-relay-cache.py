#!/usr/bin/env python3
"""Shared endpoint cache tests with synthetic signed tickets and measurements."""
from dataclasses import asdict
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader,module_from_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import os
import sys
import unittest

loader=SourceFileLoader("mr_session_relay_cache",str(Path(__file__).with_name("session-relay-cache.py")))
spec=spec_from_loader(loader.name,loader);cache=module_from_spec(spec);sys.modules[spec.name]=cache;loader.exec_module(cache)

class Shared(unittest.TestCase):
    def setUp(self):
        self.work=TemporaryDirectory();self.addCleanup(self.work.cleanup)
        self.path=Path(self.work.name)
        self.key=Ed25519PrivateKey.generate();self.now=1000;self.measured=[];self.requested=[];self.ok=True
        self.endpoint=cache.ticket.turn.Endpoint("192.0.2.2",3480,"192.0.2.2",49220,49231)
    def route(self,service="group-video-call",rid="d"*32,build="b"*64,expires=1500):
        return SimpleNamespace(route=SimpleNamespace(worker="a"*32,build=build,release="c"*64,route_id=rid,service=service,profile="debian-stream:/"+("screen-share" if service=="screen-share" else "group-video"),expires=expires))
    def request(self,pin,challenge):
        self.requested.append(pin.route_id)
        r={k:getattr(pin,k) for k in cache.ticket.PIN_FIELDS}
        r.update(schema=1,challenge=challenge,issued=self.now,expires=self.now+120,endpoint=asdict(self.endpoint),credentials=[{"username":"fixture-a","password":"pass-a"},{"username":"fixture-b","password":"pass-b"}])
        return cache.ticket.canonical({"record":r,"signature":self.key.sign(cache.ticket.DOMAIN+cache.ticket.canonical(r)).hex()})
    def measure(self,endpoint,pair):
        self.measured.append(endpoint);return self.ok
    def provider(self):
        return cache.SharedRelayHealth(self.path,self.endpoint,self.key.public_key(),self.request,clock=lambda:self.now,measure=self.measure)
    def test_shared_endpoint_and_freshness(self):
        a=self.provider();b=self.provider();r=self.route();other=self.route("screen-share","e"*32)
        self.assertIs(a(r),True);self.assertIs(b(other),True)
        self.assertEqual(len(self.measured),1);self.assertEqual(len(self.requested),1)
        # Each service has its own authorization; the cache cannot bypass its expiry.
        self.assertIs(b(self.route(expires=self.now)),False)
        self.now+=10;self.ok=False
        self.assertIs(b(other),False);self.assertEqual(len(self.measured),2)
        self.ok=True;self.assertIs(a(r),True)
    def test_wrong_build_reprobe_and_invalid_mode(self):
        a=self.provider();self.assertIs(a(self.route()),True)
        self.ok=False
        self.assertIs(a(self.route(build="f"*64)),False)
        self.assertEqual(len(self.measured),2)
        self.assertIs(a(self.route(service="voice-call")),False)
        self.assertEqual(len(self.measured),2)
        os.chmod(self.path,0o755)
        self.assertIs(a(self.route()),False)
    def test_cache_has_no_credentials_and_corrupt_record_is_not_pass(self):
        a=self.provider();self.assertIs(a(self.route()),True)
        path=next(self.path.glob("*.json"))
        self.assertNotIn(b"fixture",path.read_bytes());self.assertNotIn(b"pass-",path.read_bytes())
        path.write_text("{}")
        self.ok=False;self.assertIs(a(self.route()),False)

if __name__=="__main__":unittest.main()
