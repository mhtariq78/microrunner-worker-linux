#!/usr/bin/env python3
"""Explicit physical-console pairing of a private HTTPS viewer.

Staged for package review: no listener or trust change occurs at boot. Only
mr-admin at the physical console (sudo) can open a five-minute QR invitation.
The existing Kamaji and workload state is never accessed.
"""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
from http.server import BaseHTTPRequestHandler,HTTPServer
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import subprocess
import sys
import time

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID
from ipaddress import IPv4Address,IPv4Network

# Isolated Python deliberately excludes the script directory. Load only the
# protected installed modules, never a writable current directory.
if __name__=="__main__":
    protected=Path("/usr/libexec/microrunner")
    if Path(__file__).resolve(strict=True)!=protected/"worker-admin-access.py":
        sys.exit("Use the installed protected Worker access command.")
    for part in (protected,*(protected/n for n in ("local_admin_trust.py","lab_local_admin_pairing.py","lab_https_enrollment_decisions.py","local_ssh_recovery.py","ssh_recovery_store.py"))):
        info=part.lstat()
        expected=stat.S_ISDIR if part==protected else stat.S_ISREG
        if part.resolve(strict=True)!=part or not expected(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            sys.exit("Untrusted local pairing module.")
    sys.path.insert(0,str(protected))

from lab_local_admin_pairing import PairingSession,terminal_qr,private_ip,MAX_BODY
from local_admin_trust import Store

ROOT=Path("/etc/microrunner/https-ui")
UNIT="microrunner-worker-ui-https.service"
BOOT_PORT=18800
QR_SHA="16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f"
QR_FILE=Path("/usr/libexec/microrunner/vendor/qrcode-8.2-py3-none-any.whl")

def local_console(uid,terminal,sudo_user):
    return uid==0 and type(terminal) is str and re.fullmatch(r"/dev/tty[1-7]",terminal) is not None and sudo_user in ("mr-admin",None)

def authorize_console():
    if not os.isatty(0) or not os.isatty(1) or not local_console(os.geteuid(),os.readlink("/proc/self/fd/0"),os.environ.get("SUDO_USER")):
        raise PermissionError("Use sudo mr-worker access at the physical Debian console as mr-admin.")

def configured_address(store):
    raw,_=store.snapshot("gateway.env")
    pairs={}
    for line in raw.decode("ascii").splitlines():
        line=line.strip()
        if not line or line.startswith("#"):continue
        key,value=line.split("=",1)
        if key in pairs or key not in ("MR_WORKER_HTTPS_BIND","MR_WORKER_HTTPS_HOSTNAME"):raise ValueError("Invalid HTTPS endpoint")
        pairs[key]=value
    bind=private_ip(pairs.get("MR_WORKER_HTTPS_BIND",""))
    if pairs.get("MR_WORKER_HTTPS_HOSTNAME")!=bind:
        raise ValueError("Pairing requires HTTPS configured with its trusted literal LAN IPv4 address")
    return bind

def current_server_trust(store,bind):
    raw,_=store.snapshot("tls.crt");key=store.snapshot("tls.key")
    if key[1][2]!=0o600:raise ValueError("Server key must be private")
    leaf=x509.load_pem_x509_certificate(raw);now=datetime.now(timezone.utc)
    if (not leaf.not_valid_before_utc<=now<leaf.not_valid_after_utc
        or IPv4Address(bind) not in leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)
        or ExtendedKeyUsageOID.SERVER_AUTH not in leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value):
        raise ValueError("Current HTTPS certificate does not establish the configured endpoint")
    # The explicitly provisioned public server CA is preferred. Existing legacy
    # operator CA is usable only if its public certificate verifies this exact leaf.
    candidate=store.snapshot("server-ca.pem",True) or store.snapshot("operator-ca.pem")
    certs=x509.load_pem_x509_certificates(candidate[0]);matched=[]
    for ca in certs:
        try:leaf.verify_directly_issued_by(ca);matched.append(ca)
        except (ValueError,TypeError):pass
        except Exception:pass
    if len(matched)!=1:raise ValueError("Current HTTPS server CA is unavailable; use the physical console")
    return matched[0].public_bytes(serialization.Encoding.DER)

def restart_viewer(bind):
    subprocess.run(["/usr/bin/systemctl","restart",UNIT],check=True,timeout=25,stdout=subprocess.DEVNULL)
    subprocess.run(["/usr/bin/systemctl","is-active","--quiet",UNIT],check=True,timeout=5)
    with socket.create_connection((bind,18799),timeout=3):pass

def verified_qr_library():
    st=QR_FILE.lstat()
    if QR_FILE.resolve(strict=True)!=QR_FILE or not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022 or st.st_size>100000:
        raise ValueError("Untrusted QR dependency")
    if sha256(QR_FILE.read_bytes()).hexdigest()!=QR_SHA:raise ValueError("QR dependency checksum changed")
    sys.path.insert(0,str(QR_FILE))

