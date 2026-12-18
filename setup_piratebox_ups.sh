#!/bin/bash
#
# Installs Waveshare UPS HAT (D) battery monitoring (2026-12-03) - see
# docs/POWER-UPS-DESIGN.md §5-§9 and piratebox_ups.py's own header.
#
# Installs/updates five root-owned files in /usr/local/bin and restarts
# exactly one service (piratebox-oled, a few seconds of blank display):
#   piratebox_ups.py            NEW - the only UPS I2C reader (read-only)
#   piratebox_status_helper.sh  publishes the "ups" block in status.json
#   piratebox_history_sampler.py  records UPS voltage/current/power
#   piratebox_oled_daemon.py    Health-page battery line + battery alerts
#   piratebox_glance.py         "BATTERY" glance page
#   piratebox_ups_shutdown.py   low-battery graceful shutdown logic (2026-12-03,
#                               POWER-UPS-DESIGN.md §13), imported by piratebox_ups.py
#   set_piratebox_ups_autoshutdown.sh  operator control: status / disabled /
#                               dry-run / enabled / test-shutdown
# and, ONLY IF ABSENT, /etc/piratebox/ups-autoshutdown.conf with
# mode=disabled. An existing config (e.g. already enabled) is never
# overwritten, so reinstalling never silently changes protection.
#
# Deliberately does NOT: add a service, timer, user, group, sudoers rule,
# or php.ini change; touch networking; write any I2C register; enable
# automatic shutdown (it installs DISABLED; enabling is a separate,
# explicit `sudo set_piratebox_ups_autoshutdown.sh enabled`), or write
# anything to the HAT's MCU. piratebox_ups.py runs inside the existing root
# piratebox-status.timer tick (30s), the sampler and OLED daemon keep
# their existing accounts and only read status.json.
#
# Backs up every file it replaces to ~moose/piratebox-backups/ first.
# Rollback = copy those files back and `systemctl restart piratebox-oled`
# (piratebox_ups.py can simply be deleted; the helper then publishes
# "ups": null and every consumer falls back to its pre-UPS behaviour).
#
# Run with: sudo ./setup_piratebox_ups.sh      (idempotent)

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "This installs root-owned files into /usr/local/bin - re-run with sudo." >&2
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPERATOR=${PIRATEBOX_USER:-moose}   # the account that owns the project folder
BACKUP_DIR="/home/$OPERATOR/piratebox-backups/ups-hat-d-pre-$(date +%Y%m%d-%H%M%S)"

FILES_0755="piratebox_ups.py piratebox_status_helper.sh piratebox_ap_health.py piratebox_history_sampler.py piratebox_oled_daemon.py set_piratebox_ups_autoshutdown.sh piratebox_power_journal.py"
FILES_0644="piratebox_glance.py piratebox_ups_shutdown.py"

echo "== Pre-flight: syntax-check every file before installing anything =="
for f in piratebox_ups.py piratebox_ups_shutdown.py piratebox_ap_health.py piratebox_history_sampler.py piratebox_oled_daemon.py piratebox_glance.py piratebox_power_journal.py; do
    python3 -m py_compile "$REPO_DIR/$f"
done
bash -n "$REPO_DIR/piratebox_status_helper.sh"
bash -n "$REPO_DIR/set_piratebox_ups_autoshutdown.sh"
echo "  ok"

echo
echo "== Backing up current versions to $BACKUP_DIR =="
mkdir -p "$BACKUP_DIR"
for f in $FILES_0755 $FILES_0644; do
    if [ -f "/usr/local/bin/$f" ]; then
        cp -p "/usr/local/bin/$f" "$BACKUP_DIR/$f"
        echo "  backed up: $f"
    fi
done
chown -R "$OPERATOR:$OPERATOR" "$BACKUP_DIR"

echo
echo "== Installing to /usr/local/bin (root:root) =="
for f in $FILES_0755; do
    install -m 0755 -o root -g root "$REPO_DIR/$f" "/usr/local/bin/$f"
    echo "  installed (0755): $f"
done
for f in $FILES_0644; do
    install -m 0644 -o root -g root "$REPO_DIR/$f" "/usr/local/bin/$f"
    echo "  installed (0644): $f"
done

echo
echo "== Autoshutdown config =="
if [ -f /etc/piratebox/ups-autoshutdown.conf ]; then
    echo "  kept existing /etc/piratebox/ups-autoshutdown.conf: $(grep -E '^\s*mode\s*=' /etc/piratebox/ups-autoshutdown.conf || echo 'no mode line (= disabled)')"
else
    install -d -m 0755 -o root -g root /etc/piratebox
    install -m 0644 -o root -g root "$REPO_DIR/etc/piratebox/ups-autoshutdown.conf" /etc/piratebox/ups-autoshutdown.conf
    echo "  installed /etc/piratebox/ups-autoshutdown.conf (mode=disabled)"
fi
echo
echo "== Shunt calibration =="
# 2026-12-05: no file = provisional 0.01 ohm (operator-approved,
# POWER-UPS-DESIGN.md §14). To go back to the schematic value:
#   echo shunt_ohms=0.05 | sudo tee /etc/piratebox/ups-calibration.conf
if [ -f /etc/piratebox/ups-calibration.conf ]; then
    echo "  kept existing /etc/piratebox/ups-calibration.conf: $(grep -E '^\s*shunt_ohms' /etc/piratebox/ups-calibration.conf || echo 'no shunt_ohms line (= provisional 0.01)')"
else
    echo "  none - provisional 0.01 ohm in use (revert: shunt_ohms=0.05 in /etc/piratebox/ups-calibration.conf)"
fi

echo
echo "== Power journal (boot / orderly-stop markers, §16) =="
install -m 0644 -o root -g root "$REPO_DIR/etc/systemd/system/piratebox-power-journal.service" /etc/systemd/system/
systemctl daemon-reload
if systemctl is-active --quiet piratebox-power-journal; then
    echo "  already running (its boot record for this boot exists)"
else
    systemctl enable --now piratebox-power-journal.service
fi
python3 /usr/local/bin/piratebox_power_journal.py show | tail -3

echo
echo "== Read-only UPS probe (no register writes) =="
python3 /usr/local/bin/piratebox_ups.py || echo "  (battery monitor not answering - see docs/POWER-UPS-DESIGN.md §10)"

echo
echo "== Publishing a fresh status.json now (instead of waiting up to 30s) =="
systemctl start piratebox-status.service
python3 -c "import json; d=json.load(open('/run/piratebox/status.json')); u=d.get('ups'); print('  ups.monitor =', u.get('monitor') if isinstance(u, dict) else u); print('  autoshutdown =', (u or {}).get('autoshutdown'))"

echo
echo "== Restarting the OLED daemon to load the new display code =="
systemctl restart piratebox-oled
sleep 3
systemctl is-active piratebox-oled

echo
echo "== Verifying =="
ls -la /usr/local/bin/piratebox_ups.py /usr/local/bin/piratebox_status_helper.sh \
       /usr/local/bin/piratebox_history_sampler.py /usr/local/bin/piratebox_oled_daemon.py \
       /usr/local/bin/piratebox_glance.py /usr/local/bin/piratebox_ups_shutdown.py \
       /usr/local/bin/set_piratebox_ups_autoshutdown.sh /etc/piratebox/ups-autoshutdown.conf
systemctl --failed --no-pager

echo
echo "Done. Backups: $BACKUP_DIR"
