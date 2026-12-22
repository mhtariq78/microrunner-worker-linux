#!/bin/bash
# Native qualification ONLY: no dispatch, trust, grants, re-enrollment or credential reads.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
user=mr-vps-preview
home=/var/lib/microrunner-batch-home
custody=/var/lib/microrunner-batch-custody
asset=/opt/microrunner/png-runtime-review
unit=microrunner-debian-batch.service
image=sha256:9bd4ce77401f225d48451800898109602086cbce57258f6d62a04c326fe65730
build=4196e86ea3ef726fa40d41f4688d44bc7d34fd8a396c7d16a42c2a1f25cf353a
die(){ echo "PNG_RUNTIME_HELD: $1" >&2; exit 1; }
if [[ ${1-} == --worker ]]; then
  [[ $# == 1 && $(id -un) == "$user" && $(id -u) != 0 ]] || die "wrong worker identity"
  uid=$(id -u); runtime=/run/user/$uid
  [[ $(realpath "$home") == "$home" && $(stat -c '%u:%a' "$home") == "$uid:700" ]] || die "wrong batch home"
  [[ $(realpath "$runtime") == "$runtime" && $(stat -c '%u:%a' "$runtime") == "$uid:700" ]] || die "wrong runtime dir"
  cd "$home"
  p(){ /usr/bin/env -i HOME="$home" XDG_RUNTIME_DIR="$runtime" PATH=/usr/bin:/bin /usr/bin/podman --remote=false "$@"; }
  timeout 30 env -i HOME="$home" XDG_RUNTIME_DIR="$runtime" PATH=/usr/bin:/bin /usr/bin/podman --remote=false info --format '{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}' >/dev/null
  [[ $(timeout 3 env -i HOME="$home" XDG_RUNTIME_DIR="$runtime" PATH=/usr/bin:/bin /usr/bin/podman --remote=false info --format '{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}') == 'true|v2' ]] || die "rootless cgroups unavailable"
  if ! p image exists "$image"; then
    timeout 45 env -i HOME="$home" XDG_RUNTIME_DIR="$runtime" PATH=/usr/bin:/bin /usr/bin/podman --remote=false load -i "$asset/image-reducer-linux-amd64.oci.tar" >/dev/null
  fi
  actual=$(timeout 3 env -i HOME="$home" XDG_RUNTIME_DIR="$runtime" PATH=/usr/bin:/bin /usr/bin/podman --remote=false image inspect --format '{{.Id}}' "$image")
  [[ ${actual#sha256:} == ${image#sha256:} ]] || die "image pin mismatch"
  name=mr-png-proof-$$
  out=$(mktemp "$home/.png-proof.XXXXXXXX")
  trap 'p rm -f --ignore "$name" >/dev/null 2>&1 || :; rm -f -- "$out"' EXIT
  timeout 26 env -i HOME="$home" XDG_RUNTIME_DIR="$runtime" PATH=/usr/bin:/bin /usr/bin/podman --remote=false run --name "$name" --rm --pull=never --interactive --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges --pids-limit=64 --user=65532:65532 --log-driver=none --tmpfs=/tmp:rw,nosuid,nodev,noexec,size=32m --ulimit=nofile=256:256 --memory=128m --memory-swap=128m --cpus=1.000 --timeout=20 "$image" --decode < "$asset/fixture.png" > "$out"
  printf '%s  %s\n' 471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3 "$out" | sha256sum --strict --check --status || die "fixture result mismatch"
  if p container exists "$name"; then die "container cleanup incomplete"; else [[ $? == 1 ]]; fi
  echo "PNG_NATIVE_RUNTIME_PROOF_PASS BUILD=$build IMAGE=$image OUTPUT_SHA256=471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3 AUTHORIZATION=ABSENT"
  exit
fi
[[ $# == 0 && $EUID == 0 ]] || die "use authenticated guest root maintenance"
[[ $(dpkg-query -W -f='${Version}' microrunner-debian-batch) == '0.1.0~pngreview3' ]] || die "unexpected package version"
printf '%s  %s\n' "$build" /opt/microrunner/debian-release/bin/microrunner-debian-worker | sha256sum --strict --check --status || die "binary mismatch"
[[ $(systemctl is-enabled "$unit" 2>/dev/null || :) == disabled ]] && ! systemctl is-active --quiet "$unit" || die "batch unit must be disabled and inactive"
for x in /etc/microrunner/worker-batch-trust.json /etc/microrunner/worker-batch-grants; do [[ ! -e $x && ! -L $x ]] || die "authorization must remain absent"; done
[[ $(realpath "$asset") == "$asset" && $(stat -c '%u:%g:%a' "$asset") == 0:0:755 ]] || die "asset directory unsafe"
for x in "$asset/image-reducer-linux-amd64.oci.tar" "$asset/fixture.png" "$asset/verify-debian-png-native-runtime.sh"; do
  [[ -f $x && ! -L $x && $(stat -c '%u:%g:%a' "$x") == 0:0:644 ]] || die "asset not pinned and root-owned"
done
(cd "$asset"; printf '%s  %s\n' 6db8b7d3aa6f91c4fd9c342130854a55d805304f9cc9ece40b6e9efe47536a04 image-reducer-linux-amd64.oci.tar a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254 fixture.png | sha256sum --strict -c -)
uid=$(id -u "$user"); gid=$(id -g "$user"); [[ "$uid" != 0 && "$gid" != 0 ]] || die "account not unprivileged"
[[ $(getent passwd "$user" | cut -d: -f7) == /usr/sbin/nologin ]] || die "unexpected account"
# No allocations or security changes here. Existing admin setup must preconfigure one nonoverlapping mapping in both files.
for maps in /etc/subuid /etc/subgid; do
  awk -F: -v u="$user" -v id="$uid" '
  $2 ~ /^[0-9]+$/ && $3 ~ /^[0-9]+$/ {
     if ($1==u || $1==id) {n++; a=$2; b=$2+$3; if ($3<65536 || a<65536) bad=1}
     else {lo[++m]=$2; hi[m]=$2+$3}
  } END {for(i=1;i<=m;i++) if(lo[i]<b && hi[i]>a) bad=1; exit(n!=1 || bad)}
  ' "$maps" || die "missing or overlapping subordinate ID mapping"
done
for d in "$home" "$custody"; do
  if [[ ! -e $d && ! -L $d ]]; then install -d -m 0700 -o "$uid" -g "$gid" "$d"; fi
  [[ $(realpath "$d") == "$d" && $(stat -c '%u:%g:%a' "$d") == "$uid:$gid:700" ]] || die "unsafe state directory"
done
systemctl start "user@$uid.service"
[[ $(stat -c '%u:%g:%a' "/run/user/$uid") == "$uid:$gid:700" && -S /run/user/$uid/bus ]] || die "user runtime unavailable"
systemd-run --wait --pipe --collect --quiet --property=Type=exec --property=User="$user" --property=UMask=0077 --property=RuntimeMaxSec=120s --property=WorkingDirectory="$home" /bin/bash "$asset/verify-debian-png-native-runtime.sh" --worker
[[ $(systemctl is-enabled "$unit" 2>/dev/null || :) == disabled ]] && ! systemctl is-active --quiet "$unit" || die "batch unit changed"
echo 'PNG_NATIVE_TEST_COMPLETE; DISPATCH_UNCHANGED; SIGNED_ADMISSION_STILL_REQUIRED'
