#!/usr/bin/env python3
"""Read-only Worker display projection. Never claims, renews, saves or qualifies jobs.

Use existing TLS/identity and already reviewed grant verifier. A separate observer
can be stopped/restarted without impacting the pinned batch executable or enrollment.
No tokens, key material, signed envelopes, customer payloads or private profile data
are written to the projection.
"""
import argparse
import hashlib
import http.client
from importlib.util import module_from_spec,spec_from_file_location
import json
import os
from pathlib import Path
import re
import signal
import stat
import tempfile
import time
from threading import Event
from cryptography.exceptions import InvalidSignature

OUTPUT=Path("/run/microrunner-ui-evidence")
WORKERS={"production":Path("/var/lib/microrunner/production-enrollment"),
         "preview":Path("/var/lib/mr-vps-preview")}
PIN=Path("/etc/microrunner/worker-batch-trust.json")
RELEASE=Path("/etc/microrunner/worker-batch-grants/batch-release-v2.json")
BINARY=Path("/opt/microrunner/debian-release/bin/microrunner-debian-worker")
IDENT=re.compile(r"[a-f0-9]{32}")

def load_trusted(name):
    p=Path(__file__).resolve().with_name(name)
    st=p.lstat()
    if p.resolve(strict=True)!=p or not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:
        raise ValueError("Untrusted display dependency")
    spec=spec_from_file_location("mr_display_"+name.replace("-","_").replace(".py",""),p)
    module=module_from_spec(spec);spec.loader.exec_module(module);return module

def safe_scope_evidence(verifier,worker,now):
    """A signed scope is qualification/release evidence, not proof of current dispatch."""
    pins,_,rec=verifier.verify(verifier.read(PIN),verifier.read(RELEASE),now)
    if pins["worker"]!=worker or rec["worker"]!=worker:
        raise ValueError("Release belongs to another worker")
    verifier.secure(BINARY)
    with BINARY.open("rb") as f:
        actual=hashlib.file_digest(f,"sha256").hexdigest()
    if actual!=pins["build"]:
        raise ValueError("Release is not for installed executable")
    # Only show service/variant, tested limits, and signed validity.
    names=("service","variant","memory_mib","cpu_milli","seconds")
    return {"expires_at":rec["expires_at"],"scopes":[{k:x[k] for k in names} for x in rec["scopes"]]}

def collect(directory,api,broker,release_reader,clock=lambda:int(time.time())):
    with directory.locked():
        session=directory.session()
        if set(session)!={"worker_id","credential"}:
            raise ValueError("No active enrollment")
        key=directory.key()
        worker=hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:32]
        if not IDENT.fullmatch(worker) or worker!=session["worker_id"]:
            raise ValueError("Enrollment does not match device")
        session=dict(session)
    # All remote requests are existing read-only worker endpoints.
    # Do not hold the enrollment lock during the network round trip.
    try:agreements=broker.agreement_snapshot(api,session)
    except (OSError,ValueError,http.client.HTTPException,broker.Refused):agreements=None
    try:
        l=broker.lease_request(api,session,key,{"action":"status"},clock())
        lease={k:l[k] for k in ("active","expires_at","server_time","revision")}
    except (OSError,ValueError,http.client.HTTPException,broker.Refused):lease=None
    try: evidence=broker.display_evidence(api,session,worker) if callable(getattr(broker,"display_evidence",None)) else None
    except (OSError,ValueError,TypeError,http.client.HTTPException,broker.Refused):evidence=None
    try:release=release_reader(worker,clock())
    except (OSError,ValueError,RuntimeError,InvalidSignature):release=None
    # Recheck same enrollment before publishing. An expired/changed identity cannot
    # leak an older worker projection into the new identity's UI.
    with directory.locked():
        if directory.session()!=session or hashlib.sha256(directory.key().public_key().public_bytes_raw()).hexdigest()[:32]!=worker:
            raise ValueError("Enrollment changed during read")
    return {"schema":1,"worker":worker,"observed":clock(),"agreements":agreements,"lease":lease,"release":release,"evidence":evidence}

def publish(out,doc):
    if out.resolve(strict=True)!=out:
        raise ValueError("Unsafe projection directory")
    m=out.lstat()
    if not stat.S_ISDIR(m.st_mode) or m.st_uid!=os.geteuid() or os.geteuid()==0 or stat.S_IMODE(m.st_mode)!=0o750 or m.st_gid!=os.getegid():
        raise ValueError("Projection requires dedicated service owner and restricted read-only runtime directory")
    data=(json.dumps(doc,separators=(",",":"),ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")
    if not 0<len(data)<=32768:
        raise ValueError("Oversized display projection")
    fd,tmp=tempfile.mkstemp(prefix=".display-",dir=out)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);os.fchmod(f.fileno(),0o640);f.flush();os.fsync(f.fileno())
        os.replace(tmp,out/"display.json")
    finally:
        try:os.unlink(tmp)
        except FileNotFoundError:pass

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile",choices=sorted(WORKERS),required=True)
    args=parser.parse_args()
    if os.geteuid()==0:raise SystemExit("Use the dedicated Worker service account")
    link=load_trusted("debian-kamaji-link-canary.py")
    broker=load_trusted("kamaji-ui-enroll.py")
    verifier=load_trusted("debian-batch-release-import.py")
    directory=link.State(WORKERS[args.profile])
    stop=Event()
    for s in (signal.SIGINT,signal.SIGTERM):signal.signal(s,lambda *_:stop.set())
    while not stop.is_set():
        try:publish(OUTPUT,collect(directory,vars(link),broker,lambda worker,now:safe_scope_evidence(verifier,worker,now)))
        except (OSError,ValueError,RuntimeError,broker.Refused):
            # Do not preserve an apparently current projection from an old identity.
            try:publish(OUTPUT,{"schema":1,"worker":None,"observed":int(time.time()),"agreements":None,"lease":None,"release":None,"evidence":None})
            except (OSError,ValueError):pass
        stop.wait(30)

if __name__=="__main__":main()
