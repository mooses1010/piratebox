#!/bin/bash
#
# Updates the whole ESP32 supervisor chain from this checkout: firmware,
# Pi-side daemon, shared sensor modules, history sampler and OLED daemon.
# (The web pages are separate: piratebox_deploy.sh.)
#
#   sudo bash tools/update_esp32_supervisor.sh
#
# Needs root only to stop the service that holds the serial port and to
# write /usr/local/bin; building, backup and flashing run as the user who
# called sudo. Order: build (nothing touched if it fails) -> stop service ->
# back up the running firmware and installed modules -> flash -> install ->
# start -> verify. The service is started again whatever happens.

set -euo pipefail

if [ "$(id -u)" -ne 0 ] || [ -z "${SUDO_USER:-}" ] || [ "$SUDO_USER" = root ]; then
    echo "Run this with sudo from your normal account: sudo bash tools/update_esp32_supervisor.sh" >&2
    exit 1
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USER_HOME="$(getent passwd "$SUDO_USER" | cut -d: -f6)"
as_user() { runuser -u "$SUDO_USER" -- env HOME="$USER_HOME" "$@"; }
PY="$USER_HOME/.venvs/esp32-toolchain/bin/python3"
ESPTOOL="$USER_HOME/.platformio/packages/tool-esptoolpy/esptool.py"
ESP32_SERIAL="$(sed -n 's/^esp32_bridge_serial=\([A-Za-z0-9_-]\{1,\}\)$/\1/p' /etc/piratebox/hardware.conf 2>/dev/null | tail -n1 || true)"
DEV=/dev/serial/by-id/usb-1a86_USB_Single_Serial_${ESP32_SERIAL:-5CBB028993}-if00
BIN=/usr/local/bin
SERVICE=piratebox-esp32-supervisor.service
EXPORT=/run/piratebox-esp32/esp32-public.json
STAMP="$(date +%Y%m%d-%H%M%S)"
KEEP="$USER_HOME/piratebox-esp32-firmware-backups/pre-update-$STAMP"
UNIT_SRC="$REPO/etc/systemd/system/$SERVICE"
UNIT=/etc/systemd/system/$SERVICE
MODULES=(piratebox_esp32_supervisor.py piratebox_esp32_client.py piratebox_gnss.py piratebox_clock.py piratebox_trip.py piratebox_ds18b20_roles.py
         piratebox_hardware_health.py piratebox_history.py piratebox_history_sampler.py piratebox_esp32_bh1750.py)
WANT="$(sed -n 's/.*PIRATEBOX_FW_VERSION=\\"\([0-9.]*\)\\".*/\1/p' "$REPO/esp32-firmware/platformio.ini")"

# Preflight: everything used below, checked before anything is touched.
missing=()
for c in runuser getent systemctl install cmp sha256sum stat od tr df awk sed grep seq tail python3; do
    command -v "$c" >/dev/null || missing+=("$c")
done
for f in "$PY" "$ESPTOOL" "$USER_HOME/.venvs/esp32-toolchain/bin/pio" "$REPO/tools/flash_esp32_supervisor.sh" \
         "$REPO/tools/update_progression.sh" "$REPO/tools/diagnose_esp32_supervisor.py" "$REPO/tools/allow_gnss_position_file.sh" "$UNIT_SRC" "${MODULES[@]/#/$REPO/}"; do
    [ -e "$f" ] || missing+=("$f")
done
[ -n "$WANT" ] || missing+=("firmware version in esp32-firmware/platformio.ini")
free_kb="$(df -Pk "$USER_HOME" | awk 'NR==2 {print $4}')"
[ "$free_kb" -ge 51200 ] || missing+=("50 MB free space in $USER_HOME")
if [ "${#missing[@]}" -gt 0 ]; then
    echo "Nothing was changed. Missing:" >&2
    printf '  %s\n' "${missing[@]}" >&2
    exit 1
