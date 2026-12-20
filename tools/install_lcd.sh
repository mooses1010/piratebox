#!/bin/bash
#
# The optional 20x4 LCD, step by step (docs/LCD-20X4.md). Run as root:
#
#   sudo bash tools/install_lcd.sh preview     programs, admin page and preview.
#                                              No display, no I2C, no restart.
#   sudo bash tools/install_lcd.sh bus-now     the LCD's own I2C bus until the next
#                                              reboot only, for a first test
#   sudo bash tools/install_lcd.sh bus         adds the LCD's own I2C bus to the
#                                              start-up settings (next reboot)
#   sudo bash tools/install_lcd.sh activate    starts the display service; only
#                                              after /etc/piratebox/lcd.conf says
#                                              approved=yes (acceptance checklist)
#   sudo bash tools/install_lcd.sh deactivate  stops it and keeps it from starting
#   sudo bash tools/install_lcd.sh remove      takes programs, services and bus away
#
# None of these restarts or changes another PirateBox service.

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash tools/install_lcd.sh ${1:-preview}" >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN=/usr/local/bin
UNITS=/etc/systemd/system
CONF=/etc/piratebox/lcd.conf
BOOT=/boot/firmware/config.txt
LINE="dtoverlay=i2c-gpio,bus=7,i2c_gpio_sda=5,i2c_gpio_scl=6,i2c_gpio_delay_us=2"
MARK="# PirateBox: the 20x4 LCD's own I2C bus (docs/LCD-20X4.md)"
PROGRAMS=(piratebox_shutdown.py piratebox_lcd.py piratebox_lcd_flair.py piratebox_lcd_gauges.py piratebox_lcd_shows.py piratebox_lcd_pages.py piratebox_lcd_panel.py piratebox_lcd_power.py piratebox_lcd_scenes.py piratebox_lcd_ui.py piratebox_touch.py)
UNIT_FILES=(piratebox-lcd.service piratebox-lcd-preview.socket piratebox-lcd-preview@.service)

case "${1:-}" in
preview)
    echo "== 1/4 Checking =="
    grep -qxF "SRC=\"$REPO/var/www/html/\"" "$BIN/piratebox_deploy.sh" || { echo "Run this from the folder piratebox_deploy.sh copies from. Nothing was changed." >&2; exit 1; }
    python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "${PROGRAMS[@]/#/$REPO/}" "$REPO/piratebox_progression.py"
    # These are used as they are installed, so they must be the versions the LCD was tested with.
    for f in piratebox_esp32_client.py piratebox_hardware_health.py piratebox_temp_unit.py piratebox_trip.py piratebox_quips.py; do
        cmp -s "$REPO/$f" "$BIN/$f" || { echo "$BIN/$f differs from the project. Install that update first. Nothing was changed." >&2; exit 1; }
    done
    echo "== 2/4 Programs =="
    KEEP="/var/lib/piratebox-lcd/update-$(date +%Y%m%d-%H%M%S)"
    mkdir -p -m 0755 /var/lib/piratebox-lcd
    mkdir -m 0750 "$KEEP"
    for f in "${PROGRAMS[@]}" piratebox_progression.py; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done
    for f in "${PROGRAMS[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
    # The status report gains three mesh figures for the LCD. Only the half-minute
    # report uses the new file now; the OLED service keeps running untouched.
    if python3 "$REPO/piratebox_progression.py" | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("available") is True else 1)'; then
        install -o root -g root -m 0755 "$REPO/piratebox_progression.py" "$BIN/piratebox_progression.py"
    else
        echo "The new progression report gave no figures, so the present one stays. The mesh page will lack three values." >&2
    fi
    mkdir -p /etc/piratebox
    [ -e "$CONF" ] || install -o root -g root -m 0644 "$REPO/etc/piratebox/lcd.conf" "$CONF"
    echo "== 3/4 Preview service (the display service is NOT enabled) =="
    for u in "${UNIT_FILES[@]}"; do install -o root -g root -m 0644 "$REPO/etc/systemd/system/$u" "$UNITS/$u"; done
    systemctl daemon-reload
    systemctl enable --now piratebox-lcd-preview.socket
    python3 - <<'PY'
