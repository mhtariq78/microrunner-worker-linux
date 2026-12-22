#!/usr/bin/env python3
"""Reviewed pull-only PNG grant transport; no admin listener or dispatch changes."""
import argparse
import hashlib
import http.client
import json
import errno
import socket
import os
from pathlib import Path
import pwd
import re
import runpy
import stat
import ssl
import subprocess
import tempfile
import sys
import time

WORKER="0bc2bfc750b3b857d130a51e66597a65"
BASE=Path("/opt/microrunner/png-consent-review")
ENROLL=Path("/opt/mr-vps-preview/debian-kamaji-link-canary.py")
STATE="/var/lib/mr-vps-preview"
ACTIVATOR="activate-debian-png-admitted-pilot.py"
ACTIVATOR_PIN="789f9fa337013f0584f976b9c2676306a4c38458b0bf33fde4520a2297ae16cc"
TRUST=Path("/etc/microrunner/png-delivery-public-trust.json")
PIN_FIELDS={"schema","worker","operator","qualifier","kamaji"}

def unique(pairs):
    result=dict(pairs)
    if len(result)!=len(pairs):
        raise ValueError("Duplicate field")
    return result

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")

def public_bundle(value):
    if type(value) is not dict or set(value)!={"operator","qualifier","kamaji","grant"}:
        raise ValueError("Invalid grant delivery")
    if any(type(value[k]) is not str or re.fullmatch("[0-9a-f]{64}",value[k]) is None
           for k in ("operator","qualifier","kamaji")):
        raise ValueError("Invalid public signer")
    envelope=value["grant"]
    if type(envelope) is not dict or set(envelope)!={"record","authorization","qualification"}:
        raise ValueError("Invalid envelope")
    if (type(envelope["record"]) is not str or len(envelope["record"])>4096
        or any(type(envelope[k]) is not str or re.fullmatch("[0-9a-f]{128}",envelope[k]) is None
               for k in ("authorization","qualification"))):
        raise ValueError("Invalid public grant fields")
    return value

def verify_delivery(raw,pins,now,verify):
    """Separate local signer pins must already exist. Never trust server-supplied new keys."""
    if type(pins) is not dict or set(pins)!=PIN_FIELDS or type(pins["schema"]) is not int or pins["schema"]!=1 or pins["worker"]!=WORKER:
        raise ValueError("Missing independent local trust")
    if len(raw)>8192:
        raise ValueError("Grant delivery too large")
    value=public_bundle(json.loads(raw,object_pairs_hook=unique))
    if any(pins[k]!=value[k] for k in ("operator","qualifier","kamaji")):
        raise ValueError("Remote signer differs from the local trust anchor")
    # Verified pinned activator enforces exact build, release, image, scope,
    # both independent signatures, canonical record and bounded expiry.
    return verify(canonical(value),now)

def root_owned(path, *,directory=False):
    if path.resolve(strict=True)!=path:
        raise ValueError("Unexpected symbolic path")
    s=path.stat()
    kind=stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:
        raise ValueError("Untrusted root-owned path")
    return s

class FetchRetry(Exception):
    """Read-only fetch failure before any package can be staged."""
class FetchHeld(Exception):
    """Fixed diagnostic, not raw network or enrollment data."""

def fetch(api, state, connection=http.client.HTTPSConnection):
    try:
        return _fetch(api,state,connection)
    except BlockingIOError as exc:
        if exc.errno in (errno.EAGAIN,errno.EWOULDBLOCK):
            raise FetchRetry("STATE_BUSY") from None
        raise
    except ssl.SSLError:
        raise FetchHeld("TLS_HELD") from None
    except (TimeoutError,ConnectionError,socket.gaierror,http.client.RemoteDisconnected):
        raise FetchRetry("TRANSPORT_NOT_READY") from None

def _fetch(api, state, connection):
    with state.locked():
        session=state.session()
        if set(session)!={"worker_id","credential"} or session["worker_id"]!=WORKER:
            raise ValueError("Wrong enrolled identity")
        token=session["credential"]
        if type(token) is not str or re.fullmatch("[A-Za-z0-9_-]{43}", token) is None:
            raise ValueError("Invalid enrolled state")
        if hashlib.sha256(state.key().public_key().public_bytes_raw()).hexdigest()[:32]!=WORKER:
            raise ValueError("Wrong enrolled identity")
        net=api["HTTPS"]()
        if net.origin!=api["ORIGIN"] or net.port!=443 or not net.ssl.check_hostname or net.ssl.verify_mode!=ssl.CERT_REQUIRED:
            raise ValueError("Unapproved Kamaji origin")
        conn=connection(net.origin,net.port,context=net.ssl,timeout=7)
        try:
            conn.request("POST","/worker/v1/hostable/status",body=b"{}",headers={
                "Content-Type":"application/json","Accept":"application/json","Connection":"close",
                "Authorization":"Bearer "+token,"X-MicroRunner-Agreement":"4",
                "X-MicroRunner-Grant-Delivery":"1"})
            response=conn.getresponse()
            if response.status in (429,502,503,504):
                raise FetchRetry("HTTP_TEMPORARY")
            if response.status!=200:
                raise FetchHeld("HTTP_"+str(response.status))
            if response.getheader("Content-Type","").split(";")[0].strip()!="application/json":
                raise FetchHeld("HTTP_CONTENT_HELD")
            raw=response.read(32769)
            if len(raw)>32768:
                raise ValueError("Oversized Kamaji response")
            obj=json.loads(raw,object_pairs_hook=unique)
            if type(obj) is not dict:
                raise ValueError("Invalid Kamaji response")
            bundle=obj.get("podman_grant_delivery")
            return None if bundle is None else canonical(public_bundle(bundle))
        finally:
            conn.close()

