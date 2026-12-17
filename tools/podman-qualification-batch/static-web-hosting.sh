#!/bin/sh
set -efu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
d=/var/tmp/mr-debian-static-batch
if [ "${1-}" = worker ]; then
    [ "$(id -u)" = 10001 ]
    export XDG_RUNTIME_DIR=/run/mr-debian-static-batch
    IFS=: read -r unused controllers current </proc/self/cgroup
    case "$current" in /system.slice/mr-debian-static-batch.service/manager) ;; *) exit 2;; esac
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
    pod() { podman --remote=false --cgroup-manager=cgroupfs --root "$d/work/store" --runroot "$d/work/run" --tmpdir "$d/work/tmp" --storage-driver overlay "$@"; }
    finish() { pod rm -f --ignore mr-debian-static >/dev/null 2>&1 || :; }
    trap finish EXIT
    pod load -i "$d/static.oci.tar"
    image=sha256:fd4c0f1e8c7c2e104e781be58f791fecaa24d95b0327353218368d318888607a
    pod image exists "$image"
    pod run --pull=never --name mr-debian-static --read-only --network=none \
      --user=65534:65534 --cap-drop=all --security-opt=no-new-privileges \
      --cgroup-parent "$parent/containers" --memory=128m --memory-swap=128m --pids-limit=96 --cpus=.8 --cgroupns=private \
      --tmpfs /tmp:rw,nosuid,nodev,noexec,size=16m -v "$d/fixtures:/review:ro" \
      --env PYTHONPATH=/opt/microrunner/static-publisher:/review --entrypoint /usr/bin/python3 \
      "$image" -sB -m unittest -v test_publisher test_podman_runtime.Photo.test_jpeg_receipt_expiry_and_republish test_podman_runtime.Photo.test_rejects_oversize_and_corrupt_jpeg test_podman_runtime.Isolation
    pod rm mr-debian-static >/dev/null
    if pod container exists mr-debian-static; then exit 3; else [ "$?" = 1 ]; fi
    echo DEBIAN_WSL_STATIC_FIXTURES_VERIFIED
    exit
fi
[ "$#" = 0 ] && [ "$(id -u)" = 0 ] && [ -d "$d" ] && [ ! -L "$d" ]
cleanup() { case "$d" in /var/tmp/mr-debian-static-batch) rm -rf -- "$d";; esac; }
trap cleanup EXIT
printf '%s  %s\n' 2d237ed9538005769eafbd184dcdab286337c74764eb96a7cd9310b2a7ef30b6 "$d/static.oci.tar" | sha256sum -c
chgrp 10001 "$d" "$d/static.oci.tar" "$d/check.sh"
chmod 0750 "$d"
chmod 0440 "$d/static.oci.tar" "$d/check.sh"
chmod 0755 "$d/fixtures"
chmod 0444 "$d/fixtures/test_publisher.py" "$d/fixtures/test_podman_runtime.py"
install -m 0700 -o 10001 -g 10001 -d "$d/work"
systemd-run --quiet --wait --pipe --collect --unit=mr-debian-static-batch.service \
 --property=User=mrjob --property=Group=mrjob --property='Delegate=cpu memory pids' --property=DelegateSubgroup=manager \
 --property=CPUQuota=80% --property=MemoryMax=256M --property=MemorySwapMax=0 --property=TasksMax=96 \
 --property=RuntimeDirectory=mr-debian-static-batch --property=RuntimeDirectoryMode=0700 \
 --property=RuntimeMaxSec=150s --property=TimeoutStopSec=5s /bin/sh "$d/check.sh" worker
for count in 1 2 3 4 5; do
  [ ! -d /sys/fs/cgroup/system.slice/mr-debian-static-batch.service ] && break
  sleep 1
done
[ ! -d /sys/fs/cgroup/system.slice/mr-debian-static-batch.service ]
cleanup
[ ! -e "$d" ]
echo DEBIAN_WSL_STATIC_STAGING_AND_SCOPE_REMOVED
