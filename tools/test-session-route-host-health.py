import hashlib,json,ssl,unittest,socket,subprocess,threading
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.client import HTTPSConnection
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec,spec_from_loader
from unittest.mock import patch
import sys
loader=SourceFileLoader("mr_session_host_health",str(Path(__file__).with_name("session-route-host-health.py")))
spec=spec_from_loader(loader.name,loader);m=module_from_spec(spec);sys.modules[spec.name]=m;loader.exec_module(m)

class HostHealth(unittest.TestCase):
    def pin(self):
        route=m.signer.LocalPin("a"*32,"b"*64,"c"*64,"d"*32,"text-chat","debian-text:/text","e"*64,1100,4)
        return m.RuntimePin(route,"fixture.microrunner.top","f"*64,"sha256:"+"1"*64,128,800,"2"*32,"/var/tmp/config","/var/tmp/state")
    def test_actual_inspect_shape_and_denied_changes(self):
        p=self.pin();h={"NetworkMode":"none","ReadonlyRootfs":True,"Privileged":False,"Memory":128*1024*1024,"PidsLimit":64,"CapAdd":[],"CapDrop":["CAP_CHOWN","CAP_DAC_OVERRIDE","CAP_FOWNER","CAP_FSETID","CAP_KILL","CAP_NET_BIND_SERVICE","CAP_SETFCAP","CAP_SETGID","CAP_SETPCAP","CAP_SETUID","CAP_SYS_CHROOT"],"SecurityOpt":["no-new-privileges"],"CpuQuota":80000,"CpuPeriod":100000,"Devices":[],"PidMode":"private","IpcMode":"shareable"}
        c={"Id":p.container,"Image":p.image[7:],"State":{"Running":True,"Paused":False},"HostConfig":h,"Config":{"User":"65532:65532"},"Mounts":[{"Type":"bind","Source":p.config_dir,"Destination":"/run/microrunner/route","RW":False},{"Type":"bind","Source":p.state_dir,"Destination":"/run/microrunner/session-state","RW":True}]}
        raw=lambda x:json.dumps([x]).encode()
        m.assert_runtime(p,raw(c))
        for change in ({"NetworkMode":"host"},{"CapDrop":[]},{"CpuQuota":90000},{"ReadonlyRootfs":False},{"Privileged":True}):
            with self.assertRaises(ValueError):m.assert_runtime(p,raw({**c,"HostConfig":{**h,**change}}))
        with self.assertRaises(ValueError):m.assert_runtime(p,raw({**c,"Mounts":[{**c["Mounts"][0],"RW":True},c["Mounts"][1]]}))
        with self.assertRaises(ValueError):m.assert_runtime(p,raw({**c,"Image":"3"*64}))
    def test_origin_actual_tls_verified_nonce_not_redirect(self):
        p=self.pin();wrong=[False]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_POST(self):
                assert self.path=="/internal/v2/session-origin-probe" and self.headers["X-MicroRunner-Admission"]==p.route.admission
                n=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                d={k:getattr(p.route,k) for k in ("worker","build","release","route_id","service","profile")};d.update(nonce=("0"*32 if wrong[0] else n["nonce"]),active_sessions=1,free_slots=3)
                b=json.dumps(d).encode();self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(b)));self.end_headers();self.wfile.write(b)
        with TemporaryDirectory() as tmp:
            crt,priv=Path(tmp)/"cert",Path(tmp)/"key"
            subprocess.run(("openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN="+p.hostname,"-addext","subjectAltName=DNS:"+p.hostname,"-keyout",str(priv),"-out",str(crt)),check=True,capture_output=True,timeout=15)
            tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(crt,priv)
            with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
                server.socket=tls.wrap_socket(server.socket,server_side=True)
                t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
                class Local(HTTPSConnection):
                    def connect(self):self.sock=self._context.wrap_socket(socket.create_connection(server.server_address,timeout=5),server_hostname=self.host)
                try:
                    with patch.object(m,"HTTPSConnection",Local):
                        trust=ssl.create_default_context(cafile=str(crt));self.assertEqual(m.origin(p,context=trust),(1,3))
                        wrong[0]=True
                        with self.assertRaises(ValueError):m.origin(p,context=trust)
                        with self.assertRaises(ssl.SSLError):m.origin(p)
                finally:server.shutdown();t.join(2)

    def test_allocatable_memory_preserves_control_reserve(self):
        from types import SimpleNamespace
        for available,expected in ((1024,512),(300,0)):
            cpu=iter(("cpu 10 0 0 90 0 0 0 0","cpu 20 0 0 180 0 0 0 0"))
            def path(name):
                return SimpleNamespace(read_text=lambda:next(cpu) if name=="/proc/stat" else "MemAvailable: "+str(available*1024)+" kB")
            with patch.object(m,"Path",side_effect=path),patch.object(m.time,"sleep"):
                self.assertEqual(m.resources(),(10,expected))

if __name__=="__main__":unittest.main()
