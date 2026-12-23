"""Review-only SSH recovery policy primitives.
Separate private LAN listener and per-device key, never existing port 22,
root, password login, current authorized_keys or Kamaji state.
No listener/start/install side effects. Physical opt-in remains required.
"""
from base64 import b64decode,b64encode
from datetime import datetime,timezone
from hashlib import sha256
from ipaddress import IPv4Address,IPv4Network
from pathlib import Path
import re,stat,struct,subprocess,tempfile

ROOT=Path("/etc/microrunner/ssh-recovery")
PORT=18822
NAMESPACE="microrunner-recovery-v1"
KEYGEN=Path("/usr/bin/ssh-keygen")
HEX=re.compile(r"[a-f0-9]{32}")
NONCE=re.compile(r"[A-Za-z0-9_-]{43}")

def private_network(address,subnet):
    ip=IPv4Address(address);net=IPv4Network(subnet,strict=True)
    if str(ip)!=address or str(net)!=subnet or not 16<=net.prefixlen<=30 or ip not in net:
        raise ValueError("Expected exact dedicated private LAN subnet")
    if not any(net.subnet_of(IPv4Network(p)) for p in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")):
        raise ValueError("Public or non-LAN address refused")
    if ip in (net.network_address,net.broadcast_address):raise ValueError("Not a LAN host")
    return ip,net

def ssh_public(value):
    if type(value) is not str or not re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/]{68}",value):
        raise ValueError("Expected canonical Ed25519 public key")
    encoded=value.split(" ")[1];raw=b64decode(encoded,validate=True)
    expected=struct.pack(">I",11)+b"ssh-ed25519"+struct.pack(">I",32)
    if len(raw)!=51 or not raw.startswith(expected) or b64encode(raw).decode("ascii")!=encoded:
        raise ValueError("Invalid Ed25519 SSH wire key")
    return value,"SHA256:"+b64encode(sha256(raw).digest()).decode("ascii").rstrip("=")

def challenge(worker,nonce,address,expires):
    if not HEX.fullmatch(worker) or not NONCE.fullmatch(nonce) or str(IPv4Address(address))!=address or type(expires) is not int:
        raise ValueError("Invalid SSH pairing challenge")
    return (NAMESPACE+"\n"+worker+"\n"+nonce+"\n"+address+"\n"+str(PORT)+"\n"+str(expires)+"\n").encode("ascii")

def verify_public_operation(public,signature,worker,nonce,address,expires,now,keygen=KEYGEN):
    if not now<expires<=now+300:raise ValueError("Expired SSH invitation")
    value,_=ssh_public(public)
    if type(signature) is not bytes or not 1<=len(signature)<=4096 or not signature.startswith(b"-----BEGIN SSH SIGNATURE-----\n") or not signature.endswith(b"-----END SSH SIGNATURE-----\n"):
        raise ValueError("Invalid OpenSSH proof")
    st=keygen.lstat()
    if keygen.resolve(strict=True)!=keygen or st.st_uid!=0 or st.st_mode&0o022 or not stat.S_ISREG(st.st_mode):raise ValueError("Untrusted OpenSSH keygen")
    with tempfile.TemporaryDirectory(prefix="mr-ssh-proof-") as folder:
        d=Path(folder)
        (d/"allowed").write_text('mr-admin-recovery namespaces="'+NAMESPACE+'" '+value+"\n")
        (d/"signature").write_bytes(signature)
        result=subprocess.run([str(keygen),"-Y","verify","-f",str(d/"allowed"),"-I","mr-admin-recovery","-n",NAMESPACE,"-s",str(d/"signature")],
            input=challenge(worker,nonce,address,expires),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
        if result.returncode!=0:raise PermissionError("Invalid proof of SSH key possession")
    return ssh_public(value)

def authorized_line(public,address,subnet,expires,now):
    _,net=private_network(address,subnet);key,_=ssh_public(public)
    if type(expires) is not int or not now<expires<=now+30*86400:raise ValueError("Invalid dedicated SSH grant expiry")
    end=datetime.fromtimestamp(expires,timezone.utc).strftime("%Y%m%d%H%M%SZ")
    return f'from="{net}",restrict,pty,expiry-time="{end}" {key}\n'

def config(address,subnet):
    ip,_=private_network(address,subnet)
    return f"""Port {PORT}
ListenAddress {ip}
AddressFamily inet
HostKey {ROOT}/host_ed25519
HostKeyAlgorithms ssh-ed25519
PubkeyAcceptedAlgorithms ssh-ed25519
AuthorizedKeysFile {ROOT}/authorized_keys
PidFile /run/microrunner-ssh-recovery/sshd.pid
AllowUsers mr-admin
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
PubkeyAuthentication yes
PermitEmptyPasswords no
StrictModes yes
UsePAM yes
AllowTcpForwarding no
AllowAgentForwarding no
X11Forwarding no
PermitTunnel no
GatewayPorts no
PermitUserEnvironment no
PermitUserRC no
PermitTTY yes
LoginGraceTime 30
MaxAuthTries 3
MaxSessions 2
MaxStartups 4:50:8
LogLevel VERBOSE
"""

class SshPairingSession:
    """A second, physically authorized invitation; TLS and OS adapter supplied
    by the protected local console. Never accepts an HTTPS viewer credential
    as an SSH enrollment authorization.
    """
    def __init__(self,worker,address,ca_der,subnet,authorize,grant,clock=None):
        import time,secrets,threading
        from lab_local_admin_pairing import Invitation
        self.clock=clock or time.time
        self.authorize=authorize;self.grant=grant
        private_network(address,subnet)
        now=int(self.clock())
        if not authorize(worker,now):raise PermissionError("Physical SSH approval required")
        self.invitation=Invitation(worker,address,18800,now+300,secrets.token_urlsafe(32),ca_der).validate(now)
        self.subnet=subnet;self.lock=threading.Lock();self.result=None;self.pin=None;self.failed=0;self.closed=False
    def payload(self):
        return self.invitation.payload().replace("MRPAIR1\n","MRSSH1\n",1)
    def redeem(self,request):
        import hmac
        inv=self.invitation
        with self.lock:
            now=int(self.clock())
            if self.closed or now>=inv.expires or self.failed>=5:raise PermissionError("SSH invitation closed")
            try:
                if type(request) is not dict or set(request)!={"worker","token","public_key","signature"} or request["worker"]!=inv.worker or type(request["token"]) is not str or not hmac.compare_digest(request["token"],inv.token) or type(request["signature"]) is not str:
                    raise ValueError("Invalid invitation")
                public,pin=verify_public_operation(request["public_key"],request["signature"].encode("ascii"),inv.worker,inv.token,inv.address,inv.expires,now)
            except (ValueError,TypeError,PermissionError,UnicodeError):
                self.failed+=1;raise PermissionError("Invalid SSH proof") from None
            if self.result is not None:
                if pin!=self.pin:raise PermissionError("Invitation already redeemed")
                return dict(self.result)
            if not self.authorize(inv.worker,now):raise PermissionError("Physical SSH approval expired")
            # The separate, root-owned grant adapter must install only this
            # exact scoped public key and return its dedicated SSH host pubkey.
            host= self.grant(public,inv.address,self.subnet,now)
            host_key,host_pin=ssh_public(host)
            self.pin=pin
            self.result={"worker":inv.worker,"address":inv.address,"port":PORT,"host_key":host_key,"host_fingerprint":host_pin,"key_fingerprint":pin}
            return dict(self.result)
    def close(self):
        with self.lock:self.closed=True
