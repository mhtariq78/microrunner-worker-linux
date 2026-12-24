import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import replace
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

P=Path(__file__).with_name("tiny-linux-session-policy.py")
S=importlib.util.spec_from_file_location("tiny_session_policy",P)
M=importlib.util.module_from_spec(S)
sys.modules[S.name]=M
S.loader.exec_module(M)
KEY=Ed25519PrivateKey.generate()
PUB=KEY.public_key().public_bytes_raw()
E=M.Expected("a"*32,"b"*64,"c"*64,"d"*32,4000,4000,99,130,99,True,True,True,True)


def wire(**changes):
    facts=dict(worker=E.worker,build=E.build,session="e"*32,service=M.SERVICE,
               release=E.release,route=M.ROUTE,route_id=E.route_id,issued=99,expires=1899)
    facts.update(changes)
    return json.dumps({"facts":facts,"signature":KEY.sign(M.canonical(facts)).hex()}).encode()


class Policy(unittest.TestCase):
    def test_exact_existing_domain_and_tuple(self):
        f=json.loads(wire())["facts"]
        expected=b"microrunner-session-lease-v1\0"+json.dumps(
            ["live",*(f[k] for k in M.FIELDS)],separators=(",",":")).encode()
        self.assertEqual(M.canonical(f),expected)
        self.assertEqual(M.verify(wire(),PUB,E,100).session,"e"*32)

    def test_wrong_route_release_service_and_stale_denied(self):
        for changes in (dict(route="debian-static:/internal/v1/sites"),dict(service="static-web-hosting-v2"),
                        dict(worker="f"*32),dict(build="f"*64),dict(expires=1900),
                        dict(issued=70),dict(release="f"*64)):
            with self.assertRaises(ValueError):
                M.verify(wire(**changes),PUB,E,100)
        for expected in (replace(E,agreement=False),replace(E,kvm_only=False),
                         replace(E,capacity_ok=False),replace(E,route_verified=69),
                         replace(E,credential_until=101)):
            with self.assertRaises(ValueError):
                M.verify(wire(),PUB,expected,100)

    def test_signature_tamper(self):
        env=json.loads(wire());env["facts"]["session"]="f"*32
        with self.assertRaises(Exception):
            M.verify(json.dumps(env).encode(),PUB,E,100)

    @unittest.skipUnless(os.name=="posix" and os.geteuid()!=0,"dedicated nonroot")
    def test_custody_replay_restart_and_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"session.sqlite"
            ledger=M.Ledger(path); lease=M.verify(wire(),PUB,E,100)
            ledger.reserve(wire(),PUB,E,100)
            with self.assertRaises(RuntimeError):
                ledger.reserve(wire(session="f"*32),PUB,E,100)
            ledger.mark_running(lease.session,100)
            self.assertIsNone(ledger.stop_required(E,101))
            self.assertIsNone(ledger.stop_required(replace(E,capacity_ok=False),101))
            self.assertEqual(ledger.stop_required(replace(E,agreement=False),101),lease.session)
            self.assertEqual(M.Ledger(path).stop_required(E,102,recovering=True),lease.session)
            with self.assertRaises(RuntimeError):
                ledger.closed(lease.session,cleanup_confirmed=False)
            ledger.closed(lease.session,cleanup_confirmed=True)
            with self.assertRaises(sqlite3.IntegrityError):
                ledger.reserve(wire(),PUB,E,102)
            ledger.reserve(wire(session="f"*32),PUB,E,102)


if __name__=="__main__":
    unittest.main()
