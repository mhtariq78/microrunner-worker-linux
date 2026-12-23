import hashlib, os, shutil, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import prepare_debian_ui_controls as prep
from preflight_debian_shared_ui import file_info

@unittest.skipUnless(os.geteuid()==0,"isolated root fixture")
class PrepareControls(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.root=self.base/"root"; self.root.mkdir()
        self.bundle=self.base/"bundle"; self.bundle.mkdir()
        self.back=self.base/"backup"; self.back.mkdir(mode=0o700)
        for n in (prep.LIB,prep.UNITS,"/etc/microrunner"):
            prep.p(self.root,n).mkdir(parents=True,mode=0o755)
        repo=Path(__file__).resolve().parent.parent
        for dest,(src,_) in prep.TARGETS.items():
            path=self.bundle/src;path.parent.mkdir(parents=True,exist_ok=True)
            name=Path(src).name
            if name.endswith(".whl"):
                wheel=Path(os.environ["MR_TEST_QR_WHEEL"])
                shutil.copyfile(wheel,path)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),prep.QR_WHEEL_SHA256)
            else:
                source=repo/"console"/"deploy"/name
                if not source.exists():source=repo/"tools"/name
                path.write_bytes(source.read_bytes().replace(b"\r\n",b"\n"))
            path.chmod(0o644)
        for f in ("microrunner","microrunner-linux-desktop","dist/index.html","BUILD_IDENTITY"):
            path=self.bundle/f;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b"fixture")
        self.manifest=self.rehash()
        self.existing=prep.p(self.root,prep.LIB+"/kamaji-ui-enroll.py")
        self.existing.write_bytes(b"previous reviewed fixture")
    def rehash(self):
        out=self.bundle/"SHA256SUMS"
        lines=[f"{hashlib.sha256(p.read_bytes()).hexdigest()}  ./{p.relative_to(self.bundle).as_posix()}" for p in sorted(self.bundle.rglob("*")) if p.is_file() and p!=out]
        out.write_text("\n".join(lines)+"\n")
        return hashlib.sha256(out.read_bytes()).hexdigest()
    def plan(self,profile="preview"):return prep.plan(self.bundle,self.manifest,profile,self.root)
    def apply(self,digest,profile="preview"):
        return prep.prepare(self.bundle,self.manifest,profile,digest,self.root,self.back)
    def test_preview_prepares_no_services(self):
        records,_,_,digest=self.plan()
        self.assertIn(b"--profile preview",records[prep.UNITS+"/microrunner-ui-evidence.service"]["raw"])
        self.assertEqual(self.existing.read_bytes(),b"previous reviewed fixture")
        result=self.apply(digest)
        self.assertFalse(result["services_changed"])
        self.assertEqual(result["status"],"prepared-not-active")
        for dest,item in records.items():
            self.assertEqual(file_info(prep.p(self.root,dest),contents=True)["sha256"],item["new_sha256"])
        self.assertEqual((self.back/("ui-controls-backup-"+self.manifest[:16])/"files"/self.existing.relative_to(self.root)).read_bytes(),b"previous reviewed fixture")
    def test_standard(self):
        records,_,_,digest=self.plan("standard")
        self.assertIn(b"kamaji-ui-enroll.py standard native",records[prep.UNITS+"/microrunner-kamaji-enroll-native@.service"]["raw"])
        self.assertIn(b"remote-admin-broker.py standard",records[prep.UNITS+"/microrunner-remote-admin@.service"]["raw"])
        self.assertIn(b"--profile production",records[prep.UNITS+"/microrunner-ui-evidence.service"]["raw"])
        self.apply(digest,"standard")
    def test_stale_baseline_and_symlink(self):
        _,_,_,digest=self.plan()
        self.existing.write_bytes(b"changed")
        with self.assertRaises(ValueError):self.apply(digest)
        self.existing.unlink();self.existing.symlink_to(self.base/"missing")
        with self.assertRaises(ValueError):self.plan()
    def test_quiescence_rejects_active_ui_socket(self):
        from subprocess import CompletedProcess
        with patch.object(prep.subprocess,"run",return_value=CompletedProcess([],0,"microrunner-remote-admin.socket loaded active listening test\\n","")):
            with self.assertRaisesRegex(ValueError,"currently active"):prep.require_quiescence()
    def test_reject_substituted_wheel(self):
        (self.bundle/"staged/qrcode-8.2-py3-none-any.whl").write_bytes(b"tampered fixture")
        self.manifest=self.rehash()
        with self.assertRaisesRegex(ValueError,"Unreviewed QR wheel"):self.plan()
    def test_explicit_rollback_preserves_new_directory_data(self):
        _,_,_,digest=self.plan()
        self.apply(digest)
        data=prep.p(self.root,prep.ROOT_DIRS[0])/"newly-created-config"
        data.write_bytes(b"preserve")
        result=prep.rollback_prepared(self.bundle,self.manifest,"preview",digest,self.root,self.back)
        self.assertEqual(result["status"],"rolled-back")
        self.assertEqual(data.read_bytes(),b"preserve")
        self.assertEqual(self.existing.read_bytes(),b"previous reviewed fixture")
        self.assertFalse(prep.p(self.root,prep.LIB+"/vendor").exists())
        self.assertEqual(prep.rollback_prepared(self.bundle,self.manifest,"preview",digest,self.root,self.back)["status"],"rolled-back")
    def test_explicit_rollback_rejects_concurrent_change_before_mutation(self):
        _,_,_,digest=self.plan()
        self.apply(digest)
        before=self.existing.read_bytes()
        target=prep.p(self.root,prep.UNITS+"/microrunner-remote-admin.socket")
        target.write_bytes(b"new unrelated change")
        with self.assertRaisesRegex(ValueError,"Concurrent rollback file change"):
            prep.rollback_prepared(self.bundle,self.manifest,"preview",digest,self.root,self.back)
        self.assertEqual(self.existing.read_bytes(),before)
        self.assertEqual(target.read_bytes(),b"new unrelated change")
    def test_rollback_after_atomic_write(self):
        _,_,_,digest=self.plan()
        original=prep.atomic
        target=prep.p(self.root,prep.UNITS+"/microrunner-remote-admin.socket")
        def fault(path,*args):
            original(path,*args)
            if path==target:raise OSError("injected post-replace failure")
        with patch.object(prep,"atomic",fault):
            with self.assertRaises(OSError):self.apply(digest)
        self.assertEqual(self.existing.read_bytes(),b"previous reviewed fixture")
        self.assertFalse(target.exists())
        self.assertFalse(prep.p(self.root,prep.LIB+"/vendor").exists())
if __name__=="__main__":unittest.main()
