#!/bin/bash
#
# ONE-TIME setup (idempotent): installs PirateBox Mesh Communications
# (docs/MESH-DESIGN.md §11).
#
#   1. System account `piratebox-mesh` (nologin), member of `dialout` only
#      through the unit's SupplementaryGroups.
#   2. piratebox_mesh*.py -> /usr/local/bin (root-owned).
#   3. /var/www/html/data/mesh/ (www-data) for policy, passes, queue and
#      radio selection; seeded with the safe default policy (transmission
#      OFF, nothing public) only if absent.
#   4. www-data joins group `piratebox-mesh` so the operator page can read
#      /run/piratebox-mesh/private.json (0640); PHP-FPM open_basedir gains
#      /run/piratebox-mesh; PHP-FPM restarted (group change needs a restart).
#   5. usbserial + cdc_acm loaded at boot (/etc/modules-load.d), so the
#      unit's DeviceAllow=char-ttyUSB/char-ttyACM resolve at start.
#   6. piratebox-mesh.service enabled and (re)started.
#
# Does NOT: open, probe or configure any radio (nothing is opened until an
# operator selects one on /admin/mesh.php), install packages (pyserial is
# already present), touch networking, or grant sudo.
#
# Run with: sudo ./setup_piratebox_mesh.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Re-run with sudo." >&2; exit 1; }
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR=/var/www/html/data/mesh

python3 -c 'import serial' || { echo "pyserial missing (python3-serial) - stopping; ask the operator before installing anything." >&2; exit 1; }

echo "== Account =="
id piratebox-mesh >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --user-group piratebox-mesh
id piratebox-mesh

echo "== Program files =="
for f in piratebox_mesh.py piratebox_mesh_proto.py piratebox_mesh_policy.py piratebox_mesh_hub.py; do
    python3 -m py_compile "$REPO_DIR/$f"
    install -m 0644 -o root -g root "$REPO_DIR/$f" "/usr/local/bin/$f"
done
chmod 0755 /usr/local/bin/piratebox_mesh.py

echo "== Data directory =="
install -d -m 0775 -o www-data -g www-data "$DATA_DIR"
if [ ! -e "$DATA_DIR/policy.json" ]; then
    python3 -I -c 'import sys,json;sys.path.insert(0,"/usr/local/bin");import piratebox_mesh_policy as p;print(json.dumps(p.DEFAULT_POLICY))' > "$DATA_DIR/policy.json"
    chown www-data:www-data "$DATA_DIR/policy.json"
    echo "  seeded safe default policy (website transmission OFF)"
fi

echo "== Web access to operator status =="
if id -nG www-data | tr ' ' '\n' | grep -qx piratebox-mesh; then echo "  www-data already in piratebox-mesh"; else usermod -aG piratebox-mesh www-data; echo "  added www-data to piratebox-mesh"; fi
PHP_VER=$(ls /etc/php/ | sort -V | tail -n 1)
PHP_INI="/etc/php/$PHP_VER/fpm/php.ini"
if ! grep -q '^open_basedir.*/run/piratebox-mesh' "$PHP_INI"; then
    cp -a "$PHP_INI" "$PHP_INI.pre-mesh.$(date +%Y%m%d%H%M%S)"
    sed -i "s|^open_basedir\s*=\s*\(.*\)|open_basedir = \1:/run/piratebox-mesh|" "$PHP_INI"
    echo "  open_basedir += /run/piratebox-mesh"
fi
systemctl restart "php$PHP_VER-fpm"

echo "== Serial driver cores (load before the sandboxed service starts) =="
install -m 0644 -o root -g root "$REPO_DIR/etc/modules-load.d/piratebox-mesh.conf" /etc/modules-load.d/
modprobe usbserial
modprobe cdc_acm
grep -E ' tty(USB|ACM)$' /proc/devices

echo "== Service =="
install -m 0644 -o root -g root "$REPO_DIR/etc/systemd/system/piratebox-mesh.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable piratebox-mesh.service
systemctl restart piratebox-mesh.service
sleep 4
systemctl --no-pager --lines=5 status piratebox-mesh.service || true
ls -la /run/piratebox-mesh/ || true
echo "Done. Operator page: /admin/mesh.php (from the management network). Public: /mesh/"
