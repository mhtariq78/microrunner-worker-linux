"""Pinned synthetic, non-customer witness tests for the isolated Rust CLI."""
import argparse, hashlib, pathlib, struct, subprocess, zlib

HERE=pathlib.Path(__file__).resolve().parent
PNG=b"\x89PNG\r\n\x1a\n"

def run(binary, body, *options, error=None):
    p=subprocess.run([binary,*options],input=body,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12,check=False)
    if error is not None:
        assert p.returncode == 2 and not p.stdout and error.encode() in p.stderr,p
    else:
        assert p.returncode == 0 and 0 < len(p.stdout) <= 96*1024,p
    return p.stdout

def chunk(kind,data):
    return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--require-existing-proof",action="store_true")
    args=p.parse_args()
    matches=0
    for line in (HERE/"pinned.sha256").read_text().splitlines():
        name,original,reference=line.split()
        body=(HERE/name).read_bytes()
        assert hashlib.sha256(body).hexdigest()==original
        output=run(args.binary,body)
        assert output.startswith(PNG)
        dims=struct.unpack(">II",output[16:24])
        assert max(dims)==160 and min(dims)>0,(name,dims)
        h=hashlib.sha256(output).hexdigest()
        matches+=h==reference
        print(f"{name}: {dims[0]}x{dims[1]}, PNG {len(output)} bytes, canonical_digest_match={h==reference}, sha256={h}")
        thumb=run(args.binary,body,"--edge","48","--format","webp")
        assert thumb.startswith(b"RIFF") and thumb[8:12]==b"WEBP"
    original=(HERE/"own.png").read_bytes()
    run(args.binary,b"",error="nonempty")
    run(args.binary,b"x"*(2*1024*1024+1),error="2 MiB")
    run(args.binary,b"GIF89a",error="still image")
    run(args.binary,original,"--edge","49",error="Unknown icon size")
    run(args.binary,original[:-12],error="corrupt")
    run(args.binary,original[:33]+chunk(b"acTL",struct.pack(">II",1,0))+original[33:],error="Animated images")
    exceed=PNG+chunk(b"IHDR",struct.pack(">IIBBBBB",4097,64,8,6,0,0,0))+original[33:]
    run(args.binary,exceed,error="dimensions")
    assert not args.require_existing_proof or matches==3, "Cannot reuse existing digest-bound fixture proofs"
    print("RUST_RECIPE_FORMAT_AND_REJECTION_CHECKS_PASS")
    print(f"KAMAJI_EXISTING_FIXTURE_DIGESTS={matches}/3")

if __name__=="__main__":
    main()