fi

[ -e "$DEV" ] || { echo "The supervisor board is not connected ($DEV). Nothing changed." >&2; exit 1; }

echo "== 1/6 Building firmware $WANT and checking the Python files =="
as_user "$USER_HOME/.venvs/esp32-toolchain/bin/pio" run -s -d "$REPO/esp32-firmware" 2>/dev/null
for f in "${MODULES[@]}"; do python3 -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' "$REPO/$f"; done

echo "== 2/6 Releasing the serial port =="
systemctl stop "$SERVICE"
trap 'systemctl start "$SERVICE"' EXIT

echo "== 3/6 Backing up the running firmware (about 2-3 minutes) and installed modules =="
as_user mkdir -p "$KEEP"
for f in "${MODULES[@]}"; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done
if [ -e "$UNIT" ]; then cp -p "$UNIT" "$KEEP/"; fi
cp -p /var/lib/piratebox-esp32/*.json "$KEEP/" 2>/dev/null || true
# First 4 MB: everything the partition table covers. The file only appears
# once the read is complete.
as_user "$PY" "$ESPTOOL" -b 460800 -p "$DEV" read_flash 0 0x400000 "$KEEP/firmware-0x0-4MB.bin" | tail -3
[ "$(stat -c %s "$KEEP/firmware-0x0-4MB.bin")" -eq 4194304 ] && [ "$(od -An -N1 -tx1 "$KEEP/firmware-0x0-4MB.bin" | tr -d ' ')" = e9 ] \
    || { echo "The backup is not a valid image. Nothing was flashed." >&2; exit 1; }
(cd "$KEEP" && sha256sum firmware-0x0-4MB.bin > SHA256SUMS)
chown -R "$SUDO_USER": "$KEEP"
echo "Backup: $KEEP"
echo "Undo:   stop $SERVICE, then: $PY $ESPTOOL -p $DEV write_flash 0 $KEEP/firmware-0x0-4MB.bin"

echo "== 4/6 Flashing =="
FLASH_LOG="$KEEP/flash.log"
if ! as_user bash "$REPO/tools/flash_esp32_supervisor.sh" > "$FLASH_LOG" 2>&1; then
    tail -20 "$FLASH_LOG" >&2
    echo "Flashing FAILED. Nothing installed. Use the undo command above if the board does not answer." >&2
    exit 1
fi
grep -E 'Hash of data verified|SUCCESS' "$FLASH_LOG"

echo "== 5/6 Installing the Pi side =="
for f in "${MODULES[@]}"; do install -m 0755 -o root -g root "$REPO/$f" "$BIN/$f"; done
if ! cmp -s "$UNIT_SRC" "$UNIT"; then
    install -m 0644 -o root -g root "$UNIT_SRC" "$UNIT"
    systemctl daemon-reload
    echo "Installed the changed service unit (previous one is in the backup)."
fi
trap - EXIT
systemctl start "$SERVICE"
bash "$REPO/tools/update_progression.sh"

echo "== 6/6 Verifying =="
for _ in $(seq 1 45); do
    grep -q "\"connected\": true.*\"fw_version\": \"$WANT\"" "$EXPORT" 2>/dev/null && break
    sleep 1
done
if ! grep -q "\"connected\": true.*\"fw_version\": \"$WANT\"" "$EXPORT"; then
    echo "Firmware $WANT is NOT reporting. Check: journalctl -u $SERVICE -n 30" >&2
    exit 1
fi
sleep 6
systemctl start piratebox-history-sample.service || true
python3 "$REPO/tools/diagnose_esp32_supervisor.py" | sed -n '1,60p'
if ! grep -qE '^open_basedir.*[:=] */?[^:]*gnss-private\.json' /etc/php/*/fpm/php.ini 2>/dev/null; then
    bash "$REPO/tools/allow_gnss_position_file.sh"
fi
echo "DONE: firmware $WANT is running and reporting."
