#!/usr/bin/env python3
"""Protected draft tunnel registry. Configuration only, no connector or route authority."""
import fcntl
import json
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

NAME = "tunnel-drafts-v1.json"
MAX_BYTES = 262144
MAX_PROFILES = 8
MAX_CHANNELS = 16
PROVIDERS = {"cloudflare", "tailscale_funnel"}
ID = re.compile(r"[0-9a-f]{32}")
SERVICE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
TOKEN = re.compile(r"[A-Za-z0-9_+/=-]{32,4096}")
FORBIDDEN = {"localhost", "local", "internal", "lan", "home", "arpa", "test", "invalid", "example", "onion"}
APPROVAL = "Draft only; connector and customer routing are not verified."

def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate field")
    return result

def exact(obj, required, optional=()):
    if type(obj) is not dict or not set(required) <= set(obj) <= set(required) | set(optional):
        raise ValueError("Invalid fields")

def label(value):
    if type(value) is not str or not value.strip() or len(value.strip()) > 64 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Invalid display name")
    return value.strip()

def public_url(value, origin=False):
    if type(value) is not str or len(value) > 512 or not value.startswith("https://") or any(c.isspace() or ord(c) < 32 for c in value) or any(c in value for c in "\\?#"):
        raise ValueError("Enter a public HTTPS URL")
    p = urlsplit(value)
    host = p.hostname or ""
    if not HOST.fullmatch(host) or host.split(".")[-1] in FORBIDDEN or p.netloc.lower() != host:
        raise ValueError("Enter a public HTTPS hostname without credentials or port")
    path = p.path or "/"
    if origin and path != "/":
        raise ValueError("Enter only the HTTPS origin")
    if not origin and (not re.fullmatch(r"/[A-Za-z0-9._~/-]*", path) or "//" in path or any(s in {".", ".."} for s in path.split("/")) or path.lower().startswith(("/api/v1/admin", "/admin", "/ssh", "/api/v1/ssh"))):
        raise ValueError("Invalid public service path")
    return "https://" + host + ("" if origin else path)

def channels(rows):
    if type(rows) is not list or len(rows) > MAX_CHANNELS:
        raise ValueError("Too many channels")
    clean = []
    seen = set()
    for row in rows:
        exact(row, {"name", "service", "url"})
        service = row["service"]
        if type(service) is not str or not SERVICE.fullmatch(service):
            raise ValueError("Invalid service ID")
        url = public_url(row["url"])
        if url in seen:
            raise ValueError("A public URL must identify one channel")
        seen.add(url)
        clean.append({"name": label(row["name"]), "service": service, "url": url})
    return clean

def secret(value):
    if type(value) is not str:
        raise ValueError("Invalid Cloudflare token")
    value = value.strip()
    prefix = "cloudflared service install "
    if value.startswith(prefix):
        value = value[len(prefix):]
    if not TOKEN.fullmatch(value):
        raise ValueError("Invalid Cloudflare token (commands are never executed)")
    return value

def trusted(root):
    root = Path(root)
    s = root.lstat()
    if root.resolve(strict=True) != root or not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o022:
        raise ValueError("Untrusted configuration directory")
    return root

