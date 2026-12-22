import copy
import json
import runpy
import unittest
from pathlib import Path
from cryptography.exceptions import InvalidSignature

HERE=Path(__file__).resolve().parent
api=runpy.run_path(str(HERE/"debian-batch-release-import.py"))
fixture=json.loads((HERE.parent/"agent/src/batch_release_manifest_fixture.json").read_bytes())
pins={"schema":2,**{k:fixture[k] for k in ("worker","build","operator","qualifier")},
      "kamaji":fixture["kamaji_public"],"approved_scopes":fixture["allowed"]}
envelope=json.loads(fixture["envelope"])
encode=api["canonical"]

class ImportRelease(unittest.TestCase):
    def verify(self,p=None,e=None,now=None):
        return api["verify"](encode(pins if p is None else p),encode(envelope if e is None else e),fixture["now"] if now is None else now)

    def test_cross_language_fixture(self):
        p,e,r=self.verify()
        self.assertEqual(p,pins)
        self.assertEqual(r["scopes"],pins["approved_scopes"])
        self.assertEqual(e,envelope)

    def test_locally_pinned_operator(self):
        p=copy.deepcopy(pins);p["operator"]="ab"*32
        with self.assertRaises(InvalidSignature):self.verify(p=p)

    def test_distinct_signers(self):
        p=copy.deepcopy(pins);p["operator"]=p["qualifier"]
        with self.assertRaises(ValueError):self.verify(p=p)

    def test_worker_identity(self):
        p=copy.deepcopy(pins);p["worker"]="11"*16
        with self.assertRaises(ValueError):self.verify(p=p)

    def test_wrong_build(self):
        p=copy.deepcopy(pins);p["build"]="ff"*32
        with self.assertRaises(ValueError):self.verify(p=p)

    def test_expired(self):
        r=json.loads(envelope["record"])
        with self.assertRaises(ValueError):self.verify(now=r["expires_at"])

    def test_scope_set_cannot_drop(self):
        p=copy.deepcopy(pins);p["approved_scopes"].pop()
        with self.assertRaises(ValueError):self.verify(p=p)

    def test_scope_limits_must_match(self):
        p=copy.deepcopy(pins);p["approved_scopes"][0]["memory_mib"]+=1
        with self.assertRaises(ValueError):self.verify(p=p)

    def test_duplicate_fields(self):
        with self.assertRaises(ValueError):api["verify"](b'{"schema":2,"schema":2}',encode(envelope),fixture["now"])

    def test_no_extra_signature(self):
        e=dict(envelope);e["extra"]="not allowed"
        with self.assertRaises(ValueError):self.verify(e=e)

    def test_signature_tampering(self):
        e=dict(envelope);e["qualification"]="00"*64
        with self.assertRaises(InvalidSignature):self.verify(e=e)

if __name__=="__main__":unittest.main()
