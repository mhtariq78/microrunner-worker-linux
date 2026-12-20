"""Bounded HTTPS transport for the Debian Worker synthetic job canary."""
import http.client
import importlib.util
import json
from pathlib import Path
import re
import ssl
import sys

SPEC=importlib.util.spec_from_file_location("mr_closed_podman_wire",
    Path(__file__).with_name("debian-canary-job-wire.py"))
wire=importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name]=wire
SPEC.loader.exec_module(wire)

CLAIM="/worker/v1/podman-customer/claim"
COMPLETE="/worker/v1/podman-customer/complete"
MAX_REPLY=8192
TOKEN=re.compile(r"[A-Za-z0-9_-]{43}")
LAB_HOSTS=frozenset(("localhost","127.0.0.1"))
APPROVED_KAMAJI="67.227.96.2"


def unique(pairs):
    value={}
    for key,entry in pairs:
        if key in value:
            raise ValueError("Duplicate Kamaji response field")
        value[key]=entry
    return value


class Transport:
    def __init__(self,host,port,trust):
        if host not in LAB_HOSTS:
            raise ValueError("Use the explicitly enabled VPS canary constructor")
        self._configure(host,port,trust)

    @classmethod
    def approved_vps(cls,*,operator_confirmed=False):
        if operator_confirmed is not True:
            raise ValueError("Explicit release approval is required for the VPS job canary")
        transport=cls.__new__(cls)
        context=ssl.create_default_context()
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        transport._configure(APPROVED_KAMAJI,443,context)
        return transport

    def _configure(self,host,port,trust):
        if (type(host) is not str or type(port) is not int
                or not 1<=port<=65535 or type(trust) is not ssl.SSLContext
                or trust.verify_mode!=ssl.CERT_REQUIRED or trust.check_hostname is not True):
            raise ValueError("A verified Kamaji HTTPS endpoint is required")
        self.host,self.port,self.trust=host,port,trust

    def _post(self,route,credential,body,headers):
        if (route not in (CLAIM,COMPLETE) or type(credential) is not str
                or not TOKEN.fullmatch(credential) or type(body) is not bytes):
            raise ValueError("Invalid Worker job request")
        conn=http.client.HTTPSConnection(self.host,self.port,context=self.trust,timeout=5)
        try:
            conn.request("POST",route,body,headers|{"Authorization":"Bearer "+credential,
                                                  "Connection":"close","Accept":"application/json"})
            response=conn.getresponse()
            if response.status!=200:
                raise ValueError("Kamaji rejected the job request (HTTP %d)"%response.status)
            if response.headers.get_content_type()!="application/json":
                raise ValueError("Unexpected Kamaji response type")
            raw=response.read(MAX_REPLY+1)
            if len(raw)>MAX_REPLY:
                raise ValueError("Kamaji response too large")
            return json.loads(raw,object_pairs_hook=unique)
        finally:
            conn.close()

    def run_once(self,permit,credential,key,controller_public,clock,reserve_once,render,*,record_accepted=None):
        """A caller must supply its durable fence and pinned rootless renderer.

        Never retries completion or switches runtime after ambiguous custody.
        Local canary wire validates exact service, artifact, issuer and expiry.
        """
        if not all(callable(fn) for fn in (clock,reserve_once,render)):
            raise ValueError("Missing local execution controls")
        if record_accepted is not None and not callable(record_accepted):
            raise ValueError("Invalid acceptance recorder")
        body,nonce=wire.make_poll(permit,key,clock())
        response=self._post(CLAIM,credential,wire.canon(body),{"Content-Type":"application/json"})
        claim=wire.check_claim(permit,nonce,response,controller_public,clock())
        if claim is None:
            return "idle"
        if reserve_once(claim) is not True:
            raise ValueError("Local job reservation rejected")
        output=render(claim)
        headers=wire.completion(claim,key,output,clock())
        response=self._post(COMPLETE,credential,output,headers)
        wire.check_completion_response(claim,response)
        if record_accepted is not None:
            record_accepted({"schema":1,"status":"accepted","worker":permit.worker,
                             "job":claim.wire[2],"service":permit.service,"variant":permit.variant,
                             "manifest_sha256":permit.manifest,"release_sha256":permit.release,
                             "runtime":"linux-podman","output_sha256":response["output_sha256"],
                             "observed_at":clock(),
                             "kamaji_target":"vps" if self.host==APPROVED_KAMAJI else "local-lab"})
        return "accepted"


def run_enrolled_once(transport,state,permit,controller_public,clock,render):
    """Poll under the standard Worker account and record custody before rendering.

    Use a distinct, private canary State directory. One attempt per directory
    is intentional; a restart cannot silently re-run an uncertain job.
    """
    with state.locked():
        session=state.session()
        if (set(session)!={"worker_id","credential"} or session["worker_id"]!=permit.worker):
            raise ValueError("No matching approved Worker session")
        if state.read("job-canary-attempt.json") is not None:
            return "already-attempted"
        def fence(claim):
            job=claim.wire[2]
            state.save("job-canary-attempt.json",wire.canon(
                {"schema":1,"worker":permit.worker,"job":job,"input_sha256":wire.digest(claim.payload)}))
            return True
        def accepted(receipt):
            # Persist only after Kamaji acknowledged the exact output. Never
            # include credentials, lease, signature or customer bytes.
            state.save("job-canary-accepted.json",wire.canon(receipt))
        return transport.run_once(permit,session["credential"],state.key(),
                                  controller_public,clock,fence,render,record_accepted=accepted)
