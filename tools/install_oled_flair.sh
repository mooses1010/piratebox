#!/bin/bash
#
# Flair for the OLED (docs/OLED-FLAIR.md). Run as root:
#
#   sudo bash tools/install_oled_flair.sh install       new OLED and LCD programs, admin page with
#                                                       preview. Restarts two services: piratebox-oled
#                                                       and piratebox-lcd. The OLED stays in Normal
#                                                       until it is changed on /admin/oled.php.
#   sudo bash tools/install_oled_flair.sh undo FOLDER   puts the previous programs back
#
# XP, achievements, orders and voyages are saved, copied and compared; if anything
# fails, the previous programs return by themselves and the progress is kept.
# Never touched: hardware supervisor, touch input service and its approval, GPIO,
# I2C wiring, power thresholds, the automatic low-battery shutdown, settings.

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash tools/install_oled_flair.sh ${1:-install}" >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN=/usr/local/bin
UNITS=/etc/systemd/system
KEPT=/var/lib/piratebox-oled
SAVE=$KEPT/progression.json
REPORT=/run/piratebox-sensors/oled-flair.json
OLED=(piratebox_oled_daemon.py piratebox_oled_panel.py)
LCD=(piratebox_lcd.py piratebox_lcd_ui.py)
NEW=(piratebox_shutdown.py piratebox_oled_screen.py piratebox_oled_art.py piratebox_oled_acts.py piratebox_oled_pages.py piratebox_oled_flair.py)
PREVIEW=(piratebox-oled-preview.socket piratebox-oled-preview@.service)
# Used as they are installed, so they must be the versions this was tested with.
SAME=(piratebox_progression.py piratebox_rpg.py piratebox_quips.py piratebox_expressions.py piratebox_glance.py piratebox_touch.py piratebox_trip.py
      piratebox_lcd_pages.py piratebox_lcd_panel.py piratebox_lcd_gauges.py piratebox_lcd_shows.py piratebox_lcd_scenes.py piratebox_lcd_flair.py
      piratebox_lcd_power.py piratebox_esp32_client.py piratebox_hardware_health.py piratebox_temp_unit.py)

ready() {                # ready UNIT SINCE: does it run and report that its display answers?
    local i
    for ((i = 0; i < 45; i++)); do
        if systemctl is-active --quiet "$1" && python3 -c 'import json,sys,time
unit, since = sys.argv[1], float(sys.argv[2])
d = json.load(open(sys.argv[3] if unit == "piratebox-oled.service" else "/run/piratebox-lcd/state.json"))
ok = d.get("display") is True if unit == "piratebox-oled.service" else d["state"] != "not connected"
sys.exit(0 if ok and d["at"] > since and time.time() - d["at"] < 25 else 1)' "$1" "$2" "$REPORT" 2>/dev/null; then return 0; fi
        sleep 1
    done
    return 1
}
progress_kept() {        # nothing of the progression may have gone back
    python3 - "$1" "$SAVE" <<'PYEOF'
import json, sys
old, new = (json.load(open(p)) for p in sys.argv[1:3])
assert new["device"] == old["device"], "identity changed"
assert new["xp"]["total"] >= old["xp"]["total"] and new["xp"]["level"] >= old["xp"]["level"], "XP went back"
assert new["achievements"][:len(old["achievements"])] == old["achievements"], "achievements changed"
assert new["stats"]["lifetime_uptime_seconds"] >= old["stats"]["lifetime_uptime_seconds"], "uptime went back"
print(f"Progress kept: {new['device']['name']}, level {new['xp']['level']}, {new['xp']['total']} XP, {len(new['achievements'])} achievements.")
PYEOF
}
restart_lcd() {          # true if it runs again, or is not meant to run
    systemctl is-enabled --quiet piratebox-lcd.service || return 0
    local since
    since=$(date +%s)
    systemctl restart piratebox-lcd.service && ready piratebox-lcd.service "$since"
}
put_back() {
    local f
    systemctl stop piratebox-oled.service || true
    for f in "${OLED[@]}" "${LCD[@]}"; do install -o root -g root -m 0755 "$1/$f" "$BIN/$f"; done
    for f in "${NEW[@]}"; do if [ -e "$1/$f" ]; then install -o root -g root -m 0755 "$1/$f" "$BIN/$f"; else rm -f "${BIN:?}/$f"; fi; done
    rm -f "$REPORT"
    systemctl start piratebox-oled.service
    restart_lcd
    sleep 3
    systemctl is-active --quiet piratebox-oled.service
}

