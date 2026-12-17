#!/bin/sh
set -efu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
src=/mnt/g/MicroRunner-Builds/Linux-Worker-Data-Excel-Podman-Review
script="$src/release-stage/smoke-excel-wsl.sh"
img=sha256:ff40d86b2f3acb1563119ed379ffbeefcf0edc682525495a04524ddca9eea015
if [ "${1-}" = --worker ]; then
    [ "$#" = 3 ] && [ "$(id -u)" = 10001 ] || exit 3
    d=$2
    subgroup=$3
    export XDG_RUNTIME_DIR=/run/user/10001
    podman_test() {
        /usr/bin/podman --remote=false --root "$d/store" --runroot "$d/run" \
          --tmpdir "$d/libpod" --storage-driver vfs "$@"
    }
    timeout 30 /usr/bin/podman --remote=false --root "$d/store" --runroot "$d/run" \
      --tmpdir "$d/libpod" --storage-driver vfs load -i "$d/image.oci.tar"
    podman_test image exists "$img"
    finish() { timeout 10 /usr/bin/podman --remote=false --root "$d/store" --runroot "$d/run" --tmpdir "$d/libpod" --storage-driver vfs rm -f --ignore mr-excel-proof >/dev/null 2>&1 || :; }
    trap finish EXIT
    trap 'exit 1' INT TERM
    timeout 24 /usr/bin/podman --remote=false --root "$d/store" --runroot "$d/run" \
      --tmpdir "$d/libpod" --storage-driver vfs run --pull=never --interactive --name mr-excel-proof \
      --read-only --network=none --user=65532:65532 --cap-drop=all --security-opt=no-new-privileges \
      --cgroup-parent "$subgroup" --memory=128m --pids-limit=32 --cpus=1 --cgroupns=private \
      "$img" < "$d/fixture.json" > "$d/result.xlsx"
    printf '%s  %s\n' 4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb "$d/result.xlsx" | sha256sum -c
    podman_test rm mr-excel-proof >/dev/null
    if podman_test container exists mr-excel-proof; then exit 5; else [ "$?" = 1 ]; fi
    echo EXCEL_ROOTLESS_PODMAN_KAMAJI_GOLDEN_OK
    exit
fi
[ "$#" = 0 ] && [ "$(id -u)" = 0 ] && [ "$(id -u mrjob)" = 10001 ] || exit 3
[ "$(stat -c '%u:%g:%a' /run/user/10001)" = 10001:10001:700 ]
base=/sys/fs/cgroup
for controller in cpu memory pids; do grep -qw "$controller" "$base/cgroup.subtree_control"; done
d=$(mktemp -d /tmp/mr-excel-podman-review.XXXXXXXX)
n=mr-excel-podman-review-$(date +%s)-$$
g="$base/$n"
cleanup() {
    i=0
    while [ -d "$g" ] && [ "$i" -lt 10 ]; do
        rmdir "$g/manager" "$g/containers" "$g" 2>/dev/null || :
        if [ -d "$g" ]; then sleep 1; fi
        i=$((i+1))
    done
    if [ ! -d "$g" ]; then
        case "$d" in /tmp/mr-excel-podman-review.????????) rm -rf -- "$d";; esac
    fi
}
trap cleanup EXIT
trap 'exit 1' INT TERM
cp "$src/release-stage/microrunner-data-to-excel-linux-amd64.oci.tar" "$d/image.oci.tar"
cp "$src/services/data-to-excel/fixture.json" "$d/fixture.json"
printf '%s  %s\n' 76d35cf33d6ca108fd320fa331fd91d7a0b132478226ee4b68bd246a40014030 "$d/image.oci.tar" 96c7e3111ff5f121a52a3bc0c7a77bb1b6313a55ed194ede66f1f8d9f5d0eb2d "$d/fixture.json" | sha256sum -c
chown 10001:10001 "$d"
mkdir "$g"
printf '%s\n' '+cpu +memory +pids' > "$g/cgroup.subtree_control"
printf '%s\n' 268435456 > "$g/memory.max"
printf '%s\n' 96 > "$g/pids.max"
mkdir "$g/manager" "$g/containers"
printf '%s\n' '+cpu +memory +pids' > "$g/containers/cgroup.subtree_control"
chown 10001:10001 "$g" "$g/cgroup.procs" "$g/cgroup.subtree_control" "$g/cgroup.threads" "$g/manager/cgroup.procs" "$g/containers" "$g/containers/cgroup.procs" "$g/containers/cgroup.subtree_control" "$g/containers/cgroup.threads"
sh -c 'echo "$$" > "$1/manager/cgroup.procs"; exec su -s /bin/sh mrjob -c "/bin/sh $2 --worker $3 /$4/containers"' _ "$g" "$script" "$d" "$n"
cleanup
[ ! -d "$g" ] && [ ! -d "$d" ]
echo EXCEL_ISOLATED_STORAGE_AND_CGROUP_REMOVED