def private_subnet(bind,interfaces):
    ip=IPv4Address(private_ip(bind))
    candidates=[]
    for interface in interfaces:
        for addr in interface.get("addr_info",[]):
            if addr.get("family")=="inet" and addr.get("local")==bind:
                prefix=addr.get("prefixlen")
                if type(prefix) is not int or not 16<=prefix<=30:raise ValueError("Pairing requires a bounded private LAN subnet")
                candidates.append(IPv4Network((ip,prefix),strict=False))
    if len(candidates)!=1:raise ValueError("Configured address not uniquely assigned to an active LAN interface")
    return candidates[0]

def local_peer(bind):
    raw=subprocess.run(["/usr/sbin/ip","-j","-4","addr","show","up"],capture_output=True,check=True,timeout=5).stdout
    if len(raw)>65536:raise ValueError("Unexpected interface response")
    return private_subnet(bind,json.loads(raw))

class PrivatePairServer(HTTPServer):
    """Single bounded connection; no other API exposed on the bootstrap port."""
    def __init__(self,address,handler,context,subnet):
        self.context=context;self.subnet=subnet
        super().__init__(address,handler)
    def handle_error(self,request,client_address):
        pass # Never log an invitation or request details.
    def get_request(self):
        raw,addr=super().get_request()
        raw.settimeout(3)
        if IPv4Address(addr[0]) not in self.subnet:
            raw.close();raise PermissionError("Peer outside management subnet")
        try:return self.context.wrap_socket(raw,server_side=True),addr
        except BaseException:raw.close();raise

def handler_for(session,authority,route='/pair/v1/enroll'):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass # Never log QR codes, request content or credentials.
        def denied(self,status):
            body=b'{"state":"denied"}'
            self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store");self.send_header("Connection","close")
            self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
        def do_GET(self):self.denied(405)
        def do_POST(self):
            try:
                if (self.path!=route or self.headers.get_all("Host")!=[authority]
                    or self.headers.get_all("Content-Type")!=["application/json"]
                    or any(self.headers.get_all(k) for k in ("Origin","Cookie","Transfer-Encoding","Expect","Sec-Fetch-Site"))):
                    self.denied(403);return
                lengths=self.headers.get_all("Content-Length")
                if not lengths or len(lengths)!=1 or not re.fullmatch("[1-9][0-9]{0,4}",lengths[0]) or int(lengths[0])>MAX_BODY:
                    self.denied(400);return
                raw=self.rfile.read(int(lengths[0]))
                if len(raw)!=int(lengths[0]):self.denied(400);return
                def unique(pairs):
                    fields=dict(pairs)
                    if len(fields)!=len(pairs):raise ValueError("Duplicate request field")
                    return fields
                result=session.redeem(json.loads(raw,object_pairs_hook=unique))
                body=json.dumps(result,separators=(",",":")).encode()
                self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Cache-Control","no-store")
                self.send_header("Connection","close");self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            except (OSError,ValueError,PermissionError,RuntimeError):
                # Failure is only generic at the network boundary, local console
                # can show whether the viewer restored the original trust.
                try:self.denied(403)
                except OSError:pass
    return Handler

