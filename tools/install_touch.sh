#!/bin/bash
#
# The touch panel, step by step (docs/TOUCH-PANEL.md): keypad or five buttons. Run as root:
#
#   sudo bash tools/install_touch.sh install      menus, lock, admin page and preview.
#                                                 Restarts three PirateBox services, one
#                                                 after the other: hardware supervisor,
#                                                 OLED, LCD. Reads no new GPIO pin.
#   sudo bash tools/install_touch.sh undo FOLDER  puts the previous programs back
#   sudo bash tools/install_touch.sh activate     starts reading the panel; only after
#                                                 /etc/piratebox/touch.conf says approved=yes
#   sudo bash tools/install_touch.sh deactivate   stops that and keeps it from starting
#   sudo bash tools/install_touch.sh retire-button --panel-accepted
#                                                 takes the old mechanical button out of
#                                                 use, once the panel has passed its checklist
#   sudo bash tools/install_touch.sh restore-button   brings it back
#
# Trips, XP, settings and backups are never changed.

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash tools/install_touch.sh ${1:-install}" >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN=/usr/local/bin
UNITS=/etc/systemd/system
CONF=/etc/piratebox/touch.conf
BUS1=$UNITS/piratebox-touch.service.d/bus.conf      # only for a keypad on bus 1
KEPT=/var/lib/piratebox-touch
LCD=(piratebox_touch.py piratebox_mpr121.py piratebox_lcd.py piratebox_lcd_flair.py piratebox_lcd_gauges.py piratebox_lcd_shows.py piratebox_lcd_pages.py piratebox_lcd_panel.py piratebox_lcd_power.py piratebox_lcd_scenes.py piratebox_lcd_ui.py)
TRIP=piratebox_trip.py
PRIVATE=/run/piratebox-esp32/gnss-private.json

wait_for() {             # seconds, command...
    local n=$1 i; shift
    for ((i = 0; i < n; i++)); do if "$@" >/dev/null 2>&1; then return 0; fi; sleep 1; done
    return 1
}
trips_ready() {
    python3 -c 'import json,sys,time
d = json.load(open(sys.argv[1]))
sys.exit(0 if time.time() - d["generated_at"] < 15 and isinstance(d.get("trips"), dict) and (d["trips"].get("panel") is True) == (sys.argv[2] == "new") else 1)' "$PRIVATE" "$1"
}
lcd_ready() {
    python3 -c 'import json,sys,time
d = json.load(open("/run/piratebox-lcd/state.json"))
sys.exit(0 if time.time() - d["at"] < 15 and d["state"] != "not connected" else 1)'
}
put_back() {             # folder, files...
    local from=$1 f; shift
    for f in "$@"; do if [ -e "$from/$f" ]; then install -o root -g root -m 0755 "$from/$f" "$BIN/$f"; fi; done
}
undo_lcd() {
    put_back "$1" "${LCD[@]}"
    install -o root -g root -m 0644 "$1/piratebox-lcd.service" "$UNITS/piratebox-lcd.service"
    systemctl daemon-reload
    if systemctl is-enabled --quiet piratebox-lcd.service; then systemctl restart piratebox-lcd.service; fi
}
undo_trip() {
    put_back "$1" "$TRIP"
    systemctl restart piratebox-esp32-supervisor.service
}

case "${1:-}" in
install)
    echo "== 1/5 Checking =="
    grep -qxF "SRC=\"$REPO/var/www/html/\"" "$BIN/piratebox_deploy.sh" || { echo "Run this from the folder piratebox_deploy.sh copies from. Nothing was changed." >&2; exit 1; }
    python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "${LCD[@]/#/$REPO/}" "$REPO/$TRIP" "$REPO/piratebox_oled_panel.py" "$REPO/piratebox_oled_daemon.py"
    for f in piratebox_esp32_client.py piratebox_esp32_supervisor.py piratebox_gnss.py piratebox_hardware_health.py piratebox_temp_unit.py piratebox_quips.py piratebox_progression.py; do
        cmp -s "$REPO/$f" "$BIN/$f" || { echo "$BIN/$f differs from the project. Install that update first. Nothing was changed." >&2; exit 1; }
    done
    for f in piratebox_lcd.py "$TRIP"; do [ -e "$BIN/$f" ] || { echo "$BIN/$f is missing: install the LCD and the Voyage Computer first. Nothing was changed." >&2; exit 1; }; done
    for s in piratebox-esp32-supervisor piratebox-oled; do systemctl is-active --quiet "$s" || { echo "$s is not running. Nothing was changed." >&2; exit 1; }; done
    mkdir -p -m 0755 "$KEPT"
    KEEP="$KEPT/update-$(date +%Y%m%d-%H%M%S)"
    mkdir -m 0750 "$KEEP"
    for f in "${LCD[@]}" "$TRIP"; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done
    cp -p "$UNITS/piratebox-lcd.service" "$KEEP/"
    [ -e "$CONF" ] || install -o root -g root -m 0644 "$REPO/etc/piratebox/touch.conf" "$CONF"
    install -o root -g root -m 0644 "$REPO/etc/systemd/system/piratebox-touch.service" "$UNITS/piratebox-touch.service"

    echo "== 2/5 Voyage Computer: takes start, pause, resume and end from the panel =="
    install -o root -g root -m 0755 "$REPO/$TRIP" "$BIN/$TRIP"
    systemctl restart piratebox-esp32-supervisor.service
    if ! wait_for 45 trips_ready new; then
        echo "It did not come back as expected; the previous version is put back." >&2
        undo_trip "$KEEP"
        exit 1
    fi

    echo "== 3/5 LCD: menus and lock =="
    for f in "${LCD[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
    install -o root -g root -m 0644 "$REPO/etc/systemd/system/piratebox-lcd.service" "$UNITS/piratebox-lcd.service"
    systemctl daemon-reload
    if systemctl is-enabled --quiet piratebox-lcd.service; then
        systemctl restart piratebox-lcd.service
        sleep 3
        if ! wait_for 30 lcd_ready; then
            echo "The LCD did not come back; its previous version is put back." >&2
            undo_lcd "$KEEP"
            exit 1
        fi
    fi

    echo "== 4/5 OLED (keeps its own copies and checks XP before and after) =="
    bash "$REPO/tools/update_progression.sh"

    echo "== 5/5 Website =="
    "$BIN/piratebox_deploy.sh"
    echo
    echo "DONE. The buttons are NOT read yet. Try the menus on /admin/panel.php."
    echo "Undo (LCD, Voyage Computer): sudo bash tools/install_touch.sh undo $KEEP"
    echo "The OLED step printed its own folder above."
    ;;
