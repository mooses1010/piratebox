#!/bin/bash
#
# Operator-supervised application of the FieldSync field firewall profile
# (docs/FIELDSYNC-DESIGN.md §4). Lockout-safe by construction:
#
#   sudo tools/fieldsync_firewall_apply.sh            # apply + arm 120 s rollback
#   (open a NEW ssh session to the box; if it works:)
#   sudo tools/fieldsync_firewall_apply.sh --confirm  # cancel rollback, persist
#   sudo tools/fieldsync_firewall_apply.sh --rollback # restore the backup now
#
# Apply: saves the live ruleset to /root/nftables-before-fieldsync-*.nft,
# loads etc/nftables-fieldsync.conf (nft -c checked first), and schedules a
# transient systemd timer that restores the backup in 120 s. Until
# --confirm, /etc/nftables.conf on disk is unchanged, so even a reboot
# brings back the old rules. --confirm installs the file as
# /etc/nftables.conf (old one kept beside it), the helper and its path unit.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NEW="$REPO_DIR/etc/nftables-fieldsync.conf"
UNIT=piratebox-fieldsync-fw-rollback

case "${1:-apply}" in
apply)
    nft -c -f "$NEW"
    backup="/root/nftables-before-fieldsync-$(date +%Y%m%d-%H%M%S).nft"
    { echo "flush ruleset"; nft list ruleset; } > "$backup"
    ln -sf "$backup" /root/nftables-before-fieldsync-latest.nft
    systemd-run --unit="$UNIT" --on-active=120 /usr/sbin/nft -f "$backup"
    nft -f "$NEW"
    # The profile loads with its boot defaults (eth0 closed for NEW
    # connections; this session survives as ESTABLISHED); evaluate
    # FieldSync's report (or the helper's own home check) right away so a
    # trusted home network opens without waiting for the timer.
    bash "$REPO_DIR/piratebox_fieldsync_firewall.sh" || true
    nft list chain inet filter eth0_ssh | sed -n 3p | sed 's/^/  eth0 ssh now: /'
    nft list chain inet filter eth0_mgmt | sed -n 3p | sed 's/^/  eth0 admin now: /'
    echo "Applied. Rollback to $backup in 120 s."
    echo "NOW open a second SSH session. If it works: sudo $0 --confirm"
    ;;
--confirm)
    systemctl stop "$UNIT.timer" "$UNIT.service" 2>/dev/null || true
    cp -a /etc/nftables.conf "/etc/nftables.conf.pre-fieldsync.$(date +%Y%m%d%H%M%S)"
    install -m 0755 -o root -g root "$NEW" /etc/nftables.conf
    install -m 0755 -o root -g root "$REPO_DIR/piratebox_fieldsync_firewall.sh" /usr/local/bin/piratebox_fieldsync_firewall.sh
    install -m 0644 -o root -g root "$REPO_DIR/etc/systemd/system/piratebox-fieldsync-firewall.service" /etc/systemd/system/
    install -m 0644 -o root -g root "$REPO_DIR/etc/systemd/system/piratebox-fieldsync-firewall.path" /etc/systemd/system/
    systemctl daemon-reload
    install -m 0644 -o root -g root "$REPO_DIR/etc/systemd/system/piratebox-fieldsync-firewall.timer" /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable --now piratebox-fieldsync-firewall.path piratebox-fieldsync-firewall.timer
    systemctl start piratebox-fieldsync-firewall.service || true
    echo "Confirmed and persisted. eth0 management chains now follow FieldSync's trust report"
    echo "(and the 30 s timer). Recovery without SSH: at home it re-opens by itself (own check);"
    echo "elsewhere: visitor Wi-Fi admin -> FieldSync -> Trust the network on Ethernet now, or HDMI console."
    ;;
--rollback)
    systemctl stop "$UNIT.timer" 2>/dev/null || true
    nft -f /root/nftables-before-fieldsync-latest.nft
    echo "Restored $(readlink -f /root/nftables-before-fieldsync-latest.nft)"
    ;;
*)
    echo "usage: $0 [--confirm|--rollback]" >&2; exit 2 ;;
esac
