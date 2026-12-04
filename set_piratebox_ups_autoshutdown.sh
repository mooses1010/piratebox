#!/bin/bash
#
# Operator control for the UPS low-battery graceful shutdown
# (piratebox_ups_shutdown.py, docs/POWER-UPS-DESIGN.md §13).
#
#   sudo set_piratebox_ups_autoshutdown.sh status
#   sudo set_piratebox_ups_autoshutdown.sh disabled|dry-run|enabled
#   sudo set_piratebox_ups_autoshutdown.sh test-shutdown
#
# Mode changes rewrite only the `mode=` line of
# /etc/piratebox/ups-autoshutdown.conf (atomic, other lines kept), then
# run one status tick so the new state is published immediately.
#
# test-shutdown powers PirateBox OFF NOW through the exact production
# path (inside piratebox-status.service, same sandbox, same event log,
# same `systemctl --no-block poweroff`), regardless of mode or voltage.
# It asks for confirmation. Afterwards the Pi stays halted - the HAT does
# not cut or restore power - so switch the HAT off and on to boot again.
#
# Deliberately NOT in any sudoers grant: changing protection or powering
# off is an operator decision. Installed root:root 0755 by
# setup_piratebox_ups.sh.
set -euo pipefail

CONF_DIR="/etc/piratebox"
CONF="$CONF_DIR/ups-autoshutdown.conf"
TEST_REQUEST="/run/piratebox/ups-autoshutdown-test"
STATUS_JSON="/run/piratebox/status.json"

usage() {
    echo "Usage: sudo $0 {status|disabled|dry-run|enabled|test-shutdown}" >&2
    exit 1
}
[ "$#" -eq 1 ] || usage
ACTION="$1"

show_status() {
    echo "Config: $CONF"
    if [ -r "$CONF" ]; then
        grep -E '^\s*(mode|threshold_v|floor_v|sustain_samples)\s*=' "$CONF" | sed 's/^/  /' || true
    else
        echo "  (missing - treated as disabled)"
    fi
    echo "Live (status.json):"
    python3 - "$STATUS_JSON" <<'PY' || echo "  (status.json unreadable)"
import json, sys, time
d = json.load(open(sys.argv[1]))
u = d.get("ups") or {}
a = u.get("autoshutdown")
age = int(time.time() - d.get("generated_at", 0))
print(f"  snapshot age: {age}s   ups.monitor: {u.get('monitor')}   "
      f"battery: {(u.get('measured') or {}).get('battery_voltage_v')} V   flow: {(u.get('inferred') or {}).get('flow')}")
if not isinstance(a, dict):
    print("  autoshutdown: not published (old piratebox_ups.py installed?)")
else:
    print(f"  autoshutdown: mode={a.get('mode')} state={a.get('state')} dry_run={a.get('dry_run')} "
          f"threshold={a.get('threshold_v')} V floor={a.get('floor_v')} V")
    for k in ("note", "config_error", "pending_since", "triggered_at", "boot_grace_remaining_s"):
        if a.get(k) is not None:
            print(f"    {k}: {a.get(k)}")
PY
}

case "$ACTION" in
    status)
        show_status
        ;;
    disabled|dry-run|enabled)
        [ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
        mkdir -p "$CONF_DIR"
        TMP=$(mktemp "$CONF_DIR/.ups-autoshutdown.conf.XXXXXX")
        if [ -f "$CONF" ] && grep -qE '^\s*mode\s*=' "$CONF"; then
            sed -E "s/^\s*mode\s*=.*/mode=$ACTION/" "$CONF" > "$TMP"
        else
            { [ -f "$CONF" ] && cat "$CONF"; echo "mode=$ACTION"; } > "$TMP"
        fi
        chown root:root "$TMP"
        chmod 0644 "$TMP"
        mv -f "$TMP" "$CONF"
        echo "$(date '+%Y-%m-%d %H:%M:%S') - UPS autoshutdown mode set to: $ACTION"
        systemctl start piratebox-status.service
        show_status
        ;;
    test-shutdown)
        [ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
        echo "This POWERS OFF PirateBox now, through the real autoshutdown path."
        echo "The Pi stays halted afterwards: switch the UPS HAT off and on to boot it."
        read -r -p "Type 'shutdown' to continue: " answer
        [ "$answer" = "shutdown" ] || { echo "Cancelled."; exit 1; }
        mkdir -p "$(dirname "$TEST_REQUEST")"
        date +%s > "$TEST_REQUEST"
        echo "Test request written; running one status tick..."
        systemctl start piratebox-status.service
        echo "If PirateBox is still running in 30 s, the request failed - see"
        echo "'journalctl -u piratebox-status -n 20' and 'sudo $0 status'."
        ;;
    *)
        usage
        ;;
esac
