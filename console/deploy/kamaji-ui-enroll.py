#!/usr/bin/env python3
"""Small local-only bridge for the existing Kamaji operator enrollment."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import runpy
import socket
import struct
import time

MAX = 2048
PENDING = "kamaji-ui-enrollment.json"
MAX_AGE = 600
APPROVAL_AGE = 48 * 3600
PNG_PILOT_WORKER = "0bc2bfc750b3b857d130a51e66597a65"
BATCH_RELEASE_SERVICES = frozenset(("image-reducer","word-to-pdf","synthetic-render","data-analytics"))
REQUEST_FIELDS = {"status": {"action"}, "request": {"action", "email"},
                  "verify": {"action", "code"}, "approval": {"action"}, "lease": {"action", "lease"}, "agreements": {"action"},
                  "agreement-save": {"action", "service", "opt_in", "revision"},
                  "agreement-save-set": {"action","worker","enable","disable","revision"}}
CONFIGS = {
    "preview": ("/opt/mr-vps-preview/debian-kamaji-link-canary.py", "/var/lib/mr-vps-preview", "mr-vps-preview"),
    "standard": ("/usr/libexec/microrunner/debian-kamaji-link-canary.py", "/var/lib/microrunner/production-enrollment", "microrunner-worker"),
}


class Refused(ValueError):
    def __init__(self, state):
        self.state = state


def receive(sock,native=False):
    peer = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    if native:
        from local_native_authority import native_peer
        if not native_peer(peer[0],peer[1]):raise Refused("local_admin_required")
    elif peer[1] != pwd.getpwnam("mr-admin").pw_uid:
        raise Refused("local_admin_required")
    sock.settimeout(3)
    buf = bytearray()
    while len(buf) <= MAX:
        more = sock.recv(min(512, MAX + 1 - len(buf)))
        if not more:
            break
        buf.extend(more)
        if b"\n" in buf:
            break
    if not buf.endswith(b"\n") or len(buf) > MAX or buf.count(b"\n") != 1:
        raise Refused("invalid_request")
    def unique(items):
        value = dict(items)
        if len(value) != len(items):
            raise Refused("invalid_request")
        return value
    return json.loads(buf, object_pairs_hook=unique)


def validate(req):
    if not isinstance(req, dict) or not isinstance(req.get("action"), str):
        raise Refused("invalid_request")
    fields = REQUEST_FIELDS.get(req["action"])
    if set(req) != fields and not (req["action"] == "request" and set(req)-{"force_email"} in (fields,fields | {"profile"}, fields | {"profile", "requested_lease"})):
        raise Refused("invalid_request")
    if "force_email" in req and (req["action"]!="request" or type(req["force_email"]) is not bool):
        raise Refused("invalid_request")
    if req["action"] == "agreement-save":
        if (req["service"] != "image-reducer" or type(req["opt_in"]) is not bool
                or type(req["revision"]) is not int or not 0 <= req["revision"] < 2**53-1):
            raise Refused("invalid_agreement_selection")
    if req["action"]=="agreement-save-set":
        enable,disable=req["enable"],req["disable"]
        if (type(req["worker"]) is not str or re.fullmatch(r"[0-9a-f]{32}",req["worker"]) is None
                or type(enable) is not list or type(disable) is not list
                or not (enable or disable)
                or len(enable)+len(disable)>len(BATCH_RELEASE_SERVICES)
                or any(type(v) is not str or v not in BATCH_RELEASE_SERVICES for v in enable+disable)
                or len(set(enable+disable))!=len(enable+disable)
                or type(req["revision"]) is not int or not 0<=req["revision"]<2**53-1):
            raise Refused("invalid_agreement_selection")
    if "lease" in req and req["lease"] != {"action":"status"}:
        lease_terms(req["lease"], managed=True)
    if "email" in req and (not isinstance(req["email"], str) or len(req["email"]) > 254):
        raise Refused("invalid_request")
    if "code" in req and (not isinstance(req["code"], str) or re.fullmatch(r"[A-Z2-7]{26}", req["code"]) is None):
        raise Refused("invalid_code")
    return req["action"]


def lease_terms(terms, managed=False):
    keys = {"unit", "amount", "on_expiry"} | ({"action", "expected_revision"} if managed else set())
    if type(terms) is not dict or set(terms) != keys:
        raise Refused("invalid_lease")
    unit, amount, end = (terms[k] for k in ("unit", "amount", "on_expiry"))
    if (unit not in ("months", "years") or type(amount) is not int or
            not 1 <= amount <= (3 if unit == "years" else 36) or end not in ("notify_and_relink", "relink")):
        raise Refused("invalid_lease")
    scope = f"{unit}:{amount}:{end}"
    if managed:
        rev = terms["expected_revision"]
        if terms["action"] not in ("refresh", "request") or type(rev) is not int or not 0 <= rev < 2**53-1:
            raise Refused("invalid_lease")
        scope = f"{terms['action']}:{scope}:{rev}"
    return scope


PROFILE_LIMITS = {"worker_name":96, "operator_name":96, "email":254, "phone":48,
                  "city":80, "country":80, "site":96, "address":400}


def profile_request(key, email, now, net, profile, requested):
    if type(profile) is not dict or set(profile) != set(PROFILE_LIMITS):
        raise Refused("invalid_profile")
    if any(not isinstance(v, str) or len(v)>PROFILE_LIMITS[k] or any(ord(c)<32 for c in v) for k,v in profile.items()):
        raise Refused("invalid_profile")
    clean = {k:v.strip() for k,v in profile.items()}
    if not clean["worker_name"] or not clean["operator_name"] or clean["email"].lower() != email:
        raise Refused("invalid_profile")
    clean["email"] = email
    encoded = json.dumps(clean, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode()) > 1600:
        raise Refused("invalid_profile")
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode("ascii")
    prefix = "microrunner-worker-operator-request-profile"
    scope = lease_terms(requested) if requested is not None else None
    fields = (public, email, str(now), encoded)
    route = "/worker/v1/operator-enrollment/request"
    if scope is not None:
        fields += (scope,)
        prefix += "-lease"
        route += "-profile-lease"
    signature = key.sign((prefix + "-v1\0" + "\0".join(fields)).encode("utf-8"))
    payload = {"public_key":public, "email":email, "timestamp":now,
               "signature":base64.b64encode(signature).decode("ascii"), "profile_json":encoded}
    if requested is not None:
        payload["requested_lease"] = requested
    reply = fixed_post(net, route, payload, 202)
    if reply.get("worker_id") != enrolled_id(key) or reply.get("state") != "awaiting_code":
        raise Refused("service_unavailable")


def fixed_post(net, route, payload, wanted, auth=None, proof=None):
    if route not in {"/worker/v1/operator-enrollment/request", "/worker/v1/operator-enrollment/request-profile-lease",
                     "/worker/v1/enrollment-lease", "/worker/v1/hostable/status", "/worker/v1/hostable/save", "/worker/v1/display-evidence"}:
        raise Refused("invalid_request")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > (256 if proof else 3000):
        raise Refused("invalid_request")
    header = {"Content-Type":"application/json","Accept":"application/json","Connection":"close"}
    if route.endswith("/hostable/status"):
        if payload != {} or proof or not auth:
            raise Refused("invalid_request")
        header["X-MicroRunner-Agreement"] = "4"
        header["Authorization"] = "Bearer " + auth
    if route.endswith("/hostable/save"):
        if (type(payload) is not dict or set(payload)!={"revision","enabled","podman_enabled"}
                or type(payload["revision"]) is not int or not 0<=payload["revision"]<2**53-1
                or payload["enabled"]!=[] or type(payload["podman_enabled"]) is not list
                or len(payload["podman_enabled"])>32
                or any(type(s) is not str or re.fullmatch(r"[a-z][a-z0-9-]{0,39}",s) is None for s in payload["podman_enabled"])
                or len(set(payload["podman_enabled"]))!=len(payload["podman_enabled"])
                or proof or type(auth) is not str or re.fullmatch(r"[A-Za-z0-9_-]{43}",auth) is None):
            raise Refused("invalid_request")
        header["X-MicroRunner-Agreement"]="4"
        header["Authorization"]="Bearer "+auth
    if route=="/worker/v1/display-evidence":
        if type(payload) is not dict or payload!={} or proof or type(auth) is not str or re.fullmatch(r"[A-Za-z0-9_-]{43}",auth) is None:
            raise Refused("invalid_request")
        header["Authorization"]="Bearer "+auth
    if proof:
        header["Authorization"] = "Bearer " + auth
        header["X-MicroRunner-Worker-Renewal"] = proof
    conn = http.client.HTTPSConnection(net.origin, net.port, context=net.ssl, timeout=7)
    try:
        conn.request("POST", route, body=body, headers=header)
        reply = conn.getresponse()
        if route.endswith("/enrollment-lease"):
            if reply.status in (403, 404):
                raise Refused("lease_unavailable")
            if reply.status == 409:
                raise Refused("lease_conflict")
        if route.endswith("/hostable/save") and reply.status == 409:
            raise Refused("agreement_conflict")
        if reply.status == 429:
            raise Refused("rate_limited")
        if reply.status != wanted or reply.getheader("Content-Type","").split(";")[0].strip() != "application/json":
            raise Refused("service_unavailable")
        limit = 32768 if route.endswith(("/hostable/status","/hostable/save","/display-evidence")) else 4096
        raw = reply.read(limit + 1)
        if len(raw) > limit:
            raise Refused("service_unavailable")
        def unique(pairs):
            v=dict(pairs)
            if len(v)!=len(pairs):
                raise Refused("service_unavailable")
            return v
        parsed=json.loads(raw,object_pairs_hook=unique)
        if type(parsed) is not dict:
            raise Refused("service_unavailable")
        return parsed
    finally:
        conn.close()



def display_evidence(api, old, worker):
    """Allowlisted read-only evidence from the same authenticated Worker.
    The observer never makes display data an authorization to serve.
    """
    data=fixed_post(api["HTTPS"](),"/worker/v1/display-evidence",{},200,old["credential"])
    allowed={"schema","worker","observed","authorization_until","history","podman"}
    if set(data)!=allowed or data["schema"]!=1 or data["worker"]!=worker:
        raise Refused("service_unavailable")
    if any(type(data[k]) is not int or not 0<data[k]<2**53 for k in ("observed","authorization_until")):
        raise Refused("service_unavailable")
    jobs=data["history"]
    history_keys=("job_id","service_id","runtime","queued_at","assigned_at","claimed_at","finished_at","outcome","verified")
    if jobs is not None:
        if type(jobs) is not list or len(jobs)>40:
            raise Refused("service_unavailable")
        for j in jobs:
            if (type(j) is not dict or set(j)!=set(history_keys) or not re.fullmatch(r"[a-f0-9]{32}",j.get("job_id",""))
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}",j.get("service_id",""))
                or j["runtime"] not in ("linux-podman","standalone")
                or j["outcome"] not in ("queued","running","success","failed","timed_out","cancelled","unconfirmed")
                or type(j["verified"]) is not bool or j["outcome"]=="success" and not j["verified"]
                or any(j[k] is not None and (type(j[k]) is not int or not 0<j[k]<2**53) for k in history_keys[3:7])):
                raise Refused("service_unavailable")
        jobs=[{k:r[k] for k in history_keys} for r in jobs]
    podman=data["podman"]
    if podman is not None:
        if type(podman) is not list or len(podman)>64:
            raise Refused("service_unavailable")
        seen=set()
        for s in podman:
            if (type(s) is not dict or set(s)!={"service","variant","state"}
                or any(type(s[k]) is not str or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}",s[k]) for k in ("service","variant"))
                or s["state"] not in ("eligible","held","unknown") or (s["service"],s["variant"]) in seen):
                raise Refused("service_unavailable")
            seen.add((s["service"],s["variant"]))
        podman=[{k:r[k] for k in ("service","variant","state")} for r in podman]
    return {"observed":data["observed"],"authorization_until":data["authorization_until"],"history":jobs,"podman":podman}


def agreement_snapshot(api, old):
    # This is the same read-only status request as the Windows worker. The
    # receipt remains separate from job admission; never transmit local data.
    if not old:
        raise Refused("not_linked")
    token = old["credential"]
    if type(token) is not str or re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is None:
        raise Refused("agreements_unavailable")
    data = fixed_post(api["HTTPS"](), "/worker/v1/hostable/status", {}, 200, token)
    return parse_agreements(data)


def parse_agreements(data):
    rev, catalog = data.get("revision"), data.get("services")
    if type(rev) is not int or not 0 <= rev <= 2**53-1 or type(catalog) is not list or len(catalog) > 32:
        raise Refused("agreements_unavailable")

    def clean(value, limit, empty=True):
        if type(value) is not str or len(value) > limit or (not empty and not value) or any(not c.isprintable() for c in value):
            raise Refused("agreements_unavailable")
        return value

    def read_id(value):
        if type(value) is not str or re.fullmatch(r"[a-z][a-z0-9-]{0,39}", value) is None:
            raise Refused("agreements_unavailable")
        return value

    lanes = {}
    raw = data.get("podman_agreements", [])
    if type(raw) is not list or len(raw) > 32:
        raise Refused("agreements_unavailable")
    for row in raw:
        if type(row) is not dict or row.get("runtime") != "linux-podman":
            raise Refused("agreements_unavailable")
        name = read_id(row.get("service"))
        if name in lanes or type(row.get("selectable")) is not bool or type(row.get("opted_in")) is not bool:
            raise Refused("agreements_unavailable")
        lanes[name] = {"eligible": row["selectable"], "agreed": row["opted_in"], "reason": clean(row.get("reason"), 256)}

    result, seen = [], set()
    for item in catalog:
        if type(item) is not dict:
            raise Refused("agreements_unavailable")
        name = read_id(item.get("id"))
        if name in seen:
            raise Refused("agreements_unavailable")
        seen.add(name)
        lane = lanes.pop(name, None)
        if lane is None:
            why = clean(item.get("reason"), 256)
            lane = {"eligible": False, "agreed": False, "reason": why or "Kamaji has not confirmed a Debian Podman agreement for this service."}
        result.append({"id": name, "label": clean(item.get("label"), 72, False), **lane})
    # The Podman agreement catalog can contain released IDs absent from the
    # legacy display list. Keep their stable ID, never guess their labels.
    result.extend({"id": name, "label": name, **lane} for name, lane in sorted(lanes.items()))
    if len(result) > 48:
        raise Refused("agreements_unavailable")
    for row in result:
        # The local reviewed authority and the freshly verified Kamaji lane
        # must both permit a change; a previous consent can be withdrawn.
        row["can_change"]=row["id"] in BATCH_RELEASE_SERVICES and (row["eligible"] is True or row["agreed"] is True)
        row["change_reason"]="" if row["can_change"] else ("This build cannot change hosting consent for this service." if row["id"] not in BATCH_RELEASE_SERVICES else "Kamaji has not qualified this service for hosting.")
    return {"revision": rev, "rows": result}


def agreement_change(api,old,request):
    # Local mr-admin only; explicitly change the one reviewed PNG pilot service.
    # Preserve every other saved selection and never synthesize qualification.
    current=agreement_snapshot(api,old)
    if current["revision"]!=request["revision"]:
        raise Refused("agreement_conflict")
    service=request["service"]
    rows={r["id"]:r for r in current["rows"]}
    row=rows.get(service)
    if row is None:
        raise Refused("agreement_unavailable")
    want=request["opt_in"]
    if row["agreed"] is want:
        return current
    if want and row["eligible"] is not True:
        raise Refused("agreement_not_qualified")
    selected={r["id"] for r in current["rows"] if r["agreed"] is True}
    if want:selected.add(service)
    else:selected.discard(service)
    payload={"revision":current["revision"],"enabled":[],"podman_enabled":sorted(selected)}
    token=old["credential"]
    reply=parse_agreements(fixed_post(api["HTTPS"](),"/worker/v1/hostable/save",payload,200,token))
    actual={r["id"] for r in reply["rows"] if r["agreed"] is True}
    if reply["revision"]!=current["revision"]+1 or actual!=selected:
        # The server may have committed a change; do not retry automatically.
        raise Refused("agreement_result_unverified")
    return reply


def agreement_change_set(api,old,request):
    """One explicit native-admin revision update for a qualified batch set."""
    current=agreement_snapshot(api,old)
    if current["revision"]!=request["revision"]:raise Refused("agreement_conflict")
    rows={r["id"]:r for r in current["rows"]}
    enable,disable=set(request["enable"]),set(request["disable"])
    if not enable|disable<=rows.keys():raise Refused("agreement_unavailable")
    if any(rows[k]["agreed"] is not (k in enable) and rows[k].get("can_change") is not True for k in enable|disable):raise Refused("agreement_not_qualified")
    if any(rows[k]["agreed"] is not True and rows[k]["eligible"] is not True for k in enable):
        raise Refused("agreement_not_qualified")
    before={r["id"] for r in current["rows"] if r["agreed"] is True}
    selected=(before|enable)-disable
    if selected==before:return current
    payload={"revision":current["revision"],"enabled":[],"podman_enabled":sorted(selected)}
    reply=parse_agreements(fixed_post(api["HTTPS"](),"/worker/v1/hostable/save",payload,200,old["credential"]))
    actual={r["id"] for r in reply["rows"] if r["agreed"] is True}
    if reply["revision"]!=current["revision"]+1 or actual!=selected:
        raise Refused("agreement_result_unverified")
    return reply


def lease_request(api, old, key, command, stamp):
    if not old:
        raise Refused("not_linked")
    scope = "status" if command == {"action":"status"} else lease_terms(command, managed=True)
    token = old["credential"]
    signed = key.sign(f"microrunner-enrollment-lease-v1\0{token}\0{stamp}\0{scope}".encode("ascii"))
    proof = f"{stamp}." + base64.urlsafe_b64encode(signed).decode("ascii").rstrip("=")
    data = fixed_post(api["HTTPS"](), "/worker/v1/enrollment-lease", command, 200, token, proof)
    # Copy only the fields the Windows UI expects. Never project a server token.
    names={"active","expires_at","server_time","revision","unit","amount","on_expiry","max_months"}
    if not names.issubset(data):
        raise Refused("service_unavailable")
    view={k:data[k] for k in names}
    if (type(view["active"]) is not bool or any(type(view[k]) is not int or not 0 <= view[k] < 2**53
            for k in ("expires_at","server_time","revision","max_months")) or not 1 <= view["max_months"]<=36
            or view["on_expiry"] not in ("notify_and_relink","relink")):
        raise Refused("service_unavailable")
    if view["unit"] is None:
        if view["amount"] is not None:
            raise Refused("service_unavailable")
    else:
        lease_terms({k:view[k] for k in ("unit","amount","on_expiry")})
    pending = data.get("pending_request")
    if pending is not None:
        fields={"request_id","unit","amount","on_expiry","expected_revision","requested_at"}
        if type(pending) is not dict or set(pending)!=fields or not isinstance(pending["request_id"],str) \
                or not re.fullmatch(r"[a-f0-9]{32}",pending["request_id"]) or any(type(pending[k]) is not int or not 0 <= pending[k] < 2**53 for k in ("expected_revision","requested_at")):
            raise Refused("service_unavailable")
        lease_terms({k:pending[k] for k in ("unit","amount","on_expiry")})
        view["pending_request"]=pending
    return view


def enrolled_id(key):
    return hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:32]


def load_attempt(d, ident, now):
    raw = d.read(PENDING)
    if not raw or raw == b"{}":
        return None
    v = json.loads(raw)
    if type(v) is not dict or (set(v) != {"worker_id", "state", "stamp", "pending"} and
            not (set(v)=={"worker_id","state","stamp","pending","email"} and v.get("state")=="relink_requesting")):
        raise Refused("service_unavailable")
    if v["worker_id"] != ident or type(v["stamp"]) is not int or v["stamp"] > now:
        raise Refused("service_unavailable")
    if not (v["state"] == "code_sent" and v["pending"] is None
            or v["state"] in ("pending_approval","relink_requesting") and isinstance(v["pending"], str)
            and re.fullmatch(r"[A-Za-z0-9_-]{43}", v["pending"])
            and (v["state"]!="relink_requesting" or isinstance(v.get("email"),str) and len(v["email"])<=254)):
        raise Refused("service_unavailable")
    return v if now - v["stamp"] < (APPROVAL_AGE if v["state"] in ("pending_approval","relink_requesting") else MAX_AGE) else None


def save_attempt(d, v):
    d.save(PENDING, json.dumps(v, separators=(",", ":")).encode(), replace=True)


def response(state, ident=None, relink=False):
    return {"state": state, "worker_id": ident, "relink": relink}


def resume_relink_request(api,d,clock):
    """Retry the same private commitment; no fresh code or token on a lost reply."""
    with d.locked():
        old=d.session()
        if set(old)!={"worker_id","credential"}:
            raise Refused("service_unavailable")
        key=d.key();ident=enrolled_id(key);stamp=clock()
        if old["worker_id"]!=ident:raise Refused("service_unavailable")
        attempt=load_attempt(d,ident,stamp)
        if not attempt or attempt["state"]!="relink_requesting":
            return response(attempt["state"] if attempt else "registered",ident,True)
        old,attempt=dict(old),dict(attempt)
    try:
        phase=api["request_relink"](key,attempt["email"],clock(),attempt["pending"],api["HTTPS"]())
    except ValueError as exc:
        if str(exc) not in ("Kamaji rejected the request (HTTP 403)","Kamaji rejected the request (HTTP 404)"):
            raise
        with d.locked():
            if d.session()!=old or load_attempt(d,ident,clock())!=attempt:
                return response("busy")
            save_attempt(d,{})
        return response("email_reverification_required",ident,True)
    if phase not in ("pending_approval","approved"):
        raise Refused("service_unavailable")
    with d.locked():
        if d.session()!=old or load_attempt(d,ident,clock())!=attempt:
            return response("busy")
        save_attempt(d,{"worker_id":ident,"state":"pending_approval","stamp":attempt["stamp"],"pending":attempt["pending"]})
    return response("pending_approval",ident,True)


def prepare_relink_request(api,d,req,clock):
    if req.get("force_email") is True or not callable(api.get("request_relink")):
        return None
    with d.locked():
        old=d.session()
        if not old:return None
        if set(old)!={"worker_id","credential"}:raise Refused("other_enrollment_pending")
        key=d.key();ident=enrolled_id(key)
        if old["worker_id"]!=ident:raise Refused("service_unavailable")
        attempt=load_attempt(d,ident,clock())
        if attempt and attempt["state"]!="relink_requesting":
            return response(attempt["state"],ident,True)
        old=dict(old)
    if attempt:return resume_relink_request(api,d,clock)
    email=req["email"].strip().lower()
    if not api["is_match"](api["EMAIL"],email):raise Refused("invalid_email")
    try:
        if api["heartbeat"](old,api["HTTPS"]()) in ("checking","ready"):
            return response("checking",ident,True)
        raise Refused("service_unavailable")
    except ValueError as exc:
        if str(exc)!="Kamaji rejected the request (HTTP 403)":raise
    with d.locked():
        if d.session()!=old or load_attempt(d,ident,clock()) is not None:
            return response("busy")
        # Persist the private random token before sending any network request.
        save_attempt(d,{"worker_id":ident,"state":"relink_requesting","stamp":clock(),
                       "pending":secrets.token_urlsafe(32),"email":email})
    return resume_relink_request(api,d,clock)


def maintain_transport(api,d,clock=lambda: int(time.time())):
    """Renew only the authenticated transport inside its existing authorization."""
    with d.locked():
        session=d.session()
        if set(session)!={"worker_id","credential"}:return "not_linked"
        key=d.key();ident=enrolled_id(key)
        if session["worker_id"]!=ident:raise Refused("service_unavailable")
        session=dict(session)
    token=session["credential"]
    def request(command,scope):
        stamp=clock()
        signed=key.sign(f"microrunner-enrollment-lease-v1\\0{token}\\0{stamp}\\0{scope}".encode("ascii"))
        proof=f"{stamp}."+base64.urlsafe_b64encode(signed).decode("ascii").rstrip("=")
        view=fixed_post(api["HTTPS"](),"/worker/v1/enrollment-lease",command,200,token,proof)
        names={"worker_id","credential_until","authorization_until","transport_generation","transport_mode","server_time"}
        if (type(view) is not dict or set(view)!=names or view["worker_id"]!=ident
                or view["transport_mode"] not in ("legacy","rotating")
                or any(type(view[k]) is not int or not 0<=view[k]<2**53 for k in ("credential_until","authorization_until","transport_generation","server_time"))
                or view["credential_until"]>view["authorization_until"]):
            raise Refused("service_unavailable")
        return view
    view=request({"action":"transport_status"},"transport_status")
    if view["transport_mode"]=="legacy":return "legacy_unchanged"
    if view["authorization_until"]<=view["server_time"]:return "lease_expired"
    if view["credential_until"]<=view["server_time"]:return "transport_expired"
    if view["credential_until"]-view["server_time"]>43200:return "current"
    with d.locked():
        if d.session()!=session:return "changed"
    renewed=request({"action":"renew_transport","expected_generation":view["transport_generation"]},
                    "renew_transport:"+str(view["transport_generation"]))
    if renewed["authorization_until"]!=view["authorization_until"] or renewed["transport_generation"]!=view["transport_generation"]:
        raise Refused("service_unavailable")
    return "renewed" if renewed["credential_until"]>view["credential_until"] else "current"


def claim_pending(api, d, clock=lambda: int(time.time()), *, existing_only=False):
    """Claim only the already-verified local request and persist before check-in.

    Approval lookups are idempotent at Kamaji. Snapshot/CAS protects against
    an intervening request, lease credential rotation or another completed claim.
    The state lock is never held while waiting on TLS in this operation.
    """
    with d.locked():
        old = d.session()
        if existing_only and not old:
            return response("not_linked")
        if old and set(old) != {"worker_id", "credential"}:
            raise Refused("other_enrollment_pending")
        raw_key = d.read("canary-ed25519.key")
        if not raw_key:
            if old:
                raise Refused("service_unavailable")
            return response("not_linked")
        ident = enrolled_id(d.key())
        relink = bool(old)
        if relink and old["worker_id"] != ident:
            raise Refused("service_unavailable")
        stamp = clock()
        attempt = load_attempt(d, ident, stamp)
        if not attempt:
            return response("expired", ident, relink)
        if attempt["state"] not in ("pending_approval","relink_requesting"):
            return response("code_sent", ident, relink)
        old = dict(old)
        attempt = dict(attempt)
    if attempt["state"]=="relink_requesting":
        return resume_relink_request(api,d,clock)
    net = api["HTTPS"]()
    try:
        phase, candidate = api["approval"]({"worker_id": ident, "pending": attempt["pending"]}, net)
    except ValueError as exc:
        if str(exc) != "Kamaji rejected the request (HTTP 403)":
            raise
        phase, candidate = "expired", None

    with d.locked():
        # Never replace or clear newer local enrollment state.
        if (d.session() != old or enrolled_id(d.key()) != ident
                or load_attempt(d, ident, clock()) != attempt):
            return response("busy")
        if phase == "pending_approval":
            return response(phase, ident, relink)
        if phase in ("rejected", "expired"):
            save_attempt(d, {})
            return response(phase, ident, relink)
        if (phase != "checking" or type(candidate) is not dict
                or set(candidate) != {"worker_id", "credential"}
                or candidate["worker_id"] != ident
                or type(candidate["credential"]) is not str
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", candidate["credential"])):
            raise Refused("service_unavailable")
        # Kamaji has already issued this credential for the exact device.
        # A transient heartbeat loss must not destroy that durable handoff.
        d.set_session(candidate)
        save_attempt(d, {})
    try:
        if api["heartbeat"](candidate, net) in ("checking", "ready"):
            with d.locked():
                if d.session() == candidate:
                    return response("checking", ident, relink)
        return response("registered", ident, True)
    except (ValueError, OSError, http.client.HTTPException):
        return response("registered", ident, True)


def process(api, d, req, clock=lambda: int(time.time())):
    action = validate(req)
    now = clock()
    if action == "approval":
        return claim_pending(api, d, clock)
    if action == "request":
        prepared=prepare_relink_request(api,d,req,clock)
        if prepared is not None:return prepared
    with d.locked():
        old = d.session()
        if old and set(old) != {"worker_id", "credential"}:
            raise Refused("other_enrollment_pending")
        raw_key = d.read("canary-ed25519.key")
        if not raw_key:
            if old:
                raise Refused("service_unavailable")
            if action != "request":
                return response("not_linked")
            email = req["email"].strip().lower()
            if not api["is_match"](api["EMAIL"], email):
                raise Refused("invalid_email")
            key = d.key(create=True)
        else:
            key = d.key()
        ident = enrolled_id(key)
        relink = bool(old)
        if relink and old["worker_id"] != ident:
            raise Refused("service_unavailable")
        attempt = load_attempt(d, ident, now)

        if action == "agreements":
            return {**response("agreements_view", ident, relink), "agreements": agreement_snapshot(api, old)}

        if action == "agreement-save":
            if ident != PNG_PILOT_WORKER:
                raise Refused("agreement_wrong_worker")
            return {**response("agreements_view",ident,relink),"agreements":agreement_change(api,old,req)}

        if action == "agreement-save-set":
            # Same native socket peer, enrolled identity and locked state as
            # status. No hardcoded machine preference or legacy grant.
            if not relink:raise Refused("not_linked")
            if req["worker"]!=ident:raise Refused("agreement_wrong_worker")
            return {**response("agreements_view",ident,relink),"agreements":agreement_change_set(api,old,req)}

        if action == "lease":
            return {**response("lease_view", ident, relink), "lease": lease_request(api, old, key, req["lease"], now)}

        if action == "status":
            if attempt:
                return response(attempt["state"], ident, relink)
            return response("registered" if relink else "not_linked", ident, relink)

        if action == "request":
            if attempt:
                return response(attempt["state"], ident, relink)
            email = req["email"].strip().lower()
            if not api["is_match"](api["EMAIL"], email):
                raise Refused("invalid_email")
            net = api["HTTPS"]()
            if relink:
                try:
                    api["heartbeat"](old, net)
                    return response("checking", ident, True)
                except ValueError as exc:
                    if str(exc) != "Kamaji rejected the request (HTTP 403)":
                        raise
            if "profile" in req:
                profile_request(key, email, now, net, req["profile"], req.get("requested_lease"))
            else:
                api["request"](key, email, now, net)
            save_attempt(d, {"worker_id": ident, "state": "code_sent", "stamp": now, "pending": None})
            return response("code_sent", ident, relink)

        if not attempt:
            return response("expired", ident, relink)
        if action == "verify":
            if attempt["state"] == "pending_approval":
                return response("pending_approval", ident, relink)
            try:
                result = api["verify"](key, req["code"], api["HTTPS"]())
            except ValueError as exc:
                if str(exc) == "Kamaji rejected the request (HTTP 403)":
                    raise Refused("code_rejected") from None
                raise
            if result["worker_id"] != ident:
                raise Refused("service_unavailable")
            save_attempt(d, {"worker_id": ident, "state": "pending_approval", "stamp": clock(), "pending": result["pending"]})
            return response("pending_approval", ident, relink)

        raise Refused("invalid_request")


def main():
    import sys
    with socket.socket(fileno=os.dup(0)) as sock:
        try:
            native=len(sys.argv)==3 and sys.argv[2]=="native"
            if len(sys.argv)!=2 and not native:raise Refused("service_unavailable")
            tool, state, user = CONFIGS[sys.argv[1]]
            if os.geteuid() != pwd.getpwnam(user).pw_uid or os.geteuid() == 0:
                raise Refused("service_unavailable")
            if native:
                import stat
                directory=Path("/usr/libexec/microrunner")
                module=directory/"local_native_authority.py"
                for p in (directory,module):
                    meta=p.lstat()
                    if p.resolve(strict=True)!=p or meta.st_uid!=0 or meta.st_mode&0o022 or not (stat.S_ISDIR(meta.st_mode) if p==directory else stat.S_ISREG(meta.st_mode)):raise Refused("service_unavailable")
                sys.path.insert(0,str(directory))
            req=receive(sock,native=native)
            validate(req)
            if Path(tool).resolve(strict=True) != Path(tool) or Path(tool).stat().st_uid != 0:
                raise Refused("service_unavailable")
            api = runpy.run_path(tool)
            result = process(api, api["State"](state), req)
        except Refused as exc:
            result = response(exc.state)
        except BlockingIOError:
            result = response("busy")
        except (ValueError, OSError, KeyError, IndexError, TypeError, RecursionError, ImportError, http.client.HTTPException):
            result = response("service_unavailable")
        try:
            sock.settimeout(2)
            sock.sendall(json.dumps(result, ensure_ascii=True, separators=(",", ":")).encode() + b"\n")
        except OSError:
            pass


if __name__ == "__main__":
    main()
