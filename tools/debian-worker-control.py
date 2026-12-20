#!/usr/bin/env python3
"""Persistent Debian Worker enrollment connection. Does not qualify job execution."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import http.client
import platform
import signal
import sys
from threading import Event

NORMAL_SECONDS = 20
RETRY_LIMIT_SECONDS = 60
EXPECTED = {"checking","ready"}
ENROLLMENT = Path("/var/lib/microrunner/production-enrollment")


def step(directory, net, heartbeat):
    with directory.locked():
        session = directory.session()
        if set(session) != {"worker_id","credential"}:
            raise ValueError("A previously approved enrollment is required")
        ident = sha256(directory.key().public_key().public_bytes_raw()).hexdigest()[:32]
        if session["worker_id"] != ident:
            raise ValueError("Enrollment identity does not match local Worker key")
        state = heartbeat(session,net)
        if state not in EXPECTED:
            raise ValueError("Unexpected Kamaji check-in state")
        return state


def supervise(update, stop, report):
    delay, last = NORMAL_SECONDS, None
    while not stop.is_set():
        try:
            remote = update()
            current = "kamaji_" + remote + "_dispatch_off"
            delay = NORMAL_SECONDS
        except (OSError,ValueError,RecursionError,http.client.HTTPException):
            current = "kamaji_unavailable_dispatch_off"
            delay = min(delay * 2, RETRY_LIMIT_SECONDS)
        if current != last:
            report(current)
            last = current
        if stop.wait(delay):
            break


def main():
    if len(sys.argv) != 1 or platform.system() != "Linux" or platform.machine() != "x86_64":
        return 2
    if not ENROLLMENT.is_dir():
        return 2
    spec = spec_from_file_location("microrunner_approved_enrollment",
                                  Path(__file__).with_name("debian-kamaji-link-canary.py"))
    link = module_from_spec(spec)
    spec.loader.exec_module(link)
    stop = Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:stop.set())
    directory = link.State(ENROLLMENT)
    supervise(lambda:step(directory,link.HTTPS(),link.heartbeat), stop,
              lambda state:print(state,flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
