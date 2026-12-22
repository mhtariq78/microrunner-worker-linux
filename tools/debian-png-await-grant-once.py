#!/usr/bin/env python3
"""Bounded locally authorized exact PNG pilot, waiting on absent grant or safe pre-stage fetch retry."""
import argparse
import hashlib
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
import time

DELIVERY=Path("/opt/microrunner/png-consent-review/debian-png-grant-delivery.py")
PIN="b07fe985fc41b64d0dab69e493a4203985173f7ce088d65b88f44fdcd14a81d5"
MAX_WINDOW=7200

def await_grant(deadline,invoke,clock=time.time,sleep=time.sleep):
    now=int(clock())
    if type(deadline) is not int or not now<deadline<=now+MAX_WINDOW:
        raise ValueError("Invalid local activation window")
    while int(clock())<deadline:
        rc=invoke()
        if rc==0:return 0
        if rc not in (3,5):
            # Only an absent grant or explicitly pre-stage failure may retry.
            print("PNG_DELIVERY_ATTEMPT_HELD; RECONCILE",flush=True)
            return rc
        remaining=deadline-int(clock())
        if remaining>0:sleep(min(15,remaining))
    print("PNG_DELIVERY_WINDOW_EXPIRED_WITHOUT_GRANT",flush=True)
    return 3

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--deadline",required=True,type=int)
    a=p.parse_args()
    if os.geteuid()!=0:raise ValueError("Approved native root only")
    for path in (DELIVERY,*DELIVERY.parents):
        if path.resolve(strict=True)!=path:raise ValueError("Unexpected symbolic path")
        s=path.stat()
        if s.st_uid!=0 or s.st_mode&0o022 or not (stat.S_ISREG(s.st_mode) if path==DELIVERY else stat.S_ISDIR(s.st_mode)):
            raise ValueError("Untrusted delivery helper")
    if hashlib.sha256(DELIVERY.read_bytes()).hexdigest()!=PIN:
        raise ValueError("Unreviewed delivery helper")
    print("PNG_WAITING_FOR_INDEPENDENT_SIGNED_GRANT; DISPATCH_NOT_STARTED",flush=True)
    def invoke():
        try:
            result=subprocess.run(["/usr/bin/python3","-I","-B",str(DELIVERY),"--activate-once"],
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=285,check=False)
        except subprocess.TimeoutExpired:
            print("PNG_ACTIVATION_OUTCOME_UNVERIFIED_RECONCILE",flush=True)
            return 4
        if result.returncode!=3:
            # Relay only markers, never raw response/tracebacks.
            for line in result.stdout.decode("utf-8",errors="replace").splitlines():
                if (line.startswith(("PNG_NATIVE_PILOT_STARTED WORKER=","KAMAJI_BATCH_SIGNED_POLL_ACCEPTED","PNG_NATIVE_CONSENT_HELPERS_INSTALLED_DISABLED","PNG_BATCH_USER_RUNTIME_READY"))
                    or line in ("PNG_FETCH_RETRY_STATE_BUSY","PNG_FETCH_RETRY_TRANSPORT_NOT_READY","PNG_FETCH_RETRY_HTTP_TEMPORARY",
                                "PNG_FETCH_HELD_TLS_HELD","PNG_FETCH_HELD_HTTP_CONTENT_HELD","PNG_FETCH_LOCAL_STATE_HELD",
                                "PNG_FETCH_SUBPROCESS_HELD","PNG_LOCAL_GRANT_VERIFICATION_HELD",
                                "PNG_BATCH_READINESS_INVOCATION_HELD","PNG_BATCH_READINESS_RESTARTED",
                                "PNG_BATCH_READINESS_GRANT_HELD","PNG_BATCH_READINESS_TIME_LIMIT")
                    or re.fullmatch(r"PNG_FETCH_HELD_HTTP_[1-5][0-9]{2}",line)) :
                    print(line[:240],flush=True)
        if result.returncode==4 and "PNG_ACTIVATION_OUTCOME_UNVERIFIED_RECONCILE; DO_NOT_RETRY" in result.stderr.decode("utf-8",errors="replace").splitlines():
            print("PNG_ACTIVATION_OUTCOME_UNVERIFIED_RECONCILE; DO_NOT_RETRY",flush=True)
        return result.returncode
    return await_grant(a.deadline,invoke)

if __name__=="__main__":
    try:sys.exit(main())
    except (ValueError,OSError):
        print("PNG_DELIVERY_HELD; CHECK_STATE",file=sys.stderr)
        sys.exit(2)
