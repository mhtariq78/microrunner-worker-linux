import importlib.util
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import unittest

spec=importlib.util.spec_from_file_location("control",Path(__file__).with_name("debian-worker-control.py"))
control=importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)


class StopAfter:
    def __init__(self,count):
        self.count,self.delays=count,[]
    def is_set(self):
        return len(self.delays)>=self.count
    def wait(self,delay):
        self.delays.append(delay)
        return self.is_set()


class DebianWorkerControl(unittest.TestCase):
    def test_continuous_health_fail_recover_and_no_heartbeat_spam(self):
        stop=StopAfter(7)
        scripted=iter(("checking","checking",OSError(),OSError(),"checking","checking","checking"))
        logs=[]
        def update():
            item=next(scripted)
            if isinstance(item,Exception):
                raise item
            return item
        control.supervise(update,stop,logs.append)
        self.assertEqual([20,20,40,60,20,20,20],stop.delays)
        self.assertEqual(["kamaji_checking_dispatch_off","kamaji_unavailable_dispatch_off",
                          "kamaji_checking_dispatch_off"],logs)

    def test_reuses_approved_identity_only_and_releases_lock(self):
        public=b"protected fixture"
        identity=sha256(public).hexdigest()[:32]
        state=dict(worker_id=identity,credential="fixture")
        seen=[]
        @contextmanager
        def locked():
            seen.append("locked")
            try:
                yield
            finally:
                seen.append("unlocked")
        key=SimpleNamespace(public_key=lambda:SimpleNamespace(public_bytes_raw=lambda:public))
        storage=SimpleNamespace(locked=locked,session=lambda:dict(state),key=lambda:key)
        def heartbeat(s,net):
            seen.append(s["worker_id"])
            return "checking"
        self.assertEqual("checking",control.step(storage,None,heartbeat))
        self.assertEqual("checking",control.step(storage,None,heartbeat))
        self.assertEqual(["locked",identity,"unlocked"]*2,seen)
        state["worker_id"]="different"
        with self.assertRaisesRegex(ValueError,"does not match"):
            control.step(storage,None,heartbeat)
        self.assertEqual(["locked","unlocked"],seen[-2:])

    def test_pending_enrollment_never_calls_kamaji(self):
        from contextlib import nullcontext
        storage=SimpleNamespace(locked=nullcontext,session=lambda:{"worker_id":"test","pending":"test"})
        with self.assertRaisesRegex(ValueError,"previously approved"):
            control.step(storage,None,lambda *_:self.fail("Pending Worker sent heartbeat"))


if __name__=="__main__":
    unittest.main()