def ssh_command(args):
    from local_ssh_recovery import private_network,SshPairingSession,PORT
    from ssh_recovery_store import root_store,ROOT as SSH_ROOT,SSHD,production_stop,trusted_executable
    if args.action=="ssh-list":
        if args.device:raise ValueError("Unexpected SSH list argument")
        if not SSH_ROOT.exists():print("No dedicated SSH devices.");return
        for id,pin,state,expiry in root_store().list(int(time.time())):
            print(id,pin,state,datetime.fromtimestamp(expiry,timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
        return
    if args.action=="ssh-revoke":
        if not args.device or not re.fullmatch("[0-9a-f]{16}",args.device):raise ValueError("Use device ID from access ssh-list")
        if input("Revoke this dedicated SSH key for new sessions? Type REVOKE SSH: ").strip()!="REVOKE SSH":return
        root_store().revoke(args.device);print("SSH key revoked for new sessions; other devices preserved.");return
    if args.action=="ssh-stop":
        if args.device:raise ValueError("Unexpected SSH stop argument")
        if not SSH_ROOT.exists():print("Dedicated SSH recovery is not configured.");return
        root_store()
        if input("Stop only the dedicated SSH recovery listener (including its sessions)? Type STOP SSH: ").strip()!="STOP SSH":return
        production_stop();print("Dedicated SSH listener stopped; browser and Worker jobs unchanged.");return
    if args.device:raise ValueError("Unexpected SSH pairing argument")
    if not SSHD.exists():raise ValueError("OpenSSH server is not installed; no package installation was attempted.")
    trusted_executable(SSHD)
    holder=Store(ROOT,0,lambda:None)
    bind=configured_address(holder);subnet=str(local_peer(bind))
    private_network(bind,subnet)
    ca=current_server_trust(holder,bind);verified_qr_library()
    if input(f"Allow one 30-day mr-admin SSH recovery key from private {subnet}, port {PORT}? This allows an administrative shell. Type PAIR SSH: ").strip()!="PAIR SSH":return
    store=root_store(create=True)
    management_id=sha256(b"microrunner-local-ssh-recovery-v1\0"+ca).hexdigest()[:32]
    until=int(time.time())+300
    session=SshPairingSession(management_id,bind,ca,subnet,lambda w,n:w==management_id and n<until,store.grant)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(ROOT/"tls.crt",ROOT/"tls.key")
    server=PrivatePairServer((bind,BOOT_PORT),handler_for(session,f"{bind}:{BOOT_PORT}","/pair/v1/ssh"),ctx,IPv4Network(subnet));server.timeout=1
    try:
        print("Scan this separate SSH recovery QR privately on the Admin computer. Invitation expires in 5 minutes.")
        print(terminal_qr(session))
        completed=None
        while int(time.time())<until:
            server.handle_request()
            if session.result is not None:
                if completed is None:completed=time.monotonic()
                if time.monotonic()-completed>=15:
                    print("Dedicated SSH key approved. Use the Admin computer's pinned recovery launcher.");return
        print("SSH invitation closed. Use access ssh-list to inspect approved SSH keys.")
    finally:
        session.close();server.server_close()

def main():
    os.umask(0o077)
    authorize_console()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("pair","pair-admin","list","revoke","ssh-pair","ssh-list","ssh-revoke","ssh-stop"))
    parser.add_argument("device",nargs="?")
    args=parser.parse_args()
    if args.action.startswith("ssh-"):
        return ssh_command(args)
    holder=Store(ROOT,0,lambda:None)
    bind=configured_address(holder)
    store=Store(ROOT,0,lambda:restart_viewer(bind))
    if args.action=="list":
        with store.locked():
            _,_,devices=store.read_state()
            for pin,d in devices.items():
                print(pin[:12],d["state"],d.get("role","viewer"),datetime.fromtimestamp(d["expires"],timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
        return
    if args.action=="revoke":
        if not args.device or not re.fullmatch(r"[a-f0-9]{12,64}",args.device):raise ValueError("Use device ID from access list")
        if input("Revoke this managed HTTPS device? Type REVOKE: ").strip()!="REVOKE":return
        store.revoke(args.device);print("Device revoked; existing other pins preserved.");return
    if args.device:raise ValueError("Unexpected pairing argument")
    # Do not repair or start an unconfigured viewer, or change the existing CA.
    subprocess.run(["/usr/bin/systemctl","is-active","--quiet",UNIT],check=True,timeout=5)
    with socket.create_connection((bind,18799),timeout=3):pass
    ca=current_server_trust(store,bind)
    verified_qr_library()
    role="admin" if args.action=="pair-admin" else "viewer"
    if role=="admin":
        if input("Grant this device Worker connection/lease, reviewed hosting agreements and dedicated VM preference controls for 30 days? Type PAIR ADMIN: ").strip()!="PAIR ADMIN":return
    elif input("Pair one browser device for read-only Worker access (30 days)? Type PAIR: ").strip()!="PAIR":return
    management_id=sha256(b"microrunner-local-management-v1\0"+ca).hexdigest()[:32]
    until=int(time.time())+300
    session=PairingSession(management_id,bind,BOOT_PORT,ca,lambda w,n:w==management_id and n<until,lambda der,now:store.issue(der,now,role,return_issuer=True))
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(ROOT/"tls.crt",ROOT/"tls.key")
    server=PrivatePairServer((bind,BOOT_PORT),handler_for(session,f"{bind}:{BOOT_PORT}"),ctx,local_peer(bind));server.timeout=1
    try:
        print("Scan this QR privately on the Admin computer. Invitation expires in 5 minutes.")
        print(terminal_qr(session.invitation))
        completed=None
        while int(time.time())<until:
            server.handle_request()
            if session._result is not None:
                if completed is None:completed=time.monotonic()
                if time.monotonic()-completed>=15:
                    print("Device certificate issued; other approved devices preserved. Open the trusted Worker HTTPS address.")
                    return
        print("Invitation closed. Use access list to check the locally approved devices.")
    finally:
        session.revoke_invitation();server.server_close()

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,RuntimeError,PermissionError,subprocess.SubprocessError) as exc:
        sys.exit("Local pairing not completed. Check the protected viewer and local pairing state: "+str(exc))
