#!/usr/bin/env python3
"""Private HTTPS/SSH Admin Support for the reviewed Worker console.

Read-only remote status. Only the physically activated native UI peer may
start or cancel a five-minute, explicitly selected invitation. No remote
pairing, arbitrary command, identity, lease, or job authority.
"""
import fcntl, hashlib, json, os, re, runpy, secrets, socket, stat, struct, subprocess, sys, time
from pathlib import Path

LIB=Path("/usr/libexec/microrunner")
TLS=Path("/etc/microrunner/https-ui")
RUNTIME=Path("/run/microrunner-admin-support")
ID=re.compile(r"[a-f0-9]{32}")
MAX=4096

def unique(items):
    out=dict(items)
    if len(out)!=len(items):raise ValueError("Duplicate field")
    return out

def exact(obj,fields):
    if type(obj) is not dict or set(obj)!=fields:raise ValueError("Invalid command")

def protected(path,directory=False):
    st=path.lstat()
    if path.resolve(strict=True)!=path or st.st_uid!=0 or st.st_mode&0o022 or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)):
        raise ValueError("Untrusted support file")
    return path

def read_wire(sock):
    sock.settimeout(3);buf=bytearray()
    while len(buf)<=MAX and b"\n" not in buf:
        part=sock.recv(min(512,MAX+1-len(buf)))
        if not part:break
        buf.extend(part)
    if len(buf)>MAX or not buf.endswith(b"\n") or buf.count(b"\n")!=1:raise ValueError("Invalid request")
    return json.loads(buf,object_pairs_hook=unique)

def validate(command,local):
    if type(command) is not dict or command.get("action")!="admin-support":raise ValueError("Wrong action")
    mode=command.get("mode")
    if mode=="status":
        exact(command,{"action","mode"});return
    if not local:raise PermissionError("Physical console required")
    if mode=="pair":
        exact(command,{"action","mode","role","confirmed"})
        if command["role"] not in ("viewer","admin","ssh") or command["confirmed"] is not True:raise ValueError("Explicit role approval required")
    elif mode=="cancel":
        exact(command,{"action","mode","session"})
        if type(command["session"]) is not str or not ID.fullmatch(command["session"]):raise ValueError("Invalid invitation")
    else:raise ValueError("Unavailable support action")

def support_view(store,bind,cert,role,pin,now,active=None):
    _,pins,devices=store.read_state()
    # Show only managed public fingerprints. Legacy pins are never changed.
    if role not in ("local","admin","viewer"):raise PermissionError("Unrecognized device")
    rows=[]
    for fingerprint,d in sorted(devices.items()):
        if role=="viewer" and fingerprint!=pin:continue
        rows.append({"fingerprint":fingerprint,"role":d.get("role","viewer"),"state":d["state"] if now<d["expires"] else "expired","expires":d["expires"]})
    return {"state":"ready","role":role,"address":f"https://{bind}:18799/",
            "certificate_fingerprint":cert["fingerprint"],"certificate_expires":cert["expires"],
            "devices":rows,"legacy_count":len([x for x in pins if x not in devices]) if role!="viewer" else None,
            "can_pair":role=="local","invitation":active if role=="local" else None}

def checked_runtime(root):
    protected(root,True)
    if stat.S_IMODE(root.stat().st_mode)!=0o700:raise ValueError("Private support runtime required")
    return root

