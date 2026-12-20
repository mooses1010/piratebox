#!/bin/bash
#
# Applies the OLED daemon and its imported modules (piratebox_
# progression.py, piratebox_oled_daemon.py, piratebox_bh1750.py) to the
# live install and restarts piratebox-oled.service. Run as root:
#   sudo bash tools/update_progression.sh
#
# WHY THIS IS NEEDED (2026-09-06, Captain's Log achievement-description
# round): these files are imported/run in-process, once, at
# piratebox-oled.service startup - there is no hot-reload path, so a
# source change only takes effect after the file is replaced on disk
# AND the service is restarted. The live copies are root-owned
# (-rwxr-xr-x root:root) under /usr/local/bin/ - this repo's own copies
# change nothing live until this script (or the equivalent manual
# steps) runs, exactly the same "repo vs. deployed" split this
# project's other optional capabilities (OpenWebRX+, etc.) already have
# their own update scripts for. Kept under its original name (this was
# the first such script for the OLED subsystem) even though its scope
# has grown alongside the subsystem it deploys - a repeatable, narrowly-
# scoped script beats asking the operator to re-derive several copy
# commands from memory each round.
#
# 2026-09-07 (BH1750 ambient light sensor commissioning): extended to
# also deploy piratebox_oled_daemon.py (gained a startup-time
# registration of the new sensor into Progression's HARDWARE_SIGNALS
# registry - see that file's own comment right after Progression loads)
# and the new piratebox_bh1750.py module itself (all direct I2C access
# to the sensor - see its own header). Both copies are skipped
# harmlessly if the sensor is never wired on a given install -
# piratebox_oled_daemon.py's registration is already wrapped in its own
# try/except, degrading to "signal stays unregistered" exactly like a
# missing Progression subsystem already does.
#
# 2026-09-07, later still (ambient light At-a-Glance page): extended
# again to also deploy piratebox_glance.py - gained a new "ambient"
# GLANCE_PAGES entry consuming the same bh1750_module reference
# piratebox_oled_daemon.py already keeps (no new I2C reader, no second
# poller - see that file's own build_glance_metrics() comment). Same
# graceful-absence behavior: on an install with no BH1750, the page is
# simply never eligible (ambient_lux stays None), never a broken-
# looking placeholder.
#
# SAFE BY CONSTRUCTION: this script touches only these files and
# restarts exactly one already-optional, already-isolated service
# (piratebox-oled.service has no Requires=/BindsTo= on any core
# PirateBox service in either direction - see that unit file's own
# header). A bad copy or a restart failure here cannot affect
# hostapd/dnsmasq/nginx/php-fpm or any core PirateBox function - worst
# case, Silly Mode/the OLED face stops updating until fixed.
#
# Durable state (2026-12-16, docs/PROGRESSION-RELIABILITY.md): XP,
# achievements and history are never reset. The save is copied first, and if
# the running daemon predates save-on-stop, the progress it only holds in
# memory is copied out, checked, and becomes the save. On any failure the
# previous code is put back. An achievement a device already discovered before
# this update keeps its exact unlock timestamp and XP; it simply gains
# a description the next time the daemon builds its public summary.

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "This must be run as root (sudo bash tools/update_progression.sh)." >&2
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

BIN=/usr/local/bin
STATE_DIR=/var/lib/piratebox-oled
SAVE="$STATE_DIR/progression.json"
STAMP=$(date +%Y%m%d-%H%M%S)
KEEP="$STATE_DIR/update-$STAMP"        # save, rescued state and old code, kept
UNIT=/etc/systemd/system/piratebox-oled.service
TMPFILES=/etc/tmpfiles.d/piratebox-tmp.conf
FILES=(piratebox_rpg.py piratebox_quips.py piratebox_progression.py piratebox_oled_daemon.py piratebox_expressions.py
       piratebox_glance.py piratebox_bh1750.py piratebox_fieldsync_oled.py piratebox_admin_tls_oled.py
       piratebox_touch.py piratebox_oled_panel.py piratebox_oled_screen.py piratebox_oled_art.py piratebox_oled_acts.py
       piratebox_oled_pages.py piratebox_oled_flair.py)

python3 -c 'import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f)' "${FILES[@]/#/$REPO_ROOT/}"

