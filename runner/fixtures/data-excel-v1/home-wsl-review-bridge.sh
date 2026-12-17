#!/bin/sh
# Home WSL review only: no arguments, no customer payloads or work assignments.
set -eu
[ "$#" = 0 ]
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
[ "$(id -u)" = 0 ] && [ "$(id -u mrjob):$(id -g mrjob)" = 10001:10001 ]
[ "$(cat /proc/self/cgroup)" = '0::/' ]
for c in cpu memory pids; do grep -qw "$c" /sys/fs/cgroup/cgroup.subtree_control || { echo "EXCEL_MISSING_DELEGATED_CONTROLLER_$c" >&2; exit 55; }; done
test "$(stat -c %a:%u:%g /run/user/10001)" = 700:10001:10001
umask 077
token=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
[ "${#token}" = 16 ]
case "$token" in *[!0-9a-f]*) exit 50;; esac
dir=$(mktemp -d /run/mr-excel-runner-proof.XXXXXXXX)
store=/tmp/mr-data-excel-store-$token
g=/sys/fs/cgroup/mr-data-excel-check-$token
so=0
go=0
cleanup(){
    trap - EXIT
    code=$1
    if test "$go" = 1; then
        [ "$(readlink -f "$g")" = "/sys/fs/cgroup/mr-data-excel-check-$token" ] || return 50
        if grep -qx 'populated 1' "$g/cgroup.events"; then printf '1\n' >"$g/cgroup.kill"; fi
        tries=0
        while grep -qx 'populated 1' "$g/cgroup.events"; do
            tries=$((tries+1)); test "$tries" -lt 10 || return 50; sleep 1
        done
        tries=0
        while ! rmdir "$g/manager" "$g/containers" "$g" 2>/dev/null && test -e "$g"; do tries=$((tries+1)); test "$tries" -lt 10 || return 50; sleep 1; done
    fi
    [ ! -e "$g" ] || return 50
    if test "$so" = 1; then
        [ ! -L "$store" ] && [ "$(readlink -f "$store")" = "/tmp/mr-data-excel-store-$token" ] || return 50
        rm -rf -- "$store"
    fi
    [ ! -e "$store" ] || return 50
    iodir=/run/user/10001/mr-data-excel-io-$token
    if test -d "$iodir"; then [ ! -L "$iodir" ] && [ "$(readlink -f "$iodir")" = "/run/user/10001/mr-data-excel-io-$token" ] || return 50; rm -f -- "$iodir/input.json" "$iodir/result.xlsx"; rmdir "$iodir" || return 50; fi
    if test "$code" = 0; then
        printf '%s  %s\n' 4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb "$dir/proof.xlsx" | sha256sum -c >&2 || return 50
        cat "$dir/proof.xlsx" || return 50
    fi
    rm -f -- "$dir/runner" "$dir/image.oci.tar" "$dir/proof.xlsx"
    rmdir "$dir" || return 50
    echo FIXED_EXCEL_POSITIVE_SCOPE_AND_STORE_CLEAN >&2
    exit "$code"
}
trap 'cleanup "$?"' EXIT
trap 'exit 51' HUP INT TERM
artifact=/mnt/g/MicroRunner-Builds/Worker-Linux-Podman-Fixed-Excel-Bridge-Review/review-target/release/microrunner-podman
source=/mnt/g/MicroRunner-Builds/Linux-Worker-Data-Excel-Podman-Review/release-stage/microrunner-data-to-excel-linux-amd64.oci.tar
install -m 0555 "$artifact" "$dir/runner"
install -m 0444 "$source" "$dir/image.oci.tar"
runner="$dir/runner"
printf '%s  %s\n' 19d1ad214fbe40f19b5f1cba71eacc1ca827179b37d50524eebdfd01a3b3e4d2 "$runner" 76d35cf33d6ca108fd320fa331fd91d7a0b132478226ee4b68bd246a40014030 "$dir/image.oci.tar" | sha256sum -c >&2
chmod 0755 "$dir"
check=$(su -s /bin/sh mrjob -c "XDG_RUNTIME_DIR=/run/user/10001 $runner qualify data-to-excel" </dev/null)
printf '%s\n' "$check" >&2
case "$check" in *'verified_cpu_memory_swap_pids_scope_required'*) ;; *) exit 52;; esac
mkdir -m 0700 "$store"; so=1
mkdir -m 0700 "$store/store" "$store/run" "$store/tmp"
chown 10001:10001 "$store" "$store/store" "$store/run" "$store/tmp"
timeout 25 su -s /bin/sh mrjob -c "XDG_RUNTIME_DIR=/run/user/10001 podman --remote=false --cgroup-manager=cgroupfs --root $store/store --runroot $store/run --tmpdir $store/tmp --storage-driver vfs load --input $dir/image.oci.tar" </dev/null >&2
mkdir -m 0755 "$g"; go=1
printf '100000 100000\n' >"$g/cpu.max"
printf '268435456\n' >"$g/memory.max"
printf '0\n' >"$g/memory.swap.max"
printf '96\n' >"$g/pids.max"
printf '%s\n' '+cpu +memory +pids' >"$g/cgroup.subtree_control"
mkdir -m 0755 "$g/manager" "$g/containers"
printf '%s\n' '+cpu +memory +pids' >"$g/containers/cgroup.subtree_control"
chown 10001:10001 "$g" "$g/cgroup.procs" "$g/cgroup.threads" "$g/cgroup.subtree_control" "$g/manager/cgroup.procs" "$g/containers" "$g/containers/cgroup.procs" "$g/containers/cgroup.threads" "$g/containers/cgroup.subtree_control"
# Stdout is kept private until this process and the outer cleanup succeed.
timeout -k 5 90 /bin/sh -c 'printf "%s\n" "$$" >"$1/manager/cgroup.procs"; exec su -s /bin/sh mrjob -c "XDG_RUNTIME_DIR=/run/user/10001 $2 review-render-fixed data-to-excel"' -- "$g" "$runner" >"$dir/proof.xlsx"
test -s "$dir/proof.xlsx"
