"""Build a deterministic local OCI image from an already-reviewed static job binary."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def make_image(binary, expected, arch, name, output):
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("invalid expected hash")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name):
        raise ValueError("invalid local image name")
    if binary.is_symlink() or not binary.is_file() or binary.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("expected a regular, bounded executable")
    body = binary.read_bytes()
    if sha(body) != expected:
        raise ValueError("binary hash mismatch")
    # ELF64 little-endian, machine matching the manifest, with no ELF interpreter.
    import struct
    if len(body) < 64 or body[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError("expected little-endian ELF64")
    if struct.unpack_from("<H", body, 18)[0] != {"amd64": 62, "arm64": 183}[arch]:
        raise ValueError("binary architecture mismatch")
    offset = struct.unpack_from("<Q", body, 32)[0]
    size, count = struct.unpack_from("<HH", body, 54)
    if size != 56 or not 1 <= count <= 128 or offset < 64 or offset + size * count > len(body):
        raise ValueError("invalid executable program headers")
    headers = [struct.unpack_from("<I", body, offset + size * i)[0] for i in range(count)]
    if 1 not in headers or 3 in headers:
        raise ValueError("binary must be static")
    output.mkdir(mode=0o755)
    blobs = output / "blobs" / "sha256"
    blobs.mkdir(parents=True)

    def store(raw, media_type):
        digest = sha(raw)
        (blobs / digest).write_bytes(raw)
        return {"mediaType": media_type, "digest": "sha256:" + digest, "size": len(raw)}

    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w", format=tarfile.USTAR_FORMAT) as layer:
        info = tarfile.TarInfo("worker")
        info.size, info.mode = len(body), 0o555
        layer.addfile(info, io.BytesIO(body))
    plain = archive.getvalue()
    layer = store(gzip.compress(plain, compresslevel=9, mtime=0), "application/vnd.oci.image.layer.v1.tar+gzip")
    config = store(canonical({
        "architecture": arch, "os": "linux",
        "config": {"User": "65532:65532", "Entrypoint": ["/worker"], "WorkingDir": "/"},
        "rootfs": {"type": "layers", "diff_ids": ["sha256:" + sha(plain)]},
    }), "application/vnd.oci.image.config.v1+json")
    manifest = store(canonical({
        "schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": config, "layers": [layer],
    }), "application/vnd.oci.image.manifest.v1+json")
    manifest["annotations"] = {"org.opencontainers.image.ref.name": name}
    (output / "index.json").write_bytes(canonical({
        "schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": [manifest],
    }))
    (output / "oci-layout").write_bytes(canonical({"imageLayoutVersion": "1.0.0"}))
    return manifest["digest"]


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("binary", type=Path)
    args.add_argument("sha256")
    args.add_argument("arch", choices=("amd64", "arm64"))
    args.add_argument("name")
    args.add_argument("output", type=Path)
    opts = args.parse_args()
    print(make_image(opts.binary, opts.sha256, opts.arch, opts.name, opts.output))
