#!/usr/bin/env bash
# Install visitor-AP health monitoring (2026-12-04):
#   piratebox_ap_health.py      -> /usr/local/bin (0755, root)
#   piratebox_status_helper.sh  -> /usr/local/bin (0755, root; embeds "ap_health")
# Read-only monitoring - no new service, no timer, no recovery actions; it
# runs inside the existing piratebox-status.timer poll.
# Rollback: the previous helper is copied to the backup dir printed below;
# copy it back to /usr/local/bin and delete /usr/local/bin/piratebox_ap_health.py.
# Run with: sudo ./setup_piratebox_ap_health.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPERATOR=${PIRATEBOX_USER:-moose}   # the account that owns the project folder
BACKUP_DIR="/home/$OPERATOR/piratebox-backups/ap-health-pre-$(date +%Y%m%d-%H%M%S)"

echo "== Pre-flight =="
python3 -m py_compile "$REPO_DIR/piratebox_ap_health.py"
bash -n "$REPO_DIR/piratebox_status_helper.sh"
echo "  ok"

echo "== Backup to $BACKUP_DIR =="
mkdir -p "$BACKUP_DIR"
for f in piratebox_status_helper.sh piratebox_ap_health.py; do
    [ -f "/usr/local/bin/$f" ] && cp -a "/usr/local/bin/$f" "$BACKUP_DIR/" && echo "  saved $f"
done
chown -R "$OPERATOR:$OPERATOR" "$BACKUP_DIR"

echo "== Install =="
install -m 0755 -o root -g root "$REPO_DIR/piratebox_ap_health.py" /usr/local/bin/piratebox_ap_health.py
install -m 0755 -o root -g root "$REPO_DIR/piratebox_status_helper.sh" /usr/local/bin/piratebox_status_helper.sh
echo "  installed"

echo "== One status poll now =="
systemctl start piratebox-status.service
sleep 1
python3 - <<'PY'
import json
s = json.load(open("/run/piratebox/status.json"))
a = s.get("ap_health")
print("  ap_health:", "missing" if a is None else f"{a['state']} - {a['summary']}")
PY
