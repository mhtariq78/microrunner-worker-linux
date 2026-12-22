#!/bin/bash
# One bounded local maintenance run; never enables customer-job dispatch.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
base=/opt/microrunner/png-runtime-review
[[ $EUID == 0 && $(realpath "$base") == "$base" && $(stat -c '%u:%g:%a' "$base") == 0:0:755 ]]
cd "$base"
for x in SHA256SUMS debian-png-subid-plan.py verify-debian-png-native-runtime.sh verify-debian-native-agreements.py image-reducer-linux-amd64.oci.tar fixture.png; do
  [[ -f $x && ! -L $x && $(stat -c '%u:%g:%a' "$x") == 0:0:644 ]]
done
# The staged bundle is independently pinned by the offline installer. The
# manifest contains the exact helpers/image/input, not authority material.
sha256sum --strict -c SHA256SUMS
set +e
/usr/bin/python3 -I -B "$base/debian-png-subid-plan.py"
plan_rc=$?
if [[ $plan_rc == 0 ]]; then
  /usr/bin/python3 -I -B "$base/debian-png-subid-plan.py" --apply
  map_rc=$?
else
  map_rc=$plan_rc
fi
if [[ $map_rc == 0 ]]; then
  /bin/bash "$base/verify-debian-png-native-runtime.sh"
  runtime_rc=$?
else
  runtime_rc=125
fi
# The existing broker enforces the local native admin identity. Do not read
# enrollment secrets and do not write agreements. Run separately even if
# runtime setup failed so each real blocker has its own result.
timeout 20 runuser -u mr-admin -- /usr/bin/python3 -I -B "$base/verify-debian-native-agreements.py"
agreements_rc=$?
set -e
echo "PNG_NATIVE_REVIEW_RESULT map=$map_rc runtime=$runtime_rc agreements=$agreements_rc"
[[ $(systemctl is-enabled microrunner-debian-batch.service 2>/dev/null || :) == disabled ]] && ! systemctl is-active --quiet microrunner-debian-batch.service
[[ ! -e /etc/microrunner/worker-batch-trust.json && ! -L /etc/microrunner/worker-batch-trust.json ]]
[[ ! -e /etc/microrunner/worker-batch-grants && ! -L /etc/microrunner/worker-batch-grants ]]
[[ $map_rc == 0 && $runtime_rc == 0 && $agreements_rc == 0 ]]
