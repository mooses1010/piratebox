#!/bin/bash
#
# The safe shutdown: panel menu, farewell, last stage, admin page (docs/SAFE-SHUTDOWN.md).
# Run as root:
#
#   sudo bash tools/install_safe_shutdown.sh install       restarts three services, one after the
#                                                          other: old button, LCD, OLED
#   sudo bash tools/install_safe_shutdown.sh undo FOLDER   puts the previous programs back
#
# Nothing is shut down or restarted but these services. If anything fails, the
# previous programs return by themselves. Never touched: the automatic low-battery
# shutdown and its limits, permissions (sudoers), the UPS's controller, the touch
# input service and its approval, GPIO and wiring, ESP32, settings, progress.

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash tools/install_safe_shutdown.sh ${1:-install}" >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN=/usr/local/bin
UNITS=/etc/systemd/system
HOOK=/usr/lib/systemd/system-shutdown/piratebox
CONF=/etc/piratebox/shutdown.conf
KEPT=/var/lib/piratebox-oled
REPORT=/run/piratebox-sensors/oled-flair.json
NEW=(piratebox_shutdown.py)
OLD=(piratebox_button_daemon.py piratebox_power_journal.py piratebox_touch.py piratebox_lcd.py piratebox_lcd_ui.py piratebox_lcd_scenes.py
     piratebox_oled_daemon.py piratebox_oled_panel.py)
UNIT=(piratebox-button.service piratebox-lcd.service)
SERVICES=(piratebox-button piratebox-lcd piratebox-oled)
# Used as they are installed, so they must be the versions this was tested with.
SAME=(piratebox_ups.py piratebox_ups_shutdown.py piratebox_lcd_panel.py piratebox_lcd_pages.py piratebox_lcd_flair.py piratebox_lcd_gauges.py
      piratebox_lcd_shows.py piratebox_lcd_power.py piratebox_oled_flair.py piratebox_oled_screen.py piratebox_oled_art.py piratebox_oled_acts.py
      piratebox_oled_pages.py piratebox_expressions.py piratebox_progression.py piratebox_quips.py)

ready() {                # ready SERVICE SINCE: does it run, and does its display answer?
    local i
    for ((i = 0; i < 45; i++)); do
        if systemctl is-active --quiet "$1.service"; then
            if [ "$1" = piratebox-button ]; then
                sleep 3
                systemctl is-active --quiet "$1.service"
                return
            fi
            if python3 -c 'import json,sys,time
oled, since = sys.argv[1] == "piratebox-oled", float(sys.argv[2])
d = json.load(open(sys.argv[3] if oled else "/run/piratebox-lcd/state.json"))
ok = d.get("display") is True if oled else d["state"] != "not connected"
sys.exit(0 if ok and d["at"] > since and time.time() - d["at"] < 25 else 1)' "$1" "$2" "$REPORT" 2>/dev/null; then return 0; fi
        fi
        sleep 1
    done
    return 1
}
again() {                # restart SERVICE if it is meant to run
    systemctl is-enabled --quiet "$1.service" || return 0
    local since
    since=$(date +%s)
    systemctl restart "$1.service" && ready "$1" "$since"
}
put_back() {
    local f s good=0
    for f in "${OLD[@]}"; do install -o root -g root -m 0755 "$1/$f" "$BIN/$f"; done
    for f in "${UNIT[@]}"; do install -o root -g root -m 0644 "$1/$f" "$UNITS/$f"; done
    for f in "${NEW[@]}"; do if [ -e "$1/$f" ]; then install -o root -g root -m 0755 "$1/$f" "$BIN/$f"; else rm -f "${BIN:?}/$f"; fi; done
    if [ -e "$1/last-stage" ]; then install -o root -g root -m 0755 "$1/last-stage" "$HOOK"; else rm -f "$HOOK"; fi
    systemctl daemon-reload
    for s in "${SERVICES[@]}"; do again "$s" || good=1; done
    return $good
}

case "${1:-}" in
install)
    echo "== 1/4 Checking =="
    grep -qxF "SRC=\"$REPO/var/www/html/\"" "$BIN/piratebox_deploy.sh" || { echo "Run this from the folder piratebox_deploy.sh copies from. Nothing was changed." >&2; exit 1; }
    python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "${NEW[@]/#/$REPO/}" "${OLD[@]/#/$REPO/}"
    sh -n "$REPO/etc/systemd/system-shutdown/piratebox"
    for f in "${OLD[@]/#/$BIN/}" "${UNIT[@]/#/$UNITS/}"; do [ -e "$f" ] || { echo "$f is missing: install button, LCD and OLED software first. Nothing was changed." >&2; exit 1; }; done
    for f in "${SAME[@]}"; do cmp -s "$REPO/$f" "$BIN/$f" || { echo "$BIN/$f differs from the project. Install that update first. Nothing was changed." >&2; exit 1; }; done
    cmp -s "$REPO/etc/sudoers.d/piratebox-button" /etc/sudoers.d/piratebox-button || { echo "The old button's permission is missing or different. Nothing was changed." >&2; exit 1; }
    KEEP="$KEPT/before-safe-shutdown-$(date +%Y%m%d-%H%M%S)"
    mkdir -m 0750 "$KEEP"
    for f in "${OLD[@]}"; do cp -p "$BIN/$f" "$KEEP/"; done
    for f in "${UNIT[@]}"; do cp -p "$UNITS/$f" "$KEEP/"; done
    for f in "${NEW[@]}"; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done
    if [ -e "$HOOK" ]; then cp -p "$HOOK" "$KEEP/last-stage"; fi

    failed() {
        trap - ERR
        echo "FAILED. The previous programs are put back." >&2
        put_back "$KEEP" || echo "Look at: journalctl -u piratebox-button -u piratebox-lcd -u piratebox-oled" >&2
        exit 1
    }
    set -E                                                  # also for what fails inside a function
    trap failed ERR

    echo "== 2/4 Programs =="
    for f in "${NEW[@]}" "${OLD[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
    for f in "${UNIT[@]}"; do install -o root -g root -m 0644 "$REPO/etc/systemd/system/$f" "$UNITS/$f"; done
    install -d -o root -g root -m 0755 "$(dirname "$HOOK")" "$(dirname "$CONF")"
    install -o root -g root -m 0755 "$REPO/etc/systemd/system-shutdown/piratebox" "$HOOK"
    [ -e "$CONF" ] || install -o root -g root -m 0644 "$REPO/etc/piratebox/shutdown.conf" "$CONF"
    systemctl daemon-reload

    echo "== 3/4 Old button, LCD, OLED =="
    for s in "${SERVICES[@]}"; do
        again "$s"
        echo "  $s: works"
    done

    echo "== 4/4 Website =="
    "$BIN/piratebox_deploy.sh"
    trap - ERR
    echo
    echo "DONE. What it does and how to check it: docs/SAFE-SHUTDOWN.md"
    echo "Undo: sudo bash tools/install_safe_shutdown.sh undo $KEEP"
    ;;
undo)
    for f in "${OLD[@]}" "${UNIT[@]}"; do [ -e "${2:-}/$f" ] || { echo "No kept files in '${2:-}'. Nothing changed." >&2; exit 1; }; done
    put_back "$2" || { echo "A service did not come back. Look at: journalctl -u piratebox-button -u piratebox-lcd -u piratebox-oled" >&2; exit 1; }
    echo "DONE. The previous programs run again. $CONF stays and is ignored."
    ;;
*)
    sed -n '3,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