def stage_verified_package(base,raw):
    """Exclusive one-time staging. No replacement or retry after uncertain activation."""
    value=public_bundle(json.loads(raw,object_pairs_hook=unique))
    target=base/"grant-package.json"
    if os.path.lexists(target):raise RuntimeError("Existing package requires reconciliation")
    fd,name=tempfile.mkstemp(prefix=".png-delivery-",dir=base)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as out:
            out.write(canonical(value)+b"\n");out.flush();os.fchmod(out.fileno(),0o600);os.fsync(out.fileno())
        os.link(tmp,target,follow_symlinks=False)
        d=os.open(base,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(d)
        finally:os.close(d)
    finally:tmp.unlink(missing_ok=True)
    return target

def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--fetch-public",action="store_true",help="Existing dedicated Worker account only")
    mode.add_argument("--activate-once",action="store_true",help="Explicit local authorization for one exact PNG pilot")
    a=p.parse_args()
    if a.fetch_public:
        if os.geteuid()==0 or os.geteuid()!=pwd.getpwnam("mr-vps-preview").pw_uid:
            raise ValueError("Use the existing dedicated Worker account")
        for directory in ENROLL.parents:
            root_owned(directory,directory=True)
        root_owned(ENROLL)
        api=runpy.run_path(str(ENROLL))
        try:
            raw=fetch(api,api["State"](STATE))
        except FetchRetry as exc:
            print("PNG_FETCH_RETRY_"+str(exc),file=sys.stderr);return 5
        except FetchHeld as exc:
            print("PNG_FETCH_HELD_"+str(exc),file=sys.stderr);return 2
        except (OSError,ValueError,TypeError):
            print("PNG_FETCH_LOCAL_STATE_HELD",file=sys.stderr);return 2
        if raw is None:
            print("NO_CURRENT_GRANT",file=sys.stderr);return 3
        sys.stdout.buffer.write(raw+b"\n")
        return 0
    # Root plan is default; activation requires explicit local --activate-once.
    if os.geteuid()!=0:
        raise ValueError("Use approved root maintenance")
    for directory in (BASE,*BASE.parents,TRUST.parent,*TRUST.parent.parents):
        root_owned(directory,directory=True)
    if root_owned(TRUST).st_size>2048:
        raise ValueError("Oversized local trust")
    pins=json.loads(TRUST.read_bytes(),object_pairs_hook=unique)
    activate=BASE/ACTIVATOR
    root_owned(activate)
    if hashlib.sha256(activate.read_bytes()).hexdigest()!=ACTIVATOR_PIN:
        raise ValueError("Unreviewed activation verifier")
    script=Path(__file__)
    root_owned(script)
    got=subprocess.run(["/usr/sbin/runuser","-u","mr-vps-preview","--","/usr/bin/python3","-I","-B",str(script),"--fetch-public"],
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15,check=False)
    if got.returncode==3:
        print("PNG_GRANT_NOT_AVAILABLE; NO_WRITE")
        return 3
    marker=got.stderr.decode("ascii",errors="replace").strip()
    if got.returncode==5 and marker in {
        "PNG_FETCH_RETRY_STATE_BUSY","PNG_FETCH_RETRY_TRANSPORT_NOT_READY","PNG_FETCH_RETRY_HTTP_TEMPORARY"}:
        print(marker,flush=True)
        return 5
    if got.returncode!=0:
        if re.fullmatch(r"PNG_FETCH_HELD_HTTP_[1-5][0-9]{2}",marker) or marker in {
            "PNG_FETCH_HELD_TLS_HELD","PNG_FETCH_HELD_HTTP_CONTENT_HELD","PNG_FETCH_LOCAL_STATE_HELD"}:
            print(marker,flush=True)
        else:
            print("PNG_FETCH_SUBPROCESS_HELD",flush=True)
        return 2
    verifier=runpy.run_path(str(activate))["checked_bundle"]
    try:
        record,_,_=verify_delivery(got.stdout,pins,int(time.time()),verifier)
    except Exception:
        print("PNG_LOCAL_GRANT_VERIFICATION_HELD",flush=True)
        return 2
    if not a.activate_once:
        print("PNG_GRANT_DELIVERY_VERIFIED_NO_WRITE EXPIRES="+str(record["expires_at"]))
        return 0
    # The root-owned locally selected signer pins and exact, separately signed
    # grant are necessary but do not substitute for the explicit local mode.
    # The pinned activation script checks the runtime, current agreement and
    # service state, performs the exact single-service opt-in and starts only
    # the expiring batch unit. It may never execute arbitrary remote commands.
    stage_verified_package(BASE,got.stdout)
    try:
        subprocess.run(["/usr/bin/python3","-I","-B",str(activate)],timeout=260,check=True)
    except (OSError,subprocess.SubprocessError):
        print("PNG_ACTIVATION_OUTCOME_UNVERIFIED_RECONCILE; DO_NOT_RETRY",file=sys.stderr)
        return 4
    return 0

if __name__=="__main__":
    try:
        sys.exit(main())
    except Exception:
        # Avoid logging credentials, private enrollment details or raw responses.
        print("PNG_GRANT_DELIVERY_HELD; CHECK_STATE",file=sys.stderr)
        sys.exit(2)
