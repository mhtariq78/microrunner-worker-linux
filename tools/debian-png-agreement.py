#!/usr/bin/env python3
"""Native admin-only status and explicit opt-in for the reviewed PNG pilot."""
import argparse
import json
import os
import pwd
import socket


def main():
    p=argparse.ArgumentParser(description=__doc__)
    select=p.add_mutually_exclusive_group()
    select.add_argument("--opt-in",action="store_true")
    select.add_argument("--withdraw",action="store_true")
    p.add_argument("--revision",type=int)
    a=p.parse_args()
    if os.geteuid()!=pwd.getpwnam("mr-admin").pw_uid or os.geteuid()==0:
        p.exit(2,"Use the configured native mr-admin account.\n")
    if a.opt_in or a.withdraw:
        if a.revision is None or not 0<=a.revision<2**53-1:
            p.error("Explicit selection requires current --revision")
        req={"action":"agreement-save","service":"image-reducer","opt_in":a.opt_in,"revision":a.revision}
    else:
        if a.revision is not None:p.error("--revision needs an explicit selection")
        req={"action":"agreements"}
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(24)
        s.connect("/run/microrunner-kamaji-enroll.sock")
        s.sendall(json.dumps(req,separators=(",",":")).encode()+b"\n")
        with s.makefile("rb") as stream: raw=stream.readline(65537)
    if len(raw)>65536 or not raw.endswith(b"\n"):raise SystemExit("AGREEMENT_HELD: invalid response framing; check status before retrying")
    data=json.loads(raw)
    if data.get("state")!="agreements_view":raise SystemExit("AGREEMENT_HELD: status or selection not confirmed; check status before retrying")
    if (a.opt_in or a.withdraw) and data.get("worker_id")!="0bc2bfc750b3b857d130a51e66597a65":
        raise SystemExit("AGREEMENT_HELD: pilot Worker identity differs")
    inv=data.get("agreements",{}); rows=inv.get("rows",[])
    png=[r for r in rows if r.get("id")=="image-reducer"]
    if len(png)!=1 or type(inv.get("revision")) is not int or type(png[0].get("eligible")) is not bool or type(png[0].get("agreed")) is not bool:
        raise SystemExit("AGREEMENT_HELD: invalid result")
    if (a.opt_in or a.withdraw) and png[0]["agreed"] is not a.opt_in:
        raise SystemExit("AGREEMENT_HELD: selection not confirmed")
    print(f"PNG_AGREEMENT_REVISION={inv['revision']} ELIGIBLE={png[0]['eligible']} AGREED={png[0]['agreed']}")

if __name__=="__main__":main()
