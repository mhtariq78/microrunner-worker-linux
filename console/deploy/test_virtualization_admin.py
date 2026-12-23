import importlib.util,os,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("vm_pref",Path(__file__).with_name("virtualization-admin.py"))
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
def checks(missing=None):return [{"label":str(i),"passed":i!=missing} for i in range(5)]
def command(mode,expected=None):return {"action":"virtualization","mode":mode,**({} if expected is None else {"expected":expected})}
@unittest.skipUnless(os.geteuid()==0,"root-owned disposable configuration fixture")
class Virtualization(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
    def test_each_missing_prerequisite_blocks_and_never_creates_marker(self):
        for i in range(5):
            p=lambda:(checks(i),"fixture")
            view=mod.operate(self.root,command("status"),p)
            self.assertFalse(view["can_enable"]);self.assertFalse(view["qualified"]);self.assertFalse(view["dispatch_enabled"])
            with self.assertRaises(PermissionError):mod.operate(self.root,command("enable",False),p)
            self.assertFalse((self.root/mod.MARK).exists())
        with self.assertRaises(PermissionError):mod.operate(self.root,command("enable",False),lambda:(None,"not configured"))
    def test_guarded_opt_in_out_and_revision(self):
        p=lambda:(checks(),"fixture")
        out=mod.operate(self.root,command("enable",False),p)
        self.assertTrue(out["opted_in"]);self.assertFalse(out["qualified"]);self.assertFalse(out["dispatch_enabled"])
        self.assertEqual((self.root/mod.MARK).stat().st_size,0)
        with self.assertRaises(ValueError):mod.operate(self.root,command("disable",False),p)
        out=mod.operate(self.root,command("disable",True),lambda:(None,"runtime unavailable"))
        self.assertFalse(out["opted_in"]);self.assertFalse((self.root/mod.MARK).exists())
        self.assertFalse(out["dispatch_enabled"])
    def test_settings_share_optin_lock_and_cannot_mutate_enabled_runtime(self):
        import runpy
        resources=runpy.run_path(str(Path(__file__).with_name("virtualization-resource-settings.py")))
        resources["measure"]=lambda _ : {"cpu_budget_threads":4,"memory_budget_mib":4096,"disk_budget_gib":30,"kvm_accessible":True}
        p=lambda:(checks(),"fixture")
        desired={"vcpu":2,"ram_mib":512,"disk_gib":4,"use_kvm":True,"graphics_3d":False}
        cmd={"action":"virtualization","mode":"settings_save","expected_revision":0,"allocation":desired}
        result=mod.operate(self.root,cmd,p,resources)
        self.assertTrue(result["can_edit"]);self.assertEqual(result["revision"],1)
        self.assertIsNone(mod.marker(self.root))
        mod.operate(self.root,command("enable",False),p)
        cmd["expected_revision"]=1
        with self.assertRaises(PermissionError):mod.operate(self.root,cmd,p,resources)
        result=mod.operate(self.root,{"action":"virtualization","mode":"settings_status"},p,resources)
        self.assertFalse(result["can_edit"]);self.assertEqual(result["allocation"],desired)
    def test_existing_unknown_or_symbolic_marker_is_never_removed(self):
        other=self.root/"unrelated";other.write_text("untouched")
        (self.root/mod.MARK).symlink_to(other)
        with self.assertRaises(ValueError):mod.operate(self.root,command("disable",True),lambda:(checks(),"fixture"))
        self.assertEqual(other.read_text(),"untouched");self.assertTrue((self.root/mod.MARK).is_symlink())
    def test_commands_cannot_start_vm_or_change_any_other_file(self):
        for cmd in ({"action":"start_vm"},{"action":"virtualization","mode":"enable","expected":False,"path":"/etc/passwd"},command("enable"),{"action":"virtualization","mode":"disable","expected":"true"}):
            with self.assertRaises(ValueError):mod.operate(self.root,cmd,lambda:(checks(),"fixture"))
        self.assertFalse((self.root/mod.MARK).exists())
if __name__=="__main__":unittest.main()
