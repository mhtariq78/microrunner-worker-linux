#!/usr/bin/env python3
"""Admin-device pairing utility. Run locally, never in the Worker VM.
Input is a scanned QR text file, not a credential pasted in a public browser.
Creates a password-encrypted PFX and public server CA in a new folder.
No OS trust store or existing account is changed automatically.
"""
import argparse
from getpass import getpass
import os
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from lab_local_admin_pairing import Invitation,make_client_request,verified_https_request
import ssl,http.client,tempfile,time
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--qr-file",type=Path,required=True,help="Private scanned QR text file")
    p.add_argument("--output",type=Path,required=True,help="New local directory for paired credentials")
    a=p.parse_args()
    if a.output.exists():raise SystemExit("Choose a new folder; existing credentials will not be replaced.")
    os.umask(0o077)
    raw=a.qr_file.read_text(encoding="utf-8").strip()
    inv=Invitation.parse(raw)
    # The private key remains on this Admin device.
    key,request=make_client_request(inv)
    password=getpass("Choose a local password for the browser certificate file: ").encode()
    if not password or password!=getpass("Confirm local password: ").encode():raise SystemExit("Password did not match; invitation has not been redeemed.")
    try:result=verified_https_request(inv,request)
    except (TimeoutError,ConnectionError,http.client.RemoteDisconnected):
        time.sleep(0.25)
        result=verified_https_request(inv,request)
    cert=x509.load_pem_x509_certificate(result["certificate_pem"].encode("ascii"))
    issuer=x509.load_pem_x509_certificate(result["issuer_pem"].encode("ascii")) if "issuer_pem" in result else None
    ca=x509.load_der_x509_certificate(inv.ca_der).public_bytes(serialization.Encoding.PEM)
    ciphertext=pkcs12.serialize_key_and_certificates(b"MicroRunner Admin",key,cert,[issuer] if issuer else None,serialization.BestAvailableEncryption(password))
    # Validate actual mTLS to the management port before delivering credential files.
    with tempfile.TemporaryDirectory() as tmp:
        t=Path(tmp)
        (t/"leaf.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM)+(issuer.public_bytes(serialization.Encoding.PEM) if issuer else b""))
        (t/"client.key").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.BestAvailableEncryption(password)))
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        ctx.load_verify_locations(cadata=ca.decode("ascii"));ctx.load_cert_chain(t/"leaf.pem",t/"client.key",password=password)
        conn=http.client.HTTPSConnection(inv.address,18799,context=ctx,timeout=6)
        try:
            conn.request("GET","/api/v1/status")
            response=conn.getresponse();response.read(32769)
            if response.status!=200:raise RuntimeError("Worker did not accept the issued browser certificate")
        finally:conn.close()
    os.mkdir(a.output,0o700)
    with (a.output/"worker-admin.pfx").open("xb") as f:f.write(ciphertext)
    with (a.output/"worker-server-ca.pem").open("xb") as f:f.write(ca)
    print("Paired and verified. Open the browser certificate import wizard for worker-admin.pfx and the verified public CA only on this Admin device.")
    print("Worker:",f"https://{inv.address}:18799/")
if __name__=="__main__":main()
