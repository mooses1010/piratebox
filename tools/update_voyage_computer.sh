#!/bin/bash
#
# Installs the Voyage Computer (docs/VOYAGE-COMPUTER.md) and later changes to
# it. Run as root:   sudo bash tools/update_voyage_computer.sh
#
# Touches four Python files of the hardware supervisor and, through
# tools/update_progression.sh, the OLED daemon's. Restarts those two services.
# Does not touch the ESP32 firmware, any unit file, the web site or the
# network. The previous files are kept; if the supervisor does not come back
# healthy they are put back automatically. To go back later:
#   sudo bash tools/update_voyage_computer.sh --undo <folder printed at the end>
# (trip data in /var/lib/piratebox-esp32/trips.json is left alone by both).

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "This must be run as root (sudo bash tools/update_voyage_computer.sh)." >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN=/usr/local/bin
SERVICE=piratebox-esp32-supervisor.service
PRIVATE=/run/piratebox-esp32/gnss-private.json
FILES=(piratebox_trip.py piratebox_gnss.py piratebox_esp32_supervisor.py piratebox_esp32_client.py)

put_back() {
    for f in "${FILES[@]}"; do if [ -e "$1/$f" ]; then install -o root -g root -m 0755 "$1/$f" "$BIN/$f"; fi; done
    if [ ! -e "$1/piratebox_trip.py" ]; then rm -f /usr/local/bin/piratebox_trip.py; fi
    systemctl restart "$SERVICE"
}

if [ "${1:-}" = "--undo" ]; then
    [ -e "${2:-}/piratebox_gnss.py" ] || { echo "No kept files in '${2:-}'. Nothing changed." >&2; exit 1; }
    put_back "$2"
    systemctl restart piratebox-oled.service
    echo "Previous supervisor files restored from $2."
    exit 0
fi

echo "== 1/4 Checking =="
for f in "${FILES[@]/#/$REPO/}" "$REPO/tools/update_progression.sh"; do
    [ -e "$f" ] || { echo "Missing: $f. Nothing was changed." >&2; exit 1; }
done
python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "${FILES[@]/#/$REPO/}"
systemctl is-active --quiet "$SERVICE" || { echo "$SERVICE is not running. Nothing was changed." >&2; exit 1; }

echo "== 2/4 Hardware supervisor =="
KEEP="/var/lib/piratebox-esp32/update-$(date +%Y%m%d-%H%M%S)"
mkdir -m 0750 "$KEEP"
for f in "${FILES[@]}"; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done
trap 'trap - ERR; echo "UPDATE FAILED - putting the previous files back." >&2; put_back "$KEEP"; exit 1' ERR
for f in "${FILES[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
systemctl restart "$SERVICE"
ready() {
    python3 - "$PRIVATE" <<'PY'
import json, sys, time
try:
    d = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    sys.exit(1)
sys.exit(0 if isinstance(d.get("trips"), dict) and time.time() - d["generated_at"] < 15 else 1)
PY
}
for _ in $(seq 1 45); do if ready; then break; fi; sleep 1; done
ready
[ "$(stat -c '%a %U %G' "$PRIVATE")" = "640 piratebox-gpio www-data" ]
systemctl is-active --quiet "$SERVICE"
trap - ERR
echo "Supervisor is running with the Voyage Computer. Previous files: $KEEP"

echo "== 3/4 Captain's Log and OLED =="
bash "$REPO/tools/update_progression.sh"

echo "== 4/4 A minute of standing still must count nothing (leave PirateBox where it is) =="
sleep 60
python3 - "$PRIVATE" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
t, o, f = d["trips"], d["odometer"], d["trips"]["filter"]
print(f"Satellite fix: {'yes' if t['now'] else 'no'}; altitude steadied by pressure: {'yes' if f['pressure'] else 'no'}; "
      f"distance counted: {o['metres']:.0f} m; jumps rejected: {f['jumps']}")
print("OK: no false movement." if o["metres"] == 0 else "NOTE: some movement was counted. Expected only if PirateBox was moved.")
PY
echo "DONE. Undo: sudo bash tools/update_voyage_computer.sh --undo $KEEP"