def safe_file(fd):
    s = os.fstat(fd)
    if not stat.S_ISREG(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o077 or s.st_nlink != 1 or s.st_size > MAX_BYTES:
        raise ValueError("Untrusted draft registry")

def validate_db(doc):
    exact(doc, {"schema", "revision", "profiles"})
    if type(doc["schema"]) is not int or doc["schema"] != 1 or type(doc["revision"]) is not int or not 0 <= doc["revision"] < 2**53 - 1:
        raise ValueError("Invalid registry revision")
    profiles = doc["profiles"]
    if type(profiles) is not list or len(profiles) > MAX_PROFILES:
        raise ValueError("Invalid registry profiles")
    ids, endpoints, routes = set(), set(), set()
    for row in profiles:
        exact(row, {"id", "provider", "description", "endpoint", "channels", "credential"})
        if type(row["id"]) is not str or not ID.fullmatch(row["id"]) or row["id"] in ids or type(row["provider"]) is not str or row["provider"] not in PROVIDERS:
            raise ValueError("Invalid profile identity")
        ids.add(row["id"])
        endpoint = public_url(row["endpoint"], True)
        if endpoint != row["endpoint"] or label(row["description"]) != row["description"] or (row["provider"], endpoint) in endpoints:
            raise ValueError("Duplicate or invalid profile")
        if row["provider"] == "tailscale_funnel" and not endpoint.endswith(".ts.net"):
            raise ValueError("Tailscale profile requires a ts.net origin")
        endpoints.add((row["provider"], endpoint))
        if row["credential"] is not None and (row["provider"] != "cloudflare" or secret(row["credential"]) != row["credential"]):
            raise ValueError("Invalid stored credential")
        if channels(row["channels"]) != row["channels"]:
            raise ValueError("Invalid channel record")
        for channel in row["channels"]:
            if channel["url"] in routes:
                raise ValueError("A channel URL is already assigned")
            routes.add(channel["url"])
    return doc

def read_db(root):
    try:
        fd = os.open(root / NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return {"schema": 1, "revision": 0, "profiles": []}
    with os.fdopen(fd, "rb") as f:
        safe_file(f.fileno())
        data = f.read(MAX_BYTES + 1)
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Invalid registry size")
    return validate_db(json.loads(data, object_pairs_hook=unique))

def write_db(root, doc):
    validate_db(doc)
    data = json.dumps(doc, separators=(",", ":"), ensure_ascii=True).encode() + b"\n"
    if len(data) > MAX_BYTES:
        raise ValueError("Registry limit reached")
    fd, filename = tempfile.mkstemp(prefix=".tunnel-drafts-", dir=root)
    tmp = Path(filename)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, root / NAME)
        d = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
    finally:
        tmp.unlink(missing_ok=True)

def view(doc, admin):
    # Never include a credential, even in an Admin response.
    return {"schema": 1, "revision": doc["revision"], "can_manage_drafts": admin,
            "can_connect": False, "reason": APPROVAL,
            "profiles": [{**{k:v for k,v in r.items() if k != "credential"},
                          "credential_configured": r["credential"] is not None,
                          "state": "Draft", "route_verified": False} for r in doc["profiles"]]}

def operate(root, command, admin):
    root = trusted(root)
    if type(admin) is not bool or type(command) is not dict or command.get("action") != "tunnel-drafts":
        raise ValueError("Invalid command")
    mode = command.get("mode")
    if mode == "status":
        exact(command, {"action", "mode"})
        return view(read_db(root), admin)
    if not admin:
        raise PermissionError("Paired Admin required")
    if mode == "save":
        exact(command, {"action", "mode", "expected_revision", "provider", "description", "endpoint"}, {"profile_id", "provider_entry"})
    elif mode == "channels":
        exact(command, {"action", "mode", "expected_revision", "profile_id", "channels"})
    elif mode == "remove":
        exact(command, {"action", "mode", "expected_revision", "profile_id"})
    else:
        raise ValueError("Unsupported draft operation")
    fd = os.open(root / ".tunnel-drafts.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        safe_file(fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        doc = read_db(root)
        if type(command["expected_revision"]) is not int or command["expected_revision"] != doc["revision"]:
            raise ValueError("Drafts changed; refresh before saving")
        pid = command.get("profile_id")
        if pid is not None and (type(pid) is not str or not ID.fullmatch(pid)):
            raise ValueError("Invalid profile ID")
        rows = doc["profiles"]
        record = next((r for r in rows if r["id"] == pid), None)
        if (pid is not None and record is None) or (mode != "save" and record is None):
            raise ValueError("Profile not found")
        if mode == "save":
            provider = command["provider"]
            if type(provider) is not str or provider not in PROVIDERS or (record and record["provider"] != provider):
                raise ValueError("Invalid profile provider")
            endpoint = public_url(command["endpoint"], True)
            val = secret(command["provider_entry"]) if "provider_entry" in command else (record["credential"] if record else None)
            if provider != "cloudflare" and val is not None:
                raise ValueError("Credential not allowed")
            changed = {"id": pid or uuid.uuid4().hex, "provider": provider, "description": label(command["description"]),
                       "endpoint": endpoint, "channels": record["channels"] if record else [], "credential": val}
            if record:
                rows[rows.index(record)] = changed
            else:
                rows.append(changed)
        elif mode == "channels":
            record["channels"] = channels(command["channels"])
        else:
            rows.remove(record)
        doc["revision"] += 1
        write_db(root, doc)
        return view(doc, True)
    finally:
        os.close(fd)

# Optional socket-activated broker. No operation is reachable until a reviewed
# installer explicitly prepares the dedicated directory and enables the sockets.
def protected_helper(path):
    s=path.lstat()
    if path.resolve(strict=True)!=path or not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:
        raise ValueError("Invalid broker helper")
    return path

def remote_authority(envelope, role_for):
    exact(envelope, {"pin","command"})
    role=role_for(envelope["pin"])
    if role not in {"viewer","admin"}:
        raise PermissionError("Unrecognized device")
    return envelope["command"], role=="admin"

def read_wire(sock):
    sock.settimeout(2)
    raw=bytearray()
    while len(raw)<=32768 and b"\n" not in raw:
        chunk=sock.recv(min(1024,32769-len(raw)))
        if not chunk:break
        raw.extend(chunk)
    if len(raw)>32768 or not raw.endswith(b"\n") or raw.count(b"\n")!=1:
        raise ValueError("Invalid broker request")
    return json.loads(raw,object_pairs_hook=unique)

def main():
    import pwd,runpy,socket,struct,subprocess,time
    if os.geteuid()!=0:raise SystemExit(1)
    home=Path("/etc/microrunner")
    with socket.socket(fileno=os.dup(0)) as sock:
        try:
            pid,uid,_=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
            incoming=read_wire(sock)
            if uid==0:raise PermissionError("Root peer is not an approved UI")
            try:gateway=pwd.getpwnam("mr-worker-web").pw_uid
            except KeyError:gateway=-1
            if uid==gateway:
                broker=runpy.run_path(str(protected_helper(Path("/usr/libexec/microrunner/remote-admin-broker.py"))))
                tls=trusted(home/"https-ui")
                command,admin=remote_authority(incoming,lambda pin:broker["role_for"](pin,broker["credential"](tls,"managed-admin-devices.json"),broker["credential"](tls,"operator-pins"),int(time.time())))
            else:
                try:local=pwd.getpwnam("mr-admin").pw_uid
                except KeyError:local=-1
                if uid!=local:
                    authority=runpy.run_path(str(protected_helper(Path("/usr/libexec/microrunner/local_native_authority.py"))))
                    if not authority["native_peer"](pid,uid):raise PermissionError("Unapproved UI peer")
                command,admin=incoming,True
            result=operate(home/"tunnel-drafts",command,admin)
        except PermissionError:
            result={"state":"denied","reason":"Tunnel draft access is not authorized."}
        except BlockingIOError:
            result={"state":"busy","reason":"Another draft change is in progress. Refresh and retry."}
        except ValueError as exc:
            # Only fixed, bounded validation errors from operate are safe to
            # return; malformed wire/parser failures must not reflect input.
            result={"state":"rejected","reason":"Draft request invalid or changed. Review fields and refresh."}
        except (OSError,KeyError,TypeError,subprocess.SubprocessError):
            result={"state":"unavailable","reason":"Protected tunnel draft configuration is unavailable."}
        try:sock.sendall(json.dumps(result,separators=(",",":")).encode()+b"\n")
        except OSError:pass

if __name__=="__main__":main()
