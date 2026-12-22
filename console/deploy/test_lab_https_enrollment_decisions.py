from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import base64
import importlib.util
import sys
import tempfile
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

source = Path(__file__).resolve().with_name("lab_https_enrollment_decisions.py")
spec = importlib.util.spec_from_file_location("lab_https_enrollment_decisions", source)
lab = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lab
spec.loader.exec_module(lab)


def public_request():
    key = ec.generate_private_key(ec.SECP256R1())
    req = x509.CertificateSigningRequestBuilder().subject_name(x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "disposable-browser-fixture")]))
    return req.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


def break_signature(pem):
    lines = pem.splitlines()
    data = base64.b64decode(b"".join(lines[1:-1]))
    return lines[0]+b"\n"+base64.encodebytes(data[:-1]+bytes([data[-1]^1]))+lines[-1]+b"\n"


class LabTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.now = 1000
        self.peer = object()
        self.session = lab.LocalSession(1234, "auth-local-logon", "auth-admin-1", 1500)
        self.store = lab.LabDecisions(self.directory, "worker-a",
            lambda context: self.session if context is self.peer else None,
            clock=lambda: self.now)
        self.pem = public_request()

    def test_signature_and_bounded_public_payload(self):
        der, fp = lab.verify_public_request(self.pem)
        self.assertGreater(len(der), 0)
        self.assertEqual(len(fp), 64)
        for item in (break_signature(self.pem), self.pem * 2, self.pem+b"PRIVATE KEY",
                     b"X"*16385):
            with self.assertRaises(ValueError):
                lab.verify_public_request(item)

    def test_never_authorizes_kiosk_claim_or_other_worker(self):
        with self.assertRaises(PermissionError):
            self.store.review({"uid":1234,"authorized":True}, "worker-a", self.pem)
        with self.assertRaises(PermissionError):
            self.store.review(self.peer, "worker-b", self.pem)
        with self.assertRaises(ValueError):
            lab.LabDecisions(self.directory, "worker-b", lambda _: self.session)

    def test_pins_fingerprint_peer_and_fresh_one_time_authorization(self):
        reviewed = self.store.review(self.peer, "worker-a", self.pem)
        with self.assertRaises(PermissionError):
            self.store.approve(self.peer, **dict(reviewed, csr_fingerprint="ab"*32))
        previous = self.session
        for replacement in (replace(previous, uid=1235), replace(previous,logon_id="other-login"),
                            replace(previous,authorization_id="other-auth"), None):
            self.session = replacement
            with self.assertRaises(PermissionError):
                self.store.approve(self.peer, **reviewed)
        self.session = previous
        result = self.store.approve(self.peer, **reviewed)
        self.assertEqual(result["state"],"lab_approved_not_issued")
        self.assertNotIn("public_certificate_pem",result)
        with self.assertRaises(PermissionError):
            self.store.approve(self.peer, **reviewed)

    def test_review_expiry_and_admin_expiry(self):
        reviewed = self.store.review(self.peer,"worker-a",self.pem)
        self.now += 120
        with self.assertRaises(PermissionError):
            self.store.approve(self.peer, **reviewed)
        self.session = replace(self.session, valid_until=self.now+1)
        reviewed = self.store.review(self.peer,"worker-a",self.pem)
        self.now += 1
        with self.assertRaises(PermissionError):
            self.store.approve(self.peer, **reviewed)

    def test_concurrent_double_approval(self):
        reviewed = self.store.review(self.peer,"worker-a",self.pem)
        def one(_):
            try:
                return self.store.approve(self.peer,**reviewed)["state"]
            except PermissionError:
                return "denied"
        with ThreadPoolExecutor(max_workers=4) as pool:
            result = list(pool.map(one, range(4)))
        self.assertEqual(result.count("lab_approved_not_issued"),1)
        self.assertEqual(result.count("denied"),3)

    def test_untrusted_storage_rejected(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            root.chmod(0o755)
            with self.assertRaises(ValueError):
                lab.LabDecisions(root,"worker-a",lambda _: self.session)
            root.chmod(0o700)
            (root/"enrollment-decisions.sqlite").symlink_to(self.store.path)
            with self.assertRaises(ValueError):
                lab.LabDecisions(root,"worker-a",lambda _: self.session)


if __name__ == "__main__":
    unittest.main()
