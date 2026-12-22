"""Bounded TURN TCP-control / UDP-relay health primitive (review only).

RFC 8656 + RFC 8489 long-term MESSAGE-INTEGRITY interoperability with the
existing coturn relay. The caller must supply independently authorized exact
endpoint, relay address/range and two dedicated, short-lived credentials from a
trusted provider. No public listener, room creation, credential issuer, fallback
or Worker admission is implemented here. This verifies synthetic two-way relay
bytes, not decoded browser media or a public Worker-origin route.
"""
from dataclasses import dataclass, field
import hashlib
import hmac
import ipaddress
import secrets
import socket
import struct
import time

COOKIE = 0x2112A442
MAX_MESSAGE = 4096
USERNAME, INTEGRITY, ERROR, LIFETIME = 0x0006, 0x0008, 0x0009, 0x000D
PEER, DATA, REALM, NONCE, RELAY, TRANSPORT = 0x0012, 0x0013, 0x0014, 0x0015, 0x0016, 0x0019
ALLOCATE, REFRESH, PERMISSION, SEND, INDICATION = 0x0003, 0x0004, 0x0008, 0x0016, 0x0017


class Held(ValueError):
    pass


@dataclass(frozen=True)
class Endpoint:
    address: str
    port: int
    relayed_ip: str
    low_port: int
    high_port: int


@dataclass(frozen=True)
class Credential:
    username: str = field(repr=False)
    password: str = field(repr=False)
    expires: int


def valid(endpoint, pair, now):
    if type(endpoint) is not Endpoint:
        raise Held("Exact relay endpoint required")
    for value in (endpoint.address, endpoint.relayed_ip):
        if type(value) is not str or str(ipaddress.IPv4Address(value)) != value:
            raise Held("Exact IPv4 relay address required")
    if (type(endpoint.port) is not int or not 1 <= endpoint.port <= 65535
        or type(endpoint.low_port) is not int or type(endpoint.high_port) is not int
        or not 1024 <= endpoint.low_port <= endpoint.high_port <= 65535):
        raise Held("Invalid relay endpoint")
    if type(pair) is not tuple or len(pair) != 2 or any(type(c) is not Credential for c in pair):
        raise Held("Two distinct relay credentials required")
    if pair[0].username == pair[1].username:
        raise Held("Distinct relay credentials required")
    for c in pair:
        if (type(c.expires) is not int or not now+15 <= c.expires <= now+300
            or any(type(x) is not str or not 1 <= len(x) <= 128 or not x.isascii()
                   or not all(33 <= ord(ch) <= 126 for ch in x) for x in (c.username,c.password))):
            raise Held("Invalid short-lived credential")


def attr(kind, data):
    return struct.pack("!HH",kind,len(data))+data+b"\0"*((-len(data))%4)


def header(kind, length, tid):
    return struct.pack("!HHI12s",kind,length,COOKIE,tid)


def message(kind, tid, fields, key=None):
    body=b"".join(attr(k,v) for k,v in fields)
    if key is None:
        return header(kind,len(body),tid)+body
    prefix=header(kind,len(body)+24,tid)+body
    return prefix+attr(INTEGRITY,hmac.digest(key,prefix,"sha1"))


def unpack(raw, key=None):
    if len(raw)<20 or len(raw)>MAX_MESSAGE:
        raise Held("Malformed STUN length")
    kind,size,cookie,tid=struct.unpack("!HHI12s",raw[:20])
    if kind&0xc000 or cookie!=COOKIE or size%4 or size!=len(raw)-20:
        raise Held("Malformed STUN header")
    fields={}; pos=20; integrity=False
    while pos<len(raw):
        if len(raw)-pos<4:
            raise Held("Malformed attribute")
        at,n=struct.unpack("!HH",raw[pos:pos+4]);end=pos+4+n;nextpos=end+((-n)%4)
        if nextpos>len(raw) or at in fields:
            raise Held("Malformed or duplicate attribute")
        val=raw[pos+4:end]
        if at==INTEGRITY:
            if key is not None:
                prefix=header(kind,pos-20+24,tid)+raw[20:pos]
                if n!=20 or not hmac.compare_digest(val,hmac.digest(key,prefix,"sha1")):
                    raise Held("Unauthenticated TURN response")
                integrity=True
        elif key is not None and integrity:
            # RFC 8489 permits FINGERPRINT after integrity; no other data after
            # the authenticated region can affect the probe.
            pos=nextpos
            continue
        fields[at]=val;pos=nextpos
    if key is not None and not integrity:
        raise Held("Missing TURN response integrity")
    return kind,tid,fields


def address(value):
    if len(value)!=8 or value[:2]!=b"\0\x01":
        raise Held("Unexpected relay address family")
    port,ip=struct.unpack("!HI",value[2:])
    return str(ipaddress.IPv4Address(ip^COOKIE)),port^(COOKIE>>16)