def marker(root,name):
    try:
        fd=os.open(root/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    except FileNotFoundError:return None
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o600 or s.st_nlink!=1 or not 0<s.st_size<=MAX:raise ValueError("Unsafe invitation marker")
        return json.loads(f.read(MAX+1),object_pairs_hook=unique)

def save_marker(root,name,value):
    import tempfile
    fd,path=tempfile.mkstemp(prefix=".support-",dir=root)
    try:
        with os.fdopen(fd,"w",encoding="ascii") as f:
            os.fchmod(f.fileno(),0o600);json.dump(value,f,separators=(",",":"));f.flush();os.fsync(f.fileno())
        os.replace(path,root/name)
    finally:
        try:os.unlink(path)
        except FileNotFoundError:pass

def active_invitation(root,now):
    a=marker(root,"active.json")
    if a is None:return None
    exact(a,{"session","role","expires"})
    if type(a["session"]) is not str or not ID.fullmatch(a["session"]) or a["role"] not in ("viewer","admin","ssh") or type(a["expires"]) is not int:raise ValueError("Bad marker")
    if a["expires"]<=now:return None
    if a["expires"]>now+300:raise ValueError("Invalid expiry")
    return a

def cancelled(root,session):
    return marker(root,"cancel.json")=={"session":session}

def can_redeem(root,session,expected,worker,now,until):
    return worker==expected and now<until and not cancelled(root,session)

def cancel(root,session,now):
    a=active_invitation(root,now)
    if not a or session!=a["session"]:return {"state":"closed"}
    save_marker(root,"cancel.json",{"session":session})
    return {"state":"cancelling","session":session}

def qr_matrix(invitation):
    import qrcode
    qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,border=4,box_size=1)
    qr.add_data(invitation.payload());qr.make(fit=True)
    m=qr.get_matrix()
    if not 21<=len(m)<=185 or any(len(row)!=len(m) for row in m):raise ValueError("Invalid QR size")
    return ["".join("1" if b else "0" for b in row) for row in m]

def load_helpers():
    protected(LIB,True)
    for f in ("worker-admin-access.py","local_admin_trust.py","lab_local_admin_pairing.py","lab_https_enrollment_decisions.py","local_ssh_recovery.py","ssh_recovery_store.py","remote-admin-broker.py","local_native_authority.py"):
        protected(LIB/f)
    sys.path.insert(0,str(LIB))
    return runpy.run_path(str(LIB/"worker-admin-access.py"))

def support_status(helper,root,role,pin,now):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes,serialization
    store=helper["Store"](TLS,0,lambda:None)
    bind=helper["configured_address"](store)
    leaf=x509.load_pem_x509_certificate(store.snapshot("tls.crt")[0])
    cert={"fingerprint":leaf.fingerprint(hashes.SHA256()).hex(),"expires":int(leaf.not_valid_after_utc.timestamp())}
    active=active_invitation(root,now) if role=="local" else None
    result=support_view(store,bind,cert,role,pin,now,active)
    result["public_certificate_pem"]=leaf.public_bytes(serialization.Encoding.PEM).decode("ascii")
    if role in ("local","admin"):
        try:
            from ssh_recovery_store import root_store,ROOT as SSH_ROOT,SSHD,production_active
            ssh_devices=[]
            if SSH_ROOT.exists():
                entries,_,_=root_store().state()
                ssh_devices=[{"id":id,"fingerprint":v["fingerprint"],"state":v["state"] if now<v["expires"] else "expired","expires":v["expires"]} for id,v in sorted(entries.items())]
            result["ssh"]={"available":SSHD.exists(),"configured":SSH_ROOT.exists(),"running":production_active(),"devices":ssh_devices}
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            result["ssh"]={"available":None,"configured":None,"running":None,"devices":[]}
    # A configured address is distinct from a live listener. No network calls
    # in status, and no access to private key bytes.
    return result

