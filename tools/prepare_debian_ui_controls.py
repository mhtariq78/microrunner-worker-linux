#!/usr/bin/env python3
"""UI-only broker deployment preparation. Never restarts the Worker or publishes routes.

Default: read-only preflight against a verified immutable review bundle.
--prepare: explicitly install the reviewed fixed files after exact baseline
review, with byte-for-byte rollback. Sockets are NOT enabled, systemd is NOT
reloaded, and no credentials, enrollment, job policy or connector are modified.
"""
import argparse, hashlib, json, os, stat, tempfile, subprocess
from pathlib import Path
from preflight_debian_shared_ui import file_info, verify_bundle, stable_digest, HEX

LIB="/usr/libexec/microrunner"
UNITS="/etc/systemd/system"
CODE=("kamaji-ui-enroll.py","remote-admin-broker.py","local_native_authority.py","virtualization-admin.py",
      "virtualization-resource-settings.py","tunnel-drafts.py","admin-support.py","worker-admin-access.py",
      "lab_local_admin_pairing.py","lab_https_enrollment_decisions.py","local_admin_trust.py","local_ssh_recovery.py",
      "ssh_recovery_store.py","debian-worker-display.py")
SOCKETS=("microrunner-kamaji-enroll-native","microrunner-remote-admin",
         "microrunner-virtualization-local","microrunner-virtualization-native","microrunner-virtualization-remote",
         "microrunner-tunnel-drafts-local","microrunner-tunnel-drafts-native","microrunner-tunnel-drafts-remote",
         "microrunner-admin-support-native","microrunner-admin-support-remote")
UNIT_FILES=tuple(n+s for n in SOCKETS for s in (".socket","@.service"))+("microrunner-ssh-recovery.service","microrunner-ui-evidence.service")
ROOT_DIRS=("/etc/microrunner/tunnel-drafts","/etc/microrunner/ssh-recovery")
# No job/worker binary, credential, grant, or dispatch path occurs in this map.
TARGETS={**{f"{LIB}/{n}":(f"staged/{n}",0o644) for n in CODE},
         **{f"{UNITS}/{n}":(f"staged/{n}",0o644) for n in UNIT_FILES},
         f"{LIB}/vendor/qrcode-8.2-py3-none-any.whl":("staged/qrcode-8.2-py3-none-any.whl",0o644)}
CAP=2*1024*1024
QR_WHEEL_SHA256="16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f"

def p(root,name):
    return root/name.lstrip("/")

def protected_dir(path):
    st=path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022 or path.resolve(strict=True)!=path:
        raise ValueError("Unprotected directory: "+str(path))
    return path

def checked_file(path):
    info=file_info(path,contents=True,max_size=CAP)
    if info["state"] not in ("regular","absent"):raise ValueError("Unreviewed existing path: "+str(path))
    if info["state"]=="regular" and ("sha256" not in info or info["uid"]!=0 or int(info["mode"],8)&0o7000):
        raise ValueError("Unprotected file: "+str(path))
    return info

def bytes_for(path,info):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        raw=f.read(CAP+1)
    if len(raw)!=info["bytes"] or hashlib.sha256(raw).hexdigest()!=info["sha256"]:
        raise ValueError("File changed during review")
    return raw

