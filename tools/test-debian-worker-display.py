from contextlib import contextmanager
from hashlib import sha256
from importlib.util import spec_from_file_location,module_from_spec
from pathlib import Path
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
spec=spec_from_file_location("display",Path(__file__).with_name("debian-worker-display.py"));m=module_from_spec(spec);spec.loader.exec_module(m)
class Refused(Exception):pass
class Dir:
    def __init__(self):
        self.k=Ed25519PrivateKey.generate()
        self.worker=sha256(self.k.public_key().public_bytes_raw()).hexdigest()[:32]
        self.token="a"*43;self.inside=False
    @contextmanager
    def locked(self):
        assert not self.inside
        self.inside=True
        try:yield
        finally:self.inside=False
    def session(self):assert self.inside;return {"worker_id":self.worker,"credential":self.token}
    def key(self):assert self.inside;return self.k
class Broker:
    Refused=Refused
    def __init__(self,d):self.d=d
    def agreement_snapshot(self,api,session):
        assert not self.d.inside
        return {"revision":3,"rows":[{"id":"image-reducer","label":"Image Reducer","eligible":True,"agreed":True,"reason":"Qualified"}]}
    def lease_request(self,api,session,key,command,stamp):
        assert not self.d.inside and command=={"action":"status"}
        return {"active":True,"expires_at":2000,"server_time":1000,"revision":2,"secret":"must not project"}
class Display(unittest.TestCase):
    def test_read_only_projection_and_lease_whitelist(self):
        d=Dir();b=Broker(d)
        out=m.collect(d,{},b,lambda worker,now:{"expires_at":2000,"scopes":[]},lambda:1000)
        self.assertEqual(out["worker"],d.worker);self.assertEqual(out["agreements"]["rows"][0]["agreed"],True)
        self.assertEqual(set(out["lease"]),{"active","expires_at","server_time","revision"})
        self.assertNotIn(d.token,str(out));self.assertNotIn("secret",str(out))
    def test_failed_routes_do_not_invent_readiness(self):
        d=Dir();b=Broker(d)
        def fail(*args):raise Refused()
        b.agreement_snapshot=b.lease_request=fail
        def release(*args):raise ValueError()
        out=m.collect(d,{},b,release,lambda:1000)
        self.assertIsNone(out["agreements"]);self.assertIsNone(out["lease"]);self.assertIsNone(out["release"])
    def test_changed_credential_never_projects(self):
        d=Dir();b=Broker(d)
        old=b.agreement_snapshot
        def swap(*args):d.token="b"*43;return old(*args)
        b.agreement_snapshot=swap
        with self.assertRaises(ValueError):m.collect(d,{},b,lambda *args:None,lambda:1000)
    def test_wrong_signed_build_or_worker_not_projected(self):
        # The release verifier is additionally tested independently in the release-import suite.
        class V:
            def read(self,p):return b"root fixture"
            def verify(self,*a):return ({"worker":"b"*32},{"signed":"unused"},{"worker":"b"*32})
        with self.assertRaises(ValueError):m.safe_scope_evidence(V(),"a"*32,1000)
    def test_real_signed_scope_and_exact_binary_pin(self):
        import json,tempfile
        from unittest.mock import patch
        from cryptography.exceptions import InvalidSignature
        import runpy
        verifier=runpy.run_path(str(Path(__file__).with_name("debian-batch-release-import.py")))
        # Independent disposable role keys; no actual server or worker key.
        worker,op,qual,kamaji=[Ed25519PrivateKey.generate() for _ in range(4)]
        pub=lambda k:k.public_key().public_bytes_raw().hex()
        wid=sha256(worker.public_key().public_bytes_raw()).hexdigest()[:32]
        scope={"service":"image-reducer","variant":"still-image-to-png-v1","manifest":"a"*64,"release":"b"*64,
               "image":"sha256:"+"c"*64,"memory_mib":128,"cpu_milli":1000,"seconds":20}
        with tempfile.TemporaryDirectory() as temp:
            binary=Path(temp)/"test-bin";binary.write_bytes(b"disposable executable")
            build=sha256(binary.read_bytes()).hexdigest()
            pins={"schema":2,"worker":wid,"build":build,"operator":pub(op),"qualifier":pub(qual),"kamaji":pub(kamaji),"approved_scopes":[scope]}
            rec={"schema":2,"worker":wid,"build":build,"environment":"live","valid_from":1000,"expires_at":2000,"scopes":[scope]}
            raw=verifier["canonical"](rec)
            env={"record":raw.decode("ascii"),
                 "authorization":op.sign(b"microrunner-worker-batch-release-authorization-v2\0"+raw).hex(),
                 "qualification":qual.sign(b"microrunner-worker-batch-release-qualification-v2\0"+raw).hex()}
            class Adapter:
                def read(self,path):return verifier["canonical"](pins if path==m.PIN else env)
                def verify(self,*args):return verifier["verify"](*args)
                def secure(self,path):self.checked=path
            with patch.object(m,"BINARY",binary):
                data=m.safe_scope_evidence(Adapter(),wid,1100)
                self.assertEqual(data["scopes"][0]["memory_mib"],128)
                self.assertNotIn("image",data["scopes"][0])
                binary.write_bytes(b"changed")
                with self.assertRaises(ValueError):m.safe_scope_evidence(Adapter(),wid,1100)
                binary.write_bytes(b"disposable executable")
                env["qualification"]="0"*128
                with self.assertRaises(InvalidSignature):m.safe_scope_evidence(Adapter(),wid,1100)

if __name__=="__main__":unittest.main()
