"""Verify the dedicated native GUI belongs to the physically activated service."""
from pathlib import Path
import os,pwd,stat,subprocess

UNIT="microrunner-tauri-ui.service"
CGROUP="/system.slice/"+UNIT

def process_parent(text,pid):
    # /proc/PID/stat comm may contain whitespace or parentheses.
    start=text.find("(");end=text.rfind(")")
    if start<1 or end<=start or int(text[:start].strip())!=pid:raise ValueError("Invalid process stat")
    fields=text[end+1:].strip().split()
    if len(fields)<20:return 0
    return int(fields[1])

def service_identity():
    path=Path("/usr/bin/systemctl")
    st=path.lstat()
    if path.resolve(strict=True)!=path or st.st_uid!=0 or not stat.S_ISREG(st.st_mode) or st.st_mode&0o022:return None
    q=subprocess.run([str(path),"show",UNIT,"-p","ActiveState","-p","MainPID","-p","ControlGroup","-p","User"],capture_output=True,text=True,check=True,timeout=3)
    props=dict(line.split("=",1) for line in q.stdout.splitlines() if "=" in line)
    if props.get("ActiveState")!="active" or props.get("ControlGroup")!=CGROUP or props.get("User")!="mr-worker-ui":return None
    pid=int(props.get("MainPID","0"))
    return pid if pid>1 else None

def native_peer(pid,uid,expected_uid=None,main=None,read=None):
    if expected_uid is None:
        try:expected_uid=pwd.getpwnam("mr-worker-ui").pw_uid
        except KeyError:return False
    if uid==0 or uid!=expected_uid or type(pid) is not int or pid<=1:return False
    if main is None:main=service_identity
    if read is None:read=lambda p,n:Path(f"/proc/{p}/{n}").read_text()
    try:
        root=main()
        if type(root) is not int or root<=1:return False
        # Accept only exact root-owned service cgroup or an actual descendant of
        # its main process. PAMName=login may place the Tauri process in a
        # session scope, so ancestry is checked instead of trusting session IDs.
        cgroup=read(pid,"cgroup")
        if any(line.partition("::")[2].strip()==CGROUP for line in cgroup.splitlines()):return True
        visited=set()
        for _ in range(16):
            if pid==root:return True
            if pid<=1 or pid in visited:return False
            visited.add(pid);pid=process_parent(read(pid,"stat"),pid)
        return False
    except (ValueError,KeyError,IndexError,OSError,subprocess.SubprocessError):return False
