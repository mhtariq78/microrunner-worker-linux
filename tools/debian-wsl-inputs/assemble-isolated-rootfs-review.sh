#!/bin/sh
# Run only inside a fresh private mount/net/PID namespace. Never imports or boots WSL.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
test "$#" = 3 && test "$(id -u)" = 0
test "$(readlink /proc/self/ns/mnt)" != "$1"
test "$(readlink /proc/self/ns/net)" != "$2"
test "$(readlink /proc/self/ns/pid)" != "$3"
test "$(awk -F: 'NR>2 {gsub(/ /,"",$1);print $1}' /proc/net/dev)" = lo
awk '/MemAvailable:/{seen=1; if ($2<2000000) exit 1} END{if(!seen)exit 1}' /proc/meminfo
mount -t tmpfs -o size=900m,mode=0700,nodev,nosuid,noswap tmpfs /tmp
grep -Eq ' /tmp tmpfs .*noswap' /proc/mounts
echo DEBIAN_ASSEMBLY_ISOLATED_NETWORK_AND_TMPFS_VERIFIED

d=/mnt/g/MicroRunner-Builds/Debian13-WSL-Portable-Runtime-Review
bundle="$d/MicroRunner-Debian13-AMD64-WSL-Runtime-Inputs-Review.tar.gz"
candidate="$d/debian-13-amd64-microrunner-wsl-rootfs-review.tar.gz.candidate"
finished="$d/debian-13-amd64-microrunner-wsl-rootfs-review.tar.gz"
[ ! -e "$candidate" ] && [ ! -e "$finished" ]
printf '%s  %s\n' 889c3a6c827fbd8835f3d400d039247dcb93c2daacd867381dffb7ea526c7835 "$bundle" | sha256sum -c
mkdir -m 0755 /tmp/inputs /tmp/root
tar --numeric-owner -xzf "$bundle" -C /tmp/inputs
(cd /tmp/inputs && sha256sum -c SHA256SUMS > /tmp/mr-input-checksums)
tail -3 /tmp/mr-input-checksums
base=/tmp/inputs/base/debian-13.8-amd64-rootfs.tar.gz
python3 "$d/verify-rootfs-review.py" "$base" base
r=/tmp/root
tar --numeric-owner --same-owner --same-permissions --xattrs -xzf "$base" -C "$r"
for s in etc usr usr/sbin usr/local var var/lib var/lib/dpkg tmp proc dev home; do
    test -d "$r/$s" && test ! -L "$r/$s"
done
test -f "$r/usr/bin/setpriv" && test ! -L "$r/usr/bin/setpriv"
test ! -e "$r/usr/sbin/policy-rc.d" && test ! -L "$r/usr/sbin/policy-rc.d"
printf '%s\n' '#!/bin/sh' 'exit 101' > "$r/usr/sbin/policy-rc.d"
chmod 0555 "$r/usr/sbin/policy-rc.d"
mkdir -m 0755 "$r/tmp/mr-packages"
mount --bind /tmp/inputs/packages "$r/tmp/mr-packages"
mount -o remount,bind,ro,nodev,nosuid,noexec "$r/tmp/mr-packages"
mount -t proc -o nodev,nosuid,noexec,hidepid=2 proc "$r/proc"
mount -t tmpfs -o size=2m,mode=0755,nosuid,noswap tmpfs "$r/dev"
for s in null zero random urandom; do
    touch "$r/dev/$s"
    mount --bind "/dev/$s" "$r/dev/$s"
done
mkdir -m 0755 "$r/dev/pts"
ln -s /proc/self/fd "$r/dev/fd"
ln -s fd/0 "$r/dev/stdin"
ln -s fd/1 "$r/dev/stdout"
ln -s fd/2 "$r/dev/stderr"

