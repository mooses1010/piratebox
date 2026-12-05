#!/bin/bash
#
# Applies FieldSync's network-trust report to the eth0 management chains of
# the field firewall profile (etc/nftables-fieldsync.conf). Root; run by
# piratebox-fieldsync-firewall.path (trust file changed) and .timer (every
# 30 s, so link changes and the recovery-window expiry are noticed even
# when FieldSync is silent). Does nothing if the profile is not loaded.
#
# Decision table (revised 2026-12-04 late night):
#
#   FieldSync word        ssh      mgmt (80/443/53/67/5353)  mDNS out
#   trusted               accept   accept                    accept
#   untrusted | nolink    drop     drop                      drop
#   anything else (stopped, crashed, missing file, garbage) = NO REPORT:
#     last real word still valid (same cable session) -> hold that verdict
#     otherwise, within RECOVERY_S of boot            -> limit    drop  drop
#     otherwise                                       -> drop     drop  drop
#
# "Same cable session": the last real word is stored with eth0's
# carrier_changes counter; any unplug/replug since invalidates it, so a
# dead FieldSync can never carry "trusted" onto a different network.
# A stopped FieldSync is never read as trust.
#
# Operator recovery without SSH: power-cycle the box (GPIO25 4 s hold,
# then power) - for RECOVERY_S after boot SSH alone is reachable
# (rate-limited) until FieldSync reports. The pb-ap side is never touched.
set -euo pipefail

TRUST_FILE=${PIRATEBOX_TRUST_FILE:-/run/piratebox-fieldsync/trust}
STATE_DIR=${PIRATEBOX_FW_STATE_DIR:-/run/piratebox-fieldsync-fw}
UPTIME_FILE=${PIRATEBOX_UPTIME_FILE:-/proc/uptime}
CC_FILE=${PIRATEBOX_CARRIER_CHANGES_FILE:-/sys/class/net/eth0/carrier_changes}
RECOVERY_S=${PIRATEBOX_FW_RECOVERY_S:-600}

nft list chain inet filter eth0_ssh >/dev/null 2>&1 || exit 0   # profile not loaded

word=$(head -c 16 "$TRUST_FILE" 2>/dev/null | tr -d '[:space:]' || true)
cc=$(cat "$CC_FILE" 2>/dev/null || echo none)
up=$(cut -d. -f1 "$UPTIME_FILE" 2>/dev/null || echo 0)
mkdir -p "$STATE_DIR"
chmod 0700 "$STATE_DIR"

case "$word" in
    trusted|untrusted|nolink)
        printf '%s %s\n' "$word" "$cc" > "$STATE_DIR/last.tmp" && mv "$STATE_DIR/last.tmp" "$STATE_DIR/last"
        basis=$word; reason="report: $word" ;;
    *)
        read -r last_word last_cc < "$STATE_DIR/last" 2>/dev/null || { last_word=""; last_cc=""; }
        if [ -n "$last_word" ] && [ "$last_cc" = "$cc" ]; then
            basis=$last_word; reason="no report (${word:-none}); holding '$last_word' - cable not replugged since"
        elif [ "$up" -lt "$RECOVERY_S" ]; then
            basis=recovery; reason="no report (${word:-none}); recovery window ($up s of $RECOVERY_S s after boot)"
        else
            basis=closed; reason="no report (${word:-none}); no valid trust - closed"
        fi ;;
esac

case "$basis" in
    trusted)  want_ssh=accept; want_mgmt=accept; want_mdns=accept ;;
    recovery) want_ssh=limit;  want_mgmt=drop;   want_mdns=drop ;;
    *)        want_ssh=drop;   want_mgmt=drop;   want_mdns=drop ;;
esac

verdict_of() {   # current verdict word of a chain, from its first rule
    local body
    body=$(nft list chain inet filter "$1" 2>/dev/null) || { echo unknown; return; }
    if grep -q 'limit rate' <<<"$body"; then echo limit
    elif grep -Eq '^\s*accept\s*$' <<<"$body"; then echo accept
    elif grep -Eq '^\s*drop\s*$' <<<"$body"; then echo drop
    else echo unknown; fi
}

if [ "$(verdict_of eth0_ssh)" = "$want_ssh" ] && [ "$(verdict_of eth0_mgmt)" = "$want_mgmt" ] \
    && [ "$(verdict_of eth0_mdns_out)" = "$want_mdns" ]; then
    exit 0
fi

rule_of() {
    case "$1" in
        limit) printf 'limit rate 6/minute burst 6 packets accept\nadd rule inet filter %s drop' "$2" ;;
        *) printf '%s' "$1" ;;
    esac
}
{
    printf 'flush chain inet filter eth0_ssh\nadd rule inet filter eth0_ssh %s\n' "$(rule_of "$want_ssh" eth0_ssh)"
    printf 'flush chain inet filter eth0_mgmt\nadd rule inet filter eth0_mgmt %s\n' "$want_mgmt"
    printf 'flush chain inet filter eth0_mdns_out\nadd rule inet filter eth0_mdns_out %s\n' "$want_mdns"
} | nft -f -
logger -t piratebox-fieldsync-firewall "eth0 ssh=$want_ssh mgmt=$want_mgmt mdns-out=$want_mdns ($reason)" 2>/dev/null || true