case "${1:-}" in
install)
    echo "== 1/4 Checking =="
    grep -qxF "SRC=\"$REPO/var/www/html/\"" "$BIN/piratebox_deploy.sh" || { echo "Run this from the folder piratebox_deploy.sh copies from. Nothing was changed." >&2; exit 1; }
    python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "${OLED[@]/#/$REPO/}" "${LCD[@]/#/$REPO/}" "${NEW[@]/#/$REPO/}"
    for f in "${OLED[@]}" "${LCD[@]}"; do [ -e "$BIN/$f" ] || { echo "$BIN/$f is missing: install the OLED and the LCD software first. Nothing was changed." >&2; exit 1; }; done
    for f in "${SAME[@]}"; do cmp -s "$REPO/$f" "$BIN/$f" || { echo "$BIN/$f differs from the project. Install that update first. Nothing was changed." >&2; exit 1; }; done
    systemctl is-active --quiet piratebox-oled.service || { echo "The OLED service is not running. Nothing was changed." >&2; exit 1; }
    KEEP="$KEPT/before-oled-flair-$(date +%Y%m%d-%H%M%S)"
    mkdir -m 0750 "$KEEP"
    for f in "${OLED[@]}" "${LCD[@]}"; do cp -p "$BIN/$f" "$KEEP/"; done
    for f in "${NEW[@]}"; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done

    failed() {
        trap - ERR
        echo "FAILED. The previous programs are put back; the progress is kept." >&2
        put_back "$KEEP" || echo "Look at: journalctl -u piratebox-oled -u piratebox-lcd" >&2
        exit 1
    }
    set -E                                                  # also for what fails inside a function
    trap failed ERR

    echo "== 2/4 OLED =="
    systemctl stop piratebox-oled.service                   # saves its progress as it stops
    cp -p "$SAVE" "$KEEP/progression.json"
    for f in "${NEW[@]}" "${OLED[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
    rm -f "$REPORT"
    SINCE=$(date +%s)
    systemctl start piratebox-oled.service
    ready piratebox-oled.service "$SINCE"
    progress_kept "$KEEP/progression.json"

    echo "== 3/4 LCD and preview =="
    for f in "${LCD[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
    restart_lcd
    for f in "${PREVIEW[@]}"; do install -o root -g root -m 0644 "$REPO/etc/systemd/system/$f" "$UNITS/$f"; done
    systemctl daemon-reload
    systemctl enable --now piratebox-oled-preview.socket

    echo "== 4/4 Website =="
    "$BIN/piratebox_deploy.sh"
    trap - ERR
    echo
    echo "DONE. Choose Flair, see the gallery: /admin/oled.php"
    echo "Undo: sudo bash tools/install_oled_flair.sh undo $KEEP"
    ;;
undo)
    for f in "${OLED[@]}" "${LCD[@]}"; do [ -e "${2:-}/$f" ] || { echo "No kept files in '${2:-}'. Nothing changed." >&2; exit 1; }; done
    systemctl disable --now piratebox-oled-preview.socket 2>/dev/null || true
    put_back "$2" || { echo "A display did not come back. Look at: journalctl -u piratebox-oled -u piratebox-lcd" >&2; exit 1; }
    echo "DONE. The previous programs run again, with all progress since. The settings file stays and is ignored."
    ;;
*)
    sed -n '3,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
