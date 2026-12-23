import os,stat,subprocess,tempfile,time,unittest
from pathlib import Path
from ssh_recovery_store import RecoveryStore,id_for
from local_ssh_recovery import ssh_public

class Fixture:
    def __init__(self,d):
        self.root=Path(d)/"recovery";self.root.mkdir(mode=0o755)
        self.root.chmod(0o755)
        self.running=False;self.calls=[];self.fail=False;self.bad_config=False
        self.store=RecoveryStore(self.root,os.geteuid(),os.getegid(),self.validate,self.start,self.stop,lambda:self.running)
    def validate(self,path):
        self.calls.append("validate")
        if self.bad_config:raise ValueError("fixture invalid configuration")
        assert path.read_text().startswith("Port 18822\n")
    def start(self,address):
        self.calls.append("start")
        self.running=True
        if self.fail:raise RuntimeError("fixture listener failure")
    def stop(self):
        self.calls.append("stop");self.running=False
    def key(self,d,name):
        p=Path(d)/name
        subprocess.run(["/usr/bin/ssh-keygen","-q","-t","ed25519","-N","","-f",str(p)],check=True)
        return " ".join(Path(str(p)+".pub").read_text().split()[:2])

class Recovery(unittest.TestCase):
    def test_new_grant_preserves_previous_keys_and_revoke_only_selected(self):
        with tempfile.TemporaryDirectory() as d:
            f=Fixture(d);one=f.key(d,"one");two=f.key(d,"two");now=int(time.time())
            host=f.store.grant(one,"192.168.18.16","192.168.18.0/24",now)
            self.assertTrue(f.running);self.assertEqual(f.calls,["validate","start"])
            self.assertEqual(ssh_public(host)[0],host);self.assertIn(one,(f.root/"authorized_keys").read_text())
            self.assertEqual(stat.S_IMODE((f.root/"host_ed25519").stat().st_mode),0o600)
            self.assertEqual(f.store.grant(two,"192.168.18.16","192.168.18.0/24",now),host)
            self.assertIn(one,(f.root/"authorized_keys").read_text())
            f.store.revoke(id_for(one))
            self.assertNotIn(one,(f.root/"authorized_keys").read_text())
            self.assertIn(two,(f.root/"authorized_keys").read_text())
            self.assertTrue(f.running)
            with self.assertRaises(ValueError):f.store.grant(one,"192.168.18.16","192.168.18.0/24",now)
            with self.assertRaises(ValueError):f.store.grant(f.key(d,"three"),"192.168.18.17","192.168.18.0/24",now)
    def test_new_listener_failure_rolls_back_only_dedicated_files(self):
        with tempfile.TemporaryDirectory() as d:
            f=Fixture(d);f.fail=True;k=f.key(d,"one")
            unrelated=Path(d)/"authorized_keys";unrelated.write_text("preserved")
            with self.assertRaises(RuntimeError):f.store.grant(k,"192.168.18.16","192.168.18.0/24",int(time.time()))
            self.assertFalse(f.running);self.assertEqual(f.calls,["validate","start","stop"])
            self.assertFalse((f.root/"sshd_config").exists());self.assertFalse((f.root/"authorized_keys").exists())
            self.assertEqual(unrelated.read_text(),"preserved")
    def test_unreviewed_state_and_invalid_config_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            f=Fixture(d);k=f.key(d,"one");now=int(time.time());f.bad_config=True
            with self.assertRaises(ValueError):f.store.grant(k,"192.168.18.16","192.168.18.0/24",now)
            self.assertEqual(f.calls,["validate"]);self.assertFalse((f.root/"authorized_keys").exists())
            f.bad_config=False;f.store.grant(k,"192.168.18.16","192.168.18.0/24",now)
            with (f.root/"authorized_keys").open("a") as out:out.write("# unexpected\n")
            with self.assertRaises(ValueError):f.store.revoke(id_for(k))
            self.assertTrue(f.running)

if __name__=="__main__":unittest.main()
