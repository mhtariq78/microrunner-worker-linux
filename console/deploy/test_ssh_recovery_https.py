#!/usr/bin/env python3
"""Explicit isolated-network integration test. Run in review Linux only:
sudo unshare --net --fork python3 -B test_ssh_recovery_https.py /path/to/verified/qrcode.whl
"""
import fcntl
import hashlib
from http.client import HTTPSConnection
import importlib.util
from ipaddress import IPv4Network, ip_address
import json
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

from local_ssh_recovery import SshPairingSession, challenge, NAMESPACE
from ssh_recovery_store import RecoveryStore
from lab_local_admin_pairing import terminal_qr
from test_lab_local_admin_pairing import cert

ADDRESS = "192.168.18.16"
SUBNET = "192.168.18.0/24"

def isolated_address():
    if os.geteuid() != 0 or os.readlink("/proc/self/ns/net") == os.readlink("/proc/1/ns/net") or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Require isolated disposable network namespace")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        def set_addr(op, value):
            fcntl.ioctl(s, op, struct.pack("16sH2s4s8s", b"lo:0", socket.AF_INET, b"\0\0", socket.inet_aton(value), b"\0"*8))
        flags = struct.unpack("16sH14s", fcntl.ioctl(s, 0x8913, struct.pack("16sH14s", b"lo", 0, b"\0"*14)))[1]
        fcntl.ioctl(s, 0x8914, struct.pack("16sH14s", b"lo", flags | 1, b"\0"*14))
        set_addr(0x8916, ADDRESS)
        set_addr(0x891c, "255.255.255.0")

def main(wheel):
    if hashlib.sha256(Path(wheel).read_bytes()).hexdigest() != "16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f":
        raise ValueError("Unreviewed QR dependency")
    sys.path.insert(0, wheel)
    isolated_address()
    sp = importlib.util.spec_from_file_location("worker_access", Path(__file__).with_name("worker-admin-access.py"))
    access = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(access)
    with tempfile.TemporaryDirectory(prefix="mr-ssh-tls-review-") as d:
        p = Path(d)
        root = p / "store"
        root.mkdir()
        root.chmod(0o755)
        ca_key = ec.generate_private_key(ec.SECP256R1())
        ca = cert(ca_key, None, ca_key, "MR disposable test CA")
        key = ec.generate_private_key(ec.SECP256R1())
        now = datetime.now(timezone.utc)
        server = (x509.CertificateBuilder()
                  .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MR isolated Worker")]))
                  .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
                  .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1))
                  .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
                  .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address(ADDRESS))]), False)
                  .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
                  .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
                  .sign(ca_key, hashes.SHA256()))
        (p/"server.pem").write_bytes(server.public_bytes(serialization.Encoding.PEM))
        (p/"server.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        state = {"active": False, "grants": 0}
        def start(_):
            state["active"] = True
        def stop():
            state["active"] = False
        # Real root-store publication. Dedicated sshd activation is mocked in
        # this test; an independent portable OpenSSH session validates sshd.
        store = RecoveryStore(root, 0, 0, lambda _: None, start, stop, lambda:state["active"])
        def grant(*args):
            state["grants"] += 1
            return store.grant(*args)
        session = SshPairingSession("a"*32, ADDRESS, ca.public_bytes(serialization.Encoding.DER), SUBNET, lambda *_:True, grant)
        assert len(terminal_qr(session).splitlines()) > 15
        inv = session.invitation
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(p/"server.pem", p/"server.key")
        http = access.PrivatePairServer((ADDRESS,18800), access.handler_for(session,ADDRESS+":18800","/pair/v1/ssh"), ctx, IPv4Network(SUBNET))
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        def request(k):
            subprocess.run(["/usr/bin/ssh-keygen","-q","-t","ed25519","-N","","-f",str(k)], check=True)
            public = " ".join(Path(str(k)+".pub").read_text().split()[:2])
            proof = subprocess.run(["/usr/bin/ssh-keygen","-Y","sign","-f",str(k),"-n",NAMESPACE],input=challenge(inv.worker,inv.token,inv.address,inv.expires),capture_output=True,check=True).stdout.decode()
            return {"worker":inv.worker,"token":inv.token,"public_key":public,"signature":proof}
        def post(data,path="/pair/v1/ssh",trust=ca):
            c = HTTPSConnection(ADDRESS,18800,context=ssl.create_default_context(cadata=trust.public_bytes(serialization.Encoding.PEM).decode()),timeout=5)
            try:
                c.request("POST",path,json.dumps(data),{"Content-Type":"application/json"})
                r=c.getresponse()
                return r.status,r.read()
            finally:
                c.close()
        try:
            first=request(p/"one")
            second=request(p/"two")
            bk=ec.generate_private_key(ec.SECP256R1())
            wrong=cert(bk,None,bk,"wrong disposable CA")
            try:
                post(first,trust=wrong)
            except ssl.SSLError:
                pass
            else:
                raise AssertionError("Wrong server CA accepted")
            assert state["grants"] == 0
            assert post(first,path="/pair/v1/enroll")[0] == 403
            assert post({**first,"token":"z"*43})[0] == 403
            code,raw=post(first)
            assert code == 200, code
            received=json.loads(raw)
            assert received["worker"] == inv.worker and received["port"] == 18822
            assert first["public_key"] in (root/"authorized_keys").read_text()
            assert post(first) == (code,raw) and post(second)[0] == 403 and state["grants"] == 1
            print("PHYSICAL_QR_TLS_SSH_ROUTE_PIN_AND_STORE_PASS")
        finally:
            http.shutdown()
            http.server_close()
            thread.join(5)
            session.close()

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
