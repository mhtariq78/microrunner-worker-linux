#!/bin/sh
set -eu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
d=/var/tmp/mr-debian-pdf-batch
case "${1-}" in
load|test)
  [ "$(id -u)" = 10001 ]
  export HOME="$d/work/home" XDG_CONFIG_HOME="$d/work/config" XDG_DATA_HOME="$d/work/data" XDG_RUNTIME_DIR=/run/user/10001
  [ "$(podman --remote=false info --format '{{.Store.GraphRoot}}')" = "$XDG_DATA_HOME/containers/storage" ]
  if [ "$1" = load ]; then
     podman --remote=false load -i "$d/wordpdf.tar.gz"
  else
     "$d/runner" qualify word-to-pdf | tee "$d/work/result.json"
     grep -Fq '"fixture_passed":true' "$d/work/result.json"
     [ -z "$(podman --remote=false ps -aq)" ]
  fi
  exit
  ;;
esac
[ "$#" = 0 ] && [ "$(id -u)" = 0 ] && [ -d "$d" ] && [ ! -L "$d" ]
made=0
cleanup() {
  case "$d" in /var/tmp/mr-debian-pdf-batch) rm -rf -- "$d";; esac
  if [ "$made" = 1 ]; then rm -rf -- /run/user/10001; fi
}
trap cleanup EXIT
printf '%s  %s\n' 3adc7554fdcd29b6077b9a6f263ec4c5a45b777e1bf218187a627076e248e6a4 "$d/wordpdf.tar.gz" 7581aaae680fec503dee2bf118c64035c18c0d23702437605e935a07dd1cc1ff "$d/runner" | sha256sum -c
chgrp 10001 "$d" "$d/wordpdf.tar.gz" "$d/check.sh"
chmod 0750 "$d"
chmod 0555 "$d/runner"
chmod 0440 "$d/wordpdf.tar.gz" "$d/check.sh"
install -m 0700 -o 10001 -g 10001 -d "$d/work" "$d/work/home" "$d/work/config" "$d/work/data"
[ ! -e /run/user/10001 ] && [ ! -L /run/user/10001 ]
install -m 0700 -o 10001 -g 10001 -d /run/user/10001
made=1
systemd-run --quiet --wait --pipe --collect --unit=mr-debian-pdf-preload-batch.service \
  --property=User=mrjob --property=Group=mrjob --property=CPUQuota=80% --property=MemoryMax=768M --property=MemorySwapMax=0 --property=TasksMax=96 \
  --property=RuntimeMaxSec=360s --property=TimeoutStopSec=5s /bin/sh "$d/check.sh" load
systemd-run --quiet --wait --pipe --collect --unit=mr-word-pdf-check-batch.service \
  --property=User=mrjob --property=Group=mrjob --property=CPUQuota=80% --property=MemoryMax=512M --property=MemorySwapMax=0 --property=TasksMax=96 \
  --property=RuntimeMaxSec=65s --property=TimeoutStopSec=5s /bin/sh "$d/check.sh" test
for unit in mr-debian-pdf-preload-batch.service mr-word-pdf-check-batch.service; do
  for i in 1 2 3 4 5; do [ ! -d "/sys/fs/cgroup/system.slice/$unit" ] && break; sleep 1; done
  [ ! -d "/sys/fs/cgroup/system.slice/$unit" ]
done
cleanup
trap - EXIT
[ ! -e "$d" ] && [ ! -e /run/user/10001 ]
echo DEBIAN_WSL_WORD_PDF_STAGING_AND_SCOPE_REMOVED
