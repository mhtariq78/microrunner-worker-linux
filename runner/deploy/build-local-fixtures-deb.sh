#!/bin/sh
# Build a content-pinned offline fixture package; never installs it.
set -efu
umask 022
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/bin:/sbin
die(){ printf '%s\n' "$*" >&2; exit 2; }
[ "$#" = 4 ] || die 'usage: build-local-fixtures-deb.sh EXCEL_OCI PNG_OCI PNG_FIXTURE /absolute/new-output.deb'
excel=$1 png=$2 input=$3 out=$4
case "$out" in /*.deb) ;; *) die 'absolute .deb output required';; esac
[ -d "$(dirname -- "$out")" ] && [ ! -e "$out" ] && [ ! -L "$out" ] || die 'output must not exist'
source_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' 0; trap 'exit 2' HUP INT TERM
pkg="$tmp/pkg"; assets="$pkg/usr/share/microrunner/podman-local-fixtures-v1"
install -d -m 0755 "$pkg/DEBIAN" "$pkg/usr/libexec" "$assets"
pinned(){
    [ -f "$1" ] && [ ! -L "$1" ] || die "not a regular fixture: $3"
    [ "$(stat -c %s -- "$1")" -le 2097152 ] || die "oversized fixture: $3"
    install -m 0444 -- "$1" "$assets/$3"
    actual=$(sha256sum -- "$assets/$3")
    [ "${actual%% *}" = "$2" ] || die "fixture SHA-256 mismatch: $3"
}
pinned "$excel" 76d35cf33d6ca108fd320fa331fd91d7a0b132478226ee4b68bd246a40014030 excel.oci.tar
pinned "$png" 6db8b7d3aa6f91c4fd9c342130854a55d805304f9cc9ece40b6e9efe47536a04 png.oci.tar
pinned "$input" a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254 fixture.png
pinned "$source_dir/../fixtures/data-excel-v1/input.json" 96c7e3111ff5f121a52a3bc0c7a77bb1b6313a55ed194ede66f1f8d9f5d0eb2d excel.json
p="$pkg/usr/libexec/microrunner-podman-local-batch"
install -m 0555 -- "$source_dir/microrunner-podman-local-batch.sh" "$p"
sh -n "$p"
cat >"$pkg/DEBIAN/control" <<'CONTROL'
Package: microrunner-podman-local-fixtures
Version: 1.0.1
Architecture: amd64
Maintainer: MicroRunner maintainers
Section: utils
Priority: optional
Depends: podman, crun, systemd (>= 257), coreutils, sed
Description: Offline synthetic MicroRunner Podman qualification fixtures
 Installs a fixed launcher and isolated fixture archives for XLSX and PNG.
 Creates no accounts, persistent units, enrollments or network endpoints.
CONTROL
# Normalize package timestamps; no maintainer scripts or automatic service startup.
export SOURCE_DATE_EPOCH=1797552000
find "$pkg" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
dpkg-deb --root-owner-group --build "$pkg" "$tmp/release.deb" >/dev/null
( set -C; cat "$tmp/release.deb" >"$out" ) || die 'could not create package exclusively'
sha256sum -- "$p" "$out"
