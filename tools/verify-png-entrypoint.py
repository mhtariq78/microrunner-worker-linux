"""Offline preflight for the pinned Image Reducer OCI entrypoint; no install or traffic."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

ARCHIVE = "6db8b7d3aa6f91c4fd9c342130854a55d805304f9cc9ece40b6e9efe47536a04"
MANIFEST = "6429f84e9fe367097654d9961191e647895843ea491555709618e20669b10708"
IMAGE_ID = "9bd4ce77401f225d48451800898109602086cbce57258f6d62a04c326fe65730"
DECODER = "40d3dbb178665cf9547189fb2e4bdb0dd73aae10d32a933d7669449a23c505c4"
FIXTURE = "a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254"
OUTPUT = "471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3"


def require(check, error):
    if not check:
        raise ValueError(error)


def sha(body):
    return hashlib.sha256(body).hexdigest()


def checked(path, pin, limit):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit, "unsafe artifact path or size")
    data = path.read_bytes()
    require(sha(data) == pin, "artifact digest mismatch")
    return data


def member(tar, name, limit):
    picks = [m for m in tar.getmembers() if m.name.removeprefix("./") == name]
    require(len(picks) == 1 and picks[0].isfile() and picks[0].size <= limit, "invalid OCI archive member")
    with tar.extractfile(picks[0]) as f:
        return f.read()


def verify(root):
    archive = checked(root / "image-reducer-linux-amd64.oci.tar", ARCHIVE, 2 * 1024 * 1024)
    source = checked(root / "fixture.png", FIXTURE, 162)
    exe = root / "mr-image-decoder"
    binary = checked(exe, DECODER, 4 * 1024 * 1024)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        index = json.loads(member(tar, "index.json", 4096))
        require([m["digest"] for m in index["manifests"]] == ["sha256:" + MANIFEST], "image index mismatch")
        mf = member(tar, "blobs/sha256/" + MANIFEST, 4096)
        require(sha(mf) == MANIFEST, "manifest digest mismatch")
        refs = json.loads(mf)
        require(refs["config"]["digest"] == "sha256:" + IMAGE_ID and len(refs["layers"]) == 1,
                "image config or layers mismatch")
        cfg = member(tar, "blobs/sha256/" + IMAGE_ID, 4096)
        require(sha(cfg) == IMAGE_ID, "image ID mismatch")
        cfg = json.loads(cfg)
        require(cfg["architecture"] == "amd64" and cfg["os"] == "linux" and
                cfg["config"]["Entrypoint"] == ["/worker"] and not cfg["config"].get("Cmd"),
                "OCI entrypoint contract mismatch")
        layer_id = refs["layers"][0]["digest"].removeprefix("sha256:")
        layer = member(tar, "blobs/sha256/" + layer_id, 2 * 1024 * 1024)
        require(sha(layer) == layer_id, "OCI layer digest mismatch")
    with tarfile.open(fileobj=io.BytesIO(layer)) as tar:
        require(member(tar, "worker", 4 * 1024 * 1024) == binary, "entrypoint bytes mismatch")
    # Execute the exact static bytes from the verified layer as a normal local
    # build user. This does not stand in for the rootless Podman proof.
    bad = subprocess.run([str(exe)], input=source, capture_output=True, timeout=10)
    ok = subprocess.run([str(exe), "--decode"], input=source, capture_output=True, timeout=10)
    require(bad.returncode == 4 and not bad.stdout, "no-argument negative control mismatch")
    require(ok.returncode == 0 and sha(ok.stdout) == OUTPUT, "decoder output mismatch")
    return {"schema": 1, "image_oci_manifest": "sha256:" + MANIFEST,
            "local_podman_image_id": "sha256:" + IMAGE_ID, "image_archive_sha256": ARCHIVE,
            "fixture_input_sha256": FIXTURE, "fixture_output_sha256": OUTPUT,
            "without_arg_exit": bad.returncode, "fixed_arg": "--decode", "with_arg_exit": ok.returncode,
            "scope": "exact extracted OCI executable test; not Podman or live", "qualified": False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--artifacts", type=Path, required=True)
    a = p.parse_args()
    try:
        print(json.dumps(verify(a.artifacts.absolute()), sort_keys=True))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, tarfile.TarError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()