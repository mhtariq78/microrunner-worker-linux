"""Run the same bounded service entry point on a compiled Linux image decoder."""
import base64
import hashlib
import struct
import subprocess
from pathlib import Path
import sys

bin_path = str(Path(sys.argv[1]).resolve(strict=True))
fixture = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAKgAAAAgCAIAAAAJyqRWAAAAaUlEQVR4nO3RMQ0AIADAMEAOltCDb2RwrFWwZHPfM+hZvwP4w/go46OMjzI+yvgo46OMjzI+yvgo46OMjzI+yvgo46OMjzI+yvgo46OMjzI+yvgo46OMjzI+yvgo46OMjzI+yvgo40fTA7xiAUq783nbAAAAAElFTkSuQmCC", validate=True)
out = subprocess.run([bin_path, "--decode"], input=fixture, capture_output=True, timeout=10, check=True)
assert len(out.stdout) == 150
assert out.stdout.startswith(b"\x89PNG\r\n\x1a\n")
assert struct.unpack(">II", out.stdout[16:24]) == (160, 30)
assert hashlib.sha256(out.stdout).hexdigest() == "471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3"
for argv, data, expected in (
    (["--decode"], b"not an image", 2),
    (["--decode"], b"\x00" * (2 * 1024 * 1024 + 1), 2),
    (["--probe"], b"", 4),
):
    out = subprocess.run([bin_path, *argv], input=data, capture_output=True, timeout=10)
    assert out.returncode == expected and not out.stdout
print("IMAGE_REDUCER_LINUX_GOLDEN_AND_REJECTIONS_OK")
