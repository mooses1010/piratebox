#!/bin/bash
#
# Installs the "on USB but not usable" message (docs/ESP32-SUPERVISOR-DESIGN.md
# section 28). Run as root:   sudo bash tools/update_esp32_usb_message.sh
#
# Replaces one Python file and restarts one service, the hardware supervisor
# (a few seconds without sensor readings), then copies the website with
# piratebox_deploy.sh. No firmware, unit file, setting or data is touched. If
# the supervisor does not come back as it was, the previous file is put back.
# Undo: sudo bash tools/update_esp32_usb_message.sh --undo <folder printed at the end>

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash tools/update_esp32_usb_message.sh" >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FILE=piratebox_esp32_supervisor.py
BIN=/usr/local/bin
SERVICE=piratebox-esp32-supervisor.service
EXPORT=/run/piratebox-esp32/esp32-public.json

put_back() { install -o root -g root -m 0755 "$1/$FILE" "$BIN/$FILE"; systemctl restart "$SERVICE"; }

if [ "${1:-}" = "--undo" ]; then
    [ -e "${2:-}/$FILE" ] || { echo "No kept file in '${2:-}'. Nothing changed." >&2; exit 1; }
    put_back "$2"
    echo "Previous supervisor restored. The website needs no undo: without the new field it behaves as before."
    exit 0
fi

# was the board connected, and does the export carry the new field?
look() { python3 - "$EXPORT" "$1" <<'PY'
import json, sys, time
try:
    d = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    sys.exit(1)
ok = {"connected": d.get("connected") is True and not d.get("stale") and d.get("fw_version") is not None,
      "new": "usb_unusable" in d}[sys.argv[2]]
sys.exit(0 if ok and time.time() - d.get("generated_at", 0) < 15 else 1)
PY
}

echo "== 1/3 Checking =="
python3 -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' "$REPO/$FILE"
grep -qxF "SRC=\"$REPO/var/www/html/\"" "$BIN/piratebox_deploy.sh" || { echo "Run this from the folder piratebox_deploy.sh copies from. Nothing was changed." >&2; exit 1; }
systemctl is-active --quiet "$SERVICE" || { echo "$SERVICE is not running. Nothing was changed." >&2; exit 1; }
WAS=no; if look connected; then WAS=yes; fi
echo "ESP32 connected before: $WAS"

echo "== 2/3 Hardware supervisor =="
KEEP="/var/lib/piratebox-esp32/update-$(date +%Y%m%d-%H%M%S)"
mkdir -m 0750 "$KEEP"
cp -p "$BIN/$FILE" "$KEEP/"
trap 'trap - ERR; echo "UPDATE FAILED - putting the previous file back." >&2; put_back "$KEEP"; exit 1' ERR
install -o root -g root -m 0755 "$REPO/$FILE" "$BIN/$FILE"
systemctl restart "$SERVICE"
ready() { look new && { [ "$WAS" = no ] || look connected; }; }
for _ in $(seq 45); do if ready; then break; fi; sleep 1; done
ready
systemctl is-active --quiet "$SERVICE"
trap - ERR
echo "Supervisor is running. Previous file: $KEEP"

echo "== 3/3 Website =="
"$BIN/piratebox_deploy.sh"
echo "DONE. Undo: sudo bash tools/update_esp32_usb_message.sh --undo $KEEP"
