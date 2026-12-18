#!/bin/sh
# Package-level authoring checks; positive execution requires the intended WSL runtime.
set -efu
export LC_ALL=C
[ "$#" -eq 3 ] || { echo 'usage: test-local-fixtures-package.sh REVIEWED_ARTIFACTS_ROOT STATIC_PDF_RUNNER PINNED_SHA' >&2; exit 2; }
src=$(cd -- "$(dirname -- "$0")" && pwd -P)
d=$(mktemp -d); trap 'rm -rf -- "$d"' 0
sh "$src/build-local-fixtures-deb.sh" "$1" "$2" "$3" "$d/one.deb"
sh "$src/build-local-fixtures-deb.sh" "$1" "$2" "$3" "$d/two.deb"
cmp -- "$d/one.deb" "$d/two.deb"
printf 'tampered' >"$d/tampered"
if sh "$src/build-local-fixtures-deb.sh" "$1" "$d/tampered" "$3" "$d/bad.deb"; then exit 1; fi
[ ! -e "$d/bad.deb" ]
dpkg-deb --extract "$d/one.deb" "$d/extracted"
dpkg-deb --control "$d/one.deb" "$d/control"
[ ! -e "$d/control/postinst" ]
[ ! -e "$d/control/preinst" ]
p="$d/extracted/usr/libexec/microrunner-podman-local-batch"
sh "$p" >"$d/no-managed-unit"
sh "$p" --unknown-option >"$d/unapproved-option"
python3 - "$d/no-managed-unit" "$d/unapproved-option" <<'PY'
import json, sys
for name in sys.argv[1:]:
    with open(name, "rb") as f:
        raw = f.read(2049)
    assert len(raw) <= 2048 and raw.count(b"\n") == 1
    data = json.loads(raw)
    assert set(data) == {"schema", "runtime", "scope", "qualified", "services"}
    assert (data["schema"], data["runtime"], data["scope"], data["qualified"]) == (1, "linux-podman", "local-fixtures", False)
    assert [row["result"] for row in data["services"]] == ["blocked"] * 5
    assert [row["reason"] for row in data["services"]] == ["runtime_unavailable"] * 5
PY
printf '%s\n' 'LOCAL_PODMAN_FIXTURE_PACKAGE_TESTS_PASSED_NOT_RUNTIME_VERIFIED'
