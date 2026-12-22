#!/usr/bin/env python3
"""Synthetic independent ticket validation and fail-closed supervisor tests."""
from dataclasses import asdict
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader,module_from_spec
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

loader=SourceFileLoader("mr_session_relay_ticket",str(Path(__file__).with_name("session-relay-ticket.py")))
spec=spec_from_loader(loader.name,loader);m=module_from_spec(spec);sys.modules[spec.name]=m;loader.exec_module(m)

class Ticket(unittest.TestCase):
    def setUp(self):
        self.signer=Ed25519PrivateKey.generate()
        self.pin=SimpleNamespace(worker="a"*32,build="b"*64,release="c"*64,route_id="d"*32,service="voice-call",profile="debian-voice:/voice",expires=1500)
        self.endpoint=m.turn.Endpoint("192.0.2.2",3478,"192.0.2.2",49220,49231)
        self.challenge="e"*32
        self.now=1000
    def ticket(self,challenge=None,**overrides):
        record={key:getattr(self.pin,key) for key in m.PIN_FIELDS}
        record.update(schema=1,challenge=challenge or self.challenge,issued=1000,expires=1120,endpoint=asdict(self.endpoint),credentials=[{"username":"fixture-a","password":"fixture-only-a"},{"username":"fixture-b","password":"fixture-only-b"}])
        record.update(overrides)
        return m.canonical({"record":record,"signature":self.signer.sign(m.DOMAIN+m.canonical(record)).hex()})
    def validate(self,raw):
        return m.validate(raw,self.pin,self.challenge,self.endpoint,self.signer.public_key(),self.now)
    def test_exact_short_lived_ticket(self):
        pair=self.validate(self.ticket())
        self.assertEqual(len(pair),2)
        self.assertEqual(pair[0].expires,1120)
        self.assertNotIn("fixture-only",repr(pair))
    def test_foreign_route_nonce_and_relay_denied(self):
        for changes in ({"worker":"f"*32},{"release":"f"*64},{"route_id":"f"*32},{"service":"video-call"},{"challenge":"f"*32},{"endpoint":asdict(m.turn.Endpoint("192.0.2.3",3478,"192.0.2.3",49220,49231))},{"issued":980},{"expires":1300}):
            if "challenge" in changes:
                data=self.ticket(challenge=changes["challenge"])
            else:data=self.ticket(**changes)
            with self.assertRaises(ValueError):self.validate(data)
    def test_wrong_signature_and_duplicate_credential_denied(self):
        with self.assertRaises(m.InvalidSignature):
            m.validate(self.ticket(),self.pin,self.challenge,self.endpoint,Ed25519PrivateKey.generate().public_key(),self.now)
        c={"username":"same","password":"fixture"}
        with self.assertRaises(ValueError):self.validate(self.ticket(credentials=[c,c]))
    def test_callback_requires_actual_measurement(self):
        called=[]
        def request(pin,nonce):return self.ticket(challenge=nonce)
        h=m.RelayHealth(self.endpoint,self.signer.public_key(),request,clock=lambda:self.now,measure=lambda endpoint,creds:called.append(endpoint) or True)
        self.assertIs(h(SimpleNamespace(route=self.pin)),True);self.assertEqual(called,[self.endpoint])
        h.measure=lambda *_:False
        self.assertIs(h(SimpleNamespace(route=self.pin)),False)
        h.measure=lambda *_:True
        h.request=lambda pin,nonce:self.ticket(challenge="f"*32)
        self.assertIs(h(SimpleNamespace(route=self.pin)),False)
        self.pin.service="group-video-call"
        self.assertIs(h(SimpleNamespace(route=self.pin)),False)

if __name__=="__main__":unittest.main()
