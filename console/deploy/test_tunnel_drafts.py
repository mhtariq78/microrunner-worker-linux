import importlib.util,json,os,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("drafts",Path(__file__).with_name("tunnel-drafts.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
TOKEN="A"*64
@unittest.skipUnless(os.geteuid()==0,"root-owned disposable fixture")
class Drafts(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
    def cmd(self,mode,revision=None,admin=True,**kwargs):
        return m.operate(self.root,{"action":"tunnel-drafts","mode":mode,**({} if revision is None else {"expected_revision":revision}),**kwargs},admin)
    def create(self,rev=0,**kwargs):
        return self.cmd("save",rev,**({"provider":"cloudflare","description":"Test","endpoint":"https://worker.example.com","provider_entry":"cloudflared service install "+TOKEN}|kwargs))
    def test_roundtrip_redacted_revision_and_delete(self):
        v=self.create();p=v["profiles"][0];pid=p["id"]
        self.assertEqual(v["revision"],1);self.assertTrue(p["credential_configured"]);self.assertNotIn(TOKEN,json.dumps(v))
        self.assertFalse(v["can_connect"]);self.assertEqual(p["state"],"Draft")
        self.assertEqual((self.root/m.NAME).stat().st_mode&0o777,0o600)
        v=self.cmd("channels",1,profile_id=pid,channels=[{"name":"Voice","service":"voice-call","url":"https://voice.example.com/voice/"}])
        self.assertEqual(v["revision"],2)
        v=self.cmd("save",2,profile_id=pid,provider="cloudflare",description="Renamed",endpoint="https://worker.example.com")
        self.assertEqual(v["profiles"][0]["id"],pid);self.assertEqual(len(v["profiles"][0]["channels"]),1)
        self.assertTrue(v["profiles"][0]["credential_configured"])
        self.assertEqual(self.cmd("status",admin=False)["profiles"],v["profiles"])
        self.assertFalse(self.cmd("status",admin=False)["can_manage_drafts"])
        self.assertEqual(self.cmd("remove",3,profile_id=pid)["profiles"],[])
    def test_stale_viewer_unknown_preserved(self):
        v=self.create();pid=v["profiles"][0]["id"];raw=(self.root/m.NAME).read_bytes()
        for revision,admin,profile_id,exc in [(0,True,pid,ValueError),(1,False,pid,PermissionError),(1,True,"0"*32,ValueError)]:
            with self.assertRaises(exc):self.cmd("remove",revision,admin=admin,profile_id=profile_id)
        self.assertEqual((self.root/m.NAME).read_bytes(),raw)
    def test_invalid_profile_and_secret(self):
        for kw in [{"endpoint":"https://127.0.0.1"},{"endpoint":"https://admin@worker.example.com"},{"endpoint":"https://worker.example.com/admin"},{"provider":"tailscale_funnel"},{"provider_entry":"cloudflared service install "+TOKEN+"; id"},{"provider_entry":""}]:
            with self.assertRaises(ValueError):self.create(**kw)
        self.assertFalse((self.root/m.NAME).exists())
    def test_conflicts_and_admin_paths(self):
        p=self.create()["profiles"][0]["id"]
        for url in ["http://voice.example.com/","https://192.168.1.1/a","https://voice.example.com/admin","https://voice.example.com/%2e%2e","https://voice.example.com/../admin","https://voice.example.com/a?secret=x"]:
            with self.assertRaises(ValueError):self.cmd("channels",1,profile_id=p,channels=[{"name":"a","service":"voice","url":url}])
        self.cmd("channels",1,profile_id=p,channels=[{"name":"a","service":"voice","url":"https://voice.example.com/a"}])
        p2=self.create(2,description="Other",endpoint="https://two.example.com")["profiles"][1]["id"]
        with self.assertRaises(ValueError):self.cmd("channels",3,profile_id=p2,channels=[{"name":"b","service":"video","url":"https://voice.example.com/a"}])
        self.assertEqual(self.cmd("status")["revision"],3)
    def test_tampered_or_symlink_registry_fails_closed(self):
        other=self.root/"other";other.write_text("preserved")
        (self.root/m.NAME).symlink_to(other)
        with self.assertRaises(OSError):self.cmd("status")
        self.assertEqual(other.read_text(),"preserved")
        (self.root/m.NAME).unlink()
        (self.root/m.NAME).write_text("{}");os.chmod(self.root/m.NAME,0o600)
        with self.assertRaises(ValueError):self.create()
        self.assertEqual((self.root/m.NAME).read_text(),"{}")
    def test_no_connector_or_extra_fields(self):
        for mode in ["connect","publish","start","stop","import"]:
            with self.assertRaises(ValueError):self.cmd(mode,0)
        with self.assertRaises(ValueError):self.create(command="anything")
        self.assertFalse((self.root/m.NAME).exists())
    def test_remote_scope_and_wire(self):
        import socket
        envelope={"pin":"fixture","command":{"action":"tunnel-drafts","mode":"status"}}
        for role in ("viewer","admin"):
            cmd,admin=m.remote_authority(envelope,lambda _:role)
            self.assertEqual(admin,role=="admin");self.assertEqual(self.cmd("status",admin=admin)["can_manage_drafts"],admin)
        with self.assertRaises(PermissionError):m.remote_authority(envelope,lambda _:"denied")
        with self.assertRaises(ValueError):m.remote_authority(dict(envelope,admin=True),lambda _:"admin")
        for raw in (b'{"action":"x","action":"y"}\n',b'{}\n{}\n'):
            a,b=socket.socketpair()
            with a,b:
                b.sendall(raw);b.shutdown(socket.SHUT_WR)
                with self.assertRaises(ValueError):m.read_wire(a)

if __name__=="__main__":unittest.main()
