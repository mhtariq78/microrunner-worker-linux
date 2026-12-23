'''Real TLS and Unix-peer integration; explicit disposable WSL fixture only.'''
import os,ssl,json,time,tempfile,threading,subprocess,socket,unittest,http.client,stat,pwd,importlib.util
from pathlib import Path
from cryptography.hazmat.primitives import serialization,hashes
from cryptography.hazmat.primitives.asymmetric import ec
from test_lab_local_admin_pairing import cert
spec=importlib.util.spec_from_file_location("remote_admin_broker",Path(__file__).with_name("remote-admin-broker.py"))
broker=importlib.util.module_from_spec(spec);spec.loader.exec_module(broker)
spec2=importlib.util.spec_from_file_location("tunnel_drafts",Path(__file__).with_name("tunnel-drafts.py"))
drafts=importlib.util.module_from_spec(spec2);spec2.loader.exec_module(drafts)
spec3=importlib.util.spec_from_file_location("admin_support",Path(__file__).with_name("admin-support.py"))
support=importlib.util.module_from_spec(spec3);spec3.loader.exec_module(support)

@unittest.skipUnless(os.environ.get("MR_REMOTE_GATEWAY_LAB")=="1","explicit WSL fixture only")
class RealGateway(unittest.TestCase):
    def test_actual_tls_pin_role_and_unix_endpoint(self):
        if os.geteuid()!=0 or "microsoft" not in Path("/proc/sys/kernel/osrelease").read_text().lower():
            self.skipTest("Requires disposable WSL root fixture")
        executable=os.environ["MR_HTTPS_EXECUTABLE"];bundle=os.environ["MR_SHARED_DIST"]
        user=pwd.getpwnam(os.environ["MR_REMOTE_GATEWAY_USER"])
        self.assertNotEqual(user.pw_uid,0)
        paths=[Path('/run/microrunner-remote-admin.sock'),Path('/run/microrunner-virtualization-remote.sock'),Path('/run/microrunner-tunnel-drafts-remote.sock'),Path('/run/microrunner-admin-support-remote.sock')]
        self.assertTrue(all(not p.exists() and not p.is_symlink() for p in paths),"Never replace a pre-existing socket")
        with socket.socket() as probe:probe.bind(("127.0.0.1",18799))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);os.chmod(root,0o755)
            draftroot=root/"drafts";draftroot.mkdir(mode=0o700)
            serverkey=ec.generate_private_key(ec.SECP256R1());serverca=cert(serverkey,None,serverkey,"Disposable server CA")
            opkey=ec.generate_private_key(ec.SECP256R1());opca=cert(opkey,None,opkey,"Disposable operator CA")
            def leaf(name,cakey,ca,server=False):
                k=ec.generate_private_key(ec.SECP256R1());c=cert(cakey,ca,k,name,server=server,client=not server)
                p=root/(name+".key");p.write_bytes(k.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
                os.chmod(p,0o600);os.chown(p,user.pw_uid,user.pw_gid)
                (root/(name+".pem")).write_bytes(c.public_bytes(serialization.Encoding.PEM))
                return c.fingerprint(hashes.SHA256()).hex()
            leaf("server",serverkey,serverca,True);admin=leaf("admin",opkey,opca);viewer=leaf("viewer",opkey,opca);leaf("unpaired",opkey,opca)
            (root/"server-ca.pem").write_bytes(serverca.public_bytes(serialization.Encoding.PEM))
            (root/"operator.pem").write_bytes(opca.public_bytes(serialization.Encoding.PEM))
            pins=(admin+"\n"+viewer+"\n").encode()
            (root/"pins").write_bytes(pins)
            now=int(time.time())
            devices=json.dumps({admin:{"created":now-1,"expires":now+600,"state":"active","role":"admin"},
                                viewer:{"created":now-1,"expires":now+600,"state":"active"}}).encode()
            listeners=[];inodes=[];threads=[];stop=threading.Event();calls=[]
            def serve(s,kind):
                while not stop.is_set():
                    try:conn,_=s.accept()
                    except socket.timeout:continue
                    except OSError:return
                    with conn:
                        try:
                            if kind=="draft":
                                import struct
                                peer=struct.unpack("3i",conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
                                if peer[1]!=user.pw_uid:raise PermissionError()
                                env=drafts.read_wire(conn)
                                command,can_manage=drafts.remote_authority(env,lambda pin:broker.role_for(pin,devices,pins,int(time.time())))
                                result=drafts.operate(draftroot,command,can_manage)
                            else:env=broker.read_wire(conn,user.pw_uid)
                            if kind=="support":
                                role=broker.role_for(env["pin"],devices,pins,int(time.time()))
                                if role not in ("viewer","admin"):raise PermissionError()
                                support.validate(env["command"],False)
                                holder=type("SupportFixture",(),{"read_state":lambda self:({},pins.decode().splitlines(),json.loads(devices))})()
                                result=support.support_view(holder,"127.0.0.1",{"fingerprint":"c"*64,"expires":now+600},role,env["pin"],now)
                            elif kind=="vm":
                                if broker.role_for(env["pin"],devices,pins,int(time.time()))!="admin":raise PermissionError()
                                if env["command"]!={"action":"virtualization","mode":"status"}:raise ValueError("unexpected VM request")
                                calls.append((kind,env["pin"],env["command"]));result={"can_manage":True,"qualified":False,"dispatch_enabled":False}
                            elif kind=="enrollment":
                                result=broker.handle(env,devices,pins,int(time.time()),lambda c:calls.append((kind,env["pin"],c)) or {"state":"fixture"})
                        except (ValueError,PermissionError,OSError):result={"state":"remote_admin_required"}
                        try:conn.sendall(json.dumps(result).encode()+b"\n")
                        except OSError:pass
            proc=None
            try:
                for path,kind in zip(paths,("enrollment","vm","draft","support")):
                    s=socket.socket(socket.AF_UNIX);s.bind(str(path));st=path.lstat();inodes.append((path,st.st_dev,st.st_ino))
                    os.chown(path,0,user.pw_gid);os.chmod(path,0o660);s.listen();s.settimeout(.2);listeners.append(s)
                    t=threading.Thread(target=serve,args=(s,kind),daemon=True);t.start();threads.append(t)
                proc=subprocess.Popen(["/usr/bin/setpriv","--reuid",str(user.pw_uid),"--regid",str(user.pw_gid),"--init-groups",executable,"serve-https","127.0.0.1","127.0.0.1",bundle,str(root/"server.pem"),str(root/"server.key"),str(root/"operator.pem"),str(root/"pins"),"--paired-admin"],stderr=subprocess.PIPE,text=True)
                self.assertIn("https://127.0.0.1:18799/",proc.stderr.readline())
                def fetch(who,command,origin="https://127.0.0.1:18799",raw=None,path="/api/v1/admin/command"):
                    ctx=ssl.create_default_context(cafile=str(root/"server-ca.pem"));ctx.load_cert_chain(root/(who+".pem"),root/(who+".key"))
                    c=http.client.HTTPSConnection("127.0.0.1",18799,context=ctx,timeout=4)
                    try:
                        c.request("POST",path,raw if raw is not None else json.dumps(command,separators=(",",":")),headers={"Origin":origin,"Content-Type":"application/json","X-MR-Worker-Admin":"1","Sec-Fetch-Site":"same-origin"})
                        r=c.getresponse();b=r.read();return r.status,json.loads(b) if r.status==200 else None
                    finally:c.close()
                self.assertEqual(fetch("admin",{"action":"capabilities"}),(200,{"role":"admin","can_manage":True}))
                self.assertEqual(fetch("viewer",{"action":"capabilities"}),(200,{"role":"viewer","can_manage":False}))
                self.assertEqual(fetch("viewer",{"action":"status"})[1]["state"],"remote_admin_required")
                self.assertEqual(fetch("admin",{"action":"status"},"https://foreign.test")[0],400)
                self.assertEqual(fetch("admin",None,raw='{"action":"status","action":"agreements"}')[1]["state"],"remote_admin_required")
                with self.assertRaises((OSError,http.client.HTTPException)):fetch("unpaired",{"action":"status"})
                self.assertEqual(fetch("admin",{"action":"status"})[1]["state"],"fixture")
                self.assertEqual(fetch("admin",{"action":"virtualization","mode":"status"})[1]["dispatch_enabled"],False)
                self.assertEqual(fetch("viewer",{"action":"virtualization","mode":"status"})[1]["state"],"remote_admin_required")
                self.assertEqual(calls,[("enrollment",admin,{"action":"status"}),("vm",admin,{"action":"virtualization","mode":"status"})])
                route="/api/v1/admin/tunnel-drafts"
                status={"action":"tunnel-drafts","mode":"status"}
                self.assertFalse(fetch("viewer",status,path=route)[1]["can_manage_drafts"])
                token="a"*4000
                save={"action":"tunnel-drafts","mode":"save","expected_revision":0,"provider":"cloudflare","description":"Draft","endpoint":"https://worker.example.com","provider_entry":token}
                self.assertEqual(fetch("viewer",save,path=route)[1]["state"],"remote_admin_required")
                self.assertEqual(fetch("admin",save)[0],400)
                self.assertEqual(fetch("admin",save,"https://foreign.test",path=route)[0],400)
                self.assertEqual(fetch("admin",{"action":"status"},path=route)[0],503)
                result=fetch("admin",save,path=route)[1]
                self.assertEqual(result["revision"],1);self.assertFalse(result["can_connect"])
                self.assertNotIn(token,json.dumps(result));self.assertTrue(result["profiles"][0]["credential_configured"])
                self.assertEqual(fetch("viewer",status,path=route)[1]["profiles"],result["profiles"])
                pid=result["profiles"][0]["id"]
                change={"action":"tunnel-drafts","mode":"channels","expected_revision":1,"profile_id":pid,"channels":[{"name":"Voice","service":"voice-call","url":"https://voice.example.com/voice/"}]}
                self.assertEqual(fetch("admin",change,path=route)[1]["revision"],2)
                self.assertEqual(fetch("admin",change,path=route)[1]["state"],"remote_admin_required")
                self.assertEqual(fetch("admin",None,raw='{"action":"tunnel-drafts","action":"tunnel-drafts","mode":"status"}',path=route)[1]["state"],"remote_admin_required")
                self.assertEqual(fetch("admin",status,path=route)[1]["profiles"][0]["channels"],change["channels"])
                support_status={"action":"admin-support","mode":"status"}
                av=fetch("admin",support_status)[1];vv=fetch("viewer",support_status)[1]
                self.assertEqual(av["role"],"admin");self.assertEqual(len(av["devices"]),2)
                self.assertEqual(vv["role"],"viewer");self.assertEqual(len(vv["devices"]),1)
                self.assertFalse(av["can_pair"]);self.assertFalse(vv["can_pair"])
                for who in ("viewer","admin"):
                    self.assertEqual(fetch(who,{"action":"admin-support","mode":"pair","role":"admin","confirmed":True})[0],503)
                    self.assertEqual(fetch(who,{"action":"admin-support","mode":"cancel","session":"a"*32})[0],503)
            finally:
                if proc is not None:proc.terminate();proc.wait(timeout=5);proc.stderr.close()
                stop.set()
                for s in listeners:s.close()
                for t in threads:t.join(2)
                for path,dev,ino in inodes:
                    st=path.lstat()
                    if stat.S_ISSOCK(st.st_mode) and (st.st_dev,st.st_ino)==(dev,ino):path.unlink()
if __name__=="__main__":unittest.main()
