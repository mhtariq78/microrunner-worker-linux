"""Disposable lab exact Word recipe execution, no Worker grant or state changes."""
import hashlib,json,os,runpy,secrets,subprocess,time
from pathlib import Path
api=runpy.run_path(str(Path(__file__).with_name("qualify-batch-recipes.py")))
root=Path("/mnt/g/MicroRunner-Builds/Debian-Batch-Release-V2-Review")
r=api["parse"]((root/"review-manifest-word-sample.json").read_bytes())[0]
fixture=root/r["fixture"];assert hashlib.sha256(fixture.read_bytes()).hexdigest()==r["fixture_sha256"]
pod=("/usr/bin/podman","--remote=false","--cgroup-manager=cgroupfs")
assert subprocess.check_output((*pod,"image","inspect","--format","{{.Id}}",r["image"]),timeout=10).strip().decode().removeprefix("sha256:")==r["image"][7:]
for i in range(2):
    name="mr-word-lab-"+secrets.token_hex(8)
    start=time.monotonic()
    try:
        result=api["bounded"](api["runtime_args"](pod,name,r),fixture,r["seconds"]+5)
        actual,normalized=api["output_fingerprint"](r,result)
        assert subprocess.run((*pod,"container","exists",name),capture_output=True,timeout=10).returncode==1
        print(json.dumps(dict(run=i+1,normalized=normalized,raw_sha256=actual,bytes=len(result),seconds=round(time.monotonic()-start,3),result="PASS")),flush=True)
    finally:subprocess.run((*pod,"rm","-f","--ignore",name),capture_output=True,timeout=15)

