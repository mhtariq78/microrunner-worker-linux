"""Isolated local Admin QR pairing protocol; not mounted on production.

The caller must authenticate the physical mr-admin console and supply the dedicated
server CA and trusted issuer. QR carries public CA material plus single-use entropy.
The helper uses ordinary certificate- and hostname-checked TLS against that CA.
No Kamaji credential, password, SSH/private key, or customer record enters this protocol.
"""
from dataclasses import dataclass
from hashlib import sha256
import base64
import hmac
import http.client
import ipaddress
import json
import re
import secrets
import ssl
import threading
import time
from datetime import datetime, timezone, timedelta
from io import StringIO

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from lab_https_enrollment_decisions import verify_public_request

PREFIX = "MRPAIR1"
TTL = 300
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
ID = re.compile(r"[a-f0-9]{32}")
MAX_BODY = 24576

def encode(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

def decode(raw):
    if type(raw) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{1,3000}",raw):
        raise ValueError("Malformed public CA")
    value=base64.b64decode(raw+"="*(-len(raw)%4),altchars=b"-_",validate=True)
    if encode(value)!=raw or len(value)>2048:
        raise ValueError("Noncanonical public CA")
    return value

def private_ip(raw):
    ip=ipaddress.IPv4Address(raw)
    # Only loopback or RFC1918, not arbitrary public, mapped, link-local or wildcard.
    if str(ip)!=raw or not any(ip in net for net in map(ipaddress.ip_network,
            ("127.0.0.0/8","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))):
        raise ValueError("Expected a private IPv4 management address")
    return raw

def check_ca(der, now, expires):
    if type(der) is not bytes or not 0<len(der)<=2048:
        raise ValueError("Invalid server CA")
    cert=x509.load_der_x509_certificate(der)
    basic=cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    usage=cert.extensions.get_extension_for_class(x509.KeyUsage).value
    if not basic.ca or basic.path_length!=0 or not usage.key_cert_sign or cert.issuer!=cert.subject:
        raise ValueError("Expected a dedicated, self-issued path-length-zero CA")
    if cert.not_valid_before_utc.timestamp()>now or cert.not_valid_after_utc.timestamp()<=expires:
        raise ValueError("Server trust is not current")
    return cert

@dataclass(frozen=True, repr=False)
class Invitation:
    worker: str
    address: str
    port: int
    expires: int
    token: str
    ca_der: bytes

    def __repr__(self): return "<private one-time QR invitation>"
    def validate(self, now):
        if not isinstance(self.worker,str) or not ID.fullmatch(self.worker):
            raise ValueError("Invalid worker identity")
        private_ip(self.address)
        if type(self.port) is not int or not 1024<=self.port<=65535 or type(self.expires) is not int:
            raise ValueError("Invalid endpoint or time")
        if not now<self.expires<=now+TTL or not TOKEN.fullmatch(self.token):
            raise ValueError("Expired or invalid invitation")
        check_ca(self.ca_der,now,self.expires)
        return self

    def payload(self):
        # A compact QR text (not a URL). Do not print/log this string.
        return "\n".join((PREFIX,self.worker,self.address,str(self.port),str(self.expires),self.token,encode(self.ca_der)))

    @classmethod
    def parse(cls, raw, now=None):
        if type(raw) is not str or len(raw)>3400:
            raise ValueError("Invalid QR payload")
        prefix,worker,address,port,expires,token,ca=raw.split("\n")
        if prefix!=PREFIX or not port.isdecimal() or not expires.isdecimal():
            raise ValueError("Invalid QR version or time")
        obj=cls(worker,address,int(port),int(expires),token,decode(ca))
        if obj.payload()!=raw:
            raise ValueError("Noncanonical invitation")
        return obj.validate(int(time.time()) if now is None else now)

def terminal_qr(invitation):
    # Optional pinned pure Python wheel, no image libraries or system install.
    import qrcode
    qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,border=4,box_size=1)
    qr.add_data(invitation.payload());qr.make(fit=True)
    out=StringIO();qr.print_ascii(out=out,tty=False,invert=False)
    return out.getvalue()

def make_client_request(inv):
    key=ec.generate_private_key(ec.SECP256R1())
    csr=(x509.CertificateSigningRequestBuilder()
         .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"MicroRunner Admin device")]))
         .sign(key,hashes.SHA256()))
    pem=csr.public_bytes(serialization.Encoding.PEM).decode("ascii")
    return key,{"worker":inv.worker,"token":inv.token,"csr":pem}

