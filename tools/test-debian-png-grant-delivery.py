import hashlib
import errno
import json
import os
import stat
from pathlib import Path
from contextlib import nullcontext, contextmanager
from tempfile import TemporaryDirectory
import runpy
import ssl
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

root=Path(__file__).resolve().parent
d=runpy.run_path(str(root/"debian-png-grant-delivery.py"))
a=runpy.run_path(str(root/"activate-debian-png-admitted-pilot.py"))

class Delivery(unittest.TestCase):
    def bundle(self):
        op,qual,k=[Ed25519PrivateKey.generate() for _ in range(3)]
        pins={"schema":1,"worker":a["WORKER"],**{n:key.public_key().public_bytes_raw().hex()
              for n,key in (("operator",op),("qualifier",qual),("kamaji",k))}}
        record=a["canonical"]({**a["FIELDS"],"valid_from":900,"expires_at":1150})
        bundle={n:pins[n] for n in ("operator","qualifier","kamaji")}
        bundle["grant"]={"record":record.decode(),"authorization":op.sign(b"microrunner-worker-batch-authorization-v1\0"+record).hex(),
            "qualification":qual.sign(b"microrunner-worker-batch-qualification-v1\0"+record).hex()}
        return pins,bundle

    def verify(self,pins,bundle,now=1000):
        return d["verify_delivery"](d["canonical"](bundle),pins,now,a["checked_bundle"])

    def test_exact_signed_scope_using_separate_pins(self):
        pins,bundle=self.bundle()
        record,_,trust=self.verify(pins,bundle)
        self.assertEqual(record["worker"],a["WORKER"])
        self.assertEqual(trust["operator"],pins["operator"])
        self.assertEqual(trust["grants"],["image-reducer-png"])
        self.assertTrue(d["re"].fullmatch(r"[a-z][a-z0-9_-]{0,63}",trust["grants"][0]))
        self.assertEqual(trust["grants"][0]+".json","image-reducer-png.json")

    def test_restrictive_umask_cannot_hide_public_signed_grant_from_worker_group(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"grants"
            old=os.umask(0o077)
            try:
                a["create_grant_directory"](path,os.getgid())
            finally:
                os.umask(old)
            m=path.stat()
            self.assertEqual(stat.S_IMODE(m.st_mode),0o750)
            self.assertEqual(m.st_gid,os.getgid())
            self.assertEqual(m.st_uid,os.geteuid())

    def test_current_invocation_must_show_accepted_poll(self):
        wait=a["wait_batch_poll"]
        invocation="a"*32
        def good(*argv,**kwargs):
            if argv[0]=="systemctl":return invocation
            self.assertEqual(argv[-1],"_SYSTEMD_INVOCATION_ID="+invocation)
            return "KAMAJI_BATCH Ok(Idle)"
        with patch.dict(wait.__globals__,{"run":good}):wait()
        def held(*argv,**kwargs):
            return invocation if argv[0]=="systemctl" else "KAMAJI_BATCH_HELD: No signed live batch grants"
        with patch.dict(wait.__globals__,{"run":held}), self.assertRaisesRegex(RuntimeError,"rejected reviewed grant"):
            wait()
        def restarted(*argv,**kwargs):
            return "b"*32
        with patch.dict(wait.__globals__,{"run":restarted}), patch.object(wait.__globals__["time"],"monotonic",side_effect=[0,81]), self.assertRaisesRegex(RuntimeError,"not accepted"):
            wait()

    def test_network_delivered_keys_cannot_replace_local_pins(self):
        pins,bundle=self.bundle()
        _,other=self.bundle()
        with self.assertRaises(ValueError):
            self.verify(pins,other)
        with self.assertRaises(ValueError):
            self.verify({},bundle)

    def test_expiry_and_tampering_fail(self):
        pins,bundle=self.bundle()
        with self.assertRaises(ValueError):
            self.verify(pins,bundle,1100)
        bundle["grant"]["qualification"]="0"*128
        with self.assertRaises(Exception):
            self.verify(pins,bundle)

    def test_verified_package_is_exclusive_and_does_not_replace(self):
        pins,bundle=self.bundle()
        self.verify(pins,bundle)
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            dest=d["stage_verified_package"](base,d["canonical"](bundle))
            self.assertEqual(json.loads(dest.read_bytes()),bundle)
            self.assertEqual(dest.stat().st_mode & 0o777,0o600)
            old=dest.read_bytes()
            with self.assertRaises(RuntimeError):
                d["stage_verified_package"](base,d["canonical"](bundle))
            self.assertEqual(dest.read_bytes(),old)

    def test_fetch_state_busy_is_pre_stage_retry(self):
        @contextmanager
        def busy():
            raise BlockingIOError(errno.EAGAIN,"private state detail")
            yield
        with self.assertRaisesRegex(d["FetchRetry"],"^STATE_BUSY$"):
            d["fetch"]({},SimpleNamespace(locked=busy))

    def test_transport_retry_and_tls_hold_are_distinct(self):
        f=d["fetch"]
        for exc,kind,marker in ((TimeoutError("private"),d["FetchRetry"],"TRANSPORT_NOT_READY"),
                                (ssl.SSLCertVerificationError("private"),d["FetchHeld"],"TLS_HELD")):
            with patch.dict(f.__globals__,{"_fetch":lambda *_:(_ for _ in ()).throw(exc)}):
                with self.assertRaisesRegex(kind,"^"+marker+"$"):
                    f({},None)

    def test_fetch_only_exact_authenticated_fixed_route(self):
        pins,bundle=self.bundle()
        key=Ed25519PrivateKey.generate()
        worker=hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:32]
        state=SimpleNamespace(locked=lambda:nullcontext(),session=lambda:{"worker_id":worker,"credential":"z"*43},key=lambda:key)
        tls=ssl.create_default_context()
        api={"ORIGIN":"67.227.96.2","HTTPS":lambda:SimpleNamespace(origin="67.227.96.2",port=443,ssl=tls)}
        calls=[]
        class Conn:
            def __init__(self,*args,**kw):
                calls.append(("connect",args,kw))
            def request(self,method,path,body,headers):
                calls.append(("request",method,path,body,headers))
            def getresponse(self):
                return SimpleNamespace(status=200,getheader=lambda *_:"application/json",read=lambda n:d["canonical"]({"podman_grant_delivery":bundle}))
            def close(self):
                calls.append(("closed",))
        f=d["fetch"]
        with patch.dict(f.__globals__,{"WORKER":worker}):
            self.assertEqual(d["canonical"](bundle),f(api,state,Conn))
        method,path,body,headers=calls[1][1:]
        self.assertEqual((method,path,body),("POST","/worker/v1/hostable/status",b"{}"))
        self.assertEqual(headers["X-MicroRunner-Grant-Delivery"],"1")
        self.assertEqual(headers["Authorization"],"Bearer "+"z"*43)
        self.assertEqual(calls[-1],("closed",))
        with self.assertRaises(ValueError):
            f(api,state,Conn)

if __name__=="__main__":
    unittest.main()
