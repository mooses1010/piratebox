#!/bin/bash
#
# Root helper for the OPTIONAL FieldSync field-network firewall profile
# (docs/FIELDSYNC-DESIGN.md §4). Not installed by default. Triggered by
# piratebox-fieldsync-firewall.path whenever FieldSync rewrites
# /run/piratebox-fieldsync/trust.
#
# Input: exactly one word in that file - "trusted", "untrusted" or "nolink".
# Anything else (or a missing file) is ignored and the current verdict is
# kept. Output: the one verdict in chain inet filter eth0_mgmt is replaced,
# atomically, with accept (trusted) or drop (untrusted/nolink). Does nothing
# if that chain does not exist (i.e. the field profile was never installed).
set -euo pipefail
TRUST_FILE=${PIRATEBOX_TRUST_FILE:-/run/piratebox-fieldsync/trust}

word=$(head -c 16 "$TRUST_FILE" 2>/dev/null | tr -d '[:space:]' || true)
case "$word" in
    trusted) verdict=accept ;;
    untrusted|nolink) verdict=drop ;;
    # FieldSync stopped/crashed (its unit writes "stopped") or no trust file:
    # fail open for management, as the boot default does - a dead FieldSync
    # must never keep SSH/admin closed on a network that may be home.
    stopped|"") verdict=accept ;;
    *) exit 0 ;;
esac

if ! nft list chain inet filter eth0_mgmt >/dev/null 2>&1; then
    exit 0
fi
current=$(nft list chain inet filter eth0_mgmt | grep -Eo '^\s*(accept|drop)\s*$' | tr -d '[:space:]' | head -n1 || true)
if [ "$current" = "$verdict" ]; then
    exit 0
fi
printf 'flush chain inet filter eth0_mgmt\nadd rule inet filter eth0_mgmt %s\n' "$verdict" | nft -f -
logger -t piratebox-fieldsync-firewall "eth0 management services: $verdict (network: $word)"