# Enter the guest tree and then drop all unnecessary capabilities, including SYS_CHROOT.
inroot() {
    chroot "$r" /usr/bin/setpriv --no-new-privs \
      --bounding-set=-all,+chown,+dac_override,+fowner,+fsetid,+setgid,+setuid,+kill,+setfcap \
      /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root \
      LC_ALL=C DEBIAN_FRONTEND=noninteractive "$@"
}
mkdir -m 0755 "$r/tmp/mr-empty-sources"
touch "$r/tmp/mr-empty-sources.list"
inroot /bin/sh -eu -c '
    set -- /tmp/mr-packages/*.deb
    [ "$#" = 67 ]
    apt_local() {
        /usr/bin/apt-get --no-install-recommends -o Dpkg::Use-Pty=0 \
          -o Dir::Etc::sourcelist=/tmp/mr-empty-sources.list -o Dir::Etc::sourceparts=/tmp/mr-empty-sources \
          -o Acquire::Retries=0 -o APT::Get::AllowUnauthenticated=false "$@"
    }
    uris=$(apt_local --print-uris -y install "$@")
    printf "%s\n" "$uris" | awk "\$0 ~ /^\047/ && \$0 !~ /^\047(file:)?\/tmp\/mr-packages\// {bad=1} END{exit bad}"
    [ "$(awk -F: "NR>2 {gsub(/ /,\"\",\$1);print \$1}" /proc/net/dev)" = lo ]
    apt_local -y install "$@"
'
rm -f "$r/tmp/mr-empty-sources.list"
rmdir "$r/tmp/mr-empty-sources"
printf '%s\n' DEBIAN_OFFLINE_CLOSURE_CONFIGURED_IN_DISPOSABLE_ROOT

inroot /bin/sh -eu -c '
    ! getent passwd 10001
    ! getent group 10001
    test ! -s /etc/subuid
    test ! -s /etc/subgid
    groupadd -g 10001 mrjob
    useradd -u 10001 -g 10001 -M -d /home/mrjob -s /usr/sbin/nologin \
        -K SUB_UID_COUNT=0 -K SUB_GID_COUNT=0 mrjob
    passwd -l root
'
install -d -m 0700 "$r/home/mrjob"
chown +10001:+10001 "$r/home/mrjob"
printf '%s\n' mrjob:100000:65536 > "$r/etc/subuid"
printf '%s\n' mrjob:100000:65536 > "$r/etc/subgid"
chmod 0644 "$r/etc/subuid" "$r/etc/subgid"
install -d -o 0 -g 0 -m 0755 "$r/usr/local/libexec" "$r/usr/share/microrunner"
install -o 0 -g 0 -m 0555 /tmp/inputs/runner/microrunner-podman "$r/usr/local/libexec/microrunner-podman"
cat > "$r/etc/wsl.conf" <<'WSL'
[boot]
systemd=true

[user]
default=mrjob

[automount]
enabled=false

[interop]
enabled=false
appendWindowsPath=false
WSL
cat > "$r/usr/share/microrunner/review-status" <<'STATE'
state=static-packaging-only
runtime_qualified=false
service_qualified=false
network_listener=false
STATE
install -d -o 0 -g 0 -m 0755 "$r/etc/systemd/system" "$r/etc/systemd/user"
for scope in system user; do
    for unit in podman.socket podman.service podman-auto-update.timer podman-auto-update.service podman-restart.service; do
        p="$r/etc/systemd/$scope/$unit"
        test ! -e "$p" || test -L "$p"
        ln -sfn /dev/null "$p"
    done
done
for unit in netavark-dhcp-proxy.service netavark-dhcp-proxy.socket netavark-firewalld-reload.service; do
    ln -sfn /dev/null "$r/etc/systemd/system/$unit"
    for target in default.target sockets.target firewalld.service; do
        p="$r/etc/systemd/system/$target.wants/$unit"
        test ! -e "$p" || test -L "$p"
        if test -L "$p"; then rm -f "$p"; fi
    done
done
for unit in gpg-agent.service gpg-agent.socket gpg-agent-browser.socket gpg-agent-extra.socket gpg-agent-ssh.socket keyboxd.service keyboxd.socket dirmngr.service dirmngr.socket; do
    ln -sfn /dev/null "$r/etc/systemd/user/$unit"
    p="$r/etc/systemd/user/sockets.target.wants/$unit"
    test ! -e "$p" || test -L "$p"
    if test -L "$p"; then rm -f "$p"; fi
done
# Clear just the package-helper state markers for the explicitly masked units.
for unit in netavark-dhcp-proxy.service netavark-dhcp-proxy.socket netavark-firewalld-reload.service gpg-agent.socket gpg-agent-browser.socket gpg-agent-extra.socket gpg-agent-ssh.socket keyboxd.socket dirmngr.socket; do
    for state in deb-systemd-helper-enabled deb-systemd-user-helper-enabled; do
        for p in "$r/var/lib/systemd/$state/"*.wants/"$unit"; do
            if test -f "$p" && test ! -L "$p"; then rm -f "$p"; fi
        done
    done
done
cat > "$r/etc/systemd/system/microrunner-local-probe.service" <<'UNIT'
[Unit]
Description=MicroRunner local Podman capability review (no dispatch)
ConditionFileIsExecutable=/usr/local/libexec/microrunner-podman

[Service]
Type=oneshot
User=mrjob
Group=mrjob
Environment=HOME=/home/mrjob
Environment=XDG_RUNTIME_DIR=/run/microrunner-podman-review
RuntimeDirectory=microrunner-podman-review
RuntimeDirectoryMode=0700
Delegate=cpu memory pids
CPUQuota=80%
MemoryMax=256M
MemorySwapMax=0
TasksMax=96
TimeoutStartSec=15s
ExecStart=/usr/local/libexec/microrunner-podman probe
UNIT
# Intentionally no Install section, wants/ symlink, login, network listener or credentials.
test ! -L "$r/etc/machine-id"
printf '' > "$r/etc/machine-id"
if test -d "$r/var/lib/dbus" && test ! -L "$r/var/lib/dbus"; then
    rm -f "$r/var/lib/dbus/machine-id"
    ln -s /etc/machine-id "$r/var/lib/dbus/machine-id"
fi
rm -f "$r/var/lib/systemd/random-seed"
for unit in systemd-networkd.service systemd-networkd.socket systemd-networkd-wait-online.service; do
    p="$r/etc/systemd/system/$unit"
    test ! -e "$p" || test -L "$p"
    ln -sfn /dev/null "$p"
done
printf 'package\tversion\tarchitecture\n' > "$r/usr/share/microrunner/verified-runtime-packages.tsv"
python3 - "$r" /tmp/inputs/package-lock.tsv <<'VERIFY_PACKAGES'
import csv,pathlib,subprocess,sys
r=pathlib.Path(sys.argv[1])
lock=list(csv.DictReader(open(sys.argv[2]),delimiter='\t'))
assert len(lock)==67
installed={}
status=(r/'var/lib/dpkg/status').read_text()
for item in status.split('\n\n'):
    fields=dict(tuple(l.split(': ',1)) for l in item.splitlines() if l and not l.startswith(' ') and ': ' in l)
    if fields.get('Status')=='install ok installed':
        installed[(fields['Package'],fields['Architecture'])]=fields['Version']
lines=[]
for row in lock:
    key=row['package'],row['architecture']
    assert installed[key]==row['version'],key
    lines.append('\t'.join((row['package'],row['version'],row['architecture'])))
with (r/'usr/share/microrunner/verified-runtime-packages.tsv').open('a') as f:
    f.write('\n'.join(lines)+'\n')
for inappropriate in ('openssh-server','docker.io','docker-ce','kubelet'):
    assert not any(name==inappropriate for name,_ in installed)
print('DEBIAN_INSTALLED_67_SIGNED_VERSION_PINS_VERIFIED')
VERIFY_PACKAGES
inroot /usr/bin/podman --version
inroot /usr/bin/conmon --version
inroot /usr/bin/crun --version
inroot /usr/local/libexec/microrunner-podman --version
inroot /usr/bin/systemd-analyze verify --man=no /etc/systemd/system/microrunner-local-probe.service >/tmp/mr-unit-verify.log 2>&1 || { cat /tmp/mr-unit-verify.log; exit 1; }
test ! -s /tmp/mr-unit-verify.log || { cat /tmp/mr-unit-verify.log; exit 1; }
printf '%s\n' DEBIAN_SYSTEMD_UNIT_STATICALLY_VERIFIED_NOT_BOOTED

rm -f "$r/usr/sbin/policy-rc.d" "$r/var/log/apt/history.log" "$r/var/log/apt/term.log" "$r/var/log/dpkg.log"
for s in urandom random zero null; do umount "$r/dev/$s"; done
umount "$r/dev"
umount "$r/proc"
umount "$r/tmp/mr-packages"
rmdir "$r/tmp/mr-packages"
test "$(stat -c '%u:%g:%a' "$r/usr/bin/newuidmap")" = 0:0:4755
test "$(stat -c '%u:%g:%a' "$r/usr/bin/newgidmap")" = 0:0:4755
for f in /proc/[0-9]*/root; do
    p=$(readlink "$f" 2>/dev/null || :)
    test "$p" != "$r"
done
tar --one-file-system --numeric-owner --xattrs --acls -C "$r" -czf "$candidate" .
python3 "$d/verify-rootfs-review.py" "$candidate" assembled
mv -n "$candidate" "$finished"
test ! -e "$candidate"
sha256sum "$finished"
wc -c "$finished"
printf '%s\n' BUNDLED_DEBIAN_ROOTFS_STATICALLY_READY_NOT_IMPORTED
