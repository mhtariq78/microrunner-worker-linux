#!/bin/sh
# Fixed offline fixtures only; no enrollment, credentials, customer data or authority.
set -fu
umask 077
export PATH=/usr/sbin:/usr/bin:/bin:/sbin LC_ALL=C
cd /
uid=10001
rt=/run/user/10001
self=/usr/libexec/microrunner-podman-local-batch
assets=/usr/share/microrunner/podman-local-fixtures-v1
P=/usr/bin/podman
row() {
    printf '{"service":"%s","variant":"%s","result":"%s","reason":"%s"}' "$1" "$2" "$3" "$4"
}
report() {
    printf '{"schema":1,"runtime":"linux-podman","scope":"local-fixtures","qualified":false,"services":['
    row data-to-excel closed-plain-xlsx-v1 "$1" "$2"; printf ','
    row image-reducer still-image-to-png-v1 "$3" "$4"; printf ','
    row word-to-pdf normalized-reference-pdf-v1 not_packaged fixture_not_packaged; printf ','
    row static-web-hosting publisher-local-v1 not_packaged fixture_not_packaged; printf ','
    row media-control-plane synthetic-signaling-v1 not_packaged fixture_not_packaged
    printf ']}\n'
}
unavailable() { report blocked runtime_unavailable blocked runtime_unavailable; }
directory() {
    [ ! -L "$1" ] && [ -d "$1" ] && [ "$(stat -c '%u:%g:%a' -- "$1" 2>/dev/null)" = "$2" ]
}
trusted() {
    [ ! -L "$1" ] && [ -f "$1" ] && [ "$(stat -c '%u:%g:%a:%h' -- "$1" 2>/dev/null)" = "$2" ]
}
env_clean() {
    /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/bin:/sbin LC_ALL=C HOME=/home/mrjob \
        USER=mrjob LOGNAME=mrjob XDG_RUNTIME_DIR="$rt" DBUS_SESSION_BUS_ADDRESS="unix:path=$rt/bus" "$@"
}
pod() {
    /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/bin:/sbin LC_ALL=C HOME=/home/mrjob USER=mrjob \
        XDG_RUNTIME_DIR="$scratch/xdg" XDG_DATA_HOME="$scratch/data" XDG_CACHE_HOME="$scratch/cache" \
        /usr/bin/timeout -k 2 15 "$P" --remote=false --cgroup-manager=cgroupfs --runtime=/usr/bin/crun \
        --storage-driver=vfs --root "$scratch/store" --runroot "$scratch/run" --tmpdir "$scratch/tmp" "$@"
}
verified_asset() {
    trusted "$assets/$1" 0:0:444:1 || return 1
    size=$(stat -c %s -- "$assets/$1") || return 1
    [ "$size" -gt 0 ] && [ "$size" -le 2097152 ] || return 1
    got=$(sha256sum -- "$assets/$1") || return 1
    [ "${got%% *}" = "$2" ]
}
cleanup() {
    case "$scratch" in "$rt"/mr-local-qual-v1.??????????) ;; *) return 1;; esac
    directory "$scratch" 10001:10001:700 || return 1
    [ "$(readlink -f -- "$scratch")" = "$scratch" ] || return 1
    if [ -d "$scratch/store" ]; then
        timeout -k 2 8 env -i PATH=/usr/sbin:/usr/bin:/bin:/sbin LC_ALL=C HOME=/home/mrjob \
            USER=mrjob XDG_RUNTIME_DIR="$scratch/xdg" XDG_DATA_HOME="$scratch/data" XDG_CACHE_HOME="$scratch/cache" \
            "$P" --remote=false --storage-driver=vfs \
            --root "$scratch/store" --runroot "$scratch/run" --tmpdir "$scratch/tmp" \
            unshare /bin/rm -rf -- "$scratch" >/dev/null 2>&1 ||
            /bin/rm -rf -- "$scratch" >/dev/null 2>&1 || return 1
    fi
    # Podman can finish namespace cleanup by recreating a user-owned metadata directory.
    /bin/rm -rf -- "$scratch" >/dev/null 2>&1 || return 1
    [ ! -e "$scratch" ] && [ ! -L "$scratch" ]
}
bounded() {
    # env_clean is a shell function; bound the Podman child in its dedicated cgroup
    # through the whole transient service; cap individual I/O separately below.
    pod "$@"
}
run_case() {
    archive=$1 archive_digest=$2 input=$3 input_digest=$4 image=$5 golden=$6
    shift 6
    result=blocked reason=fixture_missing_or_invalid
    verified_asset "$archive" "$archive_digest" && verified_asset "$input" "$input_digest" || return 0
    reason=podman_failed
    scratch=$(mktemp -d -- "$rt/mr-local-qual-v1.XXXXXXXXXX") || return 0
    if mkdir -m 0700 "$scratch/store" "$scratch/run" "$scratch/tmp" "$scratch/xdg" "$scratch/data" "$scratch/cache" &&
        [ "$(bounded info --format '{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}' 2>/dev/null)" = 'true|v2' ] &&
        bounded load -i "$assets/$archive" </dev/null >/dev/null 2>&1 &&
        found=$(bounded image inspect --format '{{.Id}}|{{.Architecture}}' "$image" 2>/dev/null) &&
        { [ "$found" = "$image|amd64" ] || [ "$found" = "${image#sha256:}|amd64" ]; }; then
        if (bounded run --pull=never --interactive --name mr-local-fixture             --read-only --network=none --user=65532:65532 --cap-drop=all             --security-opt=no-new-privileges --log-driver=none --cgroup-parent "$parent/containers"             --cgroupns=private --memory=128m --memory-swap=128m --pids-limit=32 --cpus=.5             "$image" "$@" <"$assets/$input" 2>/dev/null; printf '%s\n' "$?" >"$scratch/run-status") |
            (ulimit -f 128; /bin/cat >"$scratch/output") && [ "$(cat "$scratch/run-status" 2>/dev/null)" = 0 ]; then
            got=$(sha256sum -- "$scratch/output")
            if [ "${got%% *}" = "$golden" ]; then result=passed reason=exact_output_match
            else result=failed reason=output_mismatch; fi
        fi
    fi
    # Remove only the name in this unique fixture store. Never touch the user's
    # default store or the customer store. Do not report a pass after cleanup error.
    if [ -e "$scratch/store" ]; then
        if bounded rm -f --time=0 --ignore mr-local-fixture >/dev/null 2>&1; then
            bounded container exists mr-local-fixture >/dev/null 2>&1; exists=$?
            [ "$exists" -eq 1 ] || { result=blocked; reason=cleanup_failed; }
        else result=blocked reason=cleanup_failed; fi
    fi
    cleanup || { result=blocked; reason=cleanup_failed; }
    scratch=
}
identity() {
    [ "$(id -u)" = "$uid" ] && [ "$(id -g)" = "$uid" ] && [ "$(id -un)" = mrjob ] &&
    directory "$rt" 10001:10001:700 && directory /home/mrjob 10001:10001:700 &&
    [ "$(readlink -f -- "$rt")" = "$rt" ] && [ -S "$rt/bus" ] &&
    [ "$(uname -m)" = x86_64 ] && trusted "$self" 0:0:555:1
}
inner() {
    parent=$(sed -n 's|^0::\(.*\)/supervisor$|\1|p' /proc/self/cgroup)
    # Exact unit prefix and active bounded user manager branch; caller cannot select a cgroup.
    case "$parent" in
        /user.slice/user-10001.slice/user@10001.service/app.slice/mr-local-qual-v1-*.service) ;;
        *) unavailable; return;;
    esac
    token=${parent##*/mr-local-qual-v1-}; token=${token%.service}
    case "$token" in ''|*[!0123456789abcdef]*) unavailable; return;; esac
    [ "${#token}" -eq 16 ] || { unavailable; return; }
    c=/sys/fs/cgroup$parent
    [ "$(cat "$c/cpu.max" 2>/dev/null)" = "100000 100000" ] &&
    [ "$(cat "$c/memory.max" 2>/dev/null)" = 402653184 ] &&
    [ "$(cat "$c/memory.swap.max" 2>/dev/null)" = 0 ] &&
    [ "$(cat "$c/pids.max" 2>/dev/null)" = 96 ] &&
    printf '%s\n' '+cpu +memory +pids' >"$c/cgroup.subtree_control" &&
    mkdir "$c/containers" || { unavailable; return; }
    if ! directory "$assets" 0:0:755 || [ "$(readlink -f -- "$assets")" != "$assets" ]; then
        report blocked fixture_missing_or_invalid blocked fixture_missing_or_invalid
        return
    fi
    scratch=
    trap '[ -z "$scratch" ] || cleanup' 0
    trap 'exit 2' HUP INT TERM
    run_case excel.oci.tar 76d35cf33d6ca108fd320fa331fd91d7a0b132478226ee4b68bd246a40014030 \
        excel.json 96c7e3111ff5f121a52a3bc0c7a77bb1b6313a55ed194ede66f1f8d9f5d0eb2d \
        sha256:ff40d86b2f3acb1563119ed379ffbeefcf0edc682525495a04524ddca9eea015 \
        4c897b965cd1676ec6dcd8edd14c6de5d6460ea6813cb279bd66c1deb8fdaebb
    er=$result ew=$reason
    run_case png.oci.tar 6db8b7d3aa6f91c4fd9c342130854a55d805304f9cc9ece40b6e9efe47536a04 \
        fixture.png a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254 \
        sha256:9bd4ce77401f225d48451800898109602086cbce57258f6d62a04c326fe65730 \
        471ed578b8ce71b299021b1b5aaf76263c1426e50f116428fcc902b66daf22d3 --decode
    report "$er" "$ew" "$result" "$reason"
}
case "$#:${1-}" in
    0:)
        identity || { unavailable; exit 0; }
        token=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
        case "$token" in ''|*[!0123456789abcdef]*) unavailable; exit 0;; esac
        [ "${#token}" -eq 16 ] || { unavailable; exit 0; }
        if output=$(env_clean /usr/bin/systemd-run --user --quiet --wait --pipe --collect \
            --unit="mr-local-qual-v1-$token.service" --property='Delegate=cpu memory pids' \
            --property=DelegateSubgroup=supervisor --property=CPUQuota=100% --property=MemoryMax=384M \
            --property=MemorySwapMax=0 --property=TasksMax=96 --property=RuntimeMaxSec=110s \
            --property=TimeoutStopSec=5s "$self" --inside </dev/null 2>/dev/null); then
            [ "${#output}" -le 2048 ] && [ -n "$output" ] && printf '%s\n' "$output" || unavailable
        else unavailable; fi
        ;;
    1:--inside) identity && inner || unavailable;;
    *) unavailable;;
esac
