#!/usr/bin/env python3
"""Persistent Debian Worker enrollment connection. Does not qualify job execution."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import http.client
import platform
import signal
import sys
import stat
from time import monotonic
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
    # Another enrollment/rotation may complete while HTTPS is in flight.
    # Do not hold the enrollment state lock across a slow remote heartbeat.
    state = heartbeat(session,net)
    if state not in EXPECTED:
        raise ValueError("Unexpected Kamaji check-in state")
    with directory.locked():
        if directory.session() != session:
            raise ValueError("Enrollment changed during check-in")
    return state


def connection_tick(directory, net_factory, heartbeat, claim, maintain=lambda:None):
    # The local UI has already persisted an email-verified pending request.
    # The control service may finish only that request. Kamaji still decides
    # approval; never send a code or create an identity from the daemon.
    result = claim(directory)
    state = result.get("state")
    if state == "checking":
        return "checking"
    if state == "busy":
        return "approval_pending"
    with directory.locked():
        registered = set(directory.session()) == {"worker_id", "credential"}
    if registered:
        # An unavailable legacy/disabled renewal endpoint never interrupts
        # normal enrollment heartbeat or changes the current lease.
        try:maintain()
        except (OSError,ValueError,http.client.HTTPException):pass
        return step(directory, net_factory(), heartbeat)
    if state in ("pending_approval", "code_sent", "rejected", "expired", "not_linked"):
        return state
    raise ValueError("Unexpected local enrollment state")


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
    broker_path = Path(__file__).with_name("kamaji-ui-enroll.py")
    try:
        if broker_path.resolve(strict=True) != broker_path:
            raise ValueError("Unexpected local enrollment broker")
        st = broker_path.stat()
        if st.st_uid != 0 or not stat.S_ISREG(st.st_mode) or st.st_mode & 0o022:
            raise ValueError("Untrusted local enrollment broker")
        broker_spec = spec_from_file_location("microrunner_local_enrollment_broker",broker_path)
        broker = module_from_spec(broker_spec)
        broker_spec.loader.exec_module(broker)
        if not callable(getattr(broker, 'claim_pending', None)):
            raise ValueError('Previous enrollment broker')
    except (OSError, ValueError, ImportError):
        # Compatibility with previous packages: keep current credentials
        # alive rather than preventing an already linked Worker from starting.
        update = lambda: step(directory,link.HTTPS(),link.heartbeat)
    else:
        next_maintenance=0.0
        def maintain():
            nonlocal next_maintenance
            now=monotonic()
            if now<next_maintenance:return
            next_maintenance=now+300
            if callable(getattr(broker,"maintain_transport",None)):
                broker.maintain_transport(vars(link),directory)
        update = lambda: connection_tick(directory,link.HTTPS,link.heartbeat,
                                         lambda d:broker.claim_pending(vars(link),d),maintain)
    supervise(update,stop,lambda state:print(state,flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
