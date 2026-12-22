#!/usr/bin/env python3
"""Synthetic signed group sizing, tampered policy and identity tests."""
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader,module_from_spec
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
import hashlib
import json
import sys
import unittest

loader=SourceFileLoader("mr_session_group_plan",str(Path(__file__).with_name("session-route-group-plan.py")))
spec=spec_from_loader(loader.name,loader);g=module_from_spec(spec);sys.modules[spec.name]=g;loader.exec_module(g)

class GroupPlan(unittest.TestCase):
    def setUp(self):
        self.worker,self.operator,self.qual,self.kamaji=[Ed25519PrivateKey.generate() for _ in range(4)]
        self.pub=self.worker.public_key().public_bytes_raw();self.w=hashlib.sha256(self.pub).hexdigest()[:32]
        self.build="a"*64;self.now=1000
    def doc(self,count):
        pub=lambda k:k.public_key().public_bytes_raw().hex()
        d={"schema":2,"operator":pub(self.operator),"qualifier":pub(self.qual),"kamaji":pub(self.kamaji),"entries":[]}
        can=g.sup.signer.canonical
        for i,(service,profile) in enumerate(list(g.sup.signer.ROUTES.items())[:count]):
            record=dict(worker=self.w,build=self.build,image="sha256:"+"b"*64,route_id=f"{i+1:032x}",service=service,profile=profile,hostname=f"fixture-{i}.microrunner.top",admission_sha256=hashlib.sha256(b"c"*64).hexdigest(),valid_from=900,authorization_until=1500,memory_mib=128,cpu_milli=800,slots=2)
            record["release"]=hashlib.sha256(can({k:record[k] for k in ("image","service","profile")})).hexdigest()
            d["entries"].append(dict(record=record,admission="c"*64,authorization=self.operator.sign(g.sup.DOMAIN+b"operator\0"+can(record)).hex(),qualification=self.qual.sign(g.sup.DOMAIN+b"qualifier\0"+can(record)).hex(),gateway_port=19000+i,proof_port=19100+i))
        return d
    def plan(self,doc,**kwargs):
        opts=dict(image_ready=lambda _:True,port_available=lambda _:True,now=self.now)
        opts.update(kwargs)
        return g.plan(g.sup.signer.canonical(doc),self.pub,self.build,g.Headroom(1675,2000,1024*1024*1024),**opts)
    def test_full_group_holds_and_sized_subset_ready(self):
        full=self.plan(self.doc(11));self.assertEqual(full["status"],"PLAN_HELD")
        self.assertIn("group_ram_exceeds_allocatable",full["holds"])
        self.assertIn("group_cpu_exceeds_allocatable",full["holds"])
        fit=self.plan(self.doc(2));self.assertEqual(fit["status"],"SIGNED_GROUP_PLAN_READY_NOT_STAGED")
        self.assertEqual(fit["required_memory_mib"],256);self.assertEqual(fit["allocatable_memory_mib"],1163)
        self.assertFalse(fit["dispatch_authority"]);self.assertNotIn("c"*64,json.dumps(fit))
    def test_unavailable_image_and_port_hold(self):
        result=self.plan(self.doc(1),image_ready=lambda _:False,port_available=lambda p:p!=19000)
        self.assertEqual(result["status"],"PLAN_HELD");self.assertEqual(len(result["holds"]),2)
    def test_duplicate_ports_and_tampering_denied(self):
        doc=self.doc(2);doc["entries"][1]["gateway_port"]=doc["entries"][0]["gateway_port"]
        with self.assertRaises(ValueError):self.plan(doc)
        doc=self.doc(1);doc["entries"][0]["record"]["memory_mib"]=256
        with self.assertRaises(InvalidSignature):self.plan(doc)

if __name__=="__main__":unittest.main()
