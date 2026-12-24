import hashlib,os,subprocess,tempfile,time,unittest
from pathlib import Path
import viewer_trial_proof as p

class Proof(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="mr-proof-test-");self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.key=self.path/"observer"
        subprocess.run(["ssh-keygen","-q","-t","ed25519","-N","","-f",str(self.key)],check=True)
        self.public=" ".join(self.key.with_suffix(".pub").read_text().split()[:2])
        self.pin=p.pin_public(self.public)
        self.trial=dict(nonce="1"*16,expected_html_sha256="a"*64,expires=int(time.time())+90)
        self.message=p.canonical(self.trial["nonce"],self.trial["expected_html_sha256"],self.trial["expires"])
        self.msg=self.path/"proof";self.msg.write_bytes(self.message)
        subprocess.run(["ssh-keygen","-Y","sign","-f",str(self.key),"-n",p.NAMESPACE,str(self.msg)],
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
        self.signature=self.msg.with_suffix(".sig").read_bytes()
    def test_real_signature_and_exact_nonce(self):
        p.verify_signature(self.public,self.signature,self.message,self.pin)
        with self.assertRaises(PermissionError):
            p.verify_signature(self.public,self.signature,p.canonical("2"*16,"a"*64,self.trial["expires"]),self.pin)
    def test_wrong_html_and_untrusted_key_refused(self):
        with self.assertRaises(PermissionError):
            p.verify_signature(self.public,self.signature,p.canonical("1"*16,"b"*64,self.trial["expires"]),self.pin)
        with self.assertRaises(ValueError):p.verify_signature(self.public,self.signature,self.message,"0"*64)
    def test_expired_and_symlink(self):
        fd=os.open(self.path,os.O_DIRECTORY);self.addCleanup(os.close,fd)
        name="proof-"+self.trial["nonce"]+".sig"
        (self.path/name).symlink_to(self.msg.with_suffix(".sig"))
        with self.assertRaises(OSError):
            p.verify_observation(fd,self.trial,os.getuid(),self.public,self.pin,int(time.time()))
        with self.assertRaises(ValueError):
            p.verify_observation(fd,self.trial,os.getuid(),self.public,self.pin,self.trial["expires"])
    def test_spool_signed_file_and_challenge(self):
        fd=os.open(self.path,os.O_DIRECTORY);self.addCleanup(os.close,fd)
        name="proof-"+self.trial["nonce"]+".sig"
        (self.path/name).write_bytes(self.signature)
        challenge=p.publish_challenge(fd,self.trial)
        self.assertIn(self.trial["nonce"],challenge)
        self.assertEqual(p.verify_observation(fd,self.trial,os.getuid(),self.public,self.pin,int(time.time())),"a"*64)
        with self.assertRaises(FileExistsError):p.publish_challenge(fd,self.trial)
    @unittest.skipUnless(os.geteuid()==0,"disposable root-owned fixture")
    def test_headless_transaction_confirms_only_verified_observation(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        spool=self.path/"spool";spool.mkdir(mode=0o700);os.chown(spool,65534,65534)
        sig=spool/("proof-"+self.trial["nonce"]+".sig");sig.write_bytes(self.signature);os.chown(sig,65534,65534)
        events=[]
        a=SimpleNamespace(locked=nullcontext,begin=lambda *_:self.trial,
                          confirm=lambda n,h:events.append(("confirm",n,h)) or {"status":"confirmed"},
                          load=lambda n:{"nonce":n},rollback=lambda s:events.append(("rollback",s)))
        result=p.run_trial(a,"b"*64,"c"*64,self.path,"old","d"*64,spool,65534,self.public,self.pin)
        self.assertEqual(result["status"],"confirmed")
        self.assertEqual(events,[("confirm",self.trial["nonce"],"a"*64)])
    @unittest.skipUnless(os.geteuid()==0,"disposable root-owned fixture")
    def test_headless_transaction_rolls_back_on_bad_proof(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        spool=self.path/"bad-spool";spool.mkdir(mode=0o700);os.chown(spool,65534,65534)
        sig=spool/("proof-"+self.trial["nonce"]+".sig");sig.write_bytes(b"invalid signature");os.chown(sig,65534,65534)
        events=[]
        a=SimpleNamespace(locked=nullcontext,begin=lambda *_:self.trial,
                          confirm=lambda n,h:events.append("confirm"),
                          load=lambda n:{"nonce":n},rollback=lambda s:events.append("rollback"))
        with self.assertRaises(ValueError):
            p.run_trial(a,"b"*64,"c"*64,self.path,"old","d"*64,spool,65534,self.public,self.pin)
        self.assertEqual(events,["rollback"])
if __name__=="__main__":unittest.main()
