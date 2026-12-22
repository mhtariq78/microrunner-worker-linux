import hashlib,json,unittest,sys
from pathlib import Path
from tempfile import TemporaryDirectory
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec,spec_from_loader
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
loader=SourceFileLoader("mr_session_supervisor",str(Path(__file__).with_name("session-route-supervisor.py")))
spec=spec_from_loader(loader.name,loader);m=module_from_spec(spec);sys.modules[spec.name]=m;loader.exec_module(m)

class Supervisor(unittest.TestCase):
    def fixture(self):
        w,o,q,k=[Ed25519PrivateKey.generate() for _ in range(4)]
        pub=lambda x:x.public_key().public_bytes_raw()
        d={"worker":hashlib.sha256(pub(w)).hexdigest()[:32],"build":"b"*64,"image":"sha256:"+"c"*64,"route_id":"d"*32,"service":"text-chat","profile":"debian-text:/text","hostname":"fixture.microrunner.top","admission_sha256":hashlib.sha256(b"a"*64).hexdigest(),"valid_from":900,"authorization_until":1100,"memory_mib":128,"cpu_milli":800,"slots":2}
        d["release"]=hashlib.sha256(m.signer.canonical({key:d[key] for key in ("image","service","profile")})).hexdigest()
        def signed(record):return {"schema":2,"operator":pub(o).hex(),"qualifier":pub(q).hex(),"kamaji":pub(k).hex(),"record":record,"admission":"a"*64,"authorization":o.sign(m.DOMAIN+b"operator\0"+m.signer.canonical(record)).hex(),"qualification":q.sign(m.DOMAIN+b"qualifier\0"+m.signer.canonical(record)).hex(),"container":"e"*64,"config_dir":"/var/lib/microrunner-session/config","state_dir":"/var/lib/microrunner-session/state","nonce":"f"*32,"cpu_milli":800,"probe_port":18443}
        return d,signed,pub(w)
    def test_exact_independent_release_and_distinct_consent(self):
        d,signed,pub=self.fixture();raw=signed(d)
        p,k,port=m.parse(json.dumps(raw),pub,d["build"],1000);self.assertEqual(port,18443)
        for altered,now,b in [({**raw,"qualification":"0"*128},1000,d["build"]),(signed({**d,"image":"sha256:"+"f"*64}),1000,d["build"]),(raw,1100,d["build"]),(raw,1000,"1"*64),({**raw,"config_dir":"/tmp/wrong"},1000,d["build"])]:
            with self.assertRaises((ValueError,InvalidSignature)):m.parse(json.dumps(altered),pub,b,now)
        c={"schema":1,"worker":d["worker"],"build":d["build"],"release":d["release"],"route_id":d["route_id"],"service":d["service"],"revision":1,"enabled":True}
        self.assertTrue(m.opted_in(json.dumps(c),p))
        self.assertFalse(m.opted_in(json.dumps({**c,"enabled":False}),p))
        self.assertFalse(m.opted_in(json.dumps({**c,"revision":0}),p))
        self.assertFalse(m.opted_in(json.dumps({**c,"route_id":"0"*32}),p))
    def test_atomic_health_hold_replaces_generated_proof_only(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"health.json";m.health.write_local(b'{"fixture":true}',p)
            self.assertEqual(p.stat().st_mode&0o777,0o600)
            m.health.hold_local(p);self.assertEqual(json.loads(p.read_bytes()),{"held":True})
            target=Path(tmp)/"other.json"
            with self.assertRaises(ValueError):m.health.hold_local(target)

if __name__=="__main__":unittest.main()
