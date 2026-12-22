"""Validate a Kamaji-signed synthetic TURN ticket against an exact local route.

Review-only API contract. The ticket issuer/fetch adapter and protected public
relay endpoint pin must be provided by the authorized release installer. Never
derive trusted relay pins from a ticket or browser response. Credential bytes
are passed directly to the bounded probe and never printed or persisted.
"""
from dataclasses import asdict
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec,spec_from_loader
import json
import hashlib
import http.client
import ssl
from pathlib import Path
import re
import secrets
import sys
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey, Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature

loader=SourceFileLoader("mr_session_turn_probe",str(Path(__file__).with_name("session-turn-probe.py")))
spec=spec_from_loader(loader.name,loader)
turn=module_from_spec(spec);sys.modules[spec.name]=turn;loader.exec_module(turn)
DOMAIN=b"microrunner-session-relay-ticket-v1\0"
REQUEST_DOMAIN=b"microrunner-session-relay-request-v1\0"
FIELDS={"schema","worker","build","release","route_id","service","profile","challenge","issued","expires","endpoint","credentials"}
PIN_FIELDS=("worker","build","release","route_id","service","profile")
RELAY_PORTS={
 "voice-call":3478,"video-call":3478,"group-voice-call":3480,"group-video-call":3480,
 "screen-share":3480,"one-to-one-meetup":3480,"group-meetup":3480,
}


def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError("Duplicate ticket field")
        result[k]=v
    return result


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")


def sign_request(pin,challenge,key,now):
    """Existing enrolled host key only; never place key in the container."""
    if (not isinstance(key,Ed25519PrivateKey) or type(now) is not int or not now<pin.expires
        or type(challenge) is not str or not re.fullmatch(r"[a-f0-9]{32}",challenge)
        or pin.service not in RELAY_PORTS or hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:32]!=pin.worker):
        raise ValueError("Unapproved relay ticket request")
    record={k:getattr(pin,k) for k in PIN_FIELDS}
    record.update(schema=1,challenge=challenge,issued=now)
    return canonical({"record":record,"signature":key.sign(REQUEST_DOMAIN+canonical(record)).hex()})

def validate(raw,pin,challenge,endpoint,kamaji,now):
    if (type(raw) is not bytes or not 0<len(raw)<=8192 or type(now) is not int
        or not now<pin.expires or type(challenge) is not str or not re.fullmatch(r"[a-f0-9]{32}",challenge)
        or type(endpoint) is not turn.Endpoint or RELAY_PORTS.get(pin.service)!=endpoint.port
        or not isinstance(kamaji,Ed25519PublicKey)):
        raise ValueError("Unapproved relay ticket context")
    env=json.loads(raw,object_pairs_hook=unique)
    if (type(env) is not dict or set(env)!={"record","signature"} or type(env["record"]) is not dict
        or set(env["record"])!=FIELDS or type(env["signature"]) is not str
        or not re.fullmatch(r"[a-f0-9]{128}",env["signature"])):
        raise ValueError("Invalid relay ticket envelope")
    record=env["record"]
    kamaji.verify(bytes.fromhex(env["signature"]),DOMAIN+canonical(record))
    if (type(record["schema"]) is not int or record["schema"]!=1 or
        any(record[k]!=getattr(pin,k) for k in PIN_FIELDS) or record["challenge"]!=challenge
        or type(record["issued"]) is not int or not 0<=now-record["issued"]<=15
        or type(record["expires"]) is not int or not now+15<=record["expires"]<=min(pin.expires,record["issued"]+120)
        or record["endpoint"]!=asdict(endpoint) or type(record["credentials"]) is not list
        or len(record["credentials"])!=2):
        raise ValueError("Foreign, expired or mismatched relay ticket")
    credentials=[]
    for item in record["credentials"]:
        if type(item) is not dict or set(item)!={"username","password"}:raise ValueError("Invalid relay credential record")
        credentials.append(turn.Credential(item["username"],item["password"],record["expires"]))
    pair=tuple(credentials)
    turn.valid(endpoint,pair,now)
    return pair


class RelayHealth:
    """Callable for session-route-supervisor.run(..., relay_probe=...).

    The caller establishes fixed route-to-endpoint pins, pinned Kamaji public
    verification key and authenticated ticket transport. The default supervisor
    remains held when a provider has not been wired by a reviewed release.
    """
    def __init__(self,endpoint,kamaji,request,*,clock=time.time,measure=turn.probe):
        if type(endpoint) is not turn.Endpoint or not isinstance(kamaji,Ed25519PublicKey) or not callable(request):
            raise ValueError("Protected relay endpoint, verifier and ticket provider required")
        self.endpoint=endpoint;self.kamaji=kamaji;self.request=request;self.clock=clock;self.measure=measure

    def __call__(self,runtime_pin):
        try:
            pin=runtime_pin.route;challenge=secrets.token_hex(16)
            if int(self.clock())>=pin.expires or RELAY_PORTS.get(pin.service)!=self.endpoint.port:return False
            raw=self.request(pin,challenge)
            pair=validate(raw,pin,challenge,self.endpoint,self.kamaji,int(self.clock()))
            if self.measure(self.endpoint,pair) is not True:return False
            return int(self.clock())<min(pin.expires,*(c.expires for c in pair))
        except (OSError,http.client.HTTPException,ValueError,TypeError,KeyError,AttributeError,InvalidSignature):
            return False


class RelayHTTPS:
    """Exact existing Kamaji Worker TLS origin; no redirects or plaintext fallback."""
    def __init__(self,key,token,*,origin="67.227.96.2",port=443,ca=None,clock=time.time):
        if (not isinstance(key,Ed25519PrivateKey) or type(token) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{43}",token)
            or (origin!="67.227.96.2" and not (origin=="127.0.0.1" and ca is not None))
            or (origin=="67.227.96.2" and (port!=443 or ca is not None))):
            raise ValueError("Approved Kamaji TLS origin and enrolled identity required")
        self._key=key;self._token=token;self.origin=origin;self.port=port;self.clock=clock
        self.context=ssl.create_default_context(cafile=ca);self.context.minimum_version=ssl.TLSVersion.TLSv1_2

    def __call__(self,pin,challenge):
        if self.context.verify_mode!=ssl.CERT_REQUIRED or not self.context.check_hostname:
            raise ValueError("Kamaji certificate validation required")
        body=sign_request(pin,challenge,self._key,int(self.clock()))
        if len(body)>4096:raise ValueError("Oversized relay request")
        conn=http.client.HTTPSConnection(self.origin,self.port,context=self.context,timeout=5)
        try:
            conn.request("POST","/worker/v1/session-relay-ticket",body=body,headers={"Authorization":"Bearer "+self._token,"Content-Type":"application/json","Accept":"application/json","Connection":"close"})
            response=conn.getresponse()
            if (response.status!=200 or response.getheader("Content-Type","").split(";",1)[0]!="application/json"
                or response.getheader("Cache-Control","")!="no-store"):
                raise ValueError("Relay ticket unavailable")
            raw=response.read(8193)
            if not 0<len(raw)<=8192:raise ValueError("Invalid relay ticket response size")
            return raw
        finally:conn.close()
