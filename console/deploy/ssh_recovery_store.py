"""Root-owned, dedicated SSH recovery key store. No existing SSH files touched."""
from contextlib import contextmanager
from hashlib import sha256
from datetime import datetime,timezone
import json,os,stat,subprocess,socket,time
from pathlib import Path
from local_admin_trust import Store
from local_ssh_recovery import ROOT,KEYGEN,PORT,private_network,ssh_public,authorized_line,config

UNIT="microrunner-ssh-recovery.service"
SSHD=Path("/usr/sbin/sshd")
SYSTEMCTL=Path("/usr/bin/systemctl")
def trusted_executable(path):
    st=path.lstat()
    if path.resolve(strict=True)!=path or st.st_uid!=0 or st.st_mode&0o022 or not stat.S_ISREG(st.st_mode) or not st.st_mode&0o111:
        raise ValueError("Untrusted recovery executable")
    return str(path)

def protected_directory(path,owner):
    s=path.lstat()
    if path.resolve(strict=True)!=path or not stat.S_ISDIR(s.st_mode) or s.st_uid!=owner or s.st_mode&0o022:raise ValueError("Untrusted SSH recovery directory")

def root_store(create=False):
    parent=ROOT.parent
    protected_directory(parent,0)
    if create and not ROOT.exists():
        ROOT.mkdir(mode=0o755)
        ROOT.chmod(0o755)
    protected_directory(ROOT,0)
    if stat.S_IMODE(ROOT.stat().st_mode)!=0o755:raise ValueError("Dedicated SSH directory must be root-owned and traversable (0755)")
    return RecoveryStore(ROOT,0,os.getgid(),production_validate,production_start,production_stop,production_active)

def production_active():
    control=trusted_executable(SYSTEMCTL)
    return subprocess.run([control,"is-active","--quiet",UNIT],timeout=5).returncode==0

