"""Run the isolated typed Excel Linux executable against public fixture rules."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
FIXTURE = (HERE / "fixture.json").read_bytes()
CAP = 512 * 1024
MEMBERS = {
    "[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
    "xl/_rels/workbook.xml.rels", "xl/worksheets/sheet1.xml",
}

def run(binary, raw, *argv):
    return subprocess.run([str(binary), *argv], input=raw, capture_output=True, timeout=10)

def main():
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: verify.py EXECUTABLE [taskrunner-access source directory]")
    binary = Path(sys.argv[1]).resolve(strict=True)
    good = run(binary, FIXTURE)
    assert good.returncode == 0 and not good.stderr and 0 < len(good.stdout) <= 1024 * 1024
    assert good.stdout == run(binary, FIXTURE).stdout
    assert hashlib.sha256(good.stdout).hexdigest() == (HERE / "fixture.sha256").read_text().strip()
    with ZipFile(io.BytesIO(good.stdout)) as book:
        assert len(book.infolist()) == 5 and set(book.namelist()) == MEMBERS
        sheet = book.read("xl/worksheets/sheet1.xml")
        assert b">=2+2<" in sheet and b"<f>" not in sheet
        assert b'<c r="B2"><v>7</v>' in sheet
    invalid = json.loads(FIXTURE)
    invalid["rows"][0]["not-in-fields"] = "reject"
    for data, argv in [(json.dumps(invalid).encode(), ()), (b" " * (CAP + 1), ()),
                       (b'{"job":"aggregate-xlsx","fields":[],"rows":[]}', ()), (FIXTURE, ("--job",))]:
        denied = run(binary, data, *argv)
        assert denied.returncode == 2 and denied.stdout == b""
    if len(sys.argv) == 3:
        sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
        from native_collections_adapter import verify_xlsx
        assert verify_xlsx(good.stdout) is True
        assert verify_xlsx(b"not a worksheet") is False
        print("KAMAJI_PRODUCTION_VALIDATOR_OK")
    print("TYPED_XLSX_EXACT_BYTES_AND_DENIALS_OK")

if __name__ == "__main__":
    main()
