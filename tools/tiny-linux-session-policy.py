"""Review-only dedicated Tiny Linux session policy.

Reuses Kamaji's session-lease-v1 signing bytes. No server route, job launch,
network listener, agreement change, or production activation is exposed.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from contextlib import contextmanager
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DOMAIN = b"microrunner-session-lease-v1\0"
SERVICE = "hosted-tiny-linux-v2"
ROUTE = "debian-kvm:/tiny-linux"
TTL = 1800
FRESH = 30
ID = re.compile("[a-f0-9]{32}")
DIGEST = re.compile("[a-f0-9]{64}")
SIG = re.compile("[a-f0-9]{128}")
FIELDS = ("worker", "build", "session", "service", "release", "route",
          "route_id", "issued", "expires")


def unique(pairs):
    o = dict(pairs)
    if len(o) != len(pairs):
        raise ValueError("Duplicate field")
    return o


def canonical(facts):
    # Identical array and domain to agent/src/session_handoff.rs::Facts::bytes.
    return DOMAIN + json.dumps(["live", *(facts[k] for k in FIELDS)],
                               ensure_ascii=True, separators=(",", ":")).encode("ascii")


@dataclass(frozen=True)
class Expected:
    worker: str
    build: str
    release: str
    route_id: str
    # All evidence comes from independently verified, locally trusted providers.
    credential_until: int
    qualification_until: int
    route_verified: int
    route_until: int
    control_verified: int
    opted_in: bool
    agreement: bool
    capacity_ok: bool
    kvm_only: bool


def ready(expected, now, expires, *, starting=True):
    return (type(expected) is Expected and type(now) is int and type(expires) is int
            and all(type(x) is str and p.fullmatch(x) for p, x in
                    ((ID, expected.worker), (DIGEST, expected.build),
                     (DIGEST, expected.release), (ID, expected.route_id)))
            and all(x is True for x in (expected.opted_in, expected.agreement,
                                       expected.kvm_only))
            and (not starting or expected.capacity_ok is True)
            and all(type(t) is int and 0 <= now-t < FRESH
                    for t in (expected.control_verified, expected.route_verified))
            and all(type(t) is int and t >= expires
                    for t in (expected.credential_until, expected.qualification_until))
            and type(expected.route_until) is int and now < expected.route_until
            and now < expires)


@dataclass(frozen=True)
class Lease:
    session: str
    expires: int
    binding: str
    worker: str
    build: str
    release: str
    route_id: str


def verify(raw, kamaji_key, expected, now):
    if type(raw) is not bytes or not 0 < len(raw) <= 4096 or len(kamaji_key) != 32:
        raise ValueError("Invalid envelope")
    env = json.loads(raw, object_pairs_hook=unique)
    if type(env) is not dict or set(env) != {"facts", "signature"}:
        raise ValueError("Invalid envelope")
    f = env["facts"]
    if (type(f) is not dict or set(f) != set(FIELDS)
            or type(env["signature"]) is not str or not SIG.fullmatch(env["signature"])):
        raise ValueError("Invalid signed fields")
    if (type(f["session"]) is not str or not ID.fullmatch(f["session"])
            or f["service"] != SERVICE or f["route"] != ROUTE
            or type(f["issued"]) is not int or type(f["expires"]) is not int
            or not 0 <= now-f["issued"] < FRESH or not 0 < f["expires"]-f["issued"] <= TTL
            or any(f[k] != getattr(expected, k) for k in ("worker", "build", "release", "route_id"))
            or not ready(expected, now, f["expires"])):
        raise ValueError("Lease not admissible")
    body = canonical(f)
    Ed25519PublicKey.from_public_bytes(kamaji_key).verify(bytes.fromhex(env["signature"]), body)
    return Lease(f["session"], f["expires"], hashlib.sha256(body).hexdigest(),
                 f["worker"], f["build"], f["release"], f["route_id"])


DDL = """CREATE TABLE IF NOT EXISTS tiny_session(
 session TEXT PRIMARY KEY, binding TEXT NOT NULL, expires INTEGER NOT NULL,
 worker TEXT NOT NULL, build TEXT NOT NULL, release TEXT NOT NULL, route_id TEXT NOT NULL,
 phase TEXT NOT NULL CHECK(phase IN ('reserved','running','stopping','closed')))"""


class Ledger:
    """Private durable custody. At most one live/reserved/stopping session.

    The runtime owner must prove exact cgroup cleanup before closing custody.
    Restart recovery never resumes a guest from recorded metadata. It first
    stops the exact reserved session's runtime and awaits cleanup.
    """
    def __init__(self, path: Path):
        self.path = path
        if not path.is_absolute() or path.parent.resolve(strict=True) != path.parent:
            raise PermissionError("Unsafe session state path")
        st = path.parent.lstat()
        if (os.geteuid() == 0 or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid()
                or stat.S_IMODE(st.st_mode) != 0o700):
            raise PermissionError("Require private dedicated non-root state")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        self._check()
        with self.tx() as db:
            db.execute(DDL)

    def _check(self):
        st = self.path.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
                or st.st_nlink != 1 or stat.S_IMODE(st.st_mode) != 0o600):
            raise PermissionError("Unsafe ledger file")

    @contextmanager
    def tx(self):
        self._check()
        db = sqlite3.connect(self.path, isolation_level=None, timeout=1)
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def reserve(self, raw, kamaji_key, expected, now):
        # Re-verify at the custody boundary instead of accepting a constructed Lease.
        lease = verify(raw, kamaji_key, expected, now)
        with self.tx() as db:
            if db.execute("SELECT 1 FROM tiny_session WHERE phase!='closed' LIMIT 1").fetchone():
                raise RuntimeError("Tiny Linux slot already occupied or cleanup pending")
            # Keep replay fence until explicit protected maintenance with expiry
            # proof. Bound total rows rather than delete a consumed session.
            if db.execute("SELECT count(*) FROM tiny_session").fetchone()[0] >= 1024:
                raise RuntimeError("Session replay ledger full; review required")
            db.execute("INSERT INTO tiny_session VALUES(?,?,?,?,?,?,?,'reserved')",
                       (lease.session, lease.binding, lease.expires, lease.worker,
                        lease.build, lease.release, lease.route_id))
        return lease

    def mark_running(self, session, now):
        with self.tx() as db:
            if db.execute("UPDATE tiny_session SET phase='running' WHERE session=? AND phase='reserved' AND expires>?",
                          (session, now)).rowcount != 1:
                raise RuntimeError("No valid reserved session")

    def stop_required(self, expected, now, *, recovering=False):
        with self.tx() as db:
            row = db.execute("SELECT session,expires,worker,build,release,route_id,phase FROM tiny_session WHERE phase!='closed'").fetchone()
            if row is None:
                return None
            session, expiry, worker, build, release, route_id, phase = row
            same = type(expected) is Expected and (worker, build, release, route_id) == (
                expected.worker, expected.build, expected.release, expected.route_id)
            if recovering or phase == "stopping" or not same or not ready(expected, now, expiry, starting=False):
                db.execute("UPDATE tiny_session SET phase='stopping' WHERE session=?", (session,))
                return session
            return None

    def closed(self, session, *, cleanup_confirmed):
        if cleanup_confirmed is not True:
            raise RuntimeError("Exact runtime cleanup not confirmed")
        with self.tx() as db:
            if db.execute("UPDATE tiny_session SET phase='closed' WHERE session=? AND phase='stopping'",
                          (session,)).rowcount != 1:
                raise RuntimeError("No stopping session")
