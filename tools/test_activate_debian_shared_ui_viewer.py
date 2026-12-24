import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import activate_debian_shared_ui_viewer as a

@unittest.skipUnless(os.geteuid()==0,"root-only disposable trial fixture")
class Trial(unittest.TestCase):
    baseline="a"*64
    manifest="b"*64
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="mr-viewer-transaction-")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.base=self.root/"base";self.base.mkdir()
        self.runtime=self.root/"state";self.runtime.mkdir(mode=0o700)
        self.plan=self.root/"units";self.plan.mkdir()
        self.drop=self.plan/"viewer.conf"
        release=self.base/("ui-release-"+self.manifest[:16])
        self.bundle=release/"bundle"
        (self.bundle/"dist").mkdir(parents=True)
        (self.bundle/"dist/index.html").write_bytes(b"disposable checked shared UI")
        (release/"proposed-viewer.conf").write_bytes(a.expected_dropin(self.bundle))
        self.events=[]
        self.pre=SimpleNamespace(verify_bundle=lambda *_:None)
        values={"BASE":self.base,"RUNTIME":self.runtime,"DROPIN":self.drop,
                "reviewed_baseline":lambda:(self.pre,self.baseline),
                "old_viewer":lambda *_:None,"check_old_pin":lambda *_:None,"watchers":lambda:{"job":123},
                "arm_rollback":lambda n,h:self.events.append(("arm",n)),
                "system":lambda *args,**kwargs:self.events.append(args),
                "live_viewer":lambda p:self.events.append(("verify",str(p)))}
        self.patch=patch.multiple(a,**values)
        self.patch.start()
        self.addCleanup(self.patch.stop)
    def begin(self):
        return a.begin(self.baseline,self.manifest,self.root/"helper")
    def test_wrong_proof_rollback_and_overlap(self):
        with a.locked():
            trial=self.begin()
            self.assertEqual(self.events[0][0],"arm")
            with self.assertRaises(ValueError):a.confirm(trial["nonce"],"c"*64)
            with self.assertRaises(ValueError):self.begin()
            a.rollback(a.load(trial["nonce"]))
            self.assertFalse(self.drop.exists())
            self.assertEqual(a.load(trial["nonce"])["status"],"rolled-back")
            self.assertIn(("restart",a.VIEWER),self.events)
    def test_confirmed_timer_cannot_revert(self):
        with a.locked():
            trial=self.begin()
            self.assertEqual(a.confirm(trial["nonce"],trial["expected_html_sha256"])["status"],"viewer-activated")
            a.rollback(a.load(trial["nonce"]))
            self.assertTrue(self.drop.exists())
            self.assertEqual(a.load(trial["nonce"])["status"],"confirmed")
    def test_unreviewed_baseline_and_worker_change_rejected(self):
        with a.locked():
            with self.assertRaises(ValueError):a.begin("c"*64,self.manifest,self.root/"helper")
            self.assertEqual(self.events,[])
            with patch.object(a,"watchers",side_effect=[{"job":123},{"job":456}]):
                with self.assertRaises(ValueError):self.begin()
            self.assertFalse(self.drop.exists())
    def test_external_change_preserved(self):
        with a.locked():
            trial=self.begin()
            self.drop.write_text("external")
            with self.assertRaises(ValueError):a.rollback(a.load(trial["nonce"]))
            self.assertEqual(self.drop.read_text(),"external")
    def test_failed_timer_never_updates_viewer(self):
        with a.locked(),patch.object(a,"arm_rollback",side_effect=OSError("test timer failure")):
            with self.assertRaises(OSError):self.begin()
            self.assertFalse(self.drop.exists())
            self.assertEqual(self.events,[])
            self.assertEqual([a.load(p.stem)["status"] for p in self.runtime.glob("*.json")],["rolled-back"])

class StartupEvidence(unittest.TestCase):
    expected=Path("/opt/microrunner/ui-release/example/microrunner")
    def row(self,pid=91,path=None,state="active"):
        path=path or str(self.expected)
        return {"ActiveState":state,"MainPID":str(pid),"ExecStart":"{ path="+path+" ; argv[]=test ; }"}
    def test_waits_for_exec_and_stable_pid(self):
        rows=[self.row(),self.row(),self.row(92),self.row(92)]
        with patch.object(a,"properties",side_effect=rows),patch.object(a,"process_executable",side_effect=[Path("/usr/lib/systemd/systemd"),self.expected,self.expected,self.expected]),patch.object(a.time,"sleep"):
            self.assertEqual(a.live_viewer(self.expected)["MainPID"],"92")
    def test_rejects_overriding_loaded_path_immediately(self):
        with patch.object(a,"properties",return_value=self.row(path="/wrong")),patch.object(a,"process_executable") as probe:
            with self.assertRaisesRegex(ValueError,"Loaded viewer entrypoint differs"):a.live_viewer(self.expected)
            probe.assert_not_called()
    def test_never_accepts_a_stale_or_incorrect_executable(self):
        with patch.object(a,"properties",return_value=self.row()),patch.object(a,"process_executable",return_value=Path("/wrong")),patch.object(a.time,"monotonic",side_effect=[0,13]):
            with self.assertRaisesRegex(ValueError,"startup deadline"):a.live_viewer(self.expected)
    def test_alternate_old_requires_exact_pin(self):
        with self.assertRaisesRegex(ValueError,"requires reviewed SHA256"):a.check_old_pin(a.ALTERNATE_OLD,None)
        with self.assertRaisesRegex(ValueError,"Unreviewed original viewer path"):a.check_old_pin("/wrong","a"*64)
if __name__=="__main__":unittest.main()
