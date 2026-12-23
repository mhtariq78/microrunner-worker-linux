#!/usr/bin/env python3
import importlib.util
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import socket
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("kamaji_enroll",Path(__file__).with_name("kamaji-ui-enroll.py"))
sut=importlib.util.module_from_spec(spec)
spec.loader.exec_module(sut)

class Key:
    def public_key(self): return self
    def public_bytes_raw(self): return b"k"*32

ID=hashlib.sha256(b"k"*32).hexdigest()[:32]
OLD={"worker_id":ID,"credential":"e"*43}
NEW={"worker_id":ID,"credential":"n"*43}
CODE="A"*26
class Dir:
    def __init__(self, old=None):
        self.old=old
        self.data={"canary-ed25519.key": b"raw"} if old else {}
    @contextmanager
    def locked(self): yield
    def session(self): return self.old or {}
    def read(self,n): return self.data.get(n)
    def save(self,n,data,replace=False): self.data[n]=data
    def key(self,create=False):
        if create: self.data["canary-ed25519.key"]=b"raw"
        return Key()
    def set_session(self,data): self.old=data

class Test(unittest.TestCase):
    def test_agreement_capability_is_reviewed_and_current(self):
        catalog=[{"id":s,"label":s,"reason":"Not qualified"} for s in ("image-reducer","synthetic-render","text-chat","word-to-pdf")]
        def lane(s,eligible,agreed):return {"service":s,"runtime":"linux-podman","selectable":eligible,"opted_in":agreed,"reason":"Fixture"}
        data={"revision":4,"services":catalog,"podman_agreements":[lane("image-reducer",True,False),lane("synthetic-render",False,True),lane("text-chat",True,False)]}
        rows={r["id"]:r for r in sut.parse_agreements(data)["rows"]}
        self.assertTrue(rows["image-reducer"]["can_change"]);self.assertTrue(rows["synthetic-render"]["can_change"])
        self.assertFalse(rows["text-chat"]["can_change"]);self.assertFalse(rows["word-to-pdf"]["can_change"])
        with self.assertRaises(sut.Refused):sut.validate({"action":"agreement-save-set","worker":ID,"enable":["text-chat"],"disable":[],"revision":4})
    def test_remote_cannot_claim_a_new_identity(self):
        d=Dir()
        self.assertEqual(sut.claim_pending({},d,lambda:1000,existing_only=True)["state"],"not_linked")
        self.assertEqual(d.data,{})
    def setUp(self):
        self.sent=[]
        self.phase="pending_approval"
        self.active=False
        self.net={
            "is_match":lambda p,v: p.fullmatch(v), "EMAIL":re.compile(r"[^@]+@test\.local"),
            "request":lambda k,e,t,n:self.sent.append(e),
            "verify":lambda k,c,n:{"worker_id":ID,"pending":"p"*43},
            "approval":lambda s,n:(self.phase,NEW if self.phase=="checking" else None),
            "heartbeat":self.heartbeat, "HTTPS":object,
        }
        self.clock=1000
        self.d=Dir(OLD.copy())
    def heartbeat(self,s,n):
        if s==NEW or self.active: return "checking"
        raise ValueError("Kamaji rejected the request (HTTP 403)")
    def do(self,action,**kw):
        result=sut.process(self.net,self.d,{"action":action,**kw},lambda:self.clock)
        self.assertNotIn("credential",result)
        self.assertNotIn("pending",result)
        return result["state"]
    def start(self):
        self.assertEqual("code_sent",self.do("request",email="user@test.local"))
    def test_agreements_status_only_and_no_secret_projection(self):
        fixture = {"revision": 4, "services": [
            {"id":"image-reducer", "label":"Image Reducer", "reason":"", "enabled":True, "selectable":True},
            {"id":"legacy-only", "label":"Legacy only", "reason":"", "enabled":True, "selectable":True}],
            "podman_agreements":[{"service":"image-reducer","runtime":"linux-podman",
                                  "opted_in":True,"selectable":False,"reason":"Needs qualification"}],
            "credential":"must not escape"}
        with patch.object(sut, "fixed_post", return_value=fixture) as http:
            reply=sut.process(self.net,self.d,{"action":"agreements"},lambda:self.clock)
            self.assertEqual(http.call_args.args[1:],("/worker/v1/hostable/status",{},200,OLD["credential"]))
            self.assertEqual(reply["state"],"agreements_view")
            self.assertEqual(reply["agreements"]["revision"],4)
            self.assertTrue(reply["agreements"]["rows"][0]["agreed"])
            self.assertFalse(reply["agreements"]["rows"][0]["eligible"])
            self.assertFalse(reply["agreements"]["rows"][1]["agreed"])
            self.assertNotIn("credential", json.dumps(reply))
            self.assertEqual(self.d.session(),OLD)
            before=http.call_count
            with self.assertRaises(sut.Refused): self.do("agreements", enabled=["image-reducer"])
            self.assertEqual(http.call_count,before)
        fixture["podman_agreements"] *= 2
        with patch.object(sut,"fixed_post",return_value=fixture), self.assertRaises(sut.Refused):
            sut.agreement_snapshot(self.net,OLD)

    def test_agreements_uses_exact_read_only_wire(self):
        from types import SimpleNamespace
        net=SimpleNamespace(origin="example.test",port=443,ssl=object())
        with patch.object(sut.http.client,"HTTPSConnection") as factory:
            conn=factory.return_value
            response=conn.getresponse.return_value
            response.status=200
            response.getheader.return_value="application/json"
            response.read.return_value=b'{"revision":1,"services":[]}'
            self.assertEqual(sut.fixed_post(net,"/worker/v1/hostable/status",{},200,OLD["credential"])["revision"],1)
            self.assertEqual(conn.request.call_args.args,("POST","/worker/v1/hostable/status"))
            self.assertEqual(conn.request.call_args.kwargs["headers"]["X-MicroRunner-Agreement"],"4")
            self.assertEqual(conn.request.call_args.kwargs["headers"]["Authorization"],"Bearer "+OLD["credential"])
            self.assertEqual(conn.request.call_args.kwargs["body"],b"{}")
            with self.assertRaises(sut.Refused):
                sut.fixed_post(net,"/worker/v1/hostable/save",{},200,OLD["credential"])
            self.assertEqual(factory.call_count,1)

    def test_native_png_save_wire_requires_exact_revision_selection_and_auth(self):
        from types import SimpleNamespace
        net=SimpleNamespace(origin="example.test",port=443,ssl=object())
        payload={"revision":4,"enabled":[],"podman_enabled":["image-reducer"]}
        with patch.object(sut.http.client,"HTTPSConnection") as factory:
            conn=factory.return_value
            response=conn.getresponse.return_value
            response.status=200
            response.getheader.return_value="application/json"
            response.read.return_value=b'{"revision":5,"services":[]}'
            sut.fixed_post(net,"/worker/v1/hostable/save",payload,200,OLD["credential"])
            self.assertEqual(conn.request.call_args.kwargs["headers"]["X-MicroRunner-Agreement"],"4")
            self.assertEqual(conn.request.call_args.kwargs["headers"]["Authorization"],"Bearer "+OLD["credential"])
            self.assertEqual(json.loads(conn.request.call_args.kwargs["body"]),payload)
            with self.assertRaises(sut.Refused):sut.fixed_post(net,"/worker/v1/hostable/save",{**payload,"enabled":["image-reducer"]},200,OLD["credential"])
            with self.assertRaises(sut.Refused):sut.fixed_post(net,"/worker/v1/hostable/save",payload,200,"bad")
            response.status=409
            with self.assertRaises(sut.Refused) as error:sut.fixed_post(net,"/worker/v1/hostable/save",payload,200,OLD["credential"])
            self.assertEqual(error.exception.state,"agreement_conflict")

    def test_batch_agreement_set_is_atomic_and_preserves_unrelated_selection(self):
        def catalog(revision, selected, eligible):
            ids=("image-reducer","word-to-pdf","synthetic-render","data-to-excel")
            return {"revision":revision,"services":[{"id":v,"label":v,"reason":""} for v in ids],
                "podman_agreements":[{"service":v,"runtime":"linux-podman","opted_in":v in selected,
                                     "selectable":v in eligible,"reason":""} for v in ids]}
        req={"action":"agreement-save-set","worker":ID,"enable":["image-reducer","word-to-pdf"],"disable":[],"revision":4}
        with patch.object(sut,"fixed_post",side_effect=[catalog(4,{"synthetic-render"},{"image-reducer","word-to-pdf"}),
                catalog(5,{"image-reducer","word-to-pdf","synthetic-render"},{"image-reducer","word-to-pdf"})]) as http:
            result=sut.process(self.net,self.d,req,lambda:self.clock)
            self.assertEqual(result["worker_id"],ID)
            self.assertEqual(result["agreements"]["revision"],5)
            self.assertEqual(http.call_args.args[1:],("/worker/v1/hostable/save",{"revision":4,"enabled":[],"podman_enabled":["image-reducer","synthetic-render","word-to-pdf"]},200,OLD["credential"]))
            self.assertNotIn("credential",json.dumps(result))
        with patch.object(sut,"fixed_post",return_value=catalog(4,set(),{"image-reducer"})) as http:
            with self.assertRaises(sut.Refused):sut.process(self.net,self.d,req,lambda:self.clock)
            self.assertEqual(http.call_count,1)
        with patch.object(sut,"fixed_post") as http:
            with self.assertRaises(sut.Refused):sut.process(self.net,self.d,req|{"worker":"0"*32},lambda:self.clock)
            http.assert_not_called()
        for bad in (req|{"enable":["data-to-excel"]},req|{"disable":["image-reducer"]},req|{"revision":True}):
            with self.assertRaises(sut.Refused):sut.process(self.net,self.d,bad,lambda:self.clock)

    @patch.object(sut,"PNG_PILOT_WORKER",ID)
    def test_explicit_png_opt_in_preserves_other_service_and_revision(self):
        def catalog(revision, png, eligible):
            return {"revision":revision,"services":[
                {"id":"image-reducer","label":"Image Reducer","reason":""},
                {"id":"word-to-pdf","label":"Word to PDF","reason":""}],
                "podman_agreements":[{"service":"image-reducer","runtime":"linux-podman","opted_in":png,"selectable":eligible,"reason":""},
                    {"service":"word-to-pdf","runtime":"linux-podman","opted_in":True,"selectable":False,"reason":"held"}]}
        request={"action":"agreement-save","service":"image-reducer","opt_in":True,"revision":4}
        with patch.object(sut,"fixed_post",side_effect=[catalog(4,False,True),catalog(5,True,True)]) as http:
            reply=sut.process(self.net,self.d,request,lambda:self.clock)
            self.assertEqual(reply["agreements"]["revision"],5)
            self.assertEqual(http.call_args.args[1:],("/worker/v1/hostable/save",{"revision":4,"enabled":[],"podman_enabled":["image-reducer","word-to-pdf"]},200,OLD["credential"]))
            self.assertNotIn("credential",json.dumps(reply))
            self.assertEqual(self.d.session(),OLD)
        with patch.object(sut,"fixed_post",return_value=catalog(4,False,False)) as http:
            with self.assertRaises(sut.Refused):sut.process(self.net,self.d,request,lambda:self.clock)
            self.assertEqual(http.call_count,1)
        with patch.object(sut,"fixed_post",return_value=catalog(5,True,True)) as http:
            with self.assertRaises(sut.Refused):sut.process(self.net,self.d,request,lambda:self.clock)
            self.assertEqual(http.call_count,1)
        with patch.object(sut,"fixed_post",side_effect=[catalog(5,True,False),catalog(6,False,False)]) as http:
            result=sut.process(self.net,self.d,{**request,"revision":5,"opt_in":False},lambda:self.clock)
            self.assertEqual(result["agreements"]["revision"],6)
            self.assertEqual(http.call_args.args[2]["podman_enabled"],["word-to-pdf"])
        with patch.object(sut,"fixed_post") as http:
            for bad in ({**request,"service":"word-to-pdf"},{**request,"opt_in":1},{**request,"revision":True},{**request,"extra":True}):
                with self.assertRaises(sut.Refused):sut.process(self.net,self.d,bad,lambda:self.clock)
            http.assert_not_called()

    def test_same_key_relinked_after_approval_only(self):
        self.start()
        self.start()
        self.assertEqual(self.sent,["user@test.local"])
        self.assertEqual("pending_approval",self.do("verify",code=CODE))
        self.assertEqual("pending_approval",self.do("approval"))
        self.assertEqual(self.d.session(),OLD)
        self.phase="checking"
        self.assertEqual("checking",self.do("approval"))
        self.assertEqual(self.d.session(),NEW)
        self.assertEqual(self.d.read("canary-ed25519.key"),b"raw")
    def test_claim_persists_before_heartbeat_and_recovers_after_drop(self):
        self.start()
        self.do("verify",code=CODE)
        self.phase="checking"
        def dropped(s,n):
            self.assertEqual(self.d.session(),NEW)
            raise OSError("network lost")
        self.net["heartbeat"]=dropped
        self.assertEqual("registered",self.do("approval"))
        self.assertEqual(self.d.session(),NEW)
        self.assertEqual(self.d.read(sut.PENDING),b"{}")
        self.assertEqual("registered",self.do("status"))

    def test_claim_compare_and_swap_refuses_stale_completion(self):
        self.start()
        self.do("verify",code=CODE)
        newer={"worker_id":ID,"credential":"z"*43}
        def raced(s,n):
            self.d.set_session(newer)
            return "checking",NEW
        self.net["approval"]=raced
        self.assertEqual("busy",self.do("approval"))
        self.assertEqual(self.d.session(),newer)
        self.assertEqual("pending_approval",self.do("status"))

    def test_claim_network_runs_outside_state_lock(self):
        self.start()
        self.do("verify",code=CODE)
        self.phase="checking"
        held=False
        @contextmanager
        def locked():
            nonlocal held
            self.assertFalse(held);held=True
            try: yield
            finally: held=False
        self.d.locked=locked
        def approval(*args):
            self.assertFalse(held)
            return "checking",NEW
        def heartbeat(*args):
            self.assertFalse(held)
            self.assertEqual(self.d.session(),NEW)
            return "checking"
        self.net.update(approval=approval,heartbeat=heartbeat)
        self.assertEqual("checking",self.do("approval"))
        self.assertFalse(held)

    def test_transport_renewal_is_signed_and_never_changes_enrollment(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from hashlib import sha256
        real=Ed25519PrivateKey.generate()
        ident=sha256(real.public_key().public_bytes_raw()).hexdigest()[:32]
        self.d.old={"worker_id":ident,"credential":"t"*43}
        self.d.key=lambda:real
        current=dict(worker_id=ident,credential_until=1000+60,authorization_until=1000+86400*7,
                     transport_generation=5,transport_mode="rotating",server_time=1000)
        calls=[]
        def fixed(net,path,body,wanted,token,proof):
            self.assertEqual(path,"/worker/v1/enrollment-lease")
            self.assertEqual(token,"t"*43)
            stamp,sig=proof.split(".")
            import base64
            scope=body["action"] if body["action"]=="transport_status" else "renew_transport:5"
            real.public_key().verify(base64.urlsafe_b64decode(sig+"=="),
              f"microrunner-enrollment-lease-v1\\0{token}\\0{stamp}\\0{scope}".encode("ascii"))
            calls.append(body)
            return current if len(calls)==1 else {**current,"credential_until":1000+86400}
        before=dict(self.d.old)
        with patch.object(sut,"fixed_post",side_effect=fixed):
            self.assertEqual(sut.maintain_transport(self.net,self.d,lambda:1000),"renewed")
        self.assertEqual(calls,[{"action":"transport_status"},{"action":"renew_transport","expected_generation":5}])
        self.assertEqual(self.d.old,before)

    def test_same_device_request_uses_private_commitment_path_no_code(self):
        sent=[]
        def relink(key,email,now,pending,net):
            self.assertEqual(email,"user@test.local")
            self.assertEqual(self.d.session(),OLD)
            staged=json.loads(self.d.read(sut.PENDING))
            self.assertEqual(staged["pending"],pending)
            self.assertEqual(staged["state"],"relink_requesting")
            sent.append(pending)
            return "pending_approval"
        self.net["request_relink"]=relink
        self.assertEqual("pending_approval",self.do("request",email="user@test.local"))
        self.assertEqual(self.sent,[])
        self.assertEqual(len(sent),1)
        self.phase="checking"
        self.assertEqual("checking",self.do("approval"))
        self.assertEqual(self.d.session(),NEW)

    def test_lost_relink_response_retries_same_private_token(self):
        sent=[]
        def relink(key,email,now,pending,net):
            sent.append(pending)
            if len(sent)==1:raise OSError("lost response")
            return "pending_approval"
        self.net["request_relink"]=relink
        with self.assertRaises(OSError):self.do("request",email="user@test.local")
        self.assertEqual("relink_requesting",self.do("status"))
        self.assertEqual("pending_approval",self.do("approval"))
        self.assertEqual(sent[0],sent[1]);self.assertEqual(self.sent,[])
        self.assertEqual(self.d.session(),OLD)

    def test_email_reverification_is_explicit_and_never_silent_resend(self):
        def refused(*_):raise ValueError("Kamaji rejected the request (HTTP 403)")
        self.net["request_relink"]=refused
        self.assertEqual("email_reverification_required",self.do("request",email="user@test.local"))
        self.assertEqual(self.sent,[])
        self.assertEqual(self.d.session(),OLD)
        self.assertEqual("code_sent",self.do("request",email="user@test.local",force_email=True))
        self.assertEqual(self.sent,["user@test.local"])

    def test_first_connect_can_create_key_but_not_session(self):
        self.d=Dir()
        self.assertEqual("not_linked",self.do("status"))
        self.start()
        self.assertEqual(self.d.session(),{})
        self.assertEqual("pending_approval",self.do("verify",code=CODE))
        self.phase="checking"
        self.assertEqual("checking",self.do("approval"))
        self.assertEqual(self.d.session(),NEW)
    def test_current_worker_does_not_get_another_code(self):
        self.active=True
        self.assertEqual("checking",self.do("request",email="user@test.local"))
        self.assertEqual(self.sent,[])
    def test_expired_code_and_admin_rejection_leave_old_state(self):
        self.start()
        self.clock+=600
        self.assertEqual("expired",self.do("verify",code=CODE))
        self.start()
        self.assertEqual("pending_approval",self.do("verify",code=CODE))
        self.phase="rejected"
        self.assertEqual("rejected",self.do("approval"))
        self.assertEqual(self.d.session(),OLD)
    def test_different_identity_or_malformed_command_never_sends(self):
        self.d.old={"worker_id":"f"*32, "credential":"e"*43}
        with self.assertRaises(sut.Refused):
            self.do("request",email="user@test.local")
        with self.assertRaises(sut.Refused):
            self.do("verify",code="?",credential="x")
        self.assertEqual(self.sent,[])
    def test_initial_profile_optional_lease_matches_windows_signature_fields(self):
        key=Key()
        profile={"worker_name":"Fixture","operator_name":"Operator","email":"user@test.local",
                 "phone":"","city":"","country":"","site":"","address":""}
        terms={"unit":"years","amount":2,"on_expiry":"notify_and_relink"}
        def signed(b):
            self.assertIn(b"\0years:2:notify_and_relink",b)
            self.assertTrue(b.startswith(b"microrunner-worker-operator-request-profile-lease-v1\0"))
            return b"s"*64
        key.sign=signed
        def wire(net, route, payload, wanted):
            self.assertEqual(route,"/worker/v1/operator-enrollment/request-profile-lease")
            self.assertEqual(wanted,202)
            self.assertEqual(payload["requested_lease"],terms)
            self.assertEqual(json.loads(payload["profile_json"]),profile)
            self.assertIn("signature",payload)
            return {"worker_id":ID,"state":"awaiting_code"}
        with patch.object(sut,"fixed_post",side_effect=wire):
            sut.profile_request(key,"user@test.local",1000,object(),profile,terms)

    def test_lease_proof_includes_exact_current_revision_and_returns_only_public_fields(self):
        key=Key()
        cmd={"action":"request","unit":"years","amount":2,"on_expiry":"relink","expected_revision":7}
        def signed(b):
            self.assertEqual(b,("microrunner-enrollment-lease-v1\0"+OLD["credential"]+"\0"+"1000"+"\0request:years:2:relink:7").encode())
            return b"s"*64
        key.sign=signed
        pending={"request_id":"a"*32,"unit":"years","amount":2,"on_expiry":"relink","expected_revision":7,"requested_at":1000}
        def wire(net, route, payload, wanted, token, proof):
            self.assertEqual((route,payload,wanted,token),("/worker/v1/enrollment-lease",cmd,200,OLD["credential"]))
            self.assertRegex(proof,r"^1000\.[A-Za-z0-9_-]{86}$")
            return {"active":True,"expires_at":5000,"server_time":1000,"revision":7,"max_months":36,
                    "unit":"months","amount":1,"on_expiry":"notify_and_relink",
                    "pending_request":pending,"credential":"must never leave broker"}
        with patch.object(sut,"fixed_post",side_effect=wire):
            view=sut.lease_request(self.net,OLD,key,cmd,1000)
        self.assertEqual(view["revision"],7)
        self.assertEqual(view["expires_at"],5000)
        self.assertEqual(view["pending_request"],pending)
        self.assertNotIn("credential",view)
        with self.assertRaises(sut.Refused):
            sut.lease_terms({**cmd,"amount":4},managed=True)

    def test_untrusted_local_peer_refused_before_reading_request(self):
        from types import SimpleNamespace
        a,b=socket.socketpair()
        with a,b,patch.object(sut.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=999_999)):
            b.sendall(b'{"action":"status"}\n')
            with self.assertRaisesRegex(sut.Refused,"local_admin_required"):
                sut.receive(a)

if __name__=="__main__": unittest.main()