def plan(bundle,manifest,profile,root=Path("/")):
    if profile not in ("preview","standard"):raise ValueError("Unrecognized enrollment profile")
    verify_bundle(bundle,manifest)
    records={}
    for dest,(src,mode) in TARGETS.items():
        item=bundle/src
        info=checked_file(item)
        if info["state"]!="regular":raise ValueError("Incomplete UI controls bundle: "+src)
        raw=bytes_for(item,info)
        if src.endswith(".whl") and info["sha256"]!=QR_WHEEL_SHA256:raise ValueError("Unreviewed QR wheel")
        # Standard is a closed adaptation of the already reviewed preview
        # service. Never redirect an existing Worker to the other profile.
        if profile=="standard" and dest.endswith("/microrunner-remote-admin@.service"):
            before=b"User=mr-vps-preview\nGroup=mr-vps-preview\n"
            command=b"remote-admin-broker.py preview\n"
            state=b"ReadWritePaths=/var/lib/mr-vps-preview\n"
            if any(raw.count(v)!=1 for v in (before,command,state)):raise ValueError("Unexpected remote Admin service template")
            raw=raw.replace(before,b"User=microrunner-worker\nGroup=microrunner-worker\n").replace(command,b"remote-admin-broker.py standard\n").replace(state,b"ReadWritePaths=/var/lib/microrunner/production-enrollment\n")
        if profile=="standard" and dest.endswith("/microrunner-kamaji-enroll-native@.service"):
            # This particular native unit must explicitly match the selected
            # enrollment profile; fail closed on any unexpected template.
            originals=(b"kamaji-ui-enroll.py preview native\n",b"User=mr-vps-preview\n",b"Group=mr-vps-preview\n",b"ReadWritePaths=/var/lib/mr-vps-preview\n")
            replacements=(b"kamaji-ui-enroll.py standard native\n",b"User=microrunner-worker\n",b"Group=microrunner-worker\n",b"ReadWritePaths=/var/lib/microrunner/production-enrollment\n")
            if any(raw.count(v)!=1 for v in originals):raise ValueError("Unexpected native enrollment template")
            for old,new in zip(originals,replacements):raw=raw.replace(old,new)
        if profile=="preview" and dest.endswith("/microrunner-ui-evidence.service"):
            originals=(b"User=microrunner-worker\n",b"ConditionPathIsDirectory=/var/lib/microrunner/production-enrollment\n",b"debian-worker-display.py --profile production\n",b"ReadWritePaths=/var/lib/microrunner/production-enrollment\n")
            replacements=(b"User=mr-vps-preview\n",b"ConditionPathIsDirectory=/var/lib/mr-vps-preview\n",b"debian-worker-display.py --profile preview\n",b"ReadWritePaths=/var/lib/mr-vps-preview\n")
            if any(raw.count(v)!=1 for v in originals):raise ValueError("Unexpected evidence service template")
            for old,new in zip(originals,replacements):raw=raw.replace(old,new)
        old=checked_file(p(root,dest))
        records[dest]={"old":old,"new_sha256":hashlib.sha256(raw).hexdigest(),"mode":mode,"raw":raw}
    dirs={}
    for name in ROOT_DIRS:
        dst=p(root,name);info=file_info(dst)
        if info["state"] not in ("absent","directory"):raise ValueError("Unreviewed protected directory")
        if info["state"]=="directory":protected_dir(dst)
        dirs[name]=info
    # Parent dirs are fixed targets; absent vendor dir is created only within
    # protected LIB. Existing new directories are preserved.
    for name in (LIB,UNITS,"/etc/microrunner"):
        protected_dir(p(root,name))
    vendor=p(root,LIB+"/vendor")
    if vendor.exists() or vendor.is_symlink():protected_dir(vendor)
    baseline={"profile":profile,"targets":{k:v["old"] for k,v in records.items()},"dirs":dirs,"vendor":file_info(vendor)}
    return records,dirs,baseline,stable_digest(baseline)