def open_pair(helper,root,role,send):
    import ssl
    from ipaddress import IPv4Network
    fd=os.open(root/"pair.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    session=None;server=None;sid=None;marked=False
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1:raise ValueError("Unsafe invitation lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        store=helper["Store"](TLS,0,lambda:None)
        bind=helper["configured_address"](store)
        subprocess.run(["/usr/bin/systemctl","is-active","--quiet",helper["UNIT"]],check=True,timeout=5)
        with socket.create_connection((bind,18799),timeout=3):pass
        ca=helper["current_server_trust"](store,bind)
        helper["verified_qr_library"]()
        subnet=helper["local_peer"](bind)
        sid=secrets.token_hex(16);until=int(time.time())+300
        if role=="ssh":
            from local_ssh_recovery import SshPairingSession,private_network
            from ssh_recovery_store import root_store,SSHD,trusted_executable
            if not SSHD.exists():raise ValueError("OpenSSH not installed")
            trusted_executable(SSHD)
            private_network(bind,str(subnet))
            recovery=root_store(create=False)
            management=hashlib.sha256(b"microrunner-local-ssh-recovery-v1\0"+ca).hexdigest()[:32]
            session=SshPairingSession(management,bind,ca,str(subnet),lambda w,n:can_redeem(root,sid,management,w,n,until),recovery.grant)
            invitation=session;route="/pair/v1/ssh"
        else:
            store=helper["Store"](TLS,0,lambda:helper["restart_viewer"](bind))
            management=hashlib.sha256(b"microrunner-local-management-v1\0"+ca).hexdigest()[:32]
            session=helper["PairingSession"](management,bind,helper["BOOT_PORT"],ca,lambda w,n:can_redeem(root,sid,management,w,n,until),lambda der,now:store.issue(der,now,role,return_issuer=True))
            invitation=session.invitation;route="/pair/v1/enroll"
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(TLS/"tls.crt",TLS/"tls.key")
        server=helper["PrivatePairServer"]((bind,helper["BOOT_PORT"]),helper["handler_for"](session,f"{bind}:{helper['BOOT_PORT']}",route),ctx,IPv4Network(subnet));server.timeout=1
        active={"session":sid,"role":role,"expires":until}
        matrix=qr_matrix(invitation)
        save_marker(root,"active.json",active);marked=True
        send({"state":"invitation","invitation":active,"qr":matrix})
        completed=None
        while int(time.time())<until and not cancelled(root,sid):
            server.handle_request()
            result=session.result if role=="ssh" else session._result
            if result is not None:
                if completed is None:completed=time.monotonic()
                if time.monotonic()-completed>=15:return
    finally:
        if session is not None:
            if role=="ssh":session.close()
            else:session.revoke_invitation()
        if server is not None:server.server_close()
        if marked:
            a=marker(root,"active.json")
            if a and a.get("session")==sid:(root/"active.json").unlink(missing_ok=True)
        os.close(fd)

def main():
    import pwd
    if os.geteuid()!=0:raise SystemExit(1)
    with socket.socket(fileno=os.dup(0)) as sock:
        sent=False
        def send(value):
            nonlocal sent
            if sent: return
            data=json.dumps(value,ensure_ascii=True,separators=(",",":")).encode()+b"\n"
            if len(data)>65536:raise ValueError("Support response too large")
            sock.settimeout(3);sock.sendall(data);sent=True
        try:
            pid,uid,_=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            incoming=read_wire(sock)
            try:gateway=pwd.getpwnam("mr-worker-web").pw_uid
            except KeyError:gateway=-1
            helper=load_helpers()
            root=checked_runtime(RUNTIME)
            if uid==gateway and uid!=0:
                exact(incoming,{"pin","command"});pin=incoming["pin"];command=incoming["command"]
                remote=runpy.run_path(str(LIB/"remote-admin-broker.py"))
                store=helper["Store"](TLS,0,lambda:None)
                registry=store.snapshot("managed-admin-devices.json",True)
                role=remote["role_for"](pin,registry[0] if registry else b"{}",remote["credential"](TLS,"operator-pins"),int(time.time()))
                if role not in ("admin","viewer"):raise PermissionError("Denied")
                local=False
            else:
                authority=runpy.run_path(str(LIB/"local_native_authority.py"))
                if not authority["native_peer"](pid,uid):raise PermissionError("Physical UI required")
                local=True;role="local";pin=None;command=incoming
            validate(command,local)
            if command["mode"]=="status":send(support_status(helper,root,role,pin,int(time.time())))
            elif command["mode"]=="cancel":send(cancel(root,command["session"],int(time.time())))
            else:open_pair(helper,root,command["role"],send)
        except PermissionError:
            try:send({"state":"denied","reason":"Physical console or approved HTTPS device required."})
            except OSError:pass
        except BlockingIOError:send({"state":"busy","reason":"Another invitation or protected update is active."})
        except (ValueError,OSError,TypeError,KeyError,RuntimeError,ImportError,subprocess.SubprocessError):
            try:send({"state":"unavailable","reason":"Protected HTTPS/SSH support configuration is not available."})
            except OSError:pass

if __name__=="__main__":main()
