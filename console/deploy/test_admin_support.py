import importlib.util,os,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("support",Path(__file__).with_name("admin-support.py"))
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
class Support(unittest.TestCase):
    def test_remote_scope_is_status_only(self):
        mod.validate({"action":"admin-support","mode":"status"},False)
        for mode in ("pair","cancel","revoke"):
            with self.assertRaises(PermissionError):mod.validate({"action":"admin-support","mode":mode,"confirmed":True,"role":"admin"},False)
        with self.assertRaises(ValueError):mod.validate({"action":"admin-support","mode":"status","foo":1},False)
    def test_local_explicit_confirmation_and_exact_role(self):
        for role in ("viewer","admin","ssh"):
            mod.validate({"action":"admin-support","mode":"pair","role":role,"confirmed":True},True)
        for role,allowed in (("root",True),("admin",False),("viewer",1)):
            with self.assertRaises(ValueError):mod.validate({"action":"admin-support","mode":"pair","role":role,"confirmed":allowed},True)
        with self.assertRaises(ValueError):mod.validate({"action":"admin-support","mode":"cancel","session":"../a"},True)
    def test_public_projection_and_viewer_isolation(self):
        first="a"*64;second="b"*64;legacy="c"*64
        store=type("Fixture",(),{"read_state":lambda self:({},[first,second,legacy],{first:{"role":"viewer","state":"active","expires":500},second:{"role":"admin","state":"active","expires":500}})})()
        cert={"fingerprint":"d"*64,"expires":900}
        for role,count in (("viewer",1),("admin",2),("local",2)):
            view=mod.support_view(store,"192.168.1.3",cert,role,first,100,{"session":"e"*32})
            self.assertEqual(len(view["devices"]),count)
            self.assertEqual(view["can_pair"],role=="local")
            self.assertEqual(view["legacy_count"],None if role=="viewer" else 1)
            self.assertEqual(view["invitation"] is not None,role=="local")
            self.assertNotIn("token",str(view))
    def test_real_invitation_matrix_has_no_raw_token_field(self):
        from test_lab_local_admin_pairing import QR
        fixture=QR();fixture.setUp()
        matrix=mod.qr_matrix(fixture.session.invitation)
        self.assertGreater(len(matrix),25);self.assertTrue(all(len(row)==len(matrix) and set(row)<={"0","1"} for row in matrix))
        self.assertTrue(any("1" in row for row in matrix))
        self.assertNotIn(fixture.session.invitation.token,str(matrix))
    @unittest.skipUnless(os.geteuid()==0,"root-owned disposable runtime")
    def test_native_invitation_adapter_releases_marker_and_socket_on_cancel(self):
        from test_lab_local_admin_pairing import QR
        from unittest.mock import patch,MagicMock
        from ipaddress import IPv4Network
        from cryptography.hazmat.primitives.serialization import Encoding
        fixture=QR();fixture.setUp();opened=[];closed=[];payloads=[]
        class LocalStore:
            def __init__(self,*args):pass
            def issue(self,*args,**kwargs):raise AssertionError("No certificate should be issued on cancellation")
        class Server:
            def __init__(self,address,handler,ctx,subnet):opened.append((address,str(subnet)))
            def handle_request(self):raise AssertionError("Cancelled invitation cannot accept a request")
            def server_close(self):closed.append(True)
        helper={"Store":LocalStore,"configured_address":lambda store:"192.168.1.3","UNIT":"fixture.service","current_server_trust":lambda store,bind:fixture.ca.public_bytes(Encoding.DER),"verified_qr_library":lambda:None,"local_peer":lambda bind:IPv4Network("192.168.1.0/24"),"restart_viewer":lambda bind:None,"PairingSession":__import__("lab_local_admin_pairing").PairingSession,"BOOT_PORT":18800,"PrivatePairServer":Server,"handler_for":lambda *args:None}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def send(value):
                payloads.append(value)
                self.assertEqual(value["state"],"invitation")
                self.assertEqual(value["invitation"]["role"],"admin")
                self.assertNotIn("token",str(value))
                self.assertEqual(mod.cancel(root,value["invitation"]["session"],__import__("time").time_ns()//1000000000)["state"],"cancelling")
            with patch.object(mod.subprocess,"run"),patch.object(mod.socket,"create_connection",return_value=MagicMock()),patch("ssl.SSLContext",return_value=MagicMock()):
                mod.open_pair(helper,root,"admin",send)
            self.assertEqual(opened,[(("192.168.1.3",18800),"192.168.1.0/24")]);self.assertEqual(closed,[True]);self.assertEqual(len(payloads),1)
            self.assertFalse((root/"active.json").exists())

    @unittest.skipUnless(os.geteuid()==0,"root-owned disposable runtime")
    def test_cancel_exact_session_and_expiry(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);a={"session":"a"*32,"role":"viewer","expires":150}
            mod.save_marker(root,"active.json",a)
            self.assertEqual(mod.active_invitation(root,100),a)
            self.assertTrue(mod.can_redeem(root,a["session"],"id","id",110,150))
            self.assertEqual(mod.cancel(root,"b"*32,110)["state"],"closed")
            self.assertEqual(mod.cancel(root,a["session"],110)["state"],"cancelling")
            self.assertFalse(mod.can_redeem(root,a["session"],"id","id",110,150))
            self.assertIsNone(mod.active_invitation(root,151))
if __name__=="__main__":unittest.main()