def xor_addr(peer):
    return b"\0\x01"+struct.pack("!HI",peer[1]^(COOKIE>>16),int(ipaddress.IPv4Address(peer[0]))^COOKIE)


def recv_exact(sock,size,deadline):
    raw=bytearray()
    while len(raw)<size:
        remaining=deadline-time.monotonic()
        if remaining<=0:raise Held("Relay deadline")
        sock.settimeout(remaining)
        chunk=sock.recv(size-len(raw))
        if not chunk:raise Held("Relay stream closed")
        raw.extend(chunk)
    return bytes(raw)


class Allocation:
    def __init__(self, endpoint, credential, deadline):
        self.endpoint=endpoint;self.credential=credential;self.deadline=deadline
        self.key=None;self.realm=None;self.nonce=None;self.relay=None
        remaining=deadline-time.monotonic()
        if remaining<=0:raise Held("Relay deadline")
        self.sock=socket.create_connection((endpoint.address,endpoint.port),timeout=remaining)

    def send(self,kind,tid,fields,key=None):
        remaining=self.deadline-time.monotonic()
        if remaining<=0:raise Held("Relay deadline")
        self.sock.settimeout(remaining)
        self.sock.sendall(message(kind,tid,fields,key))

    def read(self):
        hdr=recv_exact(self.sock,20,self.deadline)
        size=struct.unpack("!H",hdr[2:4])[0]
        if size>MAX_MESSAGE-20 or size%4:raise Held("Relay frame too large")
        return hdr+recv_exact(self.sock,size,self.deadline)

    def transact(self,kind,fields,auth=True):
        tid=secrets.token_bytes(12)
        if auth:
            fields=fields+[(USERNAME,self.credential.username.encode("ascii")),(REALM,self.realm),(NONCE,self.nonce)]
        self.send(kind,tid,fields,self.key if auth else None)
        raw=self.read()
        actual,returned,d=unpack(raw,self.key if auth else None)
        if returned!=tid:raise Held("Foreign transaction")
        if auth and actual!=kind|0x0100:raise Held("TURN request refused")
        return actual,d

    def allocate(self):
        fields=[(TRANSPORT,b"\x11\0\0\0"),(LIFETIME,struct.pack("!I",60))]
        kind,challenge=self.transact(ALLOCATE,fields,auth=False)
        if kind!=ALLOCATE|0x0110 or challenge.get(ERROR,b"")[:4]!=b"\0\0\x04\x01":
            raise Held("Expected TURN authentication challenge")
        self.realm=challenge.get(REALM,b"");self.nonce=challenge.get(NONCE,b"")
        if not 1<=len(self.realm)<=128 or not 1<=len(self.nonce)<=512:
            raise Held("Invalid TURN challenge")
        self.key=hashlib.md5(self.credential.username.encode()+b":"+self.realm+b":"+self.credential.password.encode()).digest()
        _,data=self.transact(ALLOCATE,fields)
        self.relay=address(data.get(RELAY,b""))
        if self.relay[0]!=self.endpoint.relayed_ip or not self.endpoint.low_port<=self.relay[1]<=self.endpoint.high_port:
            raise Held("Returned relay is outside reviewed endpoint")

    def permit(self,peer):
        self.transact(PERMISSION,[(PEER,xor_addr(peer))])

    def send_to(self,peer,payload):
        self.send(SEND,secrets.token_bytes(12),[(PEER,xor_addr(peer)),(DATA,payload)])

    def receive(self,peer,payload):
        kind,_,fields=unpack(self.read())
        if kind!=INDICATION or address(fields.get(PEER,b""))!=peer or not hmac.compare_digest(fields.get(DATA,b""),payload):
            raise Held("Relay payload mismatch")

    def close(self):
        try:
            if self.relay is not None:
                self.deadline=time.monotonic()+1
                self.transact(REFRESH,[(LIFETIME,struct.pack("!I",0))])
        except (OSError,ValueError):
            pass
        finally:self.sock.close()


def probe(endpoint,credentials,timeout=8):
    """Return True only after fresh, reciprocal exact synthetic payloads."""
    valid(endpoint,credentials,int(time.time()))
    if type(timeout) not in (int,float) or not 2<=timeout<=10:
        raise Held("Invalid relay deadline")
    deadline=time.monotonic()+timeout;alloc=[]
    try:
        for credential in credentials:
            a=Allocation(endpoint,credential,deadline);alloc.append(a);a.allocate()
        a,b=alloc
        if a.relay==b.relay:raise Held("Distinct relay allocations required")
        a.permit(b.relay);b.permit(a.relay)
        for src,dst in ((a,b),(b,a)):
            payload=secrets.token_bytes(32)
            src.send_to(dst.relay,payload);dst.receive(src.relay,payload)
        return True
    finally:
        for a in reversed(alloc):a.close()
