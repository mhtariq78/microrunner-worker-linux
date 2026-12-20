"""Closed Debian Podman canary compatibility layer. Not a mounted endpoint."""
import base64
import hashlib
import json
import re
import secrets
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

READINESS=b"microrunner-podman-customer-readiness-v1\0"
CLAIM=b"microrunner-podman-customer-claim-v1\0"
OUTPUT=b"microrunner-podman-customer-output-v1\0"
RECEIPT=b"microrunner-podman-customer-receipt-v1\0"
ID=re.compile(r"[0-9a-f]{32}\Z")
HEX=re.compile(r"[0-9a-f]{64}\Z")
SIG=re.compile(r"[0-9a-f]{128}\Z")
CLOSED={
 ("image-reducer","still-image-to-png-v1"):(162,
  "a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254",
  "471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3"),
 ("data-to-excel","closed-plain-xlsx-v1"):(340,
  "167805703eaf7e2305afcc2ff5d4249fcf97dfa5fa4a353d9283c5191b177084",
  "30d5a36ea3a8254b79f735129da571fb5424c8e0272b2adb75a0b3e0822595d9"),
}

def valid(p,v):return type(v) is str and p.fullmatch(v) is not None
def canon(v):return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")
def digest(v):return hashlib.sha256(v).hexdigest()

@dataclass(frozen=True)
class Permit:
    worker:str
    build:str
    service:str
    variant:str
    manifest:str
    release:str
    until:int

@dataclass(frozen=True)
class Claim:
    wire:tuple
    payload:bytes
    output_pin:str

def make_poll(permit,worker_key,now):
    p=permit
    if (not valid(ID,p.worker) or not all(valid(HEX,v) for v in (p.build,p.manifest,p.release))
        or (p.service,p.variant) not in CLOSED or type(now) is not int or type(p.until) is not int
        or not 0<now<p.until<=now+60 or digest(worker_key.public_key().public_bytes_raw())[:32]!=p.worker):
        raise ValueError("No active local canary permit")
    nonce=secrets.token_hex(16)
    fields=[p.worker,p.build,now,nonce]
    proof=worker_key.sign(READINESS+canon(fields)).hex()
    return {"schema":1,"build_sha256":p.build,"readiness":base64.urlsafe_b64encode(canon([now,nonce,proof])).decode().rstrip("=")},nonce

def check_claim(permit,nonce,response,controller_public,now):
    if type(response) is not dict or set(response)!={"schema","job"} or type(response["schema"]) is not int or response["schema"]!=1:
        raise ValueError("Invalid claim envelope")
    raw=response["job"]
    if raw is None:return None
    fields={"job_id","service","variant","manifest_sha256","release_sha256","runtime","signature","lease","lease_until","input_b64"}
    p=permit
    if (type(raw) is not dict or set(raw)!=fields or (raw["service"],raw["variant"],raw["manifest_sha256"],raw["release_sha256"],raw["runtime"])
         !=(p.service,p.variant,p.manifest,p.release,"linux-podman")
        or not valid(ID,raw["job_id"]) or not valid(HEX,raw["lease"]) or not valid(SIG,raw["signature"])
        or not valid(ID,nonce) or type(raw["lease_until"]) is not int or type(now) is not int
        or not now<raw["lease_until"]<=min(p.until,now+60)):
        raise ValueError("Claim does not match this exact private canary")
    size,src,out=CLOSED[(p.service,p.variant)]
    item=raw["input_b64"]
    if type(item) is not str or not 1<=len(item)<=512:
        raise ValueError("Unsupported claim payload")
    payload=base64.b64decode(item,validate=True)
    if (len(payload)!=size or base64.b64encode(payload).decode("ascii")!=item or digest(payload)!=src):
        raise ValueError("Claim is not the pinned synthetic input")
    wire=(p.worker,p.build,raw["job_id"],raw["lease"],p.service,p.variant,p.manifest,p.release,
          src,raw["lease_until"],nonce)
    try:
        Ed25519PublicKey.from_public_bytes(controller_public).verify(bytes.fromhex(raw["signature"]),CLAIM+canon(wire))
    except InvalidSignature as e:
        raise ValueError("Controller claim signature rejected") from e
    return Claim(wire,payload,out)

def completion(claim,worker_key,verified_artifact,now):
    # Call only after the protected local renderer and durable one-claim fence.
    worker,_,job,lease,service,variant,manifest,release,source,until,_=claim.wire
    if (type(now) is not int or now>=until or type(verified_artifact) is not bytes
        or not 0<len(verified_artifact)<=2*1024*1024 or digest(verified_artifact)!=claim.output_pin
        or digest(worker_key.public_key().public_bytes_raw())[:32]!=worker):
        raise ValueError("Unverified, wrong-owner or expired artifact")
    output=digest(verified_artifact)
    sig=worker_key.sign(OUTPUT+canon([worker,job,lease,service,variant,manifest,release,source,output,until]))
    return {"Content-Type":"application/octet-stream","X-MR-Job-Id":job,
            "X-MR-Podman-Lease":lease,"X-MR-Podman-Proof":base64.b64encode(sig).decode("ascii")}

def check_completion_response(claim,result):
    if (type(result) is not dict or set(result)!={"state","output_sha256"} or result.get("state")!="accepted"
        or result.get("output_sha256")!=claim.output_pin):
        raise ValueError("Kamaji did not accept exactly the verified result")
