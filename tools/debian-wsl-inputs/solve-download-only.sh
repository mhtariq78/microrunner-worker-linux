#!/bin/sh
# Prepare signed offline inputs only. Does not run dpkg/install/import.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
d=/mnt/g/MicroRunner-Builds/Debian13-WSL-Portable-Runtime-Review
key="$d/keying/unpack-keyring/usr/share/keyrings"
base="$d/base/debian-13.8-amd64-rootfs.tar.gz"
test -f "$base"
printf '%s  %s\n' 133e21d3e00f3d2179ee10bc16a86f143abd8d09d42089b8b8542a3f01c80448 "$base" | sha256sum -c
for entry in "debian-archive-trixie-automatic.gpg:04B54C3CDCA79751B16BC6B5225629DF75B188BD" "debian-archive-trixie-security-automatic.gpg:5E04A1E3223A19A20706E20F9904613D4CCE68C6" "debian-archive-trixie-stable.gpg:41587F7DB8C774BCCF131416762F67A0B2C39DE4"; do
    actual=$(gpg --homedir "$d/keying/gpg" --batch --show-keys --with-colons "$key/${entry%%:*}" 2>/dev/null | awk -F: '$1=="fpr"{print $10;exit}')
    test "$actual" = "${entry#*:}"
done
a="$d/apt-review"
mkdir -p "$a/lists/partial" "$a/state" "$a/archives/partial" "$a/empty" "$a/cache"
python3 - "$base" "$a/status" <<'PY'
import pathlib,sys,tarfile
with tarfile.open(sys.argv[1],'r:gz') as t:
    m=[x for x in t.getmembers() if x.name.removeprefix('./')=='var/lib/dpkg/status']
    assert len(m)==1 and m[0].isfile() and 4096<m[0].size<5_000_000
    out=t.extractfile(m[0]).read()
    assert len(out)==m[0].size and b'Package: apt\n' in out
pathlib.Path(sys.argv[2]).write_bytes(out)
PY
cat >"$a/sources.list" <<APT
deb [arch=amd64 signed-by=$key/debian-archive-trixie-automatic.gpg,$key/debian-archive-trixie-stable.gpg] https://deb.debian.org/debian trixie main
deb [arch=amd64 signed-by=$key/debian-archive-trixie-automatic.gpg] https://deb.debian.org/debian trixie-updates main
deb [arch=amd64 signed-by=$key/debian-archive-trixie-security-automatic.gpg] https://deb.debian.org/debian-security trixie-security main
APT
cat >"$a/apt.conf" <<APT
Dir::State "$a/state";
Dir::State::lists "$a/lists";
Dir::State::status "$a/status";
Dir::Cache "$a/cache";
Dir::Cache::archives "$a/archives";
Dir::Etc::main "/dev/null";
Dir::Etc::parts "$a/empty";
Dir::Etc::trusted "/dev/null";
Dir::Etc::trustedparts "$a/empty";
Dir::Etc::sourcelist "$a/sources.list";
Dir::Etc::sourceparts "$a/empty";
Acquire::Languages "none";
Acquire::Retries "1";
Acquire::Check-Valid-Until "true";
Acquire::AllowInsecureRepositories "false";
APT::Get::AllowUnauthenticated "false";
APT::Architecture "amd64";
Debug::NoLocking "true";
APT
export APT_CONFIG="$a/apt.conf"
apt-config dump | grep -F "Dir::State::status \"$a/status\";"
apt-config dump | grep -F "Dir::Cache::archives \"$a/archives\";"
apt-get -o APT::Update::Error-Mode=any update
set -- systemd systemd-sysv libpam-systemd dbus-user-session ca-certificates podman conmon crun uidmap fuse-overlayfs netavark aardvark-dns slirp4netns passt libc-bin libc6 libzstd1
apt-get --no-install-recommends -s install "$@" >"$a/install-plan-with-base-updates.txt"
if grep -q '^Remv ' "$a/install-plan-with-base-updates.txt"; then echo 'Unexpected removals' >&2; exit 3; fi
apt-get --download-only --no-install-recommends -y install "$@"
printf '%s\n' DEBIAN_RUNTIME_OFFLINE_ARCHIVES_ONLY
