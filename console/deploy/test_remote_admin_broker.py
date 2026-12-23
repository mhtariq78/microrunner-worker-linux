import importlib.util,json,os,socket,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("remote_admin_broker",Path(__file__).with_name("remote-admin-broker.py"))
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
ADMIN="a"*64;VIEWER="b"*64;LEGACY="c"*64;REVOKED="d"*64;EXPIRED="e"*64
NOW=1000
def registry():
    return {ADMIN:{"created":900,"expires":1100,"state":"active","role":"admin"},
            VIEWER:{"created":900,"expires":1100,"state":"active"},
            REVOKED:{"created":900,"expires":1100,"state":"revoked","role":"admin"},
            EXPIRED:{"created":800,"expires":999,"state":"active","role":"admin"}}
def role_data():return json.dumps(registry()).encode(),("\n".join([ADMIN,VIEWER,LEGACY,EXPIRED])+"\n").encode()
class Remote(unittest.TestCase):
    def test_exact_role_and_expiry(self):
        d,p=role_data()
        for pin,role in ((ADMIN,"admin"),(VIEWER,"viewer"),(LEGACY,"viewer"),(REVOKED,"denied"),(EXPIRED,"denied"),("f"*64,"denied")):
            self.assertEqual(mod.role_for(pin,d,p,NOW),role)
        self.assertEqual(mod.role_for(ADMIN,d,p,1100),"denied")
    def test_authorized_admin_only_existing_command(self):
        d,p=role_data();calls=[]
        commands=[{"action":"status"},{"action":"agreements"},{"action":"relink","email":"fixture@example.test"},{"action":"check-relink"},{"action":"lease","lease":{"action":"status"}},{"action":"lease","lease":{"action":"request","unit":"months","amount":1,"on_expiry":"relink","expected_revision":3}},
                  {"action":"agreement-save-set","worker":"1"*32,"enable":["image-reducer"],"disable":[],"revision":3}]
        for command in commands:
            self.assertEqual(mod.handle({"pin":ADMIN,"command":command},d,p,NOW,lambda c:calls.append(c) or {"ok":True}),{"ok":True})
        self.assertEqual(calls,commands)
        for pin in (VIEWER,LEGACY,EXPIRED,REVOKED):
            self.assertFalse(mod.handle({"pin":pin,"command":{"action":"capabilities"}},d,p,NOW,lambda _:self.fail("invoked"))["can_manage"])
            with self.assertRaises(PermissionError):mod.handle({"pin":pin,"command":commands[-1]},d,p,NOW,lambda _:self.fail("invoked"))
        for action in ("request","verify","approval","start_job","ssh","set_session","agreement-save"):
            with self.assertRaises(PermissionError):mod.handle({"pin":ADMIN,"command":{"action":action}},d,p,NOW,lambda _:self.fail("invoked"))
        with self.assertRaises(ValueError):mod.handle({"pin":ADMIN,"command":{"action":"status"},"other":"x"},d,p,NOW,lambda _:self.fail("invoked"))
    def test_inconsistent_registry_and_duplicate_keys_fail_closed(self):
        d,p=role_data()
        with self.assertRaises(ValueError):mod.role_for(ADMIN,d,p+ADMIN.encode()+b"\n",NOW)
        with self.assertRaises(ValueError):mod.role_for(ADMIN,d,p+REVOKED.encode()+b"\n",NOW)
        with self.assertRaises(ValueError):mod.role_for(ADMIN,b'{"a":1,"a":2}',p,NOW)
    @unittest.skipIf(os.geteuid()==0,"nonroot fixture")
    def test_peer_uid_and_duplicate_json(self):
        a,b=socket.socketpair()
        with a,b:
            b.sendall(b'{"pin":"a","pin":"b","command":{}}\n');b.shutdown(socket.SHUT_WR)
            with self.assertRaises(PermissionError):mod.read_wire(a,os.geteuid()+1)
            with self.assertRaises(ValueError):mod.read_wire(a,os.geteuid())
if __name__=="__main__":unittest.main()
