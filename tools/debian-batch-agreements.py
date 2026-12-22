#!/usr/bin/env python3
"""Native admin only: inspect or explicitly apply one qualified batch agreement set."""
import argparse
import json
import os
import pwd
import re
import socket

SUPPORTED=frozenset(("image-reducer","word-to-pdf","synthetic-render","data-analytics"))

def request(expected,enable,disable,revision):
    if not enable and not disable:
        if revision is not None:raise ValueError("revision requires an explicit selection")
        return {"action":"agreements"}
    if (type(expected) is not str or re.fullmatch(r"[0-9a-f]{32}",expected) is None
            or type(revision) is not int or not 0<=revision<2**53-1
            or any(v not in SUPPORTED for v in enable+disable)
            or len(set(enable+disable))!=len(enable+disable)):
        raise ValueError("exact enrolled Worker, current revision and distinct qualified service IDs required")
    return {"action":"agreement-save-set","worker":expected,"enable":enable,"disable":disable,"revision":revision}

def project(data,req,expected):
    if type(data) is not dict or data.get("state")!="agreements_view":
        raise ValueError("agreement status not confirmed")
    worker=data.get("worker_id")
    if type(worker) is not str or re.fullmatch(r"[0-9a-f]{32}",worker) is None or expected is not None and worker!=expected:
        raise ValueError("unexpected Worker identity")
    inv=data.get("agreements")
    if (type(inv) is not dict or type(inv.get("revision")) is not int or not 0<=inv["revision"]<2**53
            or type(inv.get("rows")) is not list or len(inv["rows"])>64):
        raise ValueError("invalid agreement response")
    selected={}
    for row in inv["rows"]:
        if (type(row) is not dict or type(row.get("id")) is not str or row["id"] in selected
                or type(row.get("agreed")) is not bool or type(row.get("eligible")) is not bool):
            raise ValueError("invalid agreement row")
        selected[row["id"]]={"id":row["id"],"agreed":row["agreed"],"eligible":row["eligible"]}
    if req["action"]=="agreement-save-set":
        if any(not selected.get(x,{}).get("agreed") for x in req["enable"]) or any(selected.get(x,{}).get("agreed") is not False for x in req["disable"]):
            raise ValueError("selection not confirmed; reconcile before retry")
        if inv["revision"] not in (req["revision"],req["revision"]+1):
            raise ValueError("unexpected agreement revision")
    return {"worker":worker,"revision":inv["revision"],"rows":[selected[k] for k in sorted(selected) if k in SUPPORTED]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--expected-worker")
    p.add_argument("--enable",action="append",default=[])
    p.add_argument("--disable",action="append",default=[])
    p.add_argument("--revision",type=int)
    a=p.parse_args()
    if os.geteuid()==0 or os.geteuid()!=pwd.getpwnam("mr-admin").pw_uid:
        p.exit(2,"Use configured native mr-admin account.\n")
    try:
        req=request(a.expected_worker,a.enable,a.disable,a.revision)
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
            s.settimeout(24);s.connect("/run/microrunner-kamaji-enroll.sock")
            s.sendall(json.dumps(req,separators=(",",":")).encode()+b"\n")
            with s.makefile("rb") as stream:raw=stream.readline(65537)
        if len(raw)>65536 or not raw.endswith(b"\n"):raise ValueError("invalid response framing")
        data=project(json.loads(raw),req,a.expected_worker)
        print(json.dumps(data,sort_keys=True,separators=(",",":")))
    except (OSError,ValueError,TypeError):
        p.exit(1,"BATCH_AGREEMENT_HELD: check authoritative status before retrying.\n")

if __name__=="__main__":main()
