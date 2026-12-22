"""Exact known built-in Word sample PDF fingerprint; metadata only.
LibreOffice generates timestamps and trailer IDs/checksum. All other bytes,
including xref offsets and every rendered stream, must match.
"""
import hashlib,re
INPUT_SHA="4b85b1a0f421fb20066440eee43b7c59393b8f4b7820c7aec2a46a1dfbcec6a3"
MODE="word-sample-pdf-metadata-normalized-v1"
def normalize(raw):
    if type(raw) is not bytes or not 8<len(raw)<=4_000_000 or not raw.startswith(b"%PDF-") or not raw.rstrip().endswith(b"%%EOF"):raise ValueError("Invalid sample PDF")
    out=raw
    for field in (b"CreateDate",b"ModifyDate",b"MetadataDate"):
        pat=rb"(<xmp:"+field+rb">)[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z(</xmp:"+field+rb">)"
        out,n=re.subn(pat,lambda m:m[1]+b"0000-00-00T00:00:00Z"+m[2],out)
        if n!=1:raise ValueError("Unexpected XMP sample metadata")
    out,n=re.subn(rb"(/CreationDate\(D:)[0-9]{14}(Z'\))",lambda m:m[1]+b"0"*14+m[2],out)
    if n!=1:raise ValueError("Unexpected sample CreationDate")
    out,n=re.subn(rb"(/ID \[ <)([A-F0-9]{32})(>\n<)\2(> \])",lambda m:m[1]+b"0"*32+m[3]+b"0"*32+m[4],out)
    if n!=1:raise ValueError("Unexpected sample trailer IDs")
    out,n=re.subn(rb"(/DocChecksum /)[A-F0-9]{32}",lambda m:m[1]+b"0"*32,out)
    if n!=1 or len(out)!=len(raw):raise ValueError("Unexpected sample checksum")
    return out
def fingerprint(raw):return hashlib.sha256(normalize(raw)).hexdigest()

