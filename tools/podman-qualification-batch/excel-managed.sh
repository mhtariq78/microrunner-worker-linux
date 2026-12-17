#!/bin/sh
set -eu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
export XDG_RUNTIME_DIR=/run/user/10001
d=/var/tmp/mr-debian-excel-batch
g=/sys/fs/cgroup/system.slice/mr-debian-excel-batch.service
[ "$(cat /proc/self/cgroup)" = '0::/system.slice/mr-debian-excel-batch.service/supervisor' ]
[ "$(id -u mrjob):$(id -g mrjob)" = 10001:10001 ]
token=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
[ "${#token}" = 16 ]
case "$token" in *[!0-9a-f]*) exit 50;; esac
s="$g/mr-data-excel-check-$token"
store="/tmp/mr-data-excel-store-$token"
io="/run/user/10001/mr-data-excel-io-$token"
created_store=0; created_runtime=0; created_scope=0
cleanup() {
 if [ "$created_scope" = 1 ]; then
   [ "$(readlink -f "$s")" = "$s" ]
   if grep -qx 'populated 1' "$s/cgroup.events"; then printf '1\n' >"$s/cgroup.kill"; fi
   for i in 1 2 3 4 5; do
      rmdir "$s/manager" "$s/containers" 2>/dev/null || :
      if rmdir "$s" 2>/dev/null; then break; fi
      sleep 1
   done
   [ ! -e "$s" ]
 fi
 if [ "$created_store" = 1 ]; then
     [ "$(readlink -f "$store")" = "$store" ]; rm -rf -- "$store"; [ ! -e "$store" ]
 fi
 if [ -d "$io" ]; then
     [ "$(readlink -f "$io")" = "$io" ]; rm -rf -- "$io"
 fi
 if [ "$created_runtime" = 1 ]; then
     [ "$(readlink -f /run/user/10001)" = /run/user/10001 ]; rm -rf -- /run/user/10001
 fi
}
trap cleanup EXIT
printf '%s  %s\n' 7581aaae680fec503dee2bf118c64035c18c0d23702437605e935a07dd1cc1ff "$d/runner" 76d35cf33d6ca108fd320fa331fd91d7a0b132478226ee4b68bd246a40014030 "$d/excel.oci.tar" | sha256sum -c >&2
[ ! -e /run/user/10001 ] && [ ! -L /run/user/10001 ]
install -d -m 0700 -o 10001 -g 10001 /run/user/10001
created_runtime=1
mkdir -m 0700 "$store"; created_store=1
install -d -m 0700 -o 10001 -g 10001 "$store/store" "$store/run" "$store/tmp" "$store/home" "$store/data" "$store/config"
chown 10001:10001 "$store"
for c in cpu memory pids; do grep -qw "$c" "$g/cgroup.controllers"; done
printf '+cpu +memory +pids\n' >"$g/cgroup.subtree_control"
mkdir "$s"; created_scope=1
printf '100000 100000\n' >"$s/cpu.max"
printf '268435456\n' >"$s/memory.max"
printf '0\n' >"$s/memory.swap.max"
printf '96\n' >"$s/pids.max"
printf '+cpu +memory +pids\n' >"$s/cgroup.subtree_control"
mkdir "$s/manager" "$s/containers"
printf '+cpu +memory +pids\n' >"$s/containers/cgroup.subtree_control"
chown 10001:10001 "$s" "$s/cgroup.procs" "$s/cgroup.threads" "$s/cgroup.subtree_control" "$s/manager/cgroup.procs" "$s/containers" "$s/containers/cgroup.procs" "$s/containers/cgroup.threads" "$s/containers/cgroup.subtree_control"
# Join only the service's private leaf, not a shared or default WSL scope.
leaf() { /bin/sh -ec 'printf "%s\n" "$$" >"$1/cgroup.procs"; shift; exec "$@"' mr-debian-leaf "$s/manager" "$@"; }
leaf runuser -u mrjob -- env XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" podman --remote=false --cgroup-manager=cgroupfs --root "$store/store" --runroot "$store/run" --tmpdir "$store/tmp" --storage-driver vfs load -i "$d/excel.oci.tar" </dev/null >&2
leaf runuser -u mrjob -- env HOME="$store/home" XDG_DATA_HOME="$store/data" XDG_CONFIG_HOME="$store/config" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" podman --remote=false info --format '{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}|{{.Host.Arch}}' >&2
leaf runuser -u mrjob -- env HOME="$store/home" XDG_DATA_HOME="$store/data" XDG_CONFIG_HOME="$store/config" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" "$d/runner" qualify data-to-excel
cleanup
trap - EXIT
