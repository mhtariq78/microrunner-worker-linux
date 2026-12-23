#!/usr/bin/env python3
'''Narrow dedicated-host preference broker. No VM creation, BIOS, hypervisor,
kernel module, group membership, service dispatch, or guest control.
'''
import fcntl,json,os,pwd,re,runpy,socket,stat,struct,subprocess,time
from pathlib import Path

ROOT=Path("/etc/microrunner")
MARK="tiny-linux-dedicated.enabled"
BIN=Path("/usr/local/bin/microrunner")
RUNTIME_USER="mr-virtualization"
LIMIT=4096

def unique(items):
    d=dict(items)
    if len(d)!=len(items):raise ValueError("Duplicate field")
    return d

def protected(path,is_dir=False,owner=0):
    s=path.lstat()
    if path.resolve(strict=True)!=path or s.st_uid!=owner or s.st_mode&0o022 or not (stat.S_ISDIR(s.st_mode) if is_dir else stat.S_ISREG(s.st_mode)):
        raise ValueError("Untrusted runtime configuration")
    return s

def marker(root):
    p=root/MARK
    try:s=protected(p)
    except FileNotFoundError:return None
    if s.st_nlink!=1 or s.st_size!=0:raise ValueError("Invalid existing runtime opt-in")
    return (s.st_dev,s.st_ino)

def read_probe():
    # Never infer actual runtime KVM permissions from the sandboxed UI,
    # or run the KVM check as root: use only the dedicated runtime identity.
    try:user=pwd.getpwnam(RUNTIME_USER)
    except KeyError:return None,"Dedicated VM runtime account is not configured."
    if user.pw_uid==0 or user.pw_gid==0:return None,"Dedicated account is invalid."
    protected(BIN);protected(Path("/usr/bin/setpriv"))
    try:
        r=subprocess.run(["/usr/bin/setpriv","--reuid",str(user.pw_uid),"--regid",str(user.pw_gid),"--init-groups","--no-new-privs",str(BIN),"--virtualization-preflight"],capture_output=True,check=True,timeout=5,
                         env={"PATH":"/usr/bin:/bin","LANG":"C"})
        if not 0<len(r.stdout)<=LIMIT:raise ValueError("Invalid preflight")
        v=json.loads(r.stdout,object_pairs_hook=unique)
        if type(v) is not dict or set(v)!={"opted_in","state","checks","qualified","dispatch_enabled"} or v["qualified"] is not False or v["dispatch_enabled"] is not False:
            raise ValueError("Invalid preflight")
        checks=v["checks"]
        if type(checks) is not list or len(checks)!=5 or any(type(c) is not dict or set(c)!={"label","passed"} or type(c["label"]) is not str or type(c["passed"]) is not bool for c in checks):raise ValueError("Invalid preflight checks")
        return checks,"Dedicated runtime preflight; no VM or job started."
    except (ValueError,OSError,subprocess.SubprocessError):return None,"Dedicated runtime preflight unavailable."

def snapshot(root,probe):
    current=marker(root) is not None
    checks,reason=probe()
    ready=checks is not None and len(checks)==5 and all(c["passed"] is True for c in checks)
    return {"opted_in":current,"can_enable":ready,"can_manage":True,"checks":checks,
            "state":"Preflight passed" if current and ready else "Blocked" if current else "Off",
            "qualified":False,"dispatch_enabled":False,"reason":reason}

def operate(root,command,probe,resources=None):
    if type(command) is not dict or command.get("action")!="virtualization":raise ValueError("Invalid command")
    mode=command.get("mode")
    if mode=="status" and set(command)=={"action","mode"}:
        protected(root,True);return snapshot(root,probe)
    settings=mode in ("settings_status","settings_save")
    if not settings and (mode not in ("enable","disable") or set(command)!={"action","mode","expected"} or type(command["expected"]) is not bool):raise ValueError("Invalid command")
    protected(root,True)
    fd=os.open(root/".virtualization-pref.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077 or s.st_nlink!=1:raise ValueError("Invalid policy lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        before=marker(root)
        if settings:
            if resources is None:
                helper=Path("/usr/libexec/microrunner/virtualization-resource-settings.py")
                protected(helper)
                resources=runpy.run_path(str(helper))
            checks,_=probe()
            return resources["operate"](root,command,before is not None,resources["measure"](checks))
        if (before is not None)!=command["expected"]:raise ValueError("Runtime preference changed; refresh.")
        if mode=="enable" and before is None:
            checks,reason=probe()
            if checks is None or len(checks)!=5 or not all(c["passed"] is True for c in checks):raise PermissionError(reason)
            file=os.open(root/MARK,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o644)
            try:os.fchmod(file,0o644);os.fsync(file)
            finally:os.close(file)
        elif mode=="disable" and before is not None:
            if marker(root)!=before:raise ValueError("Runtime preference changed.")
            (root/MARK).unlink()
        d=os.open(root,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)
        return snapshot(root,probe)
    finally:os.close(fd)

def read_wire(sock):
    sock.settimeout(3);buf=bytearray()
    while len(buf)<=LIMIT and b"\n" not in buf:
        chunk=sock.recv(min(512,LIMIT+1-len(buf)))
        if not chunk:break
        buf.extend(chunk)
    if len(buf)>LIMIT or not buf.endswith(b"\n") or buf.count(b"\n")!=1:raise ValueError("Invalid request")
    return json.loads(buf,object_pairs_hook=unique)

def allowed_local(uid,pid):
    if uid==pwd.getpwnam("mr-admin").pw_uid and uid!=0:return True
    helper=Path("/usr/libexec/microrunner/local_native_authority.py")
    protected(helper)
    return runpy.run_path(str(helper))["native_peer"](pid,uid)

def remote_command(data):
    if type(data) is not dict or set(data)!={"pin","command"}:raise PermissionError("Invalid remote authority")
    module=Path("/usr/libexec/microrunner/remote-admin-broker.py")
    protected(module);broker=runpy.run_path(str(module))
    home=ROOT/"https-ui";protected(home,True)
    role=broker["role_for"](data["pin"],broker["credential"](home,"managed-admin-devices.json"),broker["credential"](home,"operator-pins"),int(time.time()))
    if role!="admin":raise PermissionError("Explicit paired Admin required")
    return data["command"]

def main():
    if os.geteuid()!=0:raise SystemExit(1)
    with socket.socket(fileno=os.dup(0)) as sock:
        try:
            pid,uid,_=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
            incoming=read_wire(sock)
            try:gateway=pwd.getpwnam("mr-worker-web").pw_uid
            except KeyError:gateway=-1
            if uid!=0 and uid==gateway:command=remote_command(incoming)
            elif allowed_local(uid,pid):command=incoming
            else:raise PermissionError("Runtime administrator required")
            result=operate(ROOT,command,read_probe)
        except PermissionError:result={"can_manage":False,"state":"Blocked","reason":"Runtime control not authorized or prerequisite failed."}
        except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError):result={"can_manage":False,"state":"Unavailable","reason":"Refresh protected runtime configuration."}
        try:sock.sendall(json.dumps(result,separators=(",",":")).encode()+b"\n")
        except OSError:pass
if __name__=="__main__":main()
