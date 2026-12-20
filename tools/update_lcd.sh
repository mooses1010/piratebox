#!/bin/bash
#
# Brings the LCD's programs, menus and admin page to the version in this folder.
# Run as root:
#
#   sudo bash tools/update_lcd.sh install       restarts one service, piratebox-lcd; puts the
#                                               previous version back if the LCD does not return
#   sudo bash tools/update_lcd.sh undo FOLDER   puts the previous programs back
#
# Includes the software for the touch keypad (docs/TOUCH-PANEL.md), which stays off:
# NO KEYPAD IS READ until its checklist and tools/install_touch.sh activate.
# Settings are kept. Never touched: OLED, hardware supervisor, GPIO, I2C buses,
# the old button, trips, XP, the automatic low-battery shutdown.

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash tools/update_lcd.sh ${1:-install}" >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN=/usr/local/bin
UNITS=/etc/systemd/system
CONF=/etc/piratebox/touch.conf
KEPT=/var/lib/piratebox-touch
OLD=(piratebox_touch.py piratebox_lcd.py piratebox_lcd_flair.py piratebox_lcd_panel.py piratebox_lcd_ui.py)
NEW=(piratebox_shutdown.py piratebox_mpr121.py piratebox_lcd_power.py)
# Used as they are installed, so they must be the versions this was tested with.
SAME=(piratebox_lcd_gauges.py piratebox_lcd_shows.py piratebox_lcd_pages.py piratebox_lcd_scenes.py piratebox_oled_panel.py piratebox_expressions.py
      piratebox_esp32_client.py piratebox_hardware_health.py piratebox_temp_unit.py piratebox_trip.py piratebox_quips.py)

lcd_ready() {
    python3 -c 'import json,sys,time
d = json.load(open("/run/piratebox-lcd/state.json"))
sys.exit(0 if d["at"] > float(sys.argv[1]) and time.time() - d["at"] < 15 and d["state"] != "not connected" else 1)' "$1" 2>/dev/null
}
restart_lcd() {          # true if it runs again, or is not meant to run
    systemctl daemon-reload
    systemctl is-enabled --quiet piratebox-lcd.service || return 0
    local since i
    since=$(date +%s)
    systemctl restart piratebox-lcd.service || return 1
    for ((i = 0; i < 40; i++)); do
        if systemctl is-active --quiet piratebox-lcd.service && lcd_ready "$since"; then return 0; fi
        sleep 1
    done
    return 1
}
put_back() {
    local f
    for f in "${OLD[@]}" "${NEW[@]}"; do if [ -e "$1/$f" ]; then install -o root -g root -m 0755 "$1/$f" "$BIN/$f"; fi; done
    install -o root -g root -m 0644 "$1/piratebox-touch.service" "$UNITS/piratebox-touch.service"
    install -o root -g root -m 0644 "$1/touch.conf" "$CONF"
    restart_lcd
}
panel_off() {
    ! systemctl is-active --quiet piratebox-touch.service && ! systemctl is-enabled --quiet piratebox-touch.service
}

case "${1:-}" in
install)
    echo "== 1/3 Checking =="
    grep -qxF "SRC=\"$REPO/var/www/html/\"" "$BIN/piratebox_deploy.sh" || { echo "Run this from the folder piratebox_deploy.sh copies from. Nothing was changed." >&2; exit 1; }
    python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "${OLD[@]/#/$REPO/}" "${NEW[@]/#/$REPO/}"
    for f in "$CONF" "$UNITS/piratebox-touch.service" "${OLD[@]/#/$BIN/}"; do [ -e "$f" ] || { echo "$f is missing: install the LCD, the touch panel software and Flair first. Nothing was changed." >&2; exit 1; }; done
    for f in "${SAME[@]}"; do cmp -s "$REPO/$f" "$BIN/$f" || { echo "$BIN/$f differs from the project. Install that update first. Nothing was changed." >&2; exit 1; }; done
    panel_off || { echo "The touch panel is in use. First: sudo bash tools/install_touch.sh deactivate. Nothing was changed." >&2; exit 1; }
    mkdir -p -m 0755 "$KEPT"
    KEEP="$KEPT/before-update-$(date +%Y%m%d-%H%M%S)"
    mkdir -m 0750 "$KEEP"
    for f in "${OLD[@]}"; do cp -p "$BIN/$f" "$KEEP/"; done
    for f in "${NEW[@]}"; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done
    cp -p "$UNITS/piratebox-touch.service" "$CONF" "$KEEP/"

    echo "== 2/3 Programs =="
    for f in "${NEW[@]}" "${OLD[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
    install -o root -g root -m 0644 "$REPO/etc/systemd/system/piratebox-touch.service" "$UNITS/piratebox-touch.service"
    # The new hardware file says approved=no. One that names its panel already is kept as it is.
    if grep -q '^panel=' "$CONF"; then echo "Kept: $CONF"; else install -o root -g root -m 0644 "$REPO/etc/piratebox/touch.conf" "$CONF"; fi
    if ! restart_lcd; then
        echo "The LCD did not come back; its previous version is put back." >&2
        put_back "$KEEP" || echo "Look at: journalctl -u piratebox-lcd" >&2
        exit 1
    fi

    echo "== 3/3 Website =="
    "$BIN/piratebox_deploy.sh"
    echo
    python3 -c 'import json
p = json.load(open("/run/piratebox-lcd/state.json"))["supply"]
print("5 V protection: %s; supply now: %s, reported by the %s." % (p["mode"], {True: "low", False: "not low", None: "unknown"}[p["low"]],
      {"kernel": "kernel", "report": "half-minute report"}.get(p["source"], "nobody")))' 2>/dev/null || echo "5 V protection: no report (the LCD service is off, or look at /admin/lcd.php)"
    echo "DONE. Protection and figures: /admin/lcd.php. No keypad is read yet: /admin/panel.php shows a preview."
    echo "Undo: sudo bash tools/update_lcd.sh undo $KEEP"
    ;;
undo)
    for f in "${OLD[@]}" piratebox-touch.service touch.conf; do [ -e "${2:-}/$f" ] || { echo "No kept files in '${2:-}'. Nothing changed." >&2; exit 1; }; done
    systemctl disable --now piratebox-touch.service 2>/dev/null || true
    rm -f "$UNITS/piratebox-touch.service.d/bus.conf"
    put_back "$2" || { echo "The LCD did not come back. Look at: journalctl -u piratebox-lcd" >&2; exit 1; }
    echo "DONE. The previous programs run again; no keypad is read. New files stay unused in $BIN."
    ;;
*)
    sed -n '3,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
