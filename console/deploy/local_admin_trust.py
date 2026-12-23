"""Protected per-device HTTPS trust update with viewer-only restart and rollback.

Review module, no imports from job/lease/Worker identity stores. The caller is
an explicitly authorized local console adapter. Never mount as a browser API.
"""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID,NameOID

HEX=re.compile(r"[a-f0-9]{64}")
MAX=65536
class Store:
    def __init__(self,root,owner,restart_viewer):
        self.root=Path(root);self.owner=owner;self.restart=restart_viewer
        info=self.root.lstat()
        if not self.root.is_absolute() or self.root.resolve(strict=True)!=self.root or not stat.S_ISDIR(info.st_mode) or info.st_uid!=owner or info.st_mode&0o022:
            raise ValueError("Unexpected protected HTTPS directory")
    def snapshot(self,name,missing=False):
        p=self.root/name
        try:fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
        except FileNotFoundError:
            if missing:return None
            raise
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=self.owner or st.st_mode&0o022 or st.st_nlink!=1 or st.st_size>MAX:
                raise ValueError("Unsafe trust file")
            if name=="pairing-issuer.private.pem" and stat.S_IMODE(st.st_mode)!=0o600:
                raise ValueError("Issuer key must be private")
            raw=f.read(MAX+1)
            if len(raw)!=st.st_size:raise ValueError("Trust file changed")
        return raw,(st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode))
    @contextmanager
    def locked(self):
        fd=os.open(self.root/"admin-pairing.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=self.owner or st.st_nlink!=1 or stat.S_IMODE(st.st_mode)!=0o600:
                raise ValueError("Invalid local pairing lock")
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
        finally:os.close(fd)
    def write(self,name,raw,meta):
        fd,tmp=tempfile.mkstemp(prefix=".mr-pair-",dir=self.root)
        try:
            with os.fdopen(fd,"wb") as f:
                f.write(raw);os.fchown(f.fileno(),meta[0],meta[1]);os.fchmod(f.fileno(),meta[2]);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.root/name)
            d=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(d)
            finally:os.close(d)
        finally:
            try:os.unlink(tmp)
            except FileNotFoundError:pass
    def read_state(self):
        ca=self.snapshot("operator-ca.pem");pins=self.snapshot("operator-pins");registry=self.snapshot("managed-admin-devices.json",True)
        # Reject anything other than complete public certs; do not touch old CA bytes.
        if b"PRIVATE KEY" in ca[0] or not x509.load_pem_x509_certificates(ca[0]):raise ValueError("Invalid operator CA")
        entries=pins[0].decode("ascii").splitlines()
        if not 1<=len(entries)<=16 or len(set(entries))!=len(entries) or any(not HEX.fullmatch(x) for x in entries):
            raise ValueError("Invalid prior approved pins")
        devices=json.loads(registry[0]) if registry else {}
        if type(devices) is not dict or len(devices)>64 or any(not HEX.fullmatch(k) or type(v) is not dict or set(v) not in ({"created","expires","state"},{"created","expires","state","role"}) or v.get("role","viewer") not in ("viewer","admin") or v["state"] not in ("active","revoked") or any(type(v[t]) is not int for t in ("created","expires")) for k,v in devices.items()):
            raise ValueError("Invalid managed devices")
        if any((k in entries)!=(v["state"]=="active") for k,v in devices.items()):
            raise ValueError("Managed registry and pins differ; reconcile at local console")
        return {"operator-ca.pem":ca,"operator-pins":pins,"managed-admin-devices.json":registry},entries,devices
    def issuer(self,now):
        old=self.snapshot("pairing-issuer.private.pem",True)
        if old:
            end=b"-----END PRIVATE KEY-----"
            if old[0].count(end)!=1:raise ValueError("Invalid protected issuer")
            pem,cert=old[0].split(end,1)
            key=serialization.load_pem_private_key(pem+end+b"\n",password=None)
            issuer=x509.load_pem_x509_certificate(cert.lstrip())
        else:
            key=ec.generate_private_key(ec.SECP256R1())
            name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"MicroRunner dedicated local Admin issuer")])
            t=datetime.fromtimestamp(now,timezone.utc)
            issuer=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(t-timedelta(minutes=1))
              .not_valid_after(t+timedelta(days=730)).add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,data_encipherment=False,
                 key_agreement=False,key_cert_sign=True,crl_sign=True,encipher_only=False,decipher_only=False),critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),critical=False)
              .sign(key,hashes.SHA256()))
            raw=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())+issuer.public_bytes(serialization.Encoding.PEM)
            self.write("pairing-issuer.private.pem",raw,(self.owner,os.getegid(),0o600))
        public=lambda k:k.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        if not isinstance(key,ec.EllipticCurvePrivateKey) or not isinstance(key.curve,ec.SECP256R1) or public(key.public_key())!=public(issuer.public_key()):
            raise ValueError("Issuer key mismatch")
        basic=issuer.extensions.get_extension_for_class(x509.BasicConstraints).value
        issuer.verify_directly_issued_by(issuer)
        if not basic.ca or basic.path_length!=0 or issuer.not_valid_before_utc.timestamp()>now or issuer.not_valid_after_utc.timestamp()<=now+600:
            raise ValueError("Local issuer expired; deliberate offline rotation required")
        return key,issuer
    def apply(self,old,new):
        for name,before in old.items():
            if self.snapshot(name,before is None)!=before:raise ValueError("Local trust changed")
        changed=[]
        try:
            for name,raw in new.items():
                meta=old[name][1] if old[name] else (self.owner,os.getegid(),0o600)
                # Record intention before write: fsync can fail after atomic replace.
                changed.append(name);self.write(name,raw,meta)
            self.restart()
        except Exception as original:
            try:
                for name in reversed(changed):
                    previous=old[name]
                    current=self.snapshot(name,True)
                    if current==previous:continue
                    if current is None or current[0]!=new[name]:raise ValueError("Trust changed during rollback")
                    if previous is None:(self.root/name).unlink()
                    else:self.write(name,*previous)
                self.restart()
            except Exception as rollback:
                raise RuntimeError("Viewer trust rollback not verified; use local console") from rollback
            raise RuntimeError("Viewer rejected trust update; previous access restored") from original
    def issue(self,der,now,role="viewer",return_issuer=False):
        if role not in ("viewer","admin"):raise ValueError("Invalid explicit device role")
        with self.locked():
            old,pins,devices=self.read_state()
            if len(pins)>=16 or len(devices)>=64:raise ValueError("Device limit reached; revoke an old managed device first")
            req=x509.load_der_x509_csr(der)
            pub=req.public_key()
            if not req.is_signature_valid or not isinstance(pub,ec.EllipticCurvePublicKey) or not isinstance(pub.curve,ec.SECP256R1):raise ValueError("Invalid P256 public request")
            key,issuer=self.issuer(now)
            t=datetime.fromtimestamp(now,timezone.utc)
            end=min(issuer.not_valid_after_utc,t+timedelta(days=30))
            fingerprint=hashes.Hash(hashes.SHA256());fingerprint.update(der)
            name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"MicroRunner Admin "+fingerprint.finalize().hex()[:16])])
            cert=(x509.CertificateBuilder().subject_name(name).issuer_name(issuer.subject).public_key(pub)
              .serial_number(x509.random_serial_number()).not_valid_before(t-timedelta(seconds=30)).not_valid_after(end)
              .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,data_encipherment=False,
                   key_agreement=False,key_cert_sign=False,crl_sign=False,encipher_only=False,decipher_only=False),critical=True)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]),critical=False)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(pub),critical=False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),critical=False)
              .sign(key,hashes.SHA256()))
            pin=cert.fingerprint(hashes.SHA256()).hex()
            if pin in pins or pin in devices:raise ValueError("Duplicate device")
            issuer_pem=issuer.public_bytes(serialization.Encoding.PEM)
            bundle=old["operator-ca.pem"][0]
            if all(c.fingerprint(hashes.SHA256())!=issuer.fingerprint(hashes.SHA256()) for c in x509.load_pem_x509_certificates(bundle)):
                bundle+= (b"" if bundle.endswith(b"\n") else b"\n")+issuer_pem
            devices[pin]={"created":now,"expires":int(end.timestamp()),"state":"active","role":role}
            pin_raw=old["operator-pins"][0]
            pin_raw+=(b"" if pin_raw.endswith(b"\n") else b"\n")+pin.encode("ascii")+b"\n"
            self.apply(old,{"operator-ca.pem":bundle,"managed-admin-devices.json":json.dumps(devices,sort_keys=True,separators=(",",":")).encode()+b"\n","operator-pins":pin_raw})
            return (cert,issuer) if return_issuer else cert
    def revoke(self,short):
        if not re.fullmatch(r"[a-f0-9]{12,64}",short):raise ValueError("Use device ID from the local list")
        with self.locked():
            old,pins,devices=self.read_state()
            matches=[p for p,v in devices.items() if p.startswith(short) and v["state"]=="active"]
            if len(matches)!=1 or len(pins)<=1:raise ValueError("Unknown managed device or last remaining approved device")
            pin=matches[0];devices[pin]["state"]="revoked"
            # Preserve exact other line content; only remove the authorized target.
            newpins=b"".join(l for l in old["operator-pins"][0].splitlines(keepends=True) if l.strip()!=pin.encode("ascii"))
            self.apply(old,{"managed-admin-devices.json":json.dumps(devices,sort_keys=True,separators=(",",":")).encode()+b"\n","operator-pins":newpins})
