"""Isolated enrollment decision boundary. No IPC, signer, or live trust update."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

_CSR = re.compile(rb"-----BEGIN CERTIFICATE REQUEST-----\n(?:[A-Za-z0-9+/]+\n)*[A-Za-z0-9+/]+={0,2}\n-----END CERTIFICATE REQUEST-----\n?")
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_HASH = re.compile(r"[0-9a-f]{64}")
_TTL = 120


def verify_public_request(pem):
    """Return pinned DER and fingerprint, never a key or untrusted CSR claims."""
    if not isinstance(pem, bytes) or len(pem) > 16384 or not _CSR.fullmatch(pem):
        raise ValueError("Expected one bounded public PKCS#10 PEM request.")
    try:
        req = x509.load_pem_x509_csr(pem)
        key = req.public_key()
        valid_key = (isinstance(key, ed25519.Ed25519PublicKey)
                     or isinstance(key, rsa.RSAPublicKey) and 2048 <= key.key_size <= 4096
                     or isinstance(key, ec.EllipticCurvePublicKey)
                     and isinstance(key.curve, (ec.SECP256R1, ec.SECP384R1)))
        algorithm = req.signature_hash_algorithm
        if (not valid_key or algorithm is None and not isinstance(key, ed25519.Ed25519PublicKey)
                or algorithm is not None and algorithm.name not in ("sha256", "sha384", "sha512")
                or not req.is_signature_valid):
            raise ValueError("The CSR signature or key policy did not pass verification.")
        der = req.public_bytes(serialization.Encoding.DER)
    except (UnsupportedAlgorithm, InvalidSignature) as err:
        raise ValueError("The CSR signature or key policy did not pass verification.") from err
    return der, hashlib.sha256(der).hexdigest()


@dataclass(frozen=True)
class LocalSession:
    """Produced by a trusted host adapter, not deserialized from app requests."""
    uid: int
    logon_id: str
    authorization_id: str
    valid_until: float


class LabDecisions:
    """No public transport. The callback must validate current OS/admin authority.

    For isolated tests only, an adapter may use synthetic OS/admin attestations.
    Do not call from Tauri until privileged authentication is available.
    """
    def __init__(self, state_directory, worker_id, authorize_local, *, clock=time.time):
        if not _ID.fullmatch(worker_id):
            raise ValueError("Invalid local worker identity.")
        root = Path(state_directory)
        info = root.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError("An isolated private state directory is required.")
        self.path = root / "enrollment-decisions.sqlite"
        # All SQLite files stay in a private, adapter-owned directory.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        try:
            os.close(os.open(self.path, flags, 0o600))
        except FileExistsError:
            pass
        info = self.path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError("Enrollment state file is not private.")
        self.worker_id = worker_id
        self.authorize_local = authorize_local
        self.clock = clock
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS reviews(
              nonce_hash TEXT PRIMARY KEY, worker TEXT NOT NULL, fingerprint TEXT NOT NULL,
              csr_der BLOB NOT NULL, uid INTEGER NOT NULL, logon TEXT NOT NULL,
              authorization TEXT NOT NULL, expires REAL NOT NULL,
              approved_at REAL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS lab_owner(
              singleton INTEGER PRIMARY KEY CHECK(singleton=1), worker TEXT NOT NULL
            )""")
            db.execute("INSERT OR IGNORE INTO lab_owner VALUES (1,?)", (worker_id,))
            if db.execute("SELECT worker FROM lab_owner WHERE singleton=1").fetchone() != (worker_id,):
                raise ValueError("Enrollment state is bound to another Worker.")

    def _db(self):
        # Ensure all handles close, including on failed transactions.
        from contextlib import contextmanager
        @contextmanager
        def connection():
            db = sqlite3.connect(self.path, timeout=3, isolation_level=None)
            try:
                yield db
            finally:
                db.close()
        return connection()

    def _authorize(self, peer, worker_id, now):
        # peer must be an opaque OS-attested context handed in by the adapter,
        # never an HTTP body, frontend assertion or kiosk UID claim.
        if worker_id != self.worker_id:
            raise PermissionError("Incorrect Worker.")
        session = self.authorize_local(peer)
        if (not isinstance(session, LocalSession) or type(session.uid) is not int or session.uid < 0
                or not _ID.fullmatch(session.logon_id) or not _ID.fullmatch(session.authorization_id)
                or not session.valid_until > now):
            raise PermissionError("Current local administrator authorization is required.")
        return session

    def review(self, peer, worker_id, public_csr_pem):
        self._authorize(peer, worker_id, self.clock())
        der, fingerprint = verify_public_request(public_csr_pem)
        nonce = secrets.token_hex(32)
        digest = hashlib.sha256(nonce.encode("ascii")).hexdigest()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.clock()
            session = self._authorize(peer, worker_id, now)
            db.execute("DELETE FROM reviews WHERE expires<=? AND approved_at IS NULL", (now,))
            if db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] >= 512:
                raise ValueError("Isolated decision journal is full.")
            db.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?,NULL)",
                       (digest, worker_id, fingerprint, der, session.uid, session.logon_id,
                        session.authorization_id, min(now + _TTL, session.valid_until)))
            db.commit()
        return {"worker_id":worker_id,"csr_fingerprint":fingerprint,"review_nonce":nonce}

    def approve(self, peer, worker_id, csr_fingerprint, review_nonce):
        if (not isinstance(review_nonce, str) or not _HASH.fullmatch(review_nonce)
                or not isinstance(csr_fingerprint, str) or not _HASH.fullmatch(csr_fingerprint)):
            raise ValueError("Invalid review identity.")
        digest = hashlib.sha256(review_nonce.encode("ascii")).hexdigest()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.clock()
            session = self._authorize(peer, worker_id, now)
            cursor = db.execute("""UPDATE reviews SET approved_at=?
              WHERE nonce_hash=? AND worker=? AND fingerprint=? AND uid=? AND logon=?
              AND authorization=? AND expires>? AND approved_at IS NULL""",
              (now,digest,worker_id,csr_fingerprint,session.uid,session.logon_id,
               session.authorization_id,now))
            if cursor.rowcount != 1:
                raise PermissionError("Local approval no longer matches current review.")
            db.commit()
        # Not an issuance response; never accepted as a certificate by Tauri.
        return {"state":"lab_approved_not_issued","worker_id":worker_id,
                "csr_fingerprint":csr_fingerprint}