import json, socket
s = socket.socket(socket.AF_UNIX)
s.settimeout(20)
s.connect("/run/piratebox-lcd-preview.sock")
s.sendall(b'{"what":"heart","data":"home"}\n')
got = b""
while (part := s.recv(65536)):
    got += part
assert json.loads(got)["ok"] is True
print("The preview answers.")
PY
    echo "== 4/4 Website =="
    "$BIN/piratebox_deploy.sh"
    echo "DONE. Preview: /admin/lcd.php. Previous files: $KEEP"
    ;;
bus-now)
    if [ -e /dev/i2c-7 ]; then echo "/dev/i2c-7 is already there. Nothing changed."; exit 0; fi
    for n in 5 6; do
        if ! pinctrl get "$n" | grep -qE "^ *$n: ip"; then echo "GPIO$n is in use. Nothing changed." >&2; exit 1; fi
    done
    IFS=, read -ra ARGS <<< "${LINE#dtoverlay=}"        # the same values as at start-up
    dtoverlay "${ARGS[@]}"
    udevadm settle
    [ -e /dev/i2c-7 ] || { echo "The bus did not appear." >&2; exit 1; }
    echo "DONE. /dev/i2c-7 exists until the next reboot; the start-up settings are unchanged."
    ;;
bus)
    if grep -qxF "$LINE" "$BOOT"; then echo "Already there. Nothing changed."; exit 0; fi
    if grep -qE '^[[:space:]]*(dtoverlay=i2c-gpio|.*bus=7)' "$BOOT"; then echo "$BOOT already sets up another software I2C bus. Nothing changed; please look at it first." >&2; exit 1; fi
    for n in 5 6; do
        if pinctrl get "$n" 2>/dev/null | grep -qE "^ *$n: op"; then echo "GPIO$n is in use as an output. Nothing changed." >&2; exit 1; fi
    done
    cp -p "$BOOT" "$BOOT.before-lcd-$(date +%Y%m%d-%H%M%S)"
    printf '\n[all]\n%s\n%s\n' "$MARK" "$LINE" >> "$BOOT"
    echo "DONE. After the next reboot /dev/i2c-7 exists. Wire the LCD with the power off (docs/LCD-20X4.md)."
    ;;
activate)
    python3 -I "$BIN/piratebox_lcd.py" check || { echo "Not activated: the checklist in docs/LCD-20X4.md ends with approved=yes in $CONF." >&2; exit 1; }
    [ -e /dev/i2c-7 ] || { echo "/dev/i2c-7 does not exist: run 'bus' and reboot first. Nothing changed." >&2; exit 1; }
    echo "Undervoltage warnings in the last 24 hours: $(journalctl -k --since -24h --no-pager 2>/dev/null | grep -c 'Undervoltage detected' || true)"
    systemctl enable --now piratebox-lcd.service
    sleep 3
    systemctl is-active piratebox-lcd.service
    echo "DONE. Switch the display on with 'Use the LCD' on /admin/lcd.php."
    ;;
deactivate)
    systemctl disable --now piratebox-lcd.service
    echo "DONE. The display is off and stays off. The preview still works."
    ;;
remove)
    for u in piratebox-lcd.service piratebox-lcd-preview.socket; do systemctl disable --now "$u" 2>/dev/null || true; done
    for u in "${UNIT_FILES[@]}"; do rm -f "/etc/systemd/system/$u"; done
    for f in "${PROGRAMS[@]}"; do rm -f "/usr/local/bin/$f"; done
    systemctl daemon-reload
    if grep -qxF "$LINE" "$BOOT"; then
        cp -p "$BOOT" "$BOOT.before-lcd-removal-$(date +%Y%m%d-%H%M%S)"
        grep -vxF -e "$LINE" -e "$MARK" "$BOOT" > "$BOOT.new" && cat "$BOOT.new" > "$BOOT" && rm -f "$BOOT.new"
        echo "The extra I2C bus is gone after the next reboot."
    fi
    echo "DONE. Kept: $CONF and the choices made on the admin page. Unplug the LCD only with the power off."
    ;;
*)
    sed -n '3,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