def atomic(path,data,mode,uid,gid):
    protected_dir(path.parent)
    fd,tmp=tempfile.mkstemp(prefix=".mr-ui-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);os.fchmod(f.fileno(),mode);os.fchown(f.fileno(),uid,gid);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        d=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)
    finally:
        try:os.unlink(tmp)
        except FileNotFoundError:pass

def restore(root,back,records,done):
    for dest in reversed(done):
        info=records[dest]["old"];dst=p(root,dest)
        got=checked_file(dst)
        if got==info:continue
        if got.get("sha256")!=records[dest]["new_sha256"]:raise ValueError("File changed since preparation: "+dest)
        if info["state"]=="absent":dst.unlink()
        else:
            previous=back/"files"/dest.lstrip("/")
            raw=bytes_for(previous,info)
            atomic(dst,raw,int(info["mode"],8),info["uid"],info["gid"])

def require_quiescence():
    """Existing sockets can otherwise execute newly installed Python immediately."""
    result=subprocess.run(["/usr/bin/systemctl","list-units","--all","--plain","--no-legend","--no-pager"],
                          check=True,capture_output=True,text=True,timeout=15)
    for line in result.stdout.splitlines():
        fields=line.split()
        if len(fields)<4:continue
        unit,_,active,_=fields[:4]
        relevant=(unit in UNIT_FILES or any(unit.startswith(n+"@") and unit.endswith(".service") for n in SOCKETS))
        if relevant and active not in ("inactive","failed"):
            raise ValueError("UI control currently active: "+unit+"; use a guarded activation transaction")
    # Also reject an untracked process binding any relevant endpoint.
    unix=Path("/proc/net/unix").read_text().splitlines()
    for line in unix[1:]:
        fields=line.split()
        if len(fields)>7 and fields[7] in {"/run/"+n+".sock" for n in SOCKETS}:
            raise ValueError("UI socket is still bound: "+fields[7])

def prepare(bundle,manifest,profile,expected,root=Path("/"),backup_base=Path("/opt/microrunner")):
    records,dirs,base,digest=plan(bundle,manifest,profile,root)
    if not HEX.fullmatch(expected) or expected!=digest:raise ValueError("Baseline changed; review before preparation")
    if root==Path("/"):require_quiescence()
    protected_dir(backup_base)
    back=backup_base/("ui-controls-backup-"+manifest[:16])
    back.mkdir(mode=0o700)
    created=[];done=[]
    try:
        for dest,record in records.items():
            old=record["old"]
            if old["state"]=="regular":
                target=back/"files"/dest.lstrip("/")
                target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                atomic(target,bytes_for(p(root,dest),old),int(old["mode"],8),0,0)
        atomic(back/"baseline.json",json.dumps(base,sort_keys=True).encode(),0o600,0,0)
        # Before first write, re-evaluate every protected path, exact old file
        # digest, and source manifest. Never chase an independently moved file.
        _,_,_,recheck=plan(bundle,manifest,profile,root)
        if recheck!=digest:raise ValueError("Baseline changed during preparation")
        if root==Path("/"):require_quiescence()
        for name,mode in ((LIB+"/vendor",0o755),(ROOT_DIRS[0],0o700),(ROOT_DIRS[1],0o755)):
            dst=p(root,name)
            if not dst.exists():
                dst.mkdir(mode=mode);dst.chmod(mode);created.append(dst)
            else:protected_dir(dst)
        for dest,record in records.items():
            dst=p(root,dest)
            if checked_file(dst)!=record["old"]:raise ValueError("Concurrent file change: "+dest)
            if record["old"].get("sha256")==record["new_sha256"] and record["old"].get("mode")==format(record["mode"],"04o") and record["old"].get("gid")==0:continue
            done.append(dest)
            atomic(dst,record["raw"],record["mode"],0,0)
            if checked_file(dst).get("sha256")!=record["new_sha256"]:raise ValueError("Install hash differs")
        result={"baseline":digest,"manifest":manifest,"profile":profile,"prepared":done,"services_changed":False,"status":"prepared-not-active","created_dirs":[str(x) for x in created]}
        atomic(back/"prepared.json",json.dumps(result,sort_keys=True).encode(),0o600,0,0)
        return result
    except BaseException:
        restore(root,back,records,done)
        for path in reversed(created):
            try:path.rmdir()
            except OSError:pass
        raise

def rollback_prepared(bundle,manifest,profile,expected,root=Path("/"),backup_base=Path("/opt/microrunner")):
    """Restore the closed UI-only snapshot after a later activation failure."""
    if not HEX.fullmatch(manifest) or not HEX.fullmatch(expected):raise ValueError("Exact reviewed baseline and manifest required")
    protected_dir(backup_base)
    back=protected_dir(backup_base/("ui-controls-backup-"+manifest[:16]))
    def read_json(name):
        file=back/name;info=checked_file(file)
        if info["state"]!="regular":raise ValueError("Missing preparation snapshot")
        return json.loads(bytes_for(file,info))
    base=read_json("baseline.json");receipt=read_json("prepared.json")
    if stable_digest(base)!=expected or base.get("profile")!=profile:
        raise ValueError("Rollback baseline differs")
    if receipt.get("baseline")!=expected or receipt.get("manifest")!=manifest or receipt.get("profile")!=profile or receipt.get("status")!="prepared-not-active":
        raise ValueError("Rollback preparation receipt differs")
    original=base.get("targets")
    if not isinstance(original,dict) or set(original)!=set(TARGETS):raise ValueError("Unexpected baseline targets")
    records,_,_,_=plan(bundle,manifest,profile,root)
    done=[]
    # Verify every relevant current file and every rollback source first.
    # A concurrent change refuses the entire rollback before the first write.
    for dest,record in records.items():
        old=original[dest]
        if old.get("state") not in ("regular","absent"):raise ValueError("Invalid snapshot state")
        if old["state"]=="regular":
            previous=back/"files"/dest.lstrip("/")
            got=checked_file(previous)
            if got.get("sha256")!=old.get("sha256") or got.get("bytes")!=old.get("bytes"):raise ValueError("Rollback snapshot bytes differ")
            bytes_for(previous,old)
        new={"state":"regular","sha256":record["new_sha256"],"bytes":len(record["raw"]),"uid":0,"gid":0,"mode":format(record["mode"],"04o")}
        current=checked_file(p(root,dest))
        if current!=old and current!=new:raise ValueError("Concurrent rollback file change: "+dest)
        if old!=new:done.append(dest)
        record["old"]=old
    if receipt.get("prepared")!=done:raise ValueError("Prepared target closure differs")
    # The only removable directories are those created by this preparation;
    # retain any directory with data, even after a failed activation.
    expected_dirs=[]
    for name,old in [(LIB+"/vendor",base["vendor"])]+[(n,base["dirs"][n]) for n in ROOT_DIRS]:
        if name not in (LIB+"/vendor",*ROOT_DIRS):raise ValueError("Unexpected directory")
        if old.get("state")=="absent":expected_dirs.append(str(p(root,name)))
    if receipt.get("created_dirs")!=expected_dirs:raise ValueError("Created directory closure differs")
    if root==Path("/"):require_quiescence()
    restore(root,back,records,done)
    retained=[]
    for name in reversed(expected_dirs):
        directory=Path(name)
        if not directory.exists() and not directory.is_symlink():continue
        protected_dir(directory)
        try:directory.rmdir()
        except OSError:retained.append(name)
    result={"status":"rolled-back","manifest":manifest,"baseline":expected,"services_changed":False,"retained_dirs":retained}
    atomic(back/"rolled-back.json",json.dumps(result,sort_keys=True).encode(),0o600,0,0)
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle",required=True,type=Path);ap.add_argument("--manifest-sha256",required=True)
    ap.add_argument("--profile",required=True,choices=("preview","standard"));action=ap.add_mutually_exclusive_group();action.add_argument("--prepare-reviewed",action="store_true");action.add_argument("--rollback-prepared",action="store_true")
    ap.add_argument("--baseline-sha256")
    a=ap.parse_args()
    if os.geteuid()!=0:raise SystemExit("Run as root for protected review")
    bundle=protected_dir(a.bundle.resolve(strict=True))
    if a.rollback_prepared:
        if not a.baseline_sha256:ap.error("Reviewed baseline required")
        result=rollback_prepared(bundle,a.manifest_sha256,a.profile,a.baseline_sha256)
    elif a.prepare_reviewed:
        if not a.baseline_sha256:ap.error("Reviewed baseline required")
        result=prepare(bundle,a.manifest_sha256,a.profile,a.baseline_sha256)
    else:
        records,dirs,base,digest=plan(bundle,a.manifest_sha256,a.profile)
        result={"status":"review-only","baseline":digest,"profile":a.profile,"targets":{k:{"old":v["old"],"new_sha256":v["new_sha256"]} for k,v in records.items()},"dirs":dirs,"services_changed":False}
    print(json.dumps(result,sort_keys=True))
if __name__=="__main__":main()
