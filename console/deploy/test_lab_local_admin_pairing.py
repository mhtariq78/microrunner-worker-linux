import json,ssl,tempfile,threading,time,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,HTTPServer
from datetime import datetime,timezone,timedelta
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
from ipaddress import ip_address
import lab_local_admin_pairing as p

def cert(ca_key, ca, key, label, *, client=False,server=False):
    now=datetime.now(timezone.utc)
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,label)])
    b=(x509.CertificateBuilder().subject_name(name).issuer_name(ca.subject if ca else name)
       .public_key(key.public_key()).serial_number(x509.random_serial_number())
       .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1))
       .add_extension(x509.BasicConstraints(ca=not(client or server),path_length=0 if not(client or server) else None),critical=True)
       .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,data_encipherment=False,
           key_agreement=False,key_cert_sign=not(client or server),crl_sign=not(client or server),encipher_only=False,decipher_only=False),critical=True))
    b=b.add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False).add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),critical=False)
    if server:b=b.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]),critical=False).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
    if client:b=b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]),critical=False)
    return b.sign(ca_key,hashes.SHA256())

class QR(unittest.TestCase):
    def setUp(self):
        self.now=int(time.time());self.ca_key=ec.generate_private_key(ec.SECP256R1())
        self.ca=cert(self.ca_key,None,self.ca_key,"Temporary test server CA")
        self.operator_key=ec.generate_private_key(ec.SECP256R1());self.operator=cert(self.operator_key,None,self.operator_key,"Temporary operator CA")
        self.allowed=True;self.issued=0;self.worker="1"*32
        def sign(der,now):
            self.issued+=1; req=x509.load_der_x509_csr(der)
            # Sign only the verified CSR's public key, no requested extensions.
            class Public:
                def public_key(self):return req.public_key()
            return cert(self.operator_key,self.operator,Public(),"Temporary client",client=True)
        self.signer=sign
        self.authorize=lambda worker,now:self.allowed and worker==self.worker
        self.session=self.make(18800)
    def make(self,port):
        return p.PairingSession(self.worker,"127.0.0.1",port,
            self.ca.public_bytes(serialization.Encoding.DER),self.authorize,self.signer,lambda:self.now)
    def test_disposable_qr_roundtrip_and_terminal_matrix(self):
        inv=p.Invitation.parse(self.session.invitation.payload(),self.now)
        self.assertEqual(inv.worker,self.worker);self.assertEqual(inv.ca_der,self.session.invitation.ca_der)
        self.assertNotIn(inv.token,repr(inv))
        import qrcode
        rendered=p.terminal_qr(inv);self.assertGreater(len(rendered.splitlines()),15)
        self.assertNotIn(inv.token,rendered)
        self.assertRaises(ValueError,p.Invitation.parse,inv.payload().replace("127.0.0.1","8.8.8.8"),self.now)
    def test_single_issue_same_csr_retry_and_key_swap_rejected(self):
        key,req=p.make_client_request(self.session.invitation)
        a=self.session.redeem(req);self.assertEqual(a,self.session.redeem(req));self.assertEqual(self.issued,1)
        other,req2=p.make_client_request(self.session.invitation)
        with self.assertRaises(PermissionError):self.session.redeem(req2)
        self.assertEqual(self.issued,1)
    def test_wrong_worker_expiry_rate_limit_and_revoked_local_session(self):
        _,req=p.make_client_request(self.session.invitation)
        for _ in range(5):
            with self.assertRaises(PermissionError):self.session.redeem({**req,"worker":"2"*32})
        with self.assertRaises(PermissionError):self.session.redeem(req)
        s=self.make(18801);_,r=p.make_client_request(s.invitation);self.allowed=False
        with self.assertRaises(PermissionError):s.redeem(r)
        self.allowed=True;s=self.make(18802);_,r=p.make_client_request(s.invitation);self.now+=300
        with self.assertRaises(PermissionError):s.redeem(r)
        self.assertEqual(self.issued,0)
    def test_https_bootstrap_checks_hostname_and_ca_before_token_and_issues_real_client_cert(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); key=ec.generate_private_key(ec.SECP256R1())
            leaf=cert(self.ca_key,self.ca,key,"127.0.0.1",server=True)
            (root/"key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            (root/"leaf.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
            requests=[]; owner=self
            class Handler(BaseHTTPRequestHandler):
                def log_message(self,*args): pass
                def do_POST(self):
                    if self.path!="/pair/v1/enroll":self.send_error(404);return
                    n=int(self.headers["Content-Length"])
                    if n>p.MAX_BODY: self.send_error(413);return
                    requests.append(True)
                    try:body=json.dumps(owner.session.redeem(json.loads(self.rfile.read(n)))).encode()
                    except PermissionError:self.send_error(403);return
                    self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            srv=HTTPServer(("127.0.0.1",0),Handler)
            self.session=self.make(srv.server_port)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(root/"leaf.pem",root/"key.pem")
            srv.socket=ctx.wrap_socket(srv.socket,server_side=True); t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            try:
                from dataclasses import replace
                inv=self.session.invitation
                key,req=p.make_client_request(inv)
                bad=replace(inv,ca_der=self.operator.public_bytes(serialization.Encoding.DER))
                with self.assertRaises(ssl.SSLError): p.verified_https_request(bad,req,self.now)
                self.assertEqual(requests,[])
                result=p.verified_https_request(inv,req,self.now)
                self.assertEqual(self.issued,1);self.assertEqual(len(requests),1)
                self.assertEqual(result,p.verified_https_request(inv,req,self.now))
                self.assertEqual(self.issued,1)
            finally:srv.shutdown();srv.server_close();t.join(5)
    @unittest.skipUnless(__import__("os").environ.get("MR_HTTPS_EXECUTABLE") and __import__("os").environ.get("MR_SHARED_DIST"),"needs reviewed gateway build")
    def test_qr_client_certificate_opens_real_worker_gateway_and_unpaired_key_is_denied(self):
        import os,subprocess,http.client
        from contextlib import contextmanager
        inv=self.session.invitation; key,req=p.make_client_request(inv)
        result=self.session.redeem(req)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); server_key=ec.generate_private_key(ec.SECP256R1())
            server=cert(self.ca_key,self.ca,server_key,"127.0.0.1",server=True)
            def private(path,key):
                fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,"wb") as f:f.write(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            def pub(path,c):path.write_bytes(c.public_bytes(serialization.Encoding.PEM))
            private(root/"server.key",server_key);pub(root/"server.pem",server);pub(root/"ca.pem",self.ca)
            pub(root/"operator.pem",self.operator)
            private(root/"paired.key",key);(root/"paired.pem").write_text(result["certificate_pem"],encoding="ascii")
            wrong=ec.generate_private_key(ec.SECP256R1());wrong_cert=cert(self.operator_key,self.operator,wrong,"Unpaired",client=True)
            private(root/"wrong.key",wrong);pub(root/"wrong.pem",wrong_cert)
            (root/"pins").write_text(result["fingerprint"]+"\n",encoding="ascii")
            @contextmanager
            def gateway():
                proc=subprocess.Popen([os.environ["MR_HTTPS_EXECUTABLE"],"serve-https","127.0.0.1","127.0.0.1",os.environ["MR_SHARED_DIST"],
                    str(root/"server.pem"),str(root/"server.key"),str(root/"operator.pem"),str(root/"pins")],stderr=subprocess.PIPE,text=True)
                try:
                    self.assertIn("https://127.0.0.1:18799/",proc.stderr.readline())
                    yield
                finally:
                    proc.terminate();proc.wait(timeout=5);proc.stderr.close()
            def fetch(who):
                ctx=ssl.create_default_context(cafile=str(root/"ca.pem"))
                ctx.load_cert_chain(root/(who+".pem"),root/(who+".key"))
                conn=http.client.HTTPSConnection("127.0.0.1",18799,context=ctx,timeout=3)
                try:
                    conn.request("GET","/api/v1/status")
                    resp=conn.getresponse()
                    return resp.status,json.loads(resp.read())
                finally:conn.close()
            with gateway():
                status,data=fetch("paired")
                self.assertEqual(status,200)
                self.assertIn("host_telemetry",data)
                with self.assertRaises((OSError,http.client.RemoteDisconnected)):fetch("wrong")
            # For the current snapshot-credential unit, a viewer-only restart
            # applies a changed allowlist. This simulates revocation without
            # disturbing the independent enrolled Worker/control/job services.
            (root/"pins").write_text(wrong_cert.fingerprint(hashes.SHA256()).hex()+"\n",encoding="ascii")
            with gateway():
                with self.assertRaises((OSError,http.client.RemoteDisconnected)):fetch("paired")
                self.assertEqual(fetch("wrong")[0],200)

if __name__=="__main__":unittest.main()
