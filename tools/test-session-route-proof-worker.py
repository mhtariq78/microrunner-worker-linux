import hashlib,json,runpy,unittest
from pathlib import Path
from dataclasses import replace
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
api=runpy.run_path(str(Path(__file__).with_name("session-route-proof-worker.py")))

class WorkerProof(unittest.TestCase):
    def setUp(self):
        self.key=Ed25519PrivateKey.generate();self.now=1000
        worker=hashlib.sha256(self.key.public_key().public_bytes_raw()).hexdigest()[:32]
        self.pin=api["LocalPin"](worker,"a"*64,"b"*64,"c"*32,"voice-call","debian-voice:/voice","D"*64,2000,4)
        self.health=api["LocalHealth"](1000,2,2,20,512,True,True,True)
    def proof(self,p=None,a=None,n=None,h=None):
        return api["sign_probe"](p or self.pin,a or self.pin.admission,n or "e"*32,h or self.health,self.key,self.now)
    def test_signs_exact_route_without_private_admission(self):
        blob=self.proof()
        self.assertNotIn(self.pin.admission.encode(),blob)
        d=json.loads(blob)
        self.key.public_key().verify(bytes.fromhex(d["signature"]),api["DOMAIN"]+api["canonical"](d["facts"]))
        self.assertEqual(d["facts"]["nonce"],"e"*32)
    def test_wrong_admission_wrong_worker_and_nonce(self):
        for kw in (dict(a="F"*64),dict(n="invalid"),dict(p=replace(self.pin,worker="1"*32))):
            with self.assertRaises(ValueError):self.proof(**kw)
    def test_bad_or_old_local_health(self):
        for kw in (dict(rootless=False),dict(route_ok=False),dict(relay_ok=False),dict(observed=980),dict(free_slots=4)):
            with self.assertRaises(ValueError):self.proof(h=replace(self.health,**kw))

    def test_bound_loopback_http_challenge(self):
        from http.server import ThreadingHTTPServer
        from http.client import HTTPConnection
        from threading import Thread
        h=api["make_probe_handler"](lambda route,service:self.pin if (route,service)==(self.pin.route_id,self.pin.service) else None,
                                    lambda p:"proof.microrunner.top",lambda p:self.health,self.key,lambda:self.now)
        with ThreadingHTTPServer(("127.0.0.1",0),h) as server:
            t=Thread(target=server.serve_forever,daemon=True);t.start()
            def call(auth,host="proof.microrunner.top",path="/internal/v2/session-route-proof"):
                with __import__("contextlib").closing(HTTPConnection("127.0.0.1",server.server_port,timeout=3)) as c:
                    c.request("POST",path,body=api["canonical"]({"nonce":"e"*32,"route_id":self.pin.route_id,"service":self.pin.service}),
                              headers={"Host":host,"Content-Type":"application/json","X-MicroRunner-Admission":auth})
                    r=c.getresponse();return r.status,r.read()
            try:
                status,wire=call(self.pin.admission)
                self.assertEqual(status,200)
                self.assertNotIn(self.pin.admission.encode(),wire)
                self.assertEqual(call("F"*64)[0],403)
                self.assertEqual(call(self.pin.admission,"wrong.microrunner.top")[0],403)
                self.assertEqual(call(self.pin.admission,path="/unapproved")[0],404)
            finally:server.shutdown();t.join(2)

if __name__=="__main__":unittest.main()
