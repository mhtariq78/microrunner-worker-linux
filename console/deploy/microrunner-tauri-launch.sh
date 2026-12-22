#!/bin/bash
set -euo pipefail

# Invoked by microrunner-tauri-ui.service as the dedicated console account.
test "$(id -un)" = mr-worker-ui
test "$(id -u)" -ne 0
[[ $# -eq 0 || ( $# -eq 1 && ( $1 == --kiosk || $1 == --fullscreen ) ) ]] || exit 64
umask 077
export LANG=C.UTF-8 XDG_CONFIG_HOME="$HOME/.config"
export GDK_BACKEND=x11 LIBGL_ALWAYS_SOFTWARE=1
exec /usr/bin/dbus-run-session -- /usr/bin/startx \
    /opt/microrunner/tauri-ui-v1/microrunner-linux-desktop "$@" -- \
    /usr/lib/xorg/Xorg :0 vt7 -keeptty -nolisten tcp
