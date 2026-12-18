#!/bin/bash
#
# Installs PirateBox's timekeeping (docs/TIMEKEEPING.md). Run as root:
#   sudo bash tools/update_timekeeping.sh
#
# What it changes:
#   - installs ONE package, chrony, from Debian. The same step removes
#     systemd-timesyncd: both set the clock, so Debian allows only one.
#   - puts etc/chrony/chrony.conf and a small addition to chrony.service in place
#   - updates the hardware supervisor, the status helper and the OLED daemon,
#     and restarts those three services
# The clock is not set by this script. Wi-Fi, network, web server and the ESP32
# firmware are not touched; XP, voyages and trips are kept.
#
# Everything is checked and downloaded before the first change. If something
# fails on the way, the previous state is put back. To go back later (works
# without Internet):
#   sudo bash tools/update_timekeeping.sh --undo <folder printed at the end>

set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "This must be run as root (sudo bash tools/update_timekeeping.sh)." >&2; exit 1; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN=/usr/local/bin
STATE=/var/lib/piratebox-clock
SUPERVISOR=piratebox-esp32-supervisor.service
EXPORT=/run/piratebox-esp32/esp32-public.json
STATUS=/run/piratebox/status.json
UNIT=/etc/systemd/system/piratebox-status.service
DROPIN=/etc/systemd/system/chrony.service.d/piratebox.conf
CONF=/etc/chrony/chrony.conf
SOCKET=/run/chrony.gnss.sock
FILES=(piratebox_clock.py piratebox_esp32_supervisor.py piratebox_status_helper.sh)
export DEBIAN_FRONTEND=noninteractive UCF_FORCE_CONFFOLD=1
APT=(apt-get -y -q --no-install-recommends -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef)

put_back() {
    if ! dpkg-query -W -f='${db:Status-Status}' systemd-timesyncd 2>/dev/null | grep -qx installed; then
        "${APT[@]}" install "$1"/old/systemd-timesyncd_*.deb
    fi
    rm -f /etc/systemd/system/chrony.service.d/piratebox.conf
    for f in "${FILES[@]}"; do if [ -e "$1/$f" ]; then install -o root -g root -m 0755 "$1/$f" "$BIN/$f"; fi; done
    if [ ! -e "$1/piratebox_clock.py" ]; then rm -f /usr/local/bin/piratebox_clock.py; fi
    install -o root -g root -m 0644 "$1/piratebox-status.service" "$UNIT"
    systemctl daemon-reload
    systemctl enable --now systemd-timesyncd.service
    systemctl restart "$SUPERVISOR"
    systemctl start piratebox-status.service
}

if [ "${1:-}" = "--undo" ]; then
    { [ -e "${2:-}/piratebox-status.service" ] && ls "$2"/old/systemd-timesyncd_*.deb >/dev/null 2>&1; } || { echo "No kept files in '${2:-}'. Nothing changed." >&2; exit 1; }
    put_back "$2"
    echo "Previous time service and files restored from $2. (The OLED text and the website understand both.)"
    exit 0
fi

echo "== 1/5 Checking and downloading (nothing is changed yet) =="
stop() { echo "$* Nothing was changed." >&2; exit 1; }
for f in "${FILES[@]/#/$REPO/}" "$REPO/etc/chrony/chrony.conf" "$REPO/etc/systemd/system/chrony.service.d/piratebox.conf" \
         "$REPO/etc/systemd/system/piratebox-status.service" "$REPO/tools/update_progression.sh"; do
    [ -e "$f" ] || stop "Missing: $f."
done
python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "$REPO/piratebox_clock.py" "$REPO/piratebox_esp32_supervisor.py"
bash -n "$REPO/piratebox_status_helper.sh"
systemctl is-active --quiet "$SUPERVISOR" || stop "$SUPERVISOR is not running."
systemctl is-active --quiet piratebox-oled.service || stop "piratebox-oled.service is not running."
id -u piratebox-gpio >/dev/null || stop "The account piratebox-gpio is missing."
[ "$(df --output=avail -k /var | tail -1)" -gt 102400 ] || stop "Less than 100 MB free."
if dpkg --audit | grep -q .; then stop "Another package installation is unfinished (dpkg --audit)."; fi

