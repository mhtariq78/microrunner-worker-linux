"""Synthetic group staging contract, no writes outside disposable test state."""
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader,module_from_spec
from pathlib import Path
import json,sys,unittest
from cryptography.exceptions import InvalidSignature

def load(name,file):
    loader=SourceFileLoader(name,str(Path(__file__).with_name(file)))
    spec=spec_from_loader(loader.name,loader);m=module_from_spec(spec);sys.modules[spec.name]=m;loader.exec_module(m);return m

stage=load("stage_tested","session-route-group-stage.py")
fixtures=load("group_fixtures","test-session-route-group-plan.py")

class Stage(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.GroupPlan();self.f.setUp()
        self.doc=self.f.doc(2);self.report=self.f.plan(self.doc)
        self.route=self.report["routes"][0];self.item=self.doc["entries"][0]
    def test_exact_material_and_held_unit(self):
        trust,config,gate=stage.material(self.doc,self.item,self.route,self.f.pub,"d"*32,"e"*64,self.f.now)
        t,c,g=map(json.loads,(trust,config,gate));self.assertEqual(t["container"],"e"*64)
        self.assertEqual(c["pin"]["route_id"],g["route_id"]);self.assertEqual(c["nonce"],"d"*32)
        self.assertEqual(g["listen_port"],self.route["gateway_port"])
        self.assertEqual(c["worker_public"],self.f.pub.hex());self.assertNotIn("authorization",c)
        units=stage.units(g["route_id"],"e"*64,984,False)
        self.assertEqual(len(units),3)
        for text in units.values():
            self.assertIn("User=mr-vps-preview",text);self.assertNotIn("[Install]",text)
            self.assertNotIn("c"*64,text)
        self.assertIn("session-route-container-start.py --route-id "+g["route_id"],units[next(x for x in units if x.endswith("-container.service"))])
    def test_signed_tamper_fails_and_fixed_create(self):
        self.item["record"]["slots"]+=1
        with self.assertRaises(InvalidSignature):stage.material(self.doc,self.item,self.route,self.f.pub,"d"*32,"e"*64,self.f.now)
        args=stage.create_args(self.route,Path("/var/tmp/one/config"),Path("/var/tmp/one/state"))
        self.assertEqual(args[0],"create");self.assertIn("--pull=never",args);self.assertIn("--network=none",args)
        self.assertIn("--read-only",args);self.assertIn("--pids-limit=64",args);self.assertEqual(args[-1],self.route["image"])
        self.assertNotIn("--privileged",args);self.assertNotIn("--publish",args)
    def test_no_foreign_unit_identity(self):
        for rid,cid,uid in (("../bad","a"*64,984),("b"*32,"bad",984),("b"*32,"a"*64,0)):
            with self.assertRaises(ValueError):stage.units(rid,cid,uid,False)
if __name__=="__main__":unittest.main()

