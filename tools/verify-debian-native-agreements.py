#!/usr/bin/env python3
"""Read-only Agreement inventory check through the existing native admin broker."""
import json
import os
import pwd
import socket

if os.geteuid() != pwd.getpwnam("mr-admin").pw_uid or os.geteuid() == 0:
    raise SystemExit("AGREEMENTS_HELD: run as the configured native admin role")

with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
    sock.settimeout(12)
    sock.connect("/run/microrunner-kamaji-enroll.sock")
    sock.sendall(b'{"action":"agreements"}\n')
    with sock.makefile("rb") as reply:
        line = reply.readline(65537)
if len(line) > 65536 or not line.endswith(b"\n"):
    raise SystemExit("AGREEMENTS_HELD: invalid response framing")
data = json.loads(line)
if data.get("state") != "agreements_view" or not str(data.get("worker_id", "")).endswith("97a65"):
    raise SystemExit("AGREEMENTS_HELD: no verified native agreement response for enrolled Preview")
a = data.get("agreements")
if not isinstance(a, dict) or type(a.get("revision")) is not int or not isinstance(a.get("rows"), list):
    raise SystemExit("AGREEMENTS_HELD: invalid inventory")
rows = a["rows"]
if len(rows) > 48 or any(not isinstance(r, dict) for r in rows):
    raise SystemExit("AGREEMENTS_HELD: invalid rows")
png = [r for r in rows if r.get("id") == "image-reducer"]
if len(png) != 1 or type(png[0].get("eligible")) is not bool or type(png[0].get("agreed")) is not bool:
    raise SystemExit("AGREEMENTS_HELD: PNG service missing or ambiguous")
print(f"NATIVE_AGREEMENTS_READ_OK REVISION={a['revision']} ROWS={len(rows)} IMAGE_REDUCER_ELIGIBLE={png[0]['eligible']} AGREED={png[0]['agreed']}")
