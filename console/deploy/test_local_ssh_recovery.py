import tempfile,subprocess,time,unittest
from pathlib import Path
import local_ssh_recovery as sut

class SSH(unittest.TestCase):
    def test_actual_ed25519_signature_and_restricted_policy(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);key=p/"key"
            subprocess.run(["/usr/bin/ssh-keygen","-q","-t","ed25519","-N","","-f",str(key)],check=True)
            public=" ".join((p/"key.pub").read_text().split()[:2])
            worker="a"*32;nonce="x"*43;address="192.168.18.16";now=int(time.time());expires=now+200
            message=sut.challenge(worker,nonce,address,expires)
            proc=subprocess.run(["/usr/bin/ssh-keygen","-Y","sign","-f",str(key),"-n",sut.NAMESPACE],input=message,capture_output=True,check=True)
            value,pin=sut.verify_public_operation(public,proc.stdout,worker,nonce,address,expires,now)
            self.assertEqual(value,public);self.assertTrue(pin.startswith("SHA256:"))
            with self.assertRaises(PermissionError):sut.verify_public_operation(public,proc.stdout,worker,"y"*43,address,expires,now)
            with self.assertRaises(ValueError):sut.verify_public_operation(public,proc.stdout,worker,nonce,address,expires,expires)
            line=sut.authorized_line(public,address,"192.168.18.0/24",now+86400,now)
            self.assertIn('from="192.168.18.0/24",restrict,pty,expiry-time="',line)
            self.assertTrue(line.endswith(public+"\n"))
            for bad in ('command="id" '+public,public+" comment",public+"\n",public.replace("ssh-ed25519","ssh-rsa")):
                with self.assertRaises(ValueError):sut.ssh_public(bad)
    def test_independent_listener_never_weakens_existing_ssh(self):
        c=sut.config("192.168.18.16","192.168.18.0/24")
        for line in ("Port 18822","ListenAddress 192.168.18.16","PermitRootLogin no","PasswordAuthentication no","AuthenticationMethods publickey","AllowUsers mr-admin","AllowTcpForwarding no","AuthorizedKeysFile /etc/microrunner/ssh-recovery/authorized_keys"):
            self.assertIn(line+"\n",c)
        for address,subnet in (("8.8.8.8","8.8.8.0/24"),("192.168.18.16","0.0.0.0/0"),("192.168.18.16","192.168.19.0/24")):
            with self.assertRaises(ValueError):sut.config(address,subnet)

    def test_one_time_qr_session_pins_exact_host_and_key(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization
        from test_lab_local_admin_pairing import cert
        ca_key=ec.generate_private_key(ec.SECP256R1());ca=cert(ca_key,None,ca_key,"SSH disposable server CA")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);client=p/"client";host=p/"host";other=p/"other"
            for key in (client,host,other):
                subprocess.run(["/usr/bin/ssh-keygen","-q","-t","ed25519","-N","","-f",str(key)],check=True)
            pub=lambda key:" ".join(Path(str(key)+".pub").read_text().split()[:2])
            calls=[]
            now=int(time.time())
            s=sut.SshPairingSession("a"*32,"192.168.18.16",ca.public_bytes(serialization.Encoding.DER),"192.168.18.0/24",lambda w,n:w=="a"*32,lambda *a:calls.append(a) or pub(host),lambda:now)
            self.assertTrue(s.payload().startswith("MRSSH1\n"))
            inv=s.invitation
            def request(key):
                proof=subprocess.run(["/usr/bin/ssh-keygen","-Y","sign","-f",str(key),"-n",sut.NAMESPACE],input=sut.challenge(inv.worker,inv.token,inv.address,inv.expires),capture_output=True,check=True).stdout.decode("ascii")
                return {"worker":inv.worker,"token":inv.token,"public_key":pub(key),"signature":proof}
            r=request(client)
            with self.assertRaises(PermissionError):s.redeem({**r,"token":"y"*43})
            result=s.redeem(r)
            self.assertEqual(result["host_key"],pub(host))
            self.assertEqual(result["host_fingerprint"],sut.ssh_public(pub(host))[1])
            self.assertEqual(result,s.redeem(r));self.assertEqual(len(calls),1)
            with self.assertRaises(PermissionError):s.redeem(request(other))
            self.assertEqual(len(calls),1)
            s.close()
            with self.assertRaises(PermissionError):s.redeem(r)

if __name__=="__main__":unittest.main()
