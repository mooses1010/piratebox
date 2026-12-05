#!/bin/bash
#
# Applies FieldSync's network-trust report to the eth0 management chains of
# the field firewall profile (etc/nftables-fieldsync.conf). Root; run by
# piratebox-fieldsync-firewall.path (trust file changed) and .timer (every
# 30 s, so link changes are noticed and the own home check retried even
# when FieldSync is silent). Does nothing if the profile is not loaded.
#
# Decision table (revised 2026-12-04 late night):
#
#   FieldSync word        ssh      mgmt (80/443/53/67/5353)  mDNS out
#   trusted               accept   accept                    accept
#   untrusted | nolink    drop     drop                      drop
#   anything else (stopped, crashed, missing file, garbage) = NO REPORT:
#     last real word still valid (same cable session) -> hold that verdict
#     otherwise, this helper's OWN home check matches -> accept   accept  accept
#     otherwise                                       -> drop     drop    drop
#
# Own home check (2026-12-05, replaces the blind 10-minute post-boot SSH
# window): the helper computes the same network fingerprint FieldSync
# uses - sha256(salt|eth0|gateway|gateway-MAC)[:20], salt and the
# operator-trusted fingerprints read from FieldSync's state.json - from
# the kernel's own route and neighbour tables. So a dead FieldSync no
# longer locks the operator out at home, and no network that the
# operator has not trusted ever gets SSH (the old window opened
# password SSH, rate-limited, to ANY network for 10 min whenever
# FieldSync was silent after a boot). Same trust basis as FieldSync's
# report, so no new authority: anyone able to edit state.json could
# already write "trusted" to the trust file.
#
# "Same cable session": the last real word is stored with eth0's
# carrier_changes counter; any unplug/replug since invalidates it, so a
# dead FieldSync can never carry "trusted" onto a different network.
# A stopped FieldSync is never read as trust.
#
# Operator recovery without SSH: at home it opens by itself (own check);
# away from home: visitor Wi-Fi admin -> FieldSync "Trust the network on
# Ethernet now", or the HDMI console. The pb-ap side is never touched.
set -euo pipefail

TRUST_FILE=${PIRATEBOX_TRUST_FILE:-/run/piratebox-fieldsync/trust}
STATE_DIR=${PIRATEBOX_FW_STATE_DIR:-/run/piratebox-fieldsync-fw}
UPTIME_FILE=${PIRATEBOX_UPTIME_FILE:-/proc/uptime}
CC_FILE=${PIRATEBOX_CARRIER_CHANGES_FILE:-/sys/class/net/eth0/carrier_changes}
FS_STATE=${PIRATEBOX_FS_STATE_FILE:-/var/lib/piratebox-fieldsync/state.json}
IFACE=eth0
CARRIER_FILE=${PIRATEBOX_CARRIER_FILE:-/sys/class/net/$IFACE/carrier}

nft list chain inet filter eth0_ssh >/dev/null 2>&1 || exit 0   # profile not loaded

word=$(head -c 16 "$TRUST_FILE" 2>/dev/null | tr -d '[:space:]' || true)
cc=$(cat "$CC_FILE" 2>/dev/null || echo none)
up=$(cut -d. -f1 "$UPTIME_FILE" 2>/dev/null || echo 0)
mkdir -p "$STATE_DIR"
chmod 0700 "$STATE_DIR"

own_home_check() {   # prints the trusted label and succeeds only on a match
    [ "$(cat "$CARRIER_FILE" 2>/dev/null)" = 1 ] || return 1
    local gw mac
    gw=$(ip -4 route show default dev "$IFACE" 2>/dev/null | awk '{for (i=1;i<NF;i++) if ($i=="via") {print $(i+1); exit}}')
    [[ "$gw" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || return 1
    mac_of() { ip neigh show "$gw" dev "$IFACE" 2>/dev/null | grep -Ev 'FAILED|INCOMPLETE' | grep -oE 'lladdr [0-9a-f:]{17}' | head -1 | cut -d' ' -f2; }
    mac=$(mac_of)
    if [ -z "$mac" ]; then   # resolve it: one 1-byte datagram to the gateway's discard port (bash sends nothing for an empty write)
        timeout 1 bash -c "printf 'x' > /dev/udp/$gw/9" 2>/dev/null || true
        sleep 0.5; mac=$(mac_of)
    fi
    [ -n "$mac" ] || return 1
    python3 -I - "$FS_STATE" "$IFACE" "$gw" "$mac" <<'PY'
import hashlib, json, sys
path, iface, gw, mac = sys.argv[1:5]
try:
    st = json.load(open(path))
    salt, trusted = st["salt"], st["trusted"]
except Exception:
    sys.exit(1)
if not isinstance(salt, str) or not isinstance(trusted, dict):
    sys.exit(1)
fp = hashlib.sha256(f"{salt}|{iface}|{gw}|{mac.lower()}".encode()).hexdigest()[:20]
label = trusted.get(fp)
if not isinstance(label, str):
    sys.exit(1)
print("".join(ch for ch in label if ch.isprintable() and ch not in "'\"")[:40] or "trusted")
PY
}

case "$word" in
    trusted|untrusted|nolink)
        printf '%s %s\n' "$word" "$cc" > "$STATE_DIR/last.tmp" && mv "$STATE_DIR/last.tmp" "$STATE_DIR/last"
        basis=$word; reason="report: $word" ;;
    *)
        read -r last_word last_cc < "$STATE_DIR/last" 2>/dev/null || { last_word=""; last_cc=""; }
        if [ -n "$last_word" ] && [ "$last_cc" = "$cc" ]; then
            basis=$last_word; reason="no report (${word:-none}); holding '$last_word' - cable not replugged since"
        elif label=$(own_home_check); then
            basis=trusted; reason="no report (${word:-none}); own check recognised trusted network '$label'"
        else
            basis=closed; reason="no report (${word:-none}); no valid trust - closed"
        fi ;;
esac

case "$basis" in
    trusted)  want_ssh=accept; want_mgmt=accept; want_mdns=accept ;;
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
