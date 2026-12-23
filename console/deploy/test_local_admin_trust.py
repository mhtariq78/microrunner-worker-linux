import os,tempfile,time,unittest,json
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
from test_lab_local_admin_pairing import cert
from local_admin_trust import Store

class Trust(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        key=ec.generate_private_key(ec.SECP256R1());self.legacy=cert(key,None,key,"Existing operator CA")
        self.ca=self.legacy.public_bytes(serialization.Encoding.PEM)
        self.pin="1"*64
        (self.root/"operator-ca.pem").write_bytes(self.ca);(self.root/"operator-pins").write_bytes((self.pin+"\n").encode())
        self.restarts=[];self.fail=False
        def restart():
            self.restarts.append(True)
            if self.fail:self.fail=False;raise RuntimeError("simulated viewer failure")
        self.store=Store(self.root,os.geteuid(),restart);self.now=int(time.time())
    def csr(self):
        k=ec.generate_private_key(ec.SECP256R1())
        return x509.CertificateSigningRequestBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Device")])).sign(k,hashes.SHA256()).public_bytes(serialization.Encoding.DER)
    def test_new_pair_preserves_legacy_and_revoke_only_managed(self):
        issued=self.store.issue(self.csr(),self.now)
        pin=issued.fingerprint(hashes.SHA256()).hex()
        self.assertEqual(issued.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value,x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]))
        self.assertTrue((self.root/"operator-ca.pem").read_bytes().startswith(self.ca))
        self.assertEqual((self.root/"operator-pins").read_text().splitlines(),[self.pin,pin])
        self.assertEqual((self.root/"pairing-issuer.private.pem").stat().st_mode&0o777,0o600)
        self.assertRaises(ValueError,self.store.revoke,self.pin[:12])
        self.store.revoke(pin[:12]);self.assertEqual((self.root/"operator-pins").read_text().splitlines(),[self.pin])
        self.assertEqual(json.loads((self.root/"managed-admin-devices.json").read_text())[pin]["state"],"revoked")
    def test_explicit_admin_and_default_viewer_roles_are_distinct(self):
        one=self.store.issue(self.csr(),self.now);two=self.store.issue(self.csr(),self.now,"admin")
        data=json.loads((self.root/"managed-admin-devices.json").read_text())
        self.assertEqual(data[one.fingerprint(hashes.SHA256()).hex()]["role"],"viewer")
        self.assertEqual(data[two.fingerprint(hashes.SHA256()).hex()]["role"],"admin")
        self.assertRaises(ValueError,self.store.issue,self.csr(),self.now,"root")
    def test_failed_viewer_restart_restores_prior_exact_bytes(self):
        self.fail=True
        self.assertRaises(RuntimeError,self.store.issue,self.csr(),self.now)
        self.assertEqual((self.root/"operator-ca.pem").read_bytes(),self.ca)
        self.assertEqual((self.root/"operator-pins").read_bytes(),(self.pin+"\n").encode())
        self.assertFalse((self.root/"managed-admin-devices.json").exists())
        self.assertEqual(len(self.restarts),2)
    def test_untrusted_pin_list_fails_without_restart(self):
        (self.root/"operator-pins").write_text(self.pin+"\n"+self.pin+"\n")
        with self.assertRaises(ValueError):self.store.issue(self.csr(),self.now)
        self.assertEqual(self.restarts,[])
if __name__=="__main__":unittest.main()
