#!/bin/sh
# Build a content-pinned offline fixture package; never installs it.
set -efu
umask 022
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/bin:/sbin
die(){ printf '%s\n' "$*" >&2; exit 2; }
[ "$#" = 4 ] || die 'usage: build-local-fixtures-deb.sh REVIEWED_ARTIFACTS_ROOT STATIC_PDF_RUNNER EXPECTED_RUNNER_SHA256 /absolute/new-output.deb'
reviewed=$1 pdf_runner=$2 pdf_runner_sha=$3 out=$4
[ "$pdf_runner_sha" = 5edb93a5245555242fbecc9a40c297c31d433fa887d7903c4c2fb6bbf0edcd27 ] || die 'PDF runner digest does not match the fixture contract'
case "$reviewed" in /*) ;; *) die 'use an absolute existing input-artifact root';; esac
[ "$(readlink -f -- "$reviewed")" = "$reviewed" ] || die 'artifact root must not be a symlink'
case "$out" in /*.deb) ;; *) die 'absolute .deb output required';; esac
[ -d "$(dirname -- "$out")" ] && [ ! -e "$out" ] && [ ! -L "$out" ] || die 'output must not exist'
source_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' 0; trap 'exit 2' HUP INT TERM
pkg="$tmp/pkg"; assets="$pkg/usr/share/microrunner/podman-local-fixtures-v1"
install -d -m 0755 "$pkg/DEBIAN" "$pkg/usr/libexec" "$assets"
pinned(){
    [ -f "$1" ] && [ ! -L "$1" ] || die "not a regular fixture: $3"
    [ "$(stat -c %s -- "$1")" -le "${4-2097152}" ] || die "oversized fixture: $3"
    install -m "${5-0444}" -- "$1" "$assets/$3"
    actual=$(sha256sum -- "$assets/$3")
    [ "${actual%% *}" = "$2" ] || die "fixture SHA-256 mismatch: $3"
}
pinned "$reviewed/Linux-Worker-Data-Excel-Podman-Review/release-stage/microrunner-data-to-excel-linux-amd64.oci.tar" 76d35cf33d6ca108fd320fa331fd91d7a0b132478226ee4b68bd246a40014030 excel.oci.tar
pinned "$reviewed/Worker-Linux-Image-Reducer-Review/release-stage/fixture.png" a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254 fixture.png
pinned "$reviewed/Worker-Linux-Image-Reducer-Review/release-stage/image-reducer-linux-amd64.oci.tar" 6db8b7d3aa6f91c4fd9c342130854a55d805304f9cc9ece40b6e9efe47536a04 png.oci.tar
pinned "$reviewed/WordPDF-Small-Image-Review-20261213/wordpdf-nogui-v1-review.tar.gz" 3adc7554fdcd29b6077b9a6f263ec4c5a45b777e1bf218187a627076e248e6a4 pdf.oci.tar.gz 196664739
pinned "$pdf_runner" "$pdf_runner_sha" pdf-runner 16777216 0555
if readelf -lW -- "$assets/pdf-runner" | grep -Eq '^[[:space:]]*INTERP[[:space:]]'; then die 'PDF helper must be static'; fi
pinned "$reviewed/TaskRunner-Static-Podman-Review/review-artifacts/static-publisher-debian13-amd64-fd4c0f1.oci.tar" 2d237ed9538005769eafbd184dcdab286337c74764eb96a7cd9310b2a7ef30b6 session.oci.tar 50627072
install -d -m 0755 "$assets/static-tests" "$assets/media-tests"
pinned "$reviewed/TaskRunner-Static-Podman-Review/deploy/debian/static-publisher/test_publisher.py" b7244bf0170c4746a45bc9cf68f8946eb9904914994f617f53c43642ee91bbc7 static-tests/test_publisher.py
pinned "$reviewed/TaskRunner-Static-Podman-Review/deploy/debian/static-publisher/podman-review/test_podman_runtime.py" 85142a98bc54f9bac38af881588e815db996ce85b22686d5bcdac2d5d3e3f6b4 static-tests/test_podman_runtime.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-meeting/meeting_server.py" 0deef64ff6546b0228807983dc253b9c1023c7113da9cd4833384d559f2099d2 media-tests/meeting_server.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-meeting/meeting_events.py" 86721df53d602036706c9e330ecff31e08d77a88cbd08ca376256a1c769c023a media-tests/meeting_events.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-meeting/room.py" 91da117459fd5f798ae70d259e468295d9b102636f20d13866fbbc0a9e14fc16 media-tests/room.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-meeting/signaling.py" 401c06d187134a63c76afdc8bccd9a2fc9f9d9cc2a05d45929274799f2d707f0 media-tests/signaling.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-meeting/text_service.py" fb8dc1a4103338f91d08c1eb03e927de3b45a673d33efe319fafcffb2523e697 media-tests/text_service.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-meeting/voice_service.py" 0ac08a31d38593a3ab36d47990369644379ee519693a1f48e0a916b4501c1b67 media-tests/voice_service.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-meeting/video_service.py" 3b9831e0905bf0e9f1f32384328be8b285068ae85e95b214badb96fa3b245c71 media-tests/video_service.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-group/group_server.py" 1a1024c8ff19a5cf92131414c2c832950ab2fc3543fac7bbe9bc8951a6f3c859 media-tests/group_server.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-group/test_group.py" 801c92c5e7cc6045b3f462335135b57f23aa78929ba7202a30aee1af41386668 media-tests/test_group.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-multimedia/multimedia.py" c6caad05f0e2b0a88021269c8a844fce364fafa5051bd2c034feaf203194fa96 media-tests/multimedia.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-multimedia/test_multimedia.py" 79f76b04c0cff272928dea088dcf72686d717712dcf34fb0449acaa1afde5513 media-tests/test_multimedia.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-screen-share/screen_server.py" 1f675331ecf4008890c30776970aa517e0cc3a0bc203941bf1e003a5e2228680 media-tests/screen_server.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-meetup/meetup.py" c4b0a907a5c1d788badaad099887f5dc5f4988e45b5b1b616193e03c0874b630 media-tests/meetup.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-group/group_meetup.py" 8bc1cbbc962cf6af6802f2b59d0e15f12762535e3c6ad6f26ef1efa4cb1c9472 media-tests/group_meetup.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-session-cleaner/cleaner.py" e780d16aa1217fda2058e8079e54baa12ad2a122f95eac4efdcb06295db19821 media-tests/cleaner.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-live/taskrunner-customer-live/customer_invites.py" c5799a43904e3a548730e1ec511d24a1f7913188aab96a544aaa750ccd389e78 media-tests/customer_invites.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-current/taskrunner-access/mr_streaming_health.py" daf49836cf80648d90d715445dbf44e69c8eddddc707db51151585633841cb72 media-tests/mr_streaming_health.py
pinned "$reviewed/TaskRunner-Home-Podman-Services-Integration/deploy/vps-current/taskrunner-access/mr_runtime_telemetry.py" 6dcde24aa8ff9850eab227aad3f6658c4fba6d07e2b2fd87634f8a122f900faa media-tests/mr_runtime_telemetry.py
pinned "$source_dir/../../tools/podman-qualification-batch/media-checks.py" 861d50ab4eeb5b261d93f8bfd82b7f448766cee6ce415e6daf72ef7323d2b5be media-tests/media-checks.py
pinned "$source_dir/../fixtures/data-excel-v1/input.json" 96c7e3111ff5f121a52a3bc0c7a77bb1b6313a55ed194ede66f1f8d9f5d0eb2d excel.json
p="$pkg/usr/libexec/microrunner-podman-local-batch"
install -m 0555 -- "$source_dir/microrunner-podman-local-batch.sh" "$p"
sh -n "$p"
cat >"$pkg/DEBIAN/control" <<'CONTROL'
Package: microrunner-podman-local-fixtures
Version: 1.1.1
Architecture: amd64
Maintainer: MicroRunner maintainers
Section: utils
Priority: optional
Depends: podman, crun, systemd (>= 257), coreutils, sed
Description: Offline synthetic MicroRunner Podman qualification fixtures
 Installs a fixed launcher and offline fixtures for XLSX, PNG, Word-to-PDF,
 local Static Hosting and synthetic media signaling/control.
 Creates no accounts, persistent units, enrollments or network endpoints.
CONTROL
# Normalize package timestamps; no maintainer scripts or automatic service startup.
export SOURCE_DATE_EPOCH=1797552000
find "$pkg" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
dpkg-deb --threads-max=2 -Zgzip -z1 --root-owner-group --build "$pkg" "$tmp/release.deb" >/dev/null
( set -C; cat "$tmp/release.deb" >"$out" ) || die 'could not create package exclusively'
sha256sum -- "$p" "$out"
