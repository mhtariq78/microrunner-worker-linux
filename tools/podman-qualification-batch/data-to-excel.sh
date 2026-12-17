#!/bin/sh
set -eu
d=/var/tmp/mr-debian-excel-batch
[ "$(id -u)" = 0 ] && [ -d "$d" ] && [ ! -L "$d" ]
chmod 0755 "$d"
chmod 0555 "$d/runner"
chmod 0444 "$d/excel.oci.tar"
chmod 0400 "$d/excel-managed.sh"
systemd-run --quiet --wait --pipe --collect --unit=mr-debian-excel-batch.service \
 --property='Delegate=cpu memory pids' --property=DelegateSubgroup=supervisor \
 --property=CPUQuota=100% --property=MemoryMax=256M --property=MemorySwapMax=0 --property=TasksMax=96 \
 --property=RuntimeMaxSec=65s --property=TimeoutStopSec=5s /bin/sh "$d/excel-managed.sh" >"$d/result.json"
cat "$d/result.json"
grep -Fq '"fixture_passed":true,"qualified":false' "$d/result.json"
for i in 1 2 3 4 5; do [ ! -d /sys/fs/cgroup/system.slice/mr-debian-excel-batch.service ] && break; sleep 1; done
[ ! -d /sys/fs/cgroup/system.slice/mr-debian-excel-batch.service ]
[ ! -e /run/user/10001 ]
for p in /tmp/mr-data-excel-store-*; do [ ! -e "$p" ]; done
echo DEBIAN_WSL_EXCEL_BATCH_VERIFIED