undo)
    [ -e "${2:-}/piratebox_lcd.py" ] || { echo "No kept files in '${2:-}'. Nothing changed." >&2; exit 1; }
    systemctl disable --now piratebox-touch.service 2>/dev/null || true
    undo_lcd "$2"
    undo_trip "$2"
    echo "DONE. LCD and Voyage Computer run their previous versions. The OLED's new version works without the panel and may stay."
    ;;
activate)
    python3 -I "$BIN/piratebox_touch.py" check || { echo "Not activated: the checklist in docs/TOUCH-PANEL.md ends with approved=yes in $CONF." >&2; exit 1; }
    # The service may open the LCD's bus. Bus 1 (clock, OLED, battery monitor) only if touch.conf says so.
    if [ "$(python3 -I "$BIN/piratebox_touch.py" device)" = /dev/i2c-1 ]; then
        mkdir -p -m 0755 "$(dirname "$BUS1")"
        printf '# from tools/install_touch.sh activate: touch.conf says bus=1\n[Service]\nDeviceAllow=\nDeviceAllow=/dev/i2c-1 rw\n' >"$BUS1"
        chmod 0644 "$BUS1"
    else
        rm -f "$BUS1"
    fi
    systemctl daemon-reload
    systemctl enable piratebox-touch.service
    systemctl restart piratebox-touch.service
    sleep 5
    systemctl is-active piratebox-touch.service
    python3 -c 'import json
p = json.load(open("/run/piratebox-touch/state.json")).get("pad")
print("Keypad: " + p["word"] if p else "Five GPIO inputs are read.")' || echo "No report yet. Look at: journalctl -u piratebox-touch"
    echo "DONE. See 'Live keys' on /admin/panel.php, then switch on 'Use the panel' there."
    ;;
deactivate)
    systemctl disable --now piratebox-touch.service
    rm -f "$BUS1"
    echo "DONE. The panel is no longer read. Pages turn by themselves."
    ;;
retire-button)
    [ "${2:-}" = "--panel-accepted" ] || { echo "First finish the checklist in docs/TOUCH-PANEL.md, then add --panel-accepted. Nothing was changed." >&2; exit 1; }
    systemctl is-active --quiet piratebox-touch.service || { echo "The touch panel is not running, so the old button stays. Nothing was changed." >&2; exit 1; }
    [ -e "$UNITS/piratebox-button.service" ] || { echo "The old button is already gone."; exit 0; }
    mkdir -p -m 0700 "$KEPT/old-button"
    for f in "$UNITS/piratebox-button.service" "$BIN/piratebox_button_daemon.py" /etc/sudoers.d/piratebox-button; do cp -p "$f" "$KEPT/old-button/"; done
    if [ -d "$UNITS/piratebox-button.service.d" ]; then cp -rp "$UNITS/piratebox-button.service.d" "$KEPT/old-button/"; fi
    systemctl disable --now piratebox-button.service
    rm -f "$UNITS/piratebox-button.service" /usr/local/bin/piratebox_button_daemon.py /etc/sudoers.d/piratebox-button
    if [ -d "$UNITS/piratebox-button.service.d" ]; then mv "$UNITS/piratebox-button.service.d" "$KEPT/old-button/moved.d"; fi
    systemctl daemon-reload
    echo "DONE. Service, program and its permission to power off are gone; GPIO25 is free. Copies: $KEPT/old-button"
    echo "Shutting down now needs: ssh, then  sudo systemctl poweroff   (the automatic low-battery shutdown is unchanged)."
    echo "With the power off, take the old button's two wires away (pins 22 and 9)."
    ;;
restore-button)
    from="$KEPT/old-button"
    [ -e "$from/piratebox-button.service" ] || { echo "No kept copies in $from." >&2; exit 1; }
    visudo -cqf "$from/piratebox-button"
    install -o root -g root -m 0755 "$from/piratebox_button_daemon.py" "$BIN/piratebox_button_daemon.py"
    install -o root -g root -m 0440 "$from/piratebox-button" /etc/sudoers.d/piratebox-button
    install -o root -g root -m 0644 "$from/piratebox-button.service" "$UNITS/piratebox-button.service"
    if [ -d "$from/piratebox-button.service.d" ]; then cp -rp "$from/piratebox-button.service.d" "$UNITS/"; fi
    systemctl daemon-reload
    systemctl enable --now piratebox-button.service
    systemctl is-active piratebox-button.service
    echo "DONE. The old button works as before."
    ;;
*)
    sed -n '3,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
