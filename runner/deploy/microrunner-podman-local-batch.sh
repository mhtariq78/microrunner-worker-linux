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
    row word-to-pdf normalized-reference-pdf-v1 "${5-not_packaged}" "${6-fixture_not_packaged}"; printf ','
    row static-web-hosting publisher-local-v1 "${7-not_packaged}" "${8-fixture_not_packaged}"; printf ','
    row media-control-plane synthetic-signaling-v1 "${9-not_packaged}" "${10-fixture_not_packaged}"
    printf ']}\n'
}
unavailable() { report blocked runtime_unavailable blocked runtime_unavailable blocked runtime_unavailable blocked runtime_unavailable blocked runtime_unavailable; }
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
        /usr/bin/timeout -k 2 "${command_budget-15}" "$P" --remote=false --cgroup-manager=cgroupfs --runtime=/usr/bin/crun \
        --storage-driver="$driver" --root "$scratch/store" --runroot "$scratch/run" --tmpdir "$scratch/tmp" "$@"
}
verified_asset() {
    trusted "$assets/$1" 0:0:444:1 || return 1
    size=$(stat -c %s -- "$assets/$1") || return 1
    [ "$size" -gt 0 ] && [ "$size" -le "${3-2097152}" ] || return 1
    got=$(sha256sum -- "$assets/$1") || return 1
    [ "${got%% *}" = "$2" ]
}
cleanup() {
    case "$scratch" in "$rt"/mr-local-qual-v1.??????????|/home/mrjob/.mr-local-session-v1.??????????) ;; *) return 1;; esac
    directory "$scratch" 10001:10001:700 || return 1
    [ "$(readlink -f -- "$scratch")" = "$scratch" ] || return 1
    if [ -d "$scratch/store" ]; then
        timeout -k 2 8 env -i PATH=/usr/sbin:/usr/bin:/bin:/sbin LC_ALL=C HOME=/home/mrjob \
            USER=mrjob XDG_RUNTIME_DIR="$scratch/xdg" XDG_DATA_HOME="$scratch/data" XDG_CACHE_HOME="$scratch/cache" \
            "$P" --remote=false --storage-driver="$driver" \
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
    driver=vfs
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
verify_scope() {
    d="$assets/$1"
    directory "$d" 0:0:755 && [ "$(readlink -f -- "$d")" = "$d" ] || return 1
    [ "$(find "$d" -mindepth 1 -maxdepth 1 -printf . | wc -c)" -eq "$2" ] || return 1
    while IFS=' ' read -r file sum; do
        verified_asset "$1/$file" "$sum" || return 1
    done
}
session_cleanup() {
    if bounded rm -f --time=0 --ignore mr-local-fixture >/dev/null 2>&1; then
        bounded container exists mr-local-fixture >/dev/null 2>&1
        [ "$?" -eq 1 ]
    else return 1; fi
}
session_run() {
    session_result=blocked session_reason=podman_failed
    scope_name=$1
    shift
    (bounded run --pull=never --name mr-local-fixture --read-only --network=none --user=65534:65534 \
        --cap-drop=all --security-opt=no-new-privileges --log-driver=none --cgroup-parent "$parent/containers" \
        --cgroupns=private --memory=128m --memory-swap=128m --pids-limit=96 --cpus=.8 \
        --tmpfs /tmp:rw,nosuid,nodev,noexec,size=16m -v "$assets/$scope_name:/review:ro" \
        "$@" </dev/null 2>/dev/null; printf '%s\n' "$?" >"$scratch/run-status") |
        (ulimit -f 128; /bin/cat >"$scratch/session-output")
    sink=$?
    status=$(cat "$scratch/run-status" 2>/dev/null)
    if [ "$sink" -eq 0 ]; then
        if [ "$status" = 0 ]; then
            case "$scope_name" in
                static-tests) [ "$(cat "$scratch/session-output")" = MR_STATIC_LOCAL_FIXED_CHECKS_OK ];;
                media-tests) [ "$(grep -c '^MEDIA_CASE .*"live_eligible": false, "result": "pass"' "$scratch/session-output")" = 12 ];;
                *) false;;
            esac
            if [ "$?" = 0 ]; then session_result=passed session_reason=fixed_checks_passed
            else session_result=failed session_reason=fixture_assertion_failed; fi
        elif [ "$status" = 1 ]; then session_result=failed session_reason=fixture_assertion_failed; fi
    fi
    session_cleanup || { session_result=blocked; session_reason=cleanup_failed; }
}
session_fixtures() {
    sr=blocked sw=fixture_missing_or_invalid mr=blocked mw=fixture_missing_or_invalid
    static_ok=0 media_ok=0
    verify_scope static-tests 2 <<'STATIC_PINS' && static_ok=1
test_publisher.py b7244bf0170c4746a45bc9cf68f8946eb9904914994f617f53c43642ee91bbc7
test_podman_runtime.py 85142a98bc54f9bac38af881588e815db996ce85b22686d5bcdac2d5d3e3f6b4
STATIC_PINS
    verify_scope media-tests 19 <<'MEDIA_PINS' && media_ok=1
meeting_server.py 0deef64ff6546b0228807983dc253b9c1023c7113da9cd4833384d559f2099d2
meeting_events.py 86721df53d602036706c9e330ecff31e08d77a88cbd08ca376256a1c769c023a
room.py 91da117459fd5f798ae70d259e468295d9b102636f20d13866fbbc0a9e14fc16
signaling.py 401c06d187134a63c76afdc8bccd9a2fc9f9d9cc2a05d45929274799f2d707f0
text_service.py fb8dc1a4103338f91d08c1eb03e927de3b45a673d33efe319fafcffb2523e697
voice_service.py 0ac08a31d38593a3ab36d47990369644379ee519693a1f48e0a916b4501c1b67
video_service.py 3b9831e0905bf0e9f1f32384328be8b285068ae85e95b214badb96fa3b245c71
group_server.py 1a1024c8ff19a5cf92131414c2c832950ab2fc3543fac7bbe9bc8951a6f3c859
test_group.py 801c92c5e7cc6045b3f462335135b57f23aa78929ba7202a30aee1af41386668
multimedia.py c6caad05f0e2b0a88021269c8a844fce364fafa5051bd2c034feaf203194fa96
test_multimedia.py 79f76b04c0cff272928dea088dcf72686d717712dcf34fb0449acaa1afde5513
screen_server.py 1f675331ecf4008890c30776970aa517e0cc3a0bc203941bf1e003a5e2228680
meetup.py c4b0a907a5c1d788badaad099887f5dc5f4988e45b5b1b616193e03c0874b630
group_meetup.py 8bc1cbbc962cf6af6802f2b59d0e15f12762535e3c6ad6f26ef1efa4cb1c9472
cleaner.py e780d16aa1217fda2058e8079e54baa12ad2a122f95eac4efdcb06295db19821
customer_invites.py c5799a43904e3a548730e1ec511d24a1f7913188aab96a544aaa750ccd389e78
mr_streaming_health.py daf49836cf80648d90d715445dbf44e69c8eddddc707db51151585633841cb72
mr_runtime_telemetry.py 6dcde24aa8ff9850eab227aad3f6658c4fba6d07e2b2fd87634f8a122f900faa
media-checks.py 861d50ab4eeb5b261d93f8bfd82b7f448766cee6ce415e6daf72ef7323d2b5be
MEDIA_PINS
    [ "$static_ok$media_ok" != 00 ] || return 0
    verified_asset session.oci.tar 2d237ed9538005769eafbd184dcdab286337c74764eb96a7cd9310b2a7ef30b6 50627072 || return 0
    [ "$static_ok" != 1 ] || sw=podman_failed
    [ "$media_ok" != 1 ] || mw=podman_failed
    driver=overlay
    scratch=$(mktemp -d -- /home/mrjob/.mr-local-session-v1.XXXXXXXXXX) || return 0
    image=sha256:fd4c0f1e8c7c2e104e781be58f791fecaa24d95b0327353218368d318888607a
    if mkdir -m 0700 "$scratch/store" "$scratch/run" "$scratch/tmp" "$scratch/xdg" "$scratch/data" "$scratch/cache" &&
        [ "$(bounded info --format '{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}' 2>/dev/null)" = 'true|v2' ] &&
        command_budget=45 bounded load -i "$assets/session.oci.tar" </dev/null >/dev/null 2>&1 &&
        found=$(bounded image inspect --format '{{.Id}}|{{.Architecture}}' "$image" 2>/dev/null) &&
        { [ "$found" = "$image|amd64" ] || [ "$found" = "${image#sha256:}|amd64" ]; }; then
        if [ "$static_ok" = 1 ]; then
            session_run static-tests --env PYTHONPATH=/opt/microrunner/static-publisher:/review --entrypoint /bin/sh \
                "$image" -ec '/usr/bin/python3 -sB -m unittest -q test_publisher test_podman_runtime.Photo.test_jpeg_receipt_expiry_and_republish test_podman_runtime.Photo.test_rejects_oversize_and_corrupt_jpeg test_podman_runtime.Isolation && printf "%s\n" MR_STATIC_LOCAL_FIXED_CHECKS_OK'
            sr=$session_result sw=$session_reason
        fi
        if [ "$media_ok" = 1 ]; then
            session_run media-tests --entrypoint /usr/bin/python3 "$image" -sB /review/media-checks.py
            mr=$session_result mw=$session_reason
        fi
    fi
    cleanup || { sr=blocked sw=cleanup_failed mr=blocked mw=cleanup_failed; }
    scratch=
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
        report blocked fixture_missing_or_invalid blocked fixture_missing_or_invalid not_packaged fixture_not_packaged blocked fixture_missing_or_invalid blocked fixture_missing_or_invalid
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
    ir=$result iw=$reason
    session_fixtures
    report "$er" "$ew" "$ir" "$iw" not_packaged fixture_not_packaged "$sr" "$sw" "$mr" "$mw"
}
pdf_assets() {
    trusted "$assets/pdf.oci.tar.gz" 0:0:444:1 && trusted "$assets/pdf-runner" 0:0:555:1 || return 1
    [ "$(stat -c %s -- "$assets/pdf.oci.tar.gz")" = 196664739 ] || return 1
    [ "$(stat -c %s -- "$assets/pdf-runner")" -le 16777216 ] || return 1
    printf '%s  %s\n' 3adc7554fdcd29b6077b9a6f263ec4c5a45b777e1bf218187a627076e248e6a4 "$assets/pdf.oci.tar.gz" \
        5edb93a5245555242fbecc9a40c297c31d433fa887d7903c4c2fb6bbf0edcd27 "$assets/pdf-runner" | sha256sum -c >/dev/null
}
pdf_dir() {
    case "$1" in ''|*[!0123456789abcdef]*) return 1;; esac
    [ "${#1}" -eq 16 ] || return 1
    pdfdir=/home/mrjob/.mr-local-pdf-v1.$1
}
pdf_env() {
    /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/bin:/sbin LC_ALL=C HOME="$pdfdir/home" USER=mrjob LOGNAME=mrjob \
        XDG_CONFIG_HOME="$pdfdir/config" XDG_DATA_HOME="$pdfdir/data" XDG_CACHE_HOME="$pdfdir/cache" \
        XDG_RUNTIME_DIR="$pdfdir/xdg" "$@"
}
pdf_inside() {
    phase=$1; pdf_dir "$2" || return 3
    directory "$pdfdir" 10001:10001:700 && [ "$(readlink -f -- "$pdfdir")" = "$pdfdir" ] || return 3
    for child in home config data cache xdg; do directory "$pdfdir/$child" 10001:10001:700 || return 3; done
    cg=$(sed -n 's|^0::\(.*\)$|\1|p' /proc/self/cgroup)
    unit="mr-local-pdf-preload-$2.service"
    [ "$phase" = load ] || unit="mr-word-pdf-check-$2.service"
    [ "$cg" = "/user.slice/user-10001.slice/user@10001.service/app.slice/$unit" ] || return 3
    bounds_tcp=/sys/fs/cgroup$cg
    [ "$(cat "$bounds_tcp/cpu.max")" = '80000 100000' ] &&
        [ "$(cat "$bounds_tcp/pids.max")" = 96 ] &&
        [ "$(cat "$bounds_tcp/memory.swap.max")" = 0 ] || return 3
    case "$phase" in
        load)
            [ "$(cat "$bounds_tcp/memory.max")" = 805306368 ] || return 3;;
        check)
            [ "$(cat "$bounds_tcp/memory.max")" = 536870912 ] || return 3;;
        *) return 3;;
    esac
    graph=$(pdf_env "$P" --remote=false --cgroup-manager=cgroupfs info --format '{{.Store.GraphRoot}}|{{.Host.Security.Rootless}}') || return 3
    [ "$graph" = "$pdfdir/data/containers/storage|true" ] || return 3
    if [ "$phase" = load ]; then
        pdf_env "$P" --remote=false --cgroup-manager=cgroupfs load -i "$assets/pdf.oci.tar.gz" >/dev/null
    else
        out=$(pdf_env "$assets/pdf-runner" qualify word-to-pdf) || return 3
        exact='{"schema":1,"runtime":"linux-podman","service":"word-to-pdf","fixture":"word-pdf-pinned-v1","image":"sha256:b7228c8573814f86d94e2e3f51553735021295d95d840157246c1891490f4028","state":"fixture_passed","fixture_passed":true,"qualified":false,"reason":"review_only"}'
        [ "$out" = "$exact" ] || return 3
        containers=$(pdf_env "$P" --remote=false --cgroup-manager=cgroupfs ps -aq) || return 3
        [ -z "$containers" ]
    fi
}
pdf_remove() {
    case "$pdfdir" in /home/mrjob/.mr-local-pdf-v1.????????????????) ;; *) return 1;; esac
    directory "$pdfdir" 10001:10001:700 && [ "$(readlink -f -- "$pdfdir")" = "$pdfdir" ] || return 1
    if [ -d "$pdfdir/data/containers" ]; then
        pdf_env /usr/bin/timeout -k 2 20 "$P" --remote=false --cgroup-manager=cgroupfs unshare \
            /bin/rm -rf -- "$pdfdir" >/dev/null 2>&1 || :
    fi
    /bin/rm -rf -- "$pdfdir" >/dev/null 2>&1 || return 1
    [ ! -e "$pdfdir" ] && [ ! -L "$pdfdir" ]
}
pdf_test() {
    p_result=blocked p_reason=fixture_missing_or_invalid
    pdf_assets || return 0
    p_reason=podman_failed
    pdf_dir "$1" && mkdir -m 0700 -- "$pdfdir" || return 0
    trap '[ -z "$pdfdir" ] || pdf_remove' 0
    trap 'exit 2' HUP INT TERM
    if mkdir -m 0700 -- "$pdfdir/home" "$pdfdir/config" "$pdfdir/data" "$pdfdir/cache" "$pdfdir/xdg" &&
        env_clean /usr/bin/systemd-run --user --quiet --wait --pipe --collect \
            --unit="mr-local-pdf-preload-$1.service" --property=CPUQuota=80% --property=MemoryMax=768M \
            --property=MemorySwapMax=0 --property=TasksMax=96 --property=RuntimeMaxSec=300s \
            --property=TimeoutStopSec=5s "$self" --pdf-load "$1" </dev/null >/dev/null 2>&1 &&
        env_clean /usr/bin/systemd-run --user --quiet --wait --pipe --collect \
            --unit="mr-word-pdf-check-$1.service" --property=CPUQuota=80% --property=MemoryMax=512M \
            --property=MemorySwapMax=0 --property=TasksMax=96 --property=RuntimeMaxSec=65s \
            --property=TimeoutStopSec=5s "$self" --pdf-check "$1" </dev/null >/dev/null 2>&1; then
        p_result=passed p_reason=exact_output_match
    fi
    pdf_remove || { p_result=blocked; p_reason=cleanup_failed; }
    pdfdir=
    trap - 0 HUP INT TERM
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
            if [ "${#output}" -le 2048 ] && [ -n "$output" ]; then
                pdf_test "$token"
                printf '%s\n' "$output" | sed 's/"result":"not_packaged","reason":"fixture_not_packaged"/"result":"'"$p_result"'","reason":"'"$p_reason"'"/'
            else unavailable; fi
        else unavailable; fi
        ;;
    1:--inside) identity && inner || unavailable;;
    2:--pdf-load) identity && pdf_inside load "$2";;
    2:--pdf-check) identity && pdf_inside check "$2";;
    *) unavailable;;
esac
