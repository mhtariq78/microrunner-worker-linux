"""Isolated localhost integration test; needs openssl and a built shared dist."""
import hashlib
import json
import http.client
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import unittest

class Gateway(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = Path(self.tmp.name)
        cli = lambda *a: subprocess.run(["openssl",*a],cwd=p,check=True,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        cli("req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=Test CA",
            "-keyout","ca.key","-out","ca.pem",
            "-addext","basicConstraints=critical,CA:TRUE,pathlen:0","-addext","keyUsage=critical,keyCertSign,cRLSign")
        for leaf, usage in [("server","serverAuth"),("operator","clientAuth"),("wrong","clientAuth")]:
            cli("req","-newkey","rsa:2048","-nodes","-subj","/CN="+leaf,
                "-keyout",leaf+".key","-out",leaf+".csr")
            (p/"extensions").write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"+
                "authorityKeyIdentifier=keyid,issuer\nsubjectKeyIdentifier=hash\nextendedKeyUsage="+usage+"\n"+
                ("subjectAltName=DNS:localhost\n" if leaf=="server" else ""),encoding="ascii")
            cli("x509","-req","-in",leaf+".csr","-CA","ca.pem","-CAkey","ca.key","-CAcreateserial",
                "-days","1","-extfile","extensions","-out",leaf+".pem")
        (p/"pins").write_text(hashlib.sha256(ssl.PEM_cert_to_DER_cert(
            (p/"operator.pem").read_text())).hexdigest()+"\n")
        self.path = p
        self.port = 18799
        status=(p/"lab-mr-status-https-test").resolve()
        status.mkdir()
        self.gateway=subprocess.Popen([os.environ["MR_HTTPS_EXECUTABLE"],"serve-https","127.0.0.1","localhost",
            os.environ["MR_SHARED_DIST"],str(p/"server.pem"),str(p/"server.key"),str(p/"ca.pem"),str(p/"pins"),
            str(status),str(os.getuid() or 1000),str(os.getgid() or 1000)],stderr=subprocess.PIPE,text=True)
        self.addCleanup(self.stop)
        self.assertIn("https://localhost:",self.gateway.stderr.readline())

    def stop(self):
        self.gateway.terminate()
        self.gateway.wait(timeout=8)
        self.gateway.stderr.close()

    def request(self, path="/", user="operator", method="GET", headers=None):
        ctx=ssl.create_default_context(cafile=str(self.path/"ca.pem"))
        if user:
            ctx.load_cert_chain(self.path/(user+".pem"),self.path/(user+".key"))
        c=http.client.HTTPSConnection("localhost",self.port,context=ctx,timeout=4)
        try:
            c.request(method,path,headers=headers or {})
            response=c.getresponse()
            return response.status,response.headers,response.read()
        finally:
            c.close()

    def test_shared_ui_and_api_never_visible_without_exact_operator(self):
        for user in (None,"wrong"):
            with self.assertRaises((OSError,http.client.RemoteDisconnected)):
                self.request(user=user)
        status, headers, html=self.request()
        self.assertEqual(status,200)
        self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
        import re
        asset=re.search(rb'src="(/assets/[^"]+\.js)"',html)
        self.assertIsNotNone(asset)
        self.assertEqual(self.request(asset[1].decode())[0],200)
        for route in ("/api/v1/status","/api/v1/runtime","/api/v1/system","/api/v1/setup"):
            status, headers, data=self.request(route)
            self.assertEqual(status,200)
            self.assertEqual(headers.get_content_type(),'application/json')
            self.assertIsInstance(json.loads(data),dict)
        # The paired viewer and native console use one kernel telemetry contract.
        status, _, body=self.request("/api/v1/status")
        self.assertEqual(status,200)
        snapshot=json.loads(body)
        measured=snapshot["host_telemetry"]
        self.assertEqual(measured["schema"],1)
        self.assertGreater(measured["uptime_ms"],0)
        used,total=measured["memory_bytes"]
        self.assertGreater(total,0)
        self.assertLessEqual(used,total)
        active,all_ticks=measured["cpu_ticks"]
        self.assertLessEqual(active,all_ticks)
        self.assertFalse(snapshot["control"]["dispatch_enabled"])
        self.assertEqual(self.request("/api/v1/status",method="POST")[0],405)
        self.assertEqual(self.request("/api/v1/admin")[0],404)
        self.assertEqual(self.request("/assets/../ca.key")[0],404)
        self.assertEqual(self.request("/api/v1/status",headers={"Host":"other.example"})[0],400)
        self.assertEqual(self.request("/api/v1/status",headers={"Sec-Fetch-Site":"cross-site"})[0],400)
        self.assertEqual(self.request("/",headers={"Sec-Fetch-Site":"cross-site"})[0],200)

if __name__ == "__main__":
    unittest.main()
