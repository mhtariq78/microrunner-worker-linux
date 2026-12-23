#!/usr/bin/env bash
# Physical Debian root console only. A receiving plan for one previously
# reviewed archive; no code is executed before certificate and archive digests
# are verified. No service is started or restarted.
set -euo pipefail
umask 077
if [[ $EUID -ne 0 || $# -ne 6 ]];then
  echo 'Usage as authorized local root: receive-worker-review-bundle.sh HOST PORT TOKEN CERT_SHA256 ARCHIVE_SHA256 MANIFEST_SHA256' >&2
  exit 2
fi
host=$1 port=$2 token=$3 certsha=$4 archivesha=$5 manifestsha=$6
[[ $host =~ ^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)[0-9.]+$ ]]
[[ $port =~ ^[0-9]{1,5}$ ]] && (( 10#$port > 0 && 10#$port <= 65535 ))
[[ $token =~ ^[a-f0-9]{48}$ ]]
[[ $certsha =~ ^[a-f0-9]{64}$ && $archivesha =~ ^[a-f0-9]{64}$ && $manifestsha =~ ^[a-f0-9]{64}$ ]]
for command in timeout openssl curl sha256sum tar python3;do command -v "$command" >/dev/null;done
stage=$(mktemp -d /root/mr-worker-ui-review.XXXXXXXX)
# The first connection retrieves a public certificate only. It is not
# trusted for any download until its independent physical-console pin matches.
timeout 10 openssl s_client -connect "$host:$port" -showcerts </dev/null >"$stage/peer.txt" 2>/dev/null || true
openssl x509 -in "$stage/peer.txt" -out "$stage/ca.pem"
test "$(openssl x509 -in "$stage/ca.pem" -outform DER|sha256sum|cut -d' ' -f1)" = "$certsha"
# Normal TLS verification, exact IP SAN, no insecure flag and trust only for
# this request. The peer-limited invitation expires on the Windows host.
curl --cacert "$stage/ca.pem" --fail --silent --show-error --connect-timeout 5 --max-time 45   --output "$stage/bundle.tar.gz" "https://$host:$port/$token/bundle"
test "$(sha256sum "$stage/bundle.tar.gz"|cut -d' ' -f1)" = "$archivesha"
mkdir -m 0755 "$stage/source"
tar --no-same-owner --no-same-permissions -xzf "$stage/bundle.tar.gz" -C "$stage/source"
find "$stage/source" -type d -exec chmod 755 {} +
find "$stage/source" -type f -exec chmod 644 {} +
cd "$stage/source"
test "$(sha256sum SHA256SUMS|cut -d' ' -f1)" = "$manifestsha"
sha256sum -c SHA256SUMS >/dev/null
printf 'VERIFIED_WORKER_REVIEW_SOURCE=%s\n' "$stage/source"
python3 -B deployment-tools/preflight_debian_shared_ui.py --bundle "$stage/source" --manifest-sha256 "$manifestsha"
