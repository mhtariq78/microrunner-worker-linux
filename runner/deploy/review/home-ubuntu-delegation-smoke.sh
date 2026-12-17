set -eu
unit="mr-wsl-delegation-subgroup-$$.service"
test "$(ps -p 1 -o comm=)" = systemd
test "$(id -u coco)" -ne 0
systemd-run --quiet --wait --pipe --collect --expand-environment=no --unit="$unit" \
  --property=User=coco --property=WorkingDirectory=/ --property=NoNewPrivileges=yes \
  --property="Delegate=cpu memory pids" --property=DelegateSubgroup=manager --property=CPUQuota=50% \
  --property=MemoryMax=128M --property=TasksMax=64 \
  --property=RuntimeMaxSec=20s --property=TimeoutStopSec=5s \
  /bin/sh -c '
    set -eu
    test "$(id -u)" -ne 0
    IFS=: read -r id subs group < /proc/self/cgroup
    case "$group" in /system.slice/mr-wsl-delegation-subgroup-*.service/manager) ;; *) exit 2;; esac
    path="/sys/fs/cgroup${group%/manager}"
    read -r quota period < "$path/cpu.max"
    read -r memory < "$path/memory.max"
    read -r pids < "$path/pids.max"
    test "$quota" -gt 0
    test "$((quota * 2))" -eq "$period"
    test "$memory" -eq 134217728
    test "$pids" -eq 64
    for controller in cpu memory pids; do grep -qw "$controller" "$path/cgroup.controllers"; done
    echo TRANSIENT_PARENT_LIMITS_OK
    printf "%s\n" "+cpu +memory +pids" > "$path/cgroup.subtree_control"
    mkdir "$path/job"
    printf "%s\n" "25000 100000" > "$path/job/cpu.max"
    printf "%s\n" "67108864" > "$path/job/memory.max"
    printf "%s\n" "16" > "$path/job/pids.max"
    read -r innerquota innerperiod < "$path/job/cpu.max"
    read -r innermemory < "$path/job/memory.max"
    read -r innerpids < "$path/job/pids.max"
    test "$innerquota:$innerperiod:$innermemory:$innerpids" = "25000:100000:67108864:16"
    rmdir "$path/job"
    echo TRANSIENT_ROOTLESS_LIMIT_DELEGATION_PASSED
  '
for tries in 1 2 3 4 5; do
  if [ ! -d "/sys/fs/cgroup/system.slice/$unit" ]; then echo TRANSIENT_SCOPE_GONE; exit 0; fi
  sleep 1
done
exit 3
