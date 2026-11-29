#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
umask 077
mkdir -p "$XDG_RUNTIME_DIR" "$HOME/.config" "$HOME/.local/share" "$HOME/.cache"
chmod 700 "$XDG_RUNTIME_DIR"
unset WAYLAND_DISPLAY
# All podman exec commands use this same fixed, private bus address.
dbus-daemon --session --address="$DBUS_SESSION_BUS_ADDRESS" --fork --nopidfile
capsule-runtime register
python3 /usr/local/lib/cad-capsule/window_health.py >"$XDG_RUNTIME_DIR/window-health.log" 2>&1 &
health_pid=$!
touch "$XDG_RUNTIME_DIR/ready"
shutdown() {
    kill "$health_pid" 2>/dev/null || true
    wait "$health_pid" 2>/dev/null || true
    wineserver -k || true
    exit 0
}
trap shutdown TERM INT
while true; do
    sleep 3600 &
    wait "$!" || true
done
