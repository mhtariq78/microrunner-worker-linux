import importlib.util,json,ssl,tempfile,threading,time,unittest,http.client,os
from pathlib import Path
from ipaddress import IPv4Network
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from test_lab_local_admin_pairing import cert
from lab_local_admin_pairing import PairingSession,make_client_request,verified_https_request
from local_admin_trust import Store

spec=importlib.util.spec_from_file_location("worker_admin_access",Path(__file__).with_name("worker-admin-access.py"))
access=importlib.util.module_from_spec(spec);spec.loader.exec_module(access)

class AccessTest(unittest.TestCase):
    def test_console_and_subnet_boundaries(self):
        self.assertTrue(access.local_console(0,"/dev/tty1","mr-admin"))
        for uid,tty,user in [(0,"/dev/pts/1","mr-admin"),(0,"/dev/tty8","mr-admin"),(1000,"/dev/tty1","mr-admin"),(0,"/dev/tty1","other")]:
            self.assertFalse(access.local_console(uid,tty,user))
        addr=[{"addr_info":[{"family":"inet","local":"192.168.18.16","prefixlen":24}]}]
        self.assertEqual(access.private_subnet("192.168.18.16",addr),IPv4Network("192.168.18.0/24"))
        for bad in ([],addr*2,[{"addr_info":[{"family":"inet","local":"192.168.18.16","prefixlen":0}]}]):
            with self.assertRaises(ValueError):access.private_subnet("192.168.18.16",bad)
    def test_actual_tls_handler_with_managed_certificate_and_prior_pins(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);now=int(time.time())
            ca_key=ec.generate_private_key(ec.SECP256R1());ca=cert(ca_key,None,ca_key,"fixture server CA")
            legacy_key=ec.generate_private_key(ec.SECP256R1());legacy=cert(legacy_key,None,legacy_key,"legacy viewer CA")
            serverkey=ec.generate_private_key(ec.SECP256R1());leaf=cert(ca_key,ca,serverkey,"127.0.0.1",server=True)
            legacybytes=legacy.public_bytes(serialization.Encoding.PEM);pin="1"*64
            (root/"operator-ca.pem").write_bytes(legacybytes);(root/"operator-pins").write_text(pin+"\n")
            (root/"leaf.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
            (root/"server.key").write_bytes(serverkey.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            calls=[];store=Store(root,os.geteuid(),lambda:calls.append("viewer"))
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(root/"leaf.pem",root/"server.key")
            server=access.PrivatePairServer(("127.0.0.1",0),None,ctx,IPv4Network("127.0.0.0/8"))
            worker="1"*32
            session=PairingSession(worker,"127.0.0.1",server.server_port,ca.public_bytes(serialization.Encoding.DER),lambda w,n:w==worker,lambda der,stamp:store.issue(der,stamp,return_issuer=True))
            auth="127.0.0.1:"+str(server.server_port)
            server.RequestHandlerClass=access.handler_for(session,auth)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            tls=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);tls.load_verify_locations(cadata=ca.public_bytes(serialization.Encoding.PEM).decode())
            inv=session.invitation;_,req=make_client_request(inv)
            def post(body,headers,method="POST"):
                c=http.client.HTTPSConnection("127.0.0.1",server.server_port,context=tls,timeout=4)
                try:
                    c.request(method,"/pair/v1/enroll",body=body,headers=headers)
                    r=c.getresponse();r.read();return r.status
                finally:c.close()
            try:
                data=json.dumps(req).encode()
                self.assertEqual(post(data,{"Content-Type":"application/json","Origin":"https://evil.test"}),403)
                self.assertEqual(post(data,{"Content-Type":"application/json","Host":"wrong.test"}),403)
                self.assertEqual(post(b'{"token":"x","token":"y"}',{"Content-Type":"application/json"}),403)
                self.assertEqual(post(None,{},"GET"),405)
                self.assertEqual(calls,[])
                result=verified_https_request(inv,req)
                self.assertIn("issuer_pem",result)
                self.assertEqual(result,verified_https_request(inv,req))
                self.assertEqual(calls,["viewer"])
                self.assertEqual((root/"operator-pins").read_text().splitlines(),[pin,result["fingerprint"]])
                self.assertTrue((root/"operator-ca.pem").read_bytes().startswith(legacybytes))
                store.revoke(result["fingerprint"][:12])
                self.assertEqual((root/"operator-pins").read_text().splitlines(),[pin])
                self.assertEqual(calls,["viewer","viewer"])
            finally:server.shutdown();server.server_close();thread.join(5)

if __name__=="__main__":unittest.main()
