#!/bin/bash
#
# PirateBox Wi-Fi uplink (docs/WIRELESS-UPLINK-DESIGN.md §8). Three steps,
# each run by the operator with sudo; NOTHING here runs automatically.
#
#   sudo ./setup_piratebox_wifi_uplink.sh install   # inert pieces only
#   sudo ./setup_piratebox_wifi_uplink.sh enable    # supervised: hand wlan0 to NetworkManager
#   sudo ./setup_piratebox_wifi_uplink.sh disable   # rollback of enable (always safe)
#   ./setup_piratebox_wifi_uplink.sh status
#
# install: helper -> /usr/local/bin, piratebox-uplink.{path,service},
#   tmpfs exchange dirs, PHP open_basedir += /run/piratebox-uplink.
#   wlan0 stays unmanaged, so the admin page just says "not enabled".
# enable: refuses unless HTTPS-only admin is enforced and the field
#   firewall (with its wlan0 rules) is loaded. Backs up
#   99-piratebox.conf, removes wlan0 from unmanaged-devices (pb-ap stays),
#   reloads NetworkManager, sets FieldSync's wifi_uplink_interface, and
#   checks hostapd/pb-ap are untouched - if not, rolls back by itself.
# disable: wlan0 back to unmanaged, FieldSync back to Ethernet-only.
set -euo pipefail
action=${1:-}
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NMCONF=/etc/NetworkManager/conf.d/99-piratebox.conf
FSCONF=/var/www/html/data/fieldsync/config.json
need_root() { [ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }; }

set_fs_wifi() {   # $1 = interface name or "" to clear
    python3 -I - "$FSCONF" "$1" <<'PY'
import json, os, sys
path, iface = sys.argv[1], sys.argv[2]
try:
    cfg = json.load(open(path))
except (OSError, ValueError):
    cfg = {}
if iface:
    cfg["wifi_uplink_interface"] = iface
else:
    cfg.pop("wifi_uplink_interface", None)
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(cfg, f, indent=1)
st = os.stat(path) if os.path.exists(path) else None
if st:
    os.chown(tmp, st.st_uid, st.st_gid)
os.chmod(tmp, 0o664)
os.replace(tmp, path)
PY
}

ap_ok() { systemctl is-active --quiet hostapd && ip link show pb-ap 2>/dev/null | grep -q 'state UP'; }

case "$action" in
install)
    need_root
    python3 -m py_compile "$REPO_DIR/piratebox_uplink.py"
    install -m 0755 -o root -g root "$REPO_DIR/piratebox_uplink.py" /usr/local/bin/piratebox_uplink.py
    install -m 0644 -o root -g root "$REPO_DIR/etc/tmpfiles.d/piratebox-uplink.conf" /etc/tmpfiles.d/
    systemd-tmpfiles --create /etc/tmpfiles.d/piratebox-uplink.conf
    install -m 0644 -o root -g root "$REPO_DIR/etc/systemd/system/piratebox-uplink.path" /etc/systemd/system/
    install -m 0644 -o root -g root "$REPO_DIR/etc/systemd/system/piratebox-uplink.service" /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable --now piratebox-uplink.path
    PHP_VER=$(ls /etc/php/ | sort -V | tail -n 1)
    PHP_INI="/etc/php/$PHP_VER/fpm/php.ini"
    if ! grep -q '^open_basedir.*/run/piratebox-uplink' "$PHP_INI"; then
        cp -a "$PHP_INI" "$PHP_INI.pre-uplink.$(date +%Y%m%d%H%M%S)"
        sed -i "s|^open_basedir\s*=\s*\(.*\)|open_basedir = \1:/run/piratebox-uplink|" "$PHP_INI"
        echo "  open_basedir += /run/piratebox-uplink"
        systemctl restart "php$PHP_VER-fpm"
    fi
    python3 /usr/local/bin/piratebox_uplink.py status
    echo "Installed (inert: wlan0 is still unmanaged). Next, supervised: sudo $0 enable"
    ;;
enable)
    need_root
    [ -x /usr/local/bin/piratebox_uplink.py ] || { echo "run install first" >&2; exit 1; }
    grep -q '"enforced": *true' /etc/piratebox/admin-ca-public/info.json 2>/dev/null \
        || { echo "refusing: HTTPS-only admin is not enforced (setup_piratebox_admin_tls.sh enforce)" >&2; exit 1; }
    nft list chain inet filter eth0_ssh >/dev/null 2>&1 && nft list chain inet filter input | grep -q 'iifname "wlan0" drop' \
        || { echo "refusing: the field firewall with its wlan0 rules is not loaded (NETWORK-ISOLATION-VALIDATION.md §3)" >&2; exit 1; }
    ap_ok || { echo "refusing: the visitor access point is not healthy right now - fix that first" >&2; exit 1; }
    grep -q '^unmanaged-devices=.*interface-name:wlan0' "$NMCONF" || { echo "wlan0 already managed"; exit 0; }
    backup="$NMCONF.pre-uplink.$(date +%Y%m%d%H%M%S)"
    cp -a "$NMCONF" "$backup"
    sed -i 's/^unmanaged-devices=.*/unmanaged-devices=interface-name:pb-ap/' "$NMCONF"
    systemctl reload NetworkManager
    sleep 5
    pbstate=$(nmcli -t -f DEVICE,STATE device status | awk -F: '$1=="pb-ap"{print $2}')
    if ! ap_ok || [ "$pbstate" != "unmanaged" ]; then
        echo "visitor access point disturbed - rolling back" >&2
        cp -a "$backup" "$NMCONF"; systemctl reload NetworkManager
        exit 1
    fi
    set_fs_wifi wlan0
    python3 /usr/local/bin/piratebox_uplink.py status
    echo "Enabled. Add a network over HTTPS admin: https://10.0.0.1/admin/uplink.php  Undo: sudo $0 disable"
    ;;
disable)
    need_root
    set_fs_wifi ""
    if [ -f "$NMCONF" ] && ! grep -q '^unmanaged-devices=.*interface-name:wlan0' "$NMCONF"; then
        cp -a "$NMCONF" "$NMCONF.pre-uplink-disable.$(date +%Y%m%d%H%M%S)"
        sed -i 's/^unmanaged-devices=.*/unmanaged-devices=interface-name:wlan0;interface-name:pb-ap/' "$NMCONF"
        systemctl reload NetworkManager
    fi
    echo "Disabled: wlan0 unmanaged again, FieldSync Ethernet-only. Saved Wi-Fi profiles are kept"
    echo "(remove with: nmcli connection delete <name>, names start with pb-uplink-)."
    ;;
status)
    grep '^unmanaged-devices' "$NMCONF" || true
    nmcli -t -f DEVICE,TYPE,STATE device status | grep -E '^(wlan0|pb-ap):' || true
    [ -x /usr/local/bin/piratebox_uplink.py ] && echo "helper installed" || echo "helper not installed"
    systemctl is-enabled piratebox-uplink.path 2>/dev/null || true
    ;;
*)
    sed -n '2,19p' "$0"; exit 2 ;;
esac
