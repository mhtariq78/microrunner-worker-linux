#!/usr/bin/env python3
"""Headless viewer-only proof exchange for an explicitly authorized local trial.

A non-root operator can deliver only a signed observation of the exact staged
HTML through a private spool. No arbitrary root command, remote root login,
credential renewal, or Worker dispatch authority is granted by this helper.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

NAMESPACE = "microrunner-viewer-trial-v1"
IDENTITY = "mr-viewer-observer"
HEX = re.compile(r"[a-f0-9]{64}")
NONCE = re.compile(r"[a-f0-9]{16}")
PUBLIC = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]{68}")
KEYGEN = Path("/usr/bin/ssh-keygen")
MAX_PROOF = 4096

def read_regular(directory_fd,name,limit,owner=None):
    fd=os.open(name,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory_fd)
    try:
        s=os.fstat(fd)
        if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or
            not 0<s.st_size<=limit or (owner is not None and s.st_uid!=owner)):
            raise ValueError("Unexpected proof file")
        raw=os.read(fd,limit+1)
        if len(raw)!=s.st_size:
            raise ValueError("Proof file changed during read")
        return raw
    finally:os.close(fd)

def canonical(nonce,html,expires):
    if not NONCE.fullmatch(nonce) or not HEX.fullmatch(html) or type(expires) is not int or expires<0:
        raise ValueError("Invalid trial proof tuple")
    return (NAMESPACE+"\n"+nonce+"\n"+html+"\n"+str(expires)+"\n").encode("ascii")

def pin_public(public):
    if not PUBLIC.fullmatch(public):
        raise ValueError("Expected single canonical Ed25519 observer public key")
    return hashlib.sha256(public.encode("ascii")).hexdigest()

def verify_signature(public,signature,message,expected_pin,keygen=KEYGEN):
    if pin_public(public)!=expected_pin:
        raise ValueError("Observer pin differs")
    if (not isinstance(signature,bytes) or not 1<=len(signature)<=MAX_PROOF or
        not signature.startswith(b"-----BEGIN SSH SIGNATURE-----\n") or
        not signature.endswith(b"-----END SSH SIGNATURE-----\n")):
        raise ValueError("Invalid proof signature")
    info=keygen.lstat()
    if keygen.resolve()!=keygen or not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
        raise ValueError("Untrusted ssh-keygen")
    with tempfile.TemporaryDirectory(prefix="mr-viewer-proof-") as temp:
        folder=Path(temp)
        (folder/"signers").write_text(IDENTITY+' namespaces="'+NAMESPACE+'" '+public+"\n",encoding="ascii")
        (folder/"sig").write_bytes(signature)
        result=subprocess.run([str(keygen),"-Y","verify","-f",str(folder/"signers"),"-I",IDENTITY,
                               "-n",NAMESPACE,"-s",str(folder/"sig")],
                              input=message,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
        if result.returncode!=0:raise PermissionError("Independent viewer proof signature rejected")

@contextlib.contextmanager
def private_spool(path,uid):
    if uid<=0 or path.resolve(strict=True)!=path:raise ValueError("Invalid non-root proof spool")
    fd=os.open(path,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        info=os.fstat(fd)
        if info.st_uid!=uid or stat.S_IMODE(info.st_mode)!=0o700:
            raise ValueError("Proof spool must be owned by the selected non-root operator, mode 0700")
        yield fd
    finally:os.close(fd)

def publish_challenge(fd,trial):
    nonce=trial["nonce"];html=trial["expected_html_sha256"];expires=trial["expires"]
    canonical(nonce,html,expires)
    raw=json.dumps({"schema":1,"nonce":nonce,"html_sha256":html,"expires":expires},
                   separators=(",",":"),sort_keys=True).encode("ascii")+b"\n"
    name="challenge-"+nonce+".json"
    f=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o644,dir_fd=fd)
    with os.fdopen(f,"wb") as out:
        os.fchmod(out.fileno(),0o644);out.write(raw);out.flush();os.fsync(out.fileno())
    return name

def verify_observation(fd,trial,uid,public,pin,now):
    nonce=trial["nonce"];html=trial["expected_html_sha256"];expires=trial["expires"]
    message=canonical(nonce,html,expires)
    if not now<expires:raise ValueError("Viewer trial proof expired")
    # The receipt contains only the canonical signed tuple, not commands,
    # owner claims or arbitrary JSON. The signed message is reconstructed.
    signature=read_regular(fd,"proof-"+nonce+".sig",MAX_PROOF,owner=uid)
    verify_signature(public,signature,message,pin)
    return html

def run_trial(a,expected,manifest,helper,old_path,old_sha,spool,uid,public,pin):
    if pin_public(public)!=pin:raise ValueError("Observer key pin mismatch")
    trial=None
    with private_spool(spool,uid) as fd:
        try:
            with a.locked():
                trial=a.begin(expected,manifest,helper,old_path,old_sha)
            publish_challenge(fd,trial)
            print("VIEWER_TRIAL_AWAITING_SIGNED_PROOF "+trial["nonce"],flush=True)
            while int(time.time())<trial["expires"]:
                try:
                    html=verify_observation(fd,trial,uid,public,pin,int(time.time()))
                except FileNotFoundError:
                    time.sleep(0.25)
                    continue
                with a.locked():
                    result=a.confirm(trial["nonce"],html)
                print("VIEWER_ACTIVATED "+json.dumps(result,sort_keys=True),flush=True)
                return result
            raise TimeoutError("Independent viewer proof not received")
        except BaseException:
            if trial:
                with a.locked():
                    state=a.load(trial["nonce"])
                    if state:a.rollback(state)
            print("VIEWER_TRIAL_ABORTED_OR_ROLLED_BACK",flush=True)
            raise

def main():
    import pwd
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline-sha256",required=True);p.add_argument("--manifest-sha256",required=True)
    p.add_argument("--old-viewer-path",required=True);p.add_argument("--old-viewer-sha256",required=True)
    p.add_argument("--spool",type=Path,required=True);p.add_argument("--observer-public-key",required=True)
    p.add_argument("--observer-sha256",required=True)
    args=p.parse_args()
    if os.geteuid()!=0:raise SystemExit("Authorized local root invocation required")
    if not all(HEX.fullmatch(value) for value in (args.baseline_sha256,args.manifest_sha256,args.old_viewer_sha256,args.observer_sha256)):
        p.error("Exact reviewed SHA256 values required")
    # The controller may only import the exact root-owned sibling trial
    # module. This path is protected when the timer calls it independently.
    here=Path(__file__).resolve(strict=True)
    for q in (here,here.parent,here.with_name("activate_debian_shared_ui_viewer.py")):
        info=q.lstat()
        if info.st_uid!=0 or info.st_mode&0o022:
            raise SystemExit("Unprotected trial controller")
    import sys
    sys.path.insert(0,str(here.parent))
    import activate_debian_shared_ui_viewer as a
    helper=a.protected(here.with_name("activate_debian_shared_ui_viewer.py"),False)
    a.protected(here.parent,True)
    uid=pwd.getpwnam("mr-admin").pw_uid
    run_trial(a,args.baseline_sha256,args.manifest_sha256,helper,args.old_viewer_path,args.old_viewer_sha256,
              args.spool,uid,args.observer_public_key,args.observer_sha256)
if __name__=="__main__":main()