FIRST=1
if dpkg-query -W -f='${db:Status-Status}' chrony 2>/dev/null | grep -qx installed; then FIRST=0; fi
KEEP="$STATE/update-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$STATE"
mkdir -m 0755 "$KEEP" "$KEEP/new" "$KEEP/old"
if [ "$FIRST" = 1 ]; then
    VERSION=$(dpkg-query -W -f='${Version}' systemd-timesyncd) || stop "systemd-timesyncd is not installed, so there would be nothing to go back to."
    (cd "$KEEP/old" && apt-get -q download "systemd-timesyncd=$VERSION") || stop "The present time service could not be downloaded as a way back. Is there Internet access? (sudo apt-get update may help.)"
    (cd "$KEEP/new" && apt-get -q download chrony) || stop "chrony could not be downloaded."
    PLAN=$(apt-get -s --no-install-recommends install "$KEEP"/new/chrony_*.deb | grep -E '^(Inst|Remv) ' | awk '{print $1, $2}' | sort)
    [ "$PLAN" = "$(printf 'Inst chrony\nRemv systemd-timesyncd')" ] || stop "apt would do more than expected: $PLAN."
    mkdir "$KEEP/new/look"
    dpkg-deb -x "$KEEP"/new/chrony_*.deb "$KEEP/new/look"
    "$KEEP/new/look/usr/sbin/chronyd" -p -f "$REPO/etc/chrony/chrony.conf" >/dev/null || stop "chronyd does not accept etc/chrony/chrony.conf."
else
    PREVIOUS=$(ls -d "$STATE"/update-*/old/systemd-timesyncd_*.deb 2>/dev/null | tail -1)
    if [ -n "$PREVIOUS" ]; then cp -p "$PREVIOUS" "$KEEP/old/"; fi
    chronyd -p -f "$REPO/etc/chrony/chrony.conf" >/dev/null || stop "chronyd does not accept etc/chrony/chrony.conf."
fi
for f in "${FILES[@]}"; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done
cp -p "$UNIT" "$KEEP/"
if [ -e "$CONF" ]; then cp -p "$CONF" "$KEEP/"; fi
if [ "$FIRST" = 1 ]; then
    echo "Ready. This installs the package chrony and removes systemd-timesyncd (kept for --undo)."
    read -r -p "Type yes to go on: " ANSWER
    [ "$ANSWER" = yes ] || stop "Stopped."
fi

trap 'trap - ERR; echo "UPDATE FAILED - putting the previous state back." >&2; put_back "$KEEP"; echo "Previous state restored." >&2; exit 1' ERR

echo "== 2/5 Supervisor and status helper =="
for f in "${FILES[@]}"; do install -o root -g root -m 0755 "$REPO/$f" "$BIN/$f"; done
install -o root -g root -m 0644 "$REPO/etc/systemd/system/piratebox-status.service" "$UNIT"
systemctl daemon-reload
systemctl restart "$SUPERVISOR"
measures() { python3 -c 'import json,sys,time
d = json.load(open(sys.argv[1]))
sys.exit(0 if d["connected"] and time.time() - d["generated_at"] < 15 and "state" in d["sensors"]["gnss"]["clock"] else 1)' "$EXPORT" 2>/dev/null; }
for _ in $(seq 1 40); do if measures; then break; fi; sleep 1; done
measures
systemctl start piratebox-status.service

echo "== 3/5 Time service =="
install -d -m 0755 /etc/chrony "$(dirname "$DROPIN")"
install -o root -g root -m 0644 "$REPO/etc/systemd/system/chrony.service.d/piratebox.conf" "$DROPIN"
install -o root -g root -m 0644 "$REPO/etc/chrony/chrony.conf" "$CONF"
systemctl daemon-reload
if [ "$FIRST" = 1 ]; then "${APT[@]}" install "$KEEP"/new/chrony_*.deb; fi
systemctl enable chrony.service >/dev/null 2>&1
systemctl restart chrony.service
cmp "$REPO/etc/chrony/chrony.conf" "$CONF"
for _ in $(seq 1 90); do if chronyc -n -h 127.0.0.1 tracking 2>/dev/null | grep -q "Leap status *: Normal"; then break; fi; sleep 1; done
chronyc -n -h 127.0.0.1 tracking | grep -q "Leap status *: Normal"
[ "$(stat -c '%U %a' "$SOCKET")" = "piratebox-gpio 600" ]
if systemctl is-active --quiet systemd-timesyncd.service; then echo "systemd-timesyncd is still running." >&2; false; fi
systemctl start piratebox-status.service
python3 - "$STATUS" <<'PY'
import json, sys
c = json.load(open(sys.argv[1]))["time_source"]["clock"]
print(f"Clock kept by: {c['source']}. Hardware clock: {c['rtc']['health']}.")
assert c["service"] == "chrony" and c["synchronized"]
PY
trap - ERR
rm -rf "${KEEP:?}/new"

echo "== 4/5 OLED =="
bash "$REPO/tools/update_progression.sh"

echo "== 5/5 Satellites against the clock (about 70 s) =="
sleep 70
chronyc -n -h 127.0.0.1 sources
python3 - "$EXPORT" <<'PY'
import json, sys
c = json.load(open(sys.argv[1]))["sensors"]["gnss"]["clock"]
print(f"Satellite measurement: {c['state']}, {c['offset_ms']} ms (+-{c['uncertainty_ms']} ms), passed to chronyd: {'yes' if c['feeding'] else 'no'}")
PY
systemctl --failed --no-legend
echo "DONE. Undo: sudo bash tools/update_timekeeping.sh --undo $KEEP"
