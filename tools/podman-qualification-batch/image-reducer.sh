#!/bin/sh
set -efu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
d=/var/tmp/mr-debian-image-batch
if [ "${1-}" = worker ]; then
    [ "$(id -u)" = 10001 ]
    export XDG_RUNTIME_DIR=/run/mr-debian-image-batch
    IFS=: read -r unused controllers current </proc/self/cgroup
    case "$current" in /system.slice/mr-debian-image-batch.service/manager) ;; *) exit 2;; esac
    parent="${current%/manager}"
    c="/sys/fs/cgroup$parent"
    read -r q period <"$c/cpu.max"
    read -r m <"$c/memory.max"
    read -r swap <"$c/memory.swap.max"
    read -r pids <"$c/pids.max"
    [ "$((q * 100))" = "$((period * 80))" ] && [ "$m:$swap:$pids" = 268435456:0:96 ]
    for need in cpu memory pids; do grep -qw "$need" "$c/cgroup.controllers"; done
    printf '%s\n' '+cpu +memory +pids' >"$c/cgroup.subtree_control"
    mkdir "$c/containers"
    echo MANAGED_CPU_MEMORY_SWAP_PID_LIMITS_VERIFIED
    pod() { podman --remote=false --cgroup-manager=cgroupfs --root "$d/work/store" --runroot "$d/work/run" --tmpdir "$d/work/tmp" --storage-driver vfs "$@"; }
    finish() { pod rm -f --ignore mr-debian-image >/dev/null 2>&1 || :; }
    trap finish EXIT
    pod load -i "$d/image.oci.tar"
    image=sha256:9bd4ce77401f225d48451800898109602086cbce57258f6d62a04c326fe65730
    pod image exists "$image"
    pod run --pull=never --interactive --name mr-debian-image --read-only --network=none \
      --user=65532:65532 --cap-drop=all --security-opt=no-new-privileges \
      --cgroup-parent "$parent/containers" --memory=128m --memory-swap=128m --pids-limit=32 --cpus=.5 --cgroupns=private \
      "$image" --decode <"$d/fixture.png" >"$d/work/actual.png"
    printf '%s  %s\n' 471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3 "$d/work/actual.png" | sha256sum -c
    pod rm mr-debian-image >/dev/null
    if pod container exists mr-debian-image; then exit 3; else [ "$?" = 1 ]; fi
    echo DEBIAN_WSL_IMAGE_EXACT_GOLDEN_VERIFIED
    exit
fi
[ "$#" = 0 ] && [ "$(id -u)" = 0 ] && [ -d "$d" ] && [ ! -L "$d" ]
cleanup() { case "$d" in /var/tmp/mr-debian-image-batch) rm -rf -- "$d";; esac; }
trap cleanup EXIT
printf '%s  %s\n' 6db8b7d3aa6f91c4fd9c342130854a55d805304f9cc9ece40b6e9efe47536a04 "$d/image.oci.tar" a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254 "$d/fixture.png" | sha256sum -c
chgrp 10001 "$d" "$d/image.oci.tar" "$d/fixture.png" "$d/check.sh"
chmod 0750 "$d"
chmod 0440 "$d/image.oci.tar" "$d/fixture.png" "$d/check.sh"
install -m 0700 -o 10001 -g 10001 -d "$d/work"
systemd-run --quiet --wait --pipe --collect --unit=mr-debian-image-batch.service \
 --property=User=mrjob --property=Group=mrjob --property='Delegate=cpu memory pids' --property=DelegateSubgroup=manager \
 --property=CPUQuota=80% --property=MemoryMax=256M --property=MemorySwapMax=0 --property=TasksMax=96 \
 --property=RuntimeDirectory=mr-debian-image-batch --property=RuntimeDirectoryMode=0700 \
 --property=RuntimeMaxSec=55s --property=TimeoutStopSec=5s /bin/sh "$d/check.sh" worker
for count in 1 2 3 4 5; do
  [ ! -d /sys/fs/cgroup/system.slice/mr-debian-image-batch.service ] && break
  sleep 1
done
[ ! -d /sys/fs/cgroup/system.slice/mr-debian-image-batch.service ]
cleanup
[ ! -e "$d" ]
echo DEBIAN_WSL_IMAGE_STAGING_AND_SCOPE_REMOVED
