"""Loopback TLS integration for Debian's bounded canary and Kamaji's real job handler."""
import argparse
from contextlib import closing,nullcontext
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sqlite3
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

spec=importlib.util.spec_from_file_location("mr_debian_https",
    Path(__file__).with_name("debian-canary-job-transport.py"))
worker=importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
w=worker.wire
NOW=1700000000
TOKEN="x"*43
BUILD="a"*64
RELEASE="c"*64
OWNER="d"*64


def exercise(root,fixture,*,worker_phase=None):
    from native_customer_dispatch import Result,Scope
    from native_customer_podman_release import Authority,Qualification
    from native_customer_podman_signing import Signing
    from native_customer_portal import Request
    from native_customer_runtime import Adapter,Authorized,Runtime
    from native_customer_worker import serve
    import os
    state_spec=importlib.util.spec_from_file_location("mr_debian_state",
        Path(__file__).with_name("debian-kamaji-link-canary.py"))
    state_mod=importlib.util.module_from_spec(state_spec)
    state_spec.loader.exec_module(state_mod)
    enrolled=Ed25519PrivateKey.generate()
    controller=Ed25519PrivateKey.generate()
    pub=enrolled.public_key().public_bytes_raw()
    identity=w.digest(pub)[:32]
    controller_pub=controller.public_key().public_bytes_raw()
    scope=Scope("data-to-excel","closed-plain-xlsx-v1","b"*64)
    source=(fixture/"portal-xlsx-snapshot-fixture.json").read_bytes()
    artifact=(fixture/"portal-xlsx-render-candidate.xlsx").read_bytes() if worker_phase is None else None
    permit=w.Permit(identity,BUILD,scope.service,scope.variant,scope.manifest,RELEASE,NOW+40)
    with closing(sqlite3.connect(root/"registry.sqlite")) as db:
        db.execute("CREATE TABLE workers (id,state,health,last_seen,credential_until)")
        db.execute("INSERT INTO workers VALUES (?, 'ready','ok',?,?)",(identity,NOW,NOW+90))
        db.commit()
    with closing(sqlite3.connect(root/"agreements.sqlite")) as db:
        db.executescript("CREATE TABLE hosting_revision(worker,revision);"
                         "CREATE TABLE hosting_podman_enabled(worker,service);")
        db.execute("INSERT INTO hosting_revision VALUES (?,1)",(identity,))
        db.execute("INSERT INTO hosting_podman_enabled VALUES (?,?)",(identity,scope.service))
        db.commit()
    def authenticate(db,token):
        if token!=TOKEN:
            raise PermissionError()
        return {"id":identity}
    registry=SimpleNamespace(connect=lambda:closing(sqlite3.connect(root/"registry.sqlite")),
                             authenticate=authenticate)
    signing=Signing(root/"ready.sqlite",lambda:NOW,lambda i,_:pub if i==identity else None,
                    lambda i,b,t:(i,b)==(identity,BUILD),controller)
    qualify=lambda i,s,r,b,t:Qualification("e"*64,1,NOW+90,NOW+32,"f"*64) \
        if (i,s,r,b)==(identity,scope,RELEASE,BUILD) else None
    authority=Authority(registry,{identity:root/"agreements.sqlite"},
        lambda:({identity:[BUILD,"linux"]},{scope.manifest:RELEASE}),qualify,signing)
    def no_fallback():
        raise AssertionError("Unexpected VPS fallback")
    req=Request("POST","/collect/api/test-xlsx",{},source)
    adapter=Adapter(scope,lambda item:item==req,
                    lambda _:Authorized(OWNER,source,lambda *a:a,no_fallback),
                    lambda data:w.digest(data)==w.CLOSED[(scope.service,scope.variant)][2])
    runtime=Runtime(root/"jobs.sqlite",(adapter,),lambda:NOW,lambda _:(),lambda *_:None,
                   lambda *_:None,lambda _:True,podman_authority=authority)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def json(self,code,value):
            raw=json.dumps(value).encode()
            self.send_response(code)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def body(self,keys,maximum,unique):
            n=int(self.headers["Content-Length"])
            if not 1<=n<=maximum:
                raise ValueError("invalid length")
            value=json.loads(self.rfile.read(n),object_pairs_hook=unique)
            if set(value)!=set(keys):
                raise ValueError("invalid shape")
            return value
        def do_POST(self):
            if not serve(self,"POST",worker.unique,PermissionError):
                self.json(404,{"message":"unmounted test path"})
    key,crt=root/"test.key",root/"test.crt"
    subprocess.run(["/usr/bin/openssl","req","-x509","-newkey","rsa:2048","-noenc",
                    "-days","1","-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost",
                    "-keyout",str(key),"-out",str(crt)],check=True,capture_output=True)
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        server.worker_registry=registry
        server.native_customer_runtime=runtime
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt,key)
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        t=Thread(target=server.serve_forever,daemon=True)
        t.start()
        try:
            trust=ssl.create_default_context(cafile=str(crt))
            seen=[]
            def reserve(claim):
                if seen: return False
                seen.append(claim)
                return True
            net=worker.Transport("localhost",server.server_port,trust)
            wrong=worker.Transport("127.0.0.1",server.server_port,trust)
            try:
                wrong.run_once(permit,TOKEN,enrolled,controller_pub,lambda:NOW,reserve,lambda _:artifact)
            except ssl.SSLCertVerificationError:
                pass
            else:
                raise AssertionError("Accepted wrong TLS name")
            args=(permit,TOKEN,enrolled,controller_pub,lambda:NOW,reserve,lambda _:artifact)
            assert net.run_once(*args)=="idle" and not seen
            prepared=runtime.prepare(req)
            decision,assigned=runtime.select_runtime(prepared,NOW)
            assert decision is Result.WORKER and assigned.worker==identity
            if worker_phase is None:
                if os.geteuid()==0:
                    raise AssertionError("Run the worker-side test as a standard user")
                state_path=root/"worker-state"
                state_path.mkdir(mode=0o700)
                state=state_mod.State(state_path)
                with state.locked():
                    state.set_session({"worker_id":identity,"credential":TOKEN})
                    state.save("canary-ed25519.key",enrolled.private_bytes_raw())
                def render(claim):
                    with open(state_path/"job-canary-attempt.json","rb") as f:
                        assert json.load(f)["job"]==claim.wire[2]
                    seen.append(claim)
                    return artifact
                assert worker.run_enrolled_once(net,state,permit,controller_pub,lambda:NOW,render)=="accepted"
                # New Worker State instance models restarting with the same private directory.
                assert worker.run_enrolled_once(net,state_mod.State(state_path),permit,
                                                controller_pub,lambda:NOW,render)=="already-attempted"
                fresh_state=state_mod.State(state_path)
                with fresh_state.locked():
                    receipt=json.loads(fresh_state.read("job-canary-accepted.json"))
                assert receipt=={"schema":1,"status":"accepted","worker":permit.worker,
                                 "job":seen[0].wire[2],"service":permit.service,"variant":permit.variant,
                                 "manifest_sha256":permit.manifest,"release_sha256":permit.release,
                                 "runtime":"linux-podman","output_sha256":seen[0].output_pin,
                                 "observed_at":NOW,"kamaji_target":"local-lab"}
                assert len(seen)==1 and seen[0].payload==source
            else:
                artifact=worker_phase(root,server,crt,permit,enrolled,controller_pub,source)
            returned,receipt=runtime.ledger.take_result(prepared.job,OWNER)
            assert returned==artifact
            record=json.loads(receipt)
            facts=record["record"]
            assert (facts["executor"],facts["runtime"],facts["job"],facts["output_sha256"])==(
                identity,"linux-podman",prepared.job,w.digest(artifact))
            controller.public_key().verify(bytes.fromhex(record["signature"]),w.RECEIPT+w.canon(facts))
            if worker_phase is None:
                duplicate=w.completion(seen[0],enrolled,artifact,NOW)
                try:
                    net._post(worker.COMPLETE,TOKEN,artifact,duplicate)
                except ValueError as exc:
                    assert "409" in str(exc)
                else:
                    raise AssertionError("Duplicate completion accepted")
                assert net.run_once(*args)=="idle" and len(seen)==1
        finally:
            server.shutdown()
            t.join()


if __name__=="__main__":
    try:
        worker.Transport.approved_vps()
    except ValueError:
        pass
    else:
        raise AssertionError("VPS canary enabled by default")
    trusted=worker.Transport.approved_vps(operator_confirmed=True)
    assert trusted.host==worker.APPROVED_KAMAJI and trusted.port==443
    assert trusted.trust.check_hostname and trusted.trust.verify_mode==ssl.CERT_REQUIRED
    try:
        worker.Transport("wrong.example",443,ssl.create_default_context())
    except ValueError:
        pass
    else:
        raise AssertionError("Unexpected Worker destination accepted")
    p=argparse.ArgumentParser()
    p.add_argument("kamaji",type=Path)
    p.add_argument("fixtures",type=Path)
    a=p.parse_args()
    sys.path.insert(0,str(a.kamaji))
    with TemporaryDirectory(prefix="mr-debian-https-") as tmp:
        exercise(Path(tmp),a.fixtures)
    print("DEBIAN_HTTPS_XLSX_CHECK_PASSED; REAL_KAMAJI_JOB_HANDLER; PRECOMPUTED_FIXTURE; NOT_LIVE")
