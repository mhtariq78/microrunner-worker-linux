#!/bin/sh
# Package an existing verified static Linux runner. No install or service startup.
set -efu
export LC_ALL=C
die() { echo "$*" >&2; exit 2; }
[ "$#" -eq 5 ] || die "usage: build-deb.sh RUNNER SHA256 VERSION ARCH OUTPUT.deb"
bin=$1 expected=$2 version=$3 arch=$4 out=$5
[ -f "$bin" ] && [ ! -L "$bin" ] || die "runner must be a regular non-symlink file"
[ "${#expected}" -eq 64 ] || die "expected SHA-256 must be 64 lowercase hex digits"
case $expected in *[!0123456789abcdef]*) die "invalid SHA-256";; esac
case $version in *[!0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.+~-]*) die "invalid release version";; esac
printf '%s\n' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+([.+~-][a-zA-Z0-9.+~-]+)?$' || die "invalid release version"
case $arch in
  amd64) machine='Advanced Micro Devices X86-64';;
  arm64) machine='AArch64';;
  *) die "architecture not supported";;
esac
case $out in /*.deb) ;; *) die "use an absolute .deb output path";; esac
[ -d "$(dirname -- "$out")" ] && [ ! -e "$out" ] && [ ! -L "$out" ] || die "output must not already exist"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' 0
trap 'exit 1' HUP INT TERM
pkg="$work/pkg"
install -d -m 0755 "$pkg/DEBIAN" "$pkg/usr/libexec"
runner="$pkg/usr/libexec/microrunner-podman"
install -m 0755 -- "$bin" "$runner"
actual=$(sha256sum -- "$runner")
[ "${actual%% *}" = "$expected" ] || die "runner SHA-256 mismatch"
readelf -hW -- "$runner" > "$work/elf"
grep -Eq 'Class:[[:space:]]+ELF64$' "$work/elf" || die "runner is not ELF64"
grep -Eq 'Data:.*little endian$' "$work/elf" || die "runner is not little endian"
sed -n 's/^[[:space:]]*Machine:[[:space:]]*//p' "$work/elf" | grep -Fxq "$machine" || die "runner architecture mismatch"
readelf -lW -- "$runner" > "$work/program"
if grep -Eq '^[[:space:]]*INTERP[[:space:]]' "$work/program"; then die "runner must not require a dynamic loader"; fi
cat > "$pkg/DEBIAN/control" <<EOF
Package: microrunner-podman
Version: $version
Architecture: $arch
Maintainer: MicroRunner maintainers
Section: utils
Priority: optional
Depends: podman
Description: Shared headless MicroRunner Podman adapter
 Installs only the same verified runner executable used by the WSL Worker.
EOF
dpkg-deb --root-owner-group --build "$pkg" "$work/release.deb" >/dev/null
# Create exclusively, so a concurrent release can never be overwritten.
( set -C; cat "$work/release.deb" > "$out" ) || die "could not publish package"
sha256sum -- "$out"
