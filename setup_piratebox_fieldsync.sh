#!/bin/bash
#
# ONE-TIME setup (idempotent - re-run to push updates live): installs
# PirateBox FieldSync (docs/FIELDSYNC-DESIGN.md §10).
#
# What it does, and nothing else:
#   1. Creates the unprivileged system account `piratebox-fieldsync`
#      (no login shell, no home, no groups, no sudo).
#   2. Installs piratebox_fieldsync*.py to /usr/local/bin (root:root).
#   3. Creates /var/www/html/data/fieldsync/ (www-data, for the admin page's
#      settings and "sync now" requests) and seeds config.json from
#      etc/piratebox/fieldsync-initial-config.json ONLY if no config exists.
#   4. Adds FieldSync's two read paths to PHP-FPM's open_basedir and
#      reloads PHP-FPM (same approach as setup_piratebox_history.sh).
#   5. Installs and enables piratebox-fieldsync.service.
#
# What it deliberately does NOT do: change networking, NetworkManager,
# DHCP, DNS, nftables, hostapd, dnsmasq or the captive portal; grant any
# sudo; open any port. The optional field firewall profile is a separate,
# operator-supervised step (tools/fieldsync_firewall_apply.sh).
#
# Run with: sudo ./setup_piratebox_fieldsync.sh
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then
    echo "Re-run with sudo (installs a system service and edits php.ini)." >&2
    exit 1
fi
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR=/var/www/html/data/fieldsync

echo "== Account =="
if id piratebox-fieldsync >/dev/null 2>&1; then
    echo "  exists: piratebox-fieldsync"
else
    useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin \
        --user-group piratebox-fieldsync
    echo "  created: piratebox-fieldsync (system, nologin)"
fi

echo "== Program files =="
for f in piratebox_fieldsync.py piratebox_fieldsync_net.py piratebox_fieldsync_providers.py; do
    install -m 0644 -o root -g root "$REPO_DIR/$f" "/usr/local/bin/$f"
    echo "  installed: /usr/local/bin/$f"
done
chmod 0755 /usr/local/bin/piratebox_fieldsync.py

echo "== Settings directory =="
install -d -m 0775 -o www-data -g www-data "$DATA_DIR"
if [ ! -e "$DATA_DIR/config.json" ]; then
    install -m 0644 -o www-data -g www-data "$REPO_DIR/etc/piratebox/fieldsync-initial-config.json" "$DATA_DIR/config.json"
    echo "  seeded: $DATA_DIR/config.json (initial location - edit on /admin/fieldsync.php)"
else
    echo "  kept existing: $DATA_DIR/config.json"
fi

echo "== PHP-FPM open_basedir =="
PHP_VER=$(ls /etc/php/ | sort -V | tail -n 1)
PHP_INI="/etc/php/$PHP_VER/fpm/php.ini"
if [ -f "$PHP_INI" ]; then
    cp -a "$PHP_INI" "$PHP_INI.pre-fieldsync.$(date +%Y%m%d%H%M%S)"
    changed=0
    for p in /var/lib/piratebox-fieldsync /run/piratebox-fieldsync/status.json; do
        if grep -q "^open_basedir.*$p" "$PHP_INI"; then
            echo "  already present: $p"
        else
            sed -i "s|^open_basedir\s*=\s*\(.*\)|open_basedir = \1:$p|" "$PHP_INI"
            echo "  added: $p"
            changed=1
        fi
    done
    if [ "$changed" = 1 ]; then
        systemctl reload "php$PHP_VER-fpm" 2>/dev/null || systemctl restart "php$PHP_VER-fpm"
        echo "  reloaded php$PHP_VER-fpm"
    fi
else
    echo "  WARNING: $PHP_INI not found - the Situation Room will not see FieldSync data." >&2
fi

echo "== Service =="
install -m 0644 -o root -g root "$REPO_DIR/etc/systemd/system/piratebox-fieldsync.service" \
    /etc/systemd/system/piratebox-fieldsync.service
systemctl daemon-reload
systemctl enable piratebox-fieldsync.service
systemctl restart piratebox-fieldsync.service
sleep 3
systemctl --no-pager --lines=5 status piratebox-fieldsync.service || true
echo
ls -la /run/piratebox-fieldsync/ /var/lib/piratebox-fieldsync/ 2>&1 || true
echo
echo "Done. Watch it with: journalctl -u piratebox-fieldsync -f"
echo "Situation Room: http://<this box>/situation/   Admin: /admin/fieldsync.php"