def verified_https_request(inv, request, now=None):
    """One peer, one request. No system CA modification or disabled verification."""
    inv.validate(int(time.time()) if now is None else now)
    raw=json.dumps(request,separators=(",",":")).encode()
    if len(raw)>MAX_BODY:
        raise ValueError("Oversized request")
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.verify_flags |= ssl.VERIFY_X509_STRICT
    ctx.load_verify_locations(cadata=x509.load_der_x509_certificate(inv.ca_der).public_bytes(serialization.Encoding.PEM).decode("ascii"))
    c=http.client.HTTPSConnection(inv.address,inv.port,context=ctx,timeout=5)
    try:
        # connect() completes CA validation and exact IP SAN/hostname verification
        # before any token is transmitted.
        c.connect()
        c.request("POST","/pair/v1/enroll",body=raw,headers={"Content-Type":"application/json","Connection":"close"})
        response=c.getresponse()
        body=response.read(MAX_BODY+1)
        if response.status!=200 or len(body)>MAX_BODY or response.headers.get_content_type()!="application/json":
            raise PermissionError("Pairing not accepted")
        result=json.loads(body)
        if type(result) is not dict or set(result) not in ({"worker","certificate_pem","fingerprint"},{"worker","certificate_pem","fingerprint","issuer_pem"}) or result["worker"]!=inv.worker:
            raise ValueError("Invalid reviewed enrollment result")
        cert=x509.load_pem_x509_certificate(result["certificate_pem"].encode("ascii"))
        if cert.fingerprint(hashes.SHA256()).hex()!=result["fingerprint"]:
            raise ValueError("Certificate fingerprint mismatch")
        csr=x509.load_pem_x509_csr(request["csr"].encode("ascii"))
        public=lambda k:k.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        if public(cert.public_key())!=public(csr.public_key()) or not cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value==x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]):
            raise ValueError("Certificate does not match reviewed client key")
        if "issuer_pem" in result:
            issuer=x509.load_pem_x509_certificate(result["issuer_pem"].encode("ascii"))
            basic=issuer.extensions.get_extension_for_class(x509.BasicConstraints).value
            if not basic.ca or basic.path_length!=0:raise ValueError("Invalid client issuer")
            cert.verify_directly_issued_by(issuer)
        return result
    finally:
        c.close()

class PairingSession:
    """Ephemeral, isolated review broker; no network authority on its own.

    Only the tested peer adapter may call redeem after validated TLS, strict
    method/origin/bounds. authorize_local is an OS-attested local decision, not
    a value accepted from a browser request. Signer is injected by the trusted
    console; this module does not modify a live trust store or allowlist.
    """
    def __init__(self,worker,address,port,ca_der,authorize_local,signer,clock=time.time):
        self.clock=clock; self.authorize=authorize_local;self.signer=signer
        now=int(clock())
        if not authorize_local(worker,now):
            raise PermissionError("Local administrator authorization required")
        inv=Invitation(worker,address,port,now+TTL,secrets.token_urlsafe(32),ca_der).validate(now)
        self.invitation=inv;self.digest=sha256(inv.token.encode("ascii")).digest()
        self._lock=threading.Lock();self._result=None;self._csr=None;self._failed=0;self._revoked=False

    def redeem(self, request):
        with self._lock:
            now=int(self.clock())
            if self._revoked or now>=self.invitation.expires or self._failed>=5:
                raise PermissionError("Expired or closed pairing")
            # A failed request never reveals existence, worker or token correctness.
            try:
                if type(request) is not dict or set(request)!={"worker","token","csr"}:
                    raise ValueError()
                token=request["token"]
                if request["worker"]!=self.invitation.worker or type(token) is not str or not TOKEN.fullmatch(token) or not hmac.compare_digest(sha256(token.encode("ascii")).digest(),self.digest):
                    raise ValueError()
                if type(request["csr"]) is not str:
                    raise ValueError()
                der,fingerprint=verify_public_request(request["csr"].encode("ascii"))
            except (ValueError,TypeError,UnicodeError):
                self._failed+=1;raise PermissionError("Invalid pairing request") from None
            if self._result is not None:
                if fingerprint!=self._csr:
                    raise PermissionError("Invitation already redeemed")
                # Response loss retries the identical public certificate only.
                return dict(self._result)
            if not self.authorize(self.invitation.worker,now):
                raise PermissionError("Local administrator authorization expired")
            # No caller-defined certificate extensions are copied. Trusted signer
            # issues only a client credential for this verified public key.
            issued=self.signer(der,now)
            cert,issuer=issued if isinstance(issued,tuple) and len(issued)==2 else (issued,None)
            req=x509.load_der_x509_csr(der)
            public=lambda k:k.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
            if public(cert.public_key())!=public(req.public_key()) or not cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value==x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]):
                raise ValueError("Unsafe signer output")
            result={"worker":self.invitation.worker,
                "certificate_pem":cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
                "fingerprint":cert.fingerprint(hashes.SHA256()).hex()}
            if issuer is not None:
                basic=issuer.extensions.get_extension_for_class(x509.BasicConstraints).value
                if not basic.ca or basic.path_length!=0:raise ValueError("Invalid client issuer")
                cert.verify_directly_issued_by(issuer)
                result["issuer_pem"]=issuer.public_bytes(serialization.Encoding.PEM).decode("ascii")
            self._csr=fingerprint
            self._result=result
            return dict(result)

    def revoke_invitation(self):
        with self._lock:self._revoked=True
