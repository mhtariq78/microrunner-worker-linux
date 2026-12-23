import importlib.util,os,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("vm_resources",Path(__file__).with_name("virtualization-resource-settings.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
CAP={"cpu_budget_threads":4,"memory_budget_mib":4096,"disk_budget_gib":30,"kvm_accessible":True}
DESIRED={"vcpu":2,"ram_mib":512,"disk_gib":4,"use_kvm":True,"graphics_3d":False}
@unittest.skipUnless(os.geteuid()==0,"root-owned disposable settings")
class VmResources(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
    def cmd(self,mode="settings_status",enabled=False,capacity=CAP,**fields):
        return m.operate(self.root,{"action":"virtualization","mode":mode,**fields},enabled,capacity)
    def test_save_read_and_current_headroom(self):
        self.assertIsNone(self.cmd()["allocation"])
        out=self.cmd("settings_save",expected_revision=0,allocation=DESIRED)
        self.assertEqual(out["revision"],1);self.assertTrue(out["within_measured_budget"])
        self.assertEqual((self.root/m.FILE).stat().st_mode&0o777,0o600)
        self.assertFalse(out["qualified"]);self.assertFalse(out["dispatch_enabled"])
        self.assertEqual(self.cmd()["allocation"],DESIRED)
        self.assertFalse(self.cmd(capacity=CAP|{"memory_budget_mib":100})["within_measured_budget"])
        self.assertFalse(self.cmd(enabled=True)["can_edit"])
        self.assertIsNone(out["catalog"][0]["minimum_resources"])
    def test_over_budget_unknown_kvm_graphics_and_invalid_values(self):
        for desired,capacity in [(DESIRED|{"ram_mib":8192},CAP),(DESIRED,CAP|{"disk_budget_gib":None}),(DESIRED,CAP|{"kvm_accessible":False}),(DESIRED|{"graphics_3d":True},CAP),(DESIRED|{"vcpu":True},CAP)]:
            with self.assertRaises(ValueError):self.cmd("settings_save",expected_revision=0,allocation=desired,capacity=capacity)
        self.assertFalse((self.root/m.FILE).exists())
    def test_enabled_and_stale_revision_or_unknown_fields(self):
        with self.assertRaises(PermissionError):self.cmd("settings_save",enabled=True,expected_revision=0,allocation=DESIRED)
        self.cmd("settings_save",expected_revision=0,allocation=DESIRED)
        with self.assertRaises(ValueError):self.cmd("settings_save",expected_revision=0,allocation=DESIRED)
        with self.assertRaises(ValueError):self.cmd("settings_save",expected_revision=1,allocation=DESIRED,path="/etc")
        self.assertEqual(self.cmd()["revision"],1)
    def test_unknown_storage_never_claims_available(self):
        cap=m.measure(None,self.root/"absent")
        self.assertIsNone(cap["disk_budget_gib"]);self.assertIsNone(cap["kvm_accessible"]);self.assertIsNone(cap["graphics_acceleration"])
        self.assertEqual(cap["reservation_state"],"not_implemented")
if __name__=="__main__":unittest.main()
