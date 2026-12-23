"""Planning preferences for the future dedicated VM runtime.
No guest, reservation, image download, BIOS, KVM permission or job operation.
"""
import json,os,stat,tempfile,time
from pathlib import Path

FILE="virtualization-resources-v1.json"
STORAGE=Path("/var/lib/microrunner/virtualization")
LIMIT=4096
RESERVE_RAM_MIB=512
RESERVE_DISK_GIB=2

def unique(items):
    d=dict(items)
    if len(d)!=len(items):raise ValueError("Duplicate field")
    return d

def measure(checks, storage=STORAGE):
    """Use live OS counters; no invented availability or active reservation."""
    total=available=threads=free_gib=None
    try:
        threads=len(os.sched_getaffinity(0)) or None
    except (AttributeError,OSError):pass
    try:
        data={}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key,_,value=line.partition(":")
            if key in ("MemTotal","MemAvailable"):
                parts=value.split()
                if len(parts)==2 and parts[1]=="kB":data[key]=int(parts[0])//1024
        if 0<=data["MemAvailable"]<=data["MemTotal"]:
            total,available=data["MemTotal"],data["MemAvailable"]
    except (OSError,ValueError,KeyError):pass
    try:
        s=storage.lstat()
        if storage.resolve(strict=True)==storage and stat.S_ISDIR(s.st_mode):
            v=os.statvfs(storage)
            if not v.f_flag&os.ST_RDONLY:free_gib=v.f_bavail*v.f_frsize//(1<<30)
    except OSError:pass
    hardware=kvm=None
    if type(checks) is list and len(checks)==5:
        hardware=checks[0].get("passed") is True
        kvm=checks[1].get("passed") is True
    return {"sampled_at":int(time.time()),"threads":threads,"total_mib":total,"available_mib":available,
            "storage_gib":free_gib,"storage_path":str(STORAGE),"virtualization_exposed":hardware,
            "kvm_accessible":kvm,"graphics_acceleration":None,
            "cpu_reserve_threads":1,"memory_reserve_mib":RESERVE_RAM_MIB,"disk_reserve_gib":RESERVE_DISK_GIB,
            "cpu_budget_threads":None if threads is None else max(0,threads-1),
            "memory_budget_mib":None if available is None else max(0,available-RESERVE_RAM_MIB),
            "disk_budget_gib":None if free_gib is None else max(0,free_gib-RESERVE_DISK_GIB),
            "reservation_state":"not_implemented"}

def allocation(value):
    if type(value) is not dict or set(value)!={"vcpu","ram_mib","disk_gib","use_kvm","graphics_3d"}:
        raise ValueError("Invalid VM allocation")
    for key,lo,hi in [("vcpu",1,256),("ram_mib",128,1048576),("disk_gib",1,16384)]:
        if type(value[key]) is not int or not lo<=value[key]<=hi:
            raise ValueError("Invalid VM resource amount")
    if type(value["use_kvm"]) is not bool or type(value["graphics_3d"]) is not bool:
        raise ValueError("Invalid acceleration choice")
    if value["graphics_3d"]:raise ValueError("3D acceleration has not been qualified")
    return value

def read(root):
    try:fd=os.open(root/FILE,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    except FileNotFoundError:return {"schema":1,"revision":0,"allocation":None}
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077 or s.st_nlink!=1 or not 0<s.st_size<=LIMIT:
            raise ValueError("Untrusted VM resource configuration")
        doc=json.loads(f.read(LIMIT+1),object_pairs_hook=unique)
    if type(doc) is not dict or set(doc)!={"schema","revision","allocation"} or type(doc["schema"]) is not int or doc["schema"]!=1 or type(doc["revision"]) is not int or not 0<=doc["revision"]<2**53-1:
        raise ValueError("Invalid VM resource configuration")
    if doc["allocation"] is not None:allocation(doc["allocation"])
    return doc

def save(root,doc):
    fd,name=tempfile.mkstemp(prefix=".vm-settings-",dir=root)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchmod(f.fileno(),0o600);f.write(json.dumps(doc,separators=(",",":")).encode()+b"\n")
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,root/FILE)
        d=os.open(root,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)
    finally:tmp.unlink(missing_ok=True)

def feasible(value,capacity):
    if value is None:return False
    for key,budget in [("vcpu","cpu_budget_threads"),("ram_mib","memory_budget_mib"),("disk_gib","disk_budget_gib")]:
        if type(capacity.get(budget)) is not int or value[key]>capacity[budget]:return False
    if value["use_kvm"] and capacity.get("kvm_accessible") is not True:return False
    return value["graphics_3d"] is False

def operate(root,command,enabled,capacity):
    """Caller must hold the existing runtime preference lock for changes."""
    if type(enabled) is not bool:raise ValueError("Invalid runtime preference")
    doc=read(root)
    if command["mode"]=="settings_status":
        if set(command)!={"action","mode"}:raise ValueError("Unexpected fields")
    elif command["mode"]=="settings_save":
        if set(command)!={"action","mode","expected_revision","allocation"}:raise ValueError("Unexpected fields")
        if enabled:raise PermissionError("Disable dedicated runtime before editing resource preferences.")
        if type(command["expected_revision"]) is not int or command["expected_revision"]!=doc["revision"]:
            raise ValueError("Resource preferences changed")
        desired=allocation(command["allocation"])
        if not feasible(desired,capacity):raise ValueError("Not enough measured resource headroom or acceleration unavailable")
        doc={"schema":1,"revision":doc["revision"]+1,"allocation":desired};save(root,doc)
    else:raise ValueError("Unsupported VM settings operation")
    return {**doc,"can_manage":True,"can_edit":not enabled,"capacity":capacity,
            "within_measured_budget":feasible(doc["allocation"],capacity),
            "qualified":False,"dispatch_enabled":False,
            "catalog":[{"name":"Tiny Linux","state":"Image not yet reviewed","qualified":False,
                        "minimum_resources":None,"can_test":False}],
            "reason":"Planning preference only. Guest image, actual reservation and qualification are separate."}
