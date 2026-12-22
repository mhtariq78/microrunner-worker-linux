"""Tests for disabled-only account runtime dependency preparation."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import runpy
import unittest
from unittest.mock import patch

sut=runpy.run_path(str(Path(__file__).with_name("prepare-debian-batch-user-runtime.py")))
g=sut["apply"].__globals__


class RuntimeDependency(unittest.TestCase):
    def test_uid_derived_not_pinned(self):
        for uid in (984,1234,2000):
            self.assertEqual(sut["unit_text"](uid),
                f"[Unit]\nRequires=user@{uid}.service\nAfter=user@{uid}.service\n".encode())
        for uid in (0,-1,2**32-1,True,"984"):
            with self.assertRaises(ValueError):
                sut["unit_text"](uid)

    def test_dispatched_or_authorized_unit_refused(self):
        for enabled,active,auth in (("enabled","inactive",False),("disabled","active",False),
                                     ("disabled","inactive",True)):
            def cmd(*argv,**kwargs):
                return (0,enabled if argv[1]=="is-enabled" else active)
            with patch.dict(g,{"command":cmd}),patch("os.path.lexists",return_value=auth):
                with self.assertRaises(RuntimeError):
                    sut["assert_disabled"]()

    def test_exact_account_and_binary_plan(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            exe=root/"binary"; exe.write_bytes(b"fixture")
            unit=root/"unit"; unit.write_text("User=mr-vps-preview\n")
            overrides={"BIN":exe,"BUILD":sha256(b"fixture").hexdigest(),"UNIT_FILE":unit,
                        "ROOT":root,"UNIT_DIR":root/"dropdir","DROP":root/"dropdir"/"10-user-runtime.conf",
                        "trusted":lambda *a,**kw:None,"assert_disabled":lambda:None}
            account=SimpleNamespace(pw_uid=1234,pw_gid=1234,pw_shell="/usr/sbin/nologin")
            with patch.dict(g,overrides),patch("os.geteuid",return_value=0),patch("pwd.getpwnam",return_value=account):
                self.assertEqual((1234,sut["unit_text"](1234)),sut["plan"]())
                exe.write_bytes(b"tamper")
                with self.assertRaises(ValueError):
                    sut["plan"]()

    def test_apply_never_enables_or_starts_and_rolls_back(self):
        for success in (True,False):
            with TemporaryDirectory() as tmp:
                folder=Path(tmp)/"dropdir"; drop=folder/"10-user-runtime.conf"
                calls=[]; uid=1234; raw=sut["unit_text"](uid)
                def cmd(*argv,**kw):
                    calls.append(argv)
                    if argv[1]=="show":
                        return 0, f"user@{uid}.service" if success else "wrong.service"
                    return 0,""
                with patch.dict(g,{"UNIT_DIR":folder,"DROP":drop,"plan":lambda:(uid,raw),
                                  "trusted":lambda *a,**kw:None,"assert_disabled":lambda:None,
                                  "command":cmd}):
                    if success:
                        sut["apply"]()
                        self.assertEqual(raw,drop.read_bytes())
                    else:
                        with self.assertRaises(RuntimeError):
                            sut["apply"]()
                        self.assertFalse(drop.exists())
                    self.assertFalse(any(c[1] in ("enable","start","restart") for c in calls))


if __name__=="__main__":
    unittest.main()