def production_validate(path):
    if not SSHD.exists():raise ValueError("OpenSSH server is not installed; no installation was attempted")
    if not Path("/run/sshd").is_dir():raise ValueError("OpenSSH privilege-separation directory is unavailable; use the reviewed OpenSSH setup")
    protected_directory(Path("/run/sshd"),0)
    subprocess.run([trusted_executable(SSHD),"-t","-f",str(path)],check=True,timeout=8,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    control=trusted_executable(SYSTEMCTL)
    unit=subprocess.run([control,"show",UNIT,"-p","FragmentPath","-p","DropInPaths","-p","ExecStart"],check=True,timeout=5,capture_output=True,text=True).stdout
    props=dict(line.split("=",1) for line in unit.splitlines() if "=" in line)
    fragment=Path(props.get("FragmentPath",""))
    if str(fragment) not in ("/etc/systemd/system/"+UNIT,"/usr/lib/systemd/system/"+UNIT) or props.get("DropInPaths")!="":
        raise ValueError("Unexpected dedicated SSH unit configuration")
    st=fragment.lstat()
    if fragment.resolve(strict=True)!=fragment or st.st_uid!=0 or not stat.S_ISREG(st.st_mode) or st.st_mode&0o022:
        raise ValueError("Untrusted dedicated SSH unit")
    if "argv[]=/usr/sbin/sshd -D -e -f /etc/microrunner/ssh-recovery/sshd_config ;" not in props.get("ExecStart",""):
        raise ValueError("Dedicated SSH unit command differs from review")

def production_start(address):
    control=trusted_executable(SYSTEMCTL)
    if not production_active():subprocess.run([control,"start",UNIT],check=True,timeout=15,stdout=subprocess.DEVNULL)
    # Type=simple can be active before sshd binds. Wait for the exact
    # listener banner, without restarting repeatedly or opening another port.
    deadline=time.monotonic()+10
    while True:
        if not production_active():raise RuntimeError("Dedicated SSH service not active")
        try:
            with socket.create_connection((address,PORT),timeout=2) as conn:
                conn.settimeout(2)
                if not conn.recv(256).startswith(b"SSH-2.0-"):raise RuntimeError("Dedicated SSH listener did not answer")
            return
        except ConnectionRefusedError:
            if time.monotonic()>=deadline:raise RuntimeError("Dedicated SSH listener startup deadline exceeded")
            time.sleep(0.2)

def production_stop():
    subprocess.run([trusted_executable(SYSTEMCTL),"stop",UNIT],check=True,timeout=15,stdout=subprocess.DEVNULL)
    if production_active():raise RuntimeError("Dedicated SSH listener did not stop")

def id_for(key):return sha256(key.encode("ascii")).hexdigest()[:16]
def clean_public(raw):
    p=raw.decode("ascii").split()
    if len(p)<2:raise ValueError("Invalid dedicated host public key")
    return ssh_public(" ".join(p[:2]))[0]

class RecoveryStore:
    def __init__(self,root,owner,gid,validate,start,stop,active):
        self.root=Path(root);self.owner=owner;self.gid=gid
        protected_directory(self.root,owner)
        self.files=Store(self.root,owner,lambda:None)
        self.validate=validate;self.start=start;self.stop=stop;self.active=active

    def atomic(self,name,raw,mode):
        self.files.write(name,raw,(self.owner,self.gid,mode))

    def host_public(self):
        private=self.files.snapshot("host_ed25519",True);public=self.files.snapshot("host_ed25519.pub",True)
        if (private is None)!=(public is None):raise ValueError("Incomplete dedicated host key; inspect locally")
        if private is None:
            if self.active():raise ValueError("Active SSH recovery has no dedicated host key")
            subprocess.run([trusted_executable(KEYGEN),"-q","-t","ed25519","-N","","-C","MicroRunner dedicated recovery","-f",str(self.root/"host_ed25519")],check=True,timeout=8)
            private=self.files.snapshot("host_ed25519");public=self.files.snapshot("host_ed25519.pub")
        if private[1][2]!=0o600:raise ValueError("Dedicated host key must be private")
        found=clean_public(public[0])
        derived=clean_public(subprocess.run([trusted_executable(KEYGEN),"-y","-f",str(self.root/"host_ed25519")],check=True,timeout=5,capture_output=True).stdout)
        if found!=derived:raise ValueError("Dedicated host key pair mismatch")
        return found

    def state(self):
        registry=self.files.snapshot("devices.json",True);keys=self.files.snapshot("authorized_keys",True)
        if (registry is None)!=(keys is None):raise ValueError("Incomplete dedicated SSH grant store")
        if registry is None:return {},None,None
        if registry[1][2]!=0o600 or keys[1][2]!=0o644:raise ValueError("Unexpected dedicated grant permissions")
        entries=json.loads(registry[0])
        if type(entries) is not dict or len(entries)>64:raise ValueError("Invalid dedicated device registry")
        for id,v in entries.items():
            if type(v) is not dict or set(v)!={"public","fingerprint","address","subnet","created","expires","state"}:raise ValueError("Invalid SSH device record")
            k,p=ssh_public(v["public"])
            if id!=id_for(k) or p!=v["fingerprint"] or v["state"] not in ("active","revoked"):raise ValueError("Invalid SSH device identity")
            if type(v["created"]) is not int:raise ValueError("Invalid SSH grant timestamp")
            authorized_line(k,v["address"],v["subnet"],v["expires"],v["created"])
        if keys[0]!=self.render(entries):raise ValueError("Unreviewed dedicated authorized_keys content")
        return entries,registry,keys

    def render(self,entries):
        return "".join(authorized_line(v["public"],v["address"],v["subnet"],v["expires"],v["created"]) for _,v in sorted(entries.items()) if v["state"]=="active").encode("ascii")

    def restore(self,name,old):
        if old is None:
            current=self.files.snapshot(name,True)
            if current is not None:(self.root/name).unlink()
        else:self.files.write(name,*old)

    def grant(self,public,address,subnet,now):
        private_network(address,subnet);k,pin=ssh_public(public);identifier=id_for(k)
        with self.files.locked():
            if type(now) is not int or now<0:raise ValueError("Invalid SSH grant time")
            oldcfg=self.files.snapshot("sshd_config",True)
            candidate=config(address,subnet).encode("ascii")
            if oldcfg is not None and (oldcfg[0]!=candidate or oldcfg[1][2]!=0o644):raise ValueError("Dedicated SSH address or configuration changed; inspect locally")
            entries,oldreg,oldkeys=self.state()
            if identifier in entries or len(entries)>=64:raise ValueError("Dedicated device already recorded or registry full")
            was_active=self.active()
            if was_active and oldcfg is None:raise ValueError("Unexpected running dedicated SSH recovery")
            # Installed host key is independent of the system OpenSSH host key.
            host=self.host_public()
            entries[identifier]={"public":k,"fingerprint":pin,"address":address,"subnet":subnet,"created":now,"expires":now+30*86400,"state":"active"}
            try:
                if oldcfg is None:self.atomic("sshd_config",candidate,0o644)
                self.validate(self.root/"sshd_config")
                # Validate before publishing a key: an already-running daemon
                # reads this file during authentication, without restart.
                if was_active:self.start(address)
                self.atomic("devices.json",json.dumps(entries,sort_keys=True,separators=(",",":")).encode("ascii"),0o600)
                self.atomic("authorized_keys",self.render(entries),0o644)
                self.start(address)
                return host
            except BaseException:
                # Stop only the independently started recovery listener, never ssh.service.
                try:
                    if not was_active and self.active():self.stop()
                finally:
                    self.restore("authorized_keys",oldkeys);self.restore("devices.json",oldreg);self.restore("sshd_config",oldcfg)
                raise

    def list(self,now):
        with self.files.locked():
            entries,_,_=self.state()
            return [(id,v["fingerprint"],v["state"] if now<v["expires"] else "expired",v["expires"]) for id,v in sorted(entries.items())]

    def revoke(self,identifier):
        with self.files.locked():
            entries,oldreg,oldkeys=self.state()
            if identifier not in entries or entries[identifier]["state"]!="active":raise ValueError("Unrecognized active recovery device")
            entries[identifier]["state"]="revoked"
            try:
                self.atomic("authorized_keys",self.render(entries),0o644)
                self.atomic("devices.json",json.dumps(entries,sort_keys=True,separators=(",",":")).encode("ascii"),0o600)
            except BaseException:
                self.restore("authorized_keys",oldkeys);self.restore("devices.json",oldreg);raise
            # Existing established sessions are not interrupted by revocation;
            # no new authentication is possible with this key.
            return True