mkdir -m 0750 "$KEEP"
for f in "${FILES[@]}"; do if [ -e "$BIN/$f" ]; then cp -p "$BIN/$f" "$KEEP/"; fi; done
cp -p "$BIN/piratebox-silly" "$UNIT" "$TMPFILES" "$KEEP/"
if [ -e "$SAVE" ]; then cp -p "$SAVE" "$KEEP/progression.json"; fi

# A daemon from before 2026-12-16 does not save when stopped. Copy its unsaved
# progress out of memory first, and refuse to stop it if that fails.
PID=$(systemctl show -p MainPID --value piratebox-oled)
RESCUED=""
if [ "${PID:-0}" -gt 0 ] && [ -e "$SAVE" ] && ! grep -q "^class Saver" "$BIN/piratebox_progression.py"; then
    if python3 "$REPO_ROOT/tools/progression_memory_rescue.py" --pid "$PID" --disk "$SAVE" --out "$KEEP/rescued.json"; then
        RESCUED="$KEEP/rescued.json"
    elif [ "${1:-}" != "--accept-progress-loss" ]; then
        echo >&2
        echo "STOPPED: nothing was installed or restarted; the running daemon still holds its progress." >&2
        echo "To update anyway and lose what it never saved, re-run with --accept-progress-loss." >&2
        exit 1
    fi
fi

rollback() {
    trap - ERR
    echo "UPDATE FAILED - putting the previous code back. Progression data is kept." >&2
    systemctl stop piratebox-oled || true
    for f in "${FILES[@]}" piratebox-silly; do if [ -e "$KEEP/$f" ]; then cp -p "$KEEP/$f" "$BIN/$f"; fi; done
    cp -p "$KEEP/piratebox-oled.service" "$UNIT"
    cp -p "$KEEP/piratebox-tmp.conf" "$TMPFILES"
    systemctl daemon-reload
    systemctl start piratebox-oled || true
    exit 1
}
trap rollback ERR

systemctl stop piratebox-oled
if [ -n "$RESCUED" ]; then
    install -o piratebox-gpio -g gpio -m 0640 "$RESCUED" "$SAVE.rescued"
    mv "$SAVE.rescued" "$SAVE"
    sync -f "$SAVE"
fi
for f in "${FILES[@]}" piratebox-silly; do
    install -o root -g root -m 0755 "$REPO_ROOT/$f" "$BIN/$f"
    echo "Installed $BIN/$f"
done
install -o root -g root -m 0644 "$REPO_ROOT/etc/systemd/system/piratebox-oled.service" "$UNIT"
install -o root -g root -m 0644 "$REPO_ROOT/etc/tmpfiles.d/piratebox-tmp.conf" "$TMPFILES"
systemctl daemon-reload
systemctl start piratebox-oled
sleep 12

# The new daemon must be up and have saved a state at least as far along as
# what it was given.
systemctl is-active --quiet piratebox-oled
python3 - "$SAVE" "${RESCUED:-$KEEP/progression.json}" <<'PYEOF'
import json, os, sys, time
new = json.load(open(sys.argv[1]))
if os.path.exists(sys.argv[2]):
    old = json.load(open(sys.argv[2]))
    assert new["device"] == old["device"], "identity changed"
    assert new["xp"]["total"] >= old["xp"]["total"] and new["xp"]["level"] >= old["xp"]["level"], "XP went back"
    assert new["achievements"][:len(old["achievements"])] == old["achievements"], "achievements changed"
    assert new["stats"]["lifetime_uptime_seconds"] >= old["stats"]["lifetime_uptime_seconds"], "uptime went back"
assert time.time() - new["updated_at"] < 60, "the new daemon has not saved"
print(f"Verified: {new['device']['name']}, level {new['xp']['level']}, {new['xp']['total']} XP, "
      f"{new['stats']['lifetime_uptime_seconds'] / 86400:.2f} days, {len(new['achievements'])} achievements.")
PYEOF
trap - ERR
echo "Previous code and save kept in $KEEP"
systemctl status piratebox-oled --no-pager -l || true
echo
echo "Recent journal:"
journalctl -u piratebox-oled --no-pager -n 20 || true
