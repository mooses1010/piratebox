#!/bin/bash
#
# Flair for the 20x4 LCD (docs/LCD-FLAIR.md). Run as root:
#
#   sudo bash tools/install_flair.sh install       new LCD programs, admin page and gallery.
#                                                  Restarts one service: piratebox-lcd.
#                                                  The presentation stays Normal until it is
#                                                  changed on /admin/lcd.php.
#   sudo bash tools/install_flair.sh undo FOLDER   puts the previous LCD programs back
#
# Never touched: OLED, hardware supervisor, touch input service, its approval,
# GPIO, I2C wiring, trips, XP, settings, power thresholds.

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash tools/install_flair.sh ${1:-install}" >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN=/usr/local/bin
KEPT=/var/lib/piratebox-lcd
OLD=(piratebox_lcd.py piratebox_lcd_pages.py piratebox_lcd_panel.py piratebox_lcd_scenes.py piratebox_lcd_ui.py)
NEW=(piratebox_shutdown.py piratebox_lcd_power.py piratebox_lcd_flair.py piratebox_lcd_gauges.py piratebox_lcd_shows.py)

lcd_ready() {
    python3 -c 'import json,sys,time
d = json.load(open("/run/piratebox-lcd/state.json"))
sys.exit(0 if d["at"] > float(sys.argv[1]) and time.time() - d["at"] < 15 and d["state"] != "not connected" else 1)' "$1" 2>/dev/null
}
restart_lcd() {          # true if it runs again, or is not meant to run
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
    for f in "${OLD[@]}"; do install -o root -g root -m 0755 "$1/$f" "$BIN/$f"; done
    restart_lcd
}

case "${1:-}" in
install)
    echo "== 1/3 Checking =="
    grep -qxF "SRC=\"$REPO/var/www/html/\"" "$BIN/piratebox_deploy.sh" || { echo "Run this from the folder piratebox_deploy.sh copies from. Nothing was changed." >&2; exit 1; }
    python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "${OLD[@]/#/$REPO/}" "${NEW[@]/#/$REPO/}"
    for f in "${OLD[@]}"; do [ -e "$BIN/$f" ] || { echo "$BIN/$f is missing: install the LCD and the touch panel software first. Nothing was changed." >&2; exit 1; }; done
    # Used as they are installed, so they must be the versions this was tested with.
    for f in piratebox_touch.py piratebox_oled_panel.py piratebox_expressions.py piratebox_esp32_client.py piratebox_hardware_health.py piratebox_temp_unit.py piratebox_trip.py piratebox_quips.py; do
        cmp -s "$REPO/$f" "$BIN/$f" || { echo "$BIN/$f differs from the project. Install that update first. Nothing was changed." >&2; exit 1; }
    done
    mkdir -p -m 0755 "$KEPT"
    KEEP="$KEPT/before-flair-$(date +%Y%m%d-%H%M%S)"
    mkdir -m 0750 "$KEEP"
    for f in "${OLD[@]}"; do cp -p "$BIN/$f" "$KEEP/"; done

    echo "== 2/3 LCD programs =="
    for f in "${NEW[@]}" "${OLD[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
    if ! restart_lcd; then
        echo "The LCD did not come back; its previous version is put back." >&2
        put_back "$KEEP" || echo "Look at: journalctl -u piratebox-lcd" >&2
        exit 1
    fi

    echo "== 3/3 Website =="
    "$BIN/piratebox_deploy.sh"
    echo
    echo "DONE. Presentation, gallery and settings: /admin/lcd.php"
    echo "Undo: sudo bash tools/install_flair.sh undo $KEEP"
    ;;
undo)
    for f in "${OLD[@]}"; do [ -e "${2:-}/$f" ] || { echo "No kept files in '${2:-}'. Nothing changed." >&2; exit 1; }; done
    put_back "$2" || { echo "The LCD did not come back. Look at: journalctl -u piratebox-lcd" >&2; exit 1; }
    echo "DONE. The LCD runs its previous version, which ignores the Flair settings. The three new files stay unused in $BIN."
    ;;
*)
    sed -n '3,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
