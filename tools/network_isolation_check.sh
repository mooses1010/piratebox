#!/usr/bin/env bash
# Read-only network isolation snapshot (2026-12-04). No root, changes
# nothing, sends nothing off the box. Facts that can only be proven from
# another device are listed at the end as such - this script never claims
# them. Procedure: docs/NETWORK-ISOLATION-VALIDATION.md.
#   tools/network_isolation_check.sh
set -uo pipefail

ok()   { printf '  [ok]   %s\n' "$*"; }
warn() { printf '  [WARN] %s\n' "$*"; }
info() { printf '  [info] %s\n' "$*"; }

echo "== Forwarding (visitors must never be routed to the uplink) =="
v4=$(cat /proc/sys/net/ipv4/ip_forward 2>/dev/null || echo '?')
v6=$(cat /proc/sys/net/ipv6/conf/all/forwarding 2>/dev/null || echo '?')
[ "$v4" = 0 ] && ok "IPv4 forwarding off" || warn "IPv4 forwarding = $v4"
[ "$v6" = 0 ] && ok "IPv6 forwarding off" || warn "IPv6 forwarding = $v6"
if grep -q 'policy drop' <(sed -n '/chain forward/,/}/p' /etc/nftables.conf 2>/dev/null); then
    ok "persisted nftables forward policy: drop"
else
    info "persisted nftables forward chain has no drop policy (forwarding is off in the kernel; the field profile adds drop)"
fi

echo "== Interfaces and routes =="
ip -br addr 2>/dev/null | sed 's/^/  /'
def=$(ip route show default 2>/dev/null | head -n1)
case "$def" in
    *"dev eth0"*) ok "default route via eth0 only" ;;
    "") info "no default route (offline)" ;;
    *) warn "default route not via eth0: $def" ;;
esac
ip route show default 2>/dev/null | grep -q "dev pb-ap" && warn "a default route points at the visitor AP"

echo "== Listening services (wildcard = reachable on every interface unless a firewall says otherwise) =="
ss -ltnuH 2>/dev/null | awk '{print $1, $5}' | sort -u | while read -r proto addr; do
    case "$addr" in
        127.*|"[::1]"*) continue ;;
    esac
    port=${addr##*:}
    case "$port" in
        22) what="SSH" ;; 80) what="web site (incl. /admin)" ;; 53) what="DNS (dnsmasq)" ;;
        67) what="DHCP server" ;; 68|546) what="DHCP client" ;; 5353) what="mDNS (avahi)" ;; *) what="?" ;;
    esac
    printf '  %-4s %-22s %s\n' "$proto" "$addr" "$what"
done

echo "== Persisted firewall (/etc/nftables.conf) =="
if grep -q 'iifname != { "eth0", "lo" } tcp dport 22 reject' /etc/nftables.conf 2>/dev/null; then
    ok "SSH refused from every interface except eth0 and loopback (visitors cannot reach SSH)"
else
    warn "SSH restriction rule not found in /etc/nftables.conf"
fi
if grep -q 'chain eth0_ssh' /etc/nftables.conf 2>/dev/null; then
    ok "field profile installed (eth0 management follows FieldSync trust)"
    last=$(journalctl -t piratebox-fieldsync-firewall -n 1 -o cat --no-pager 2>/dev/null)
    info "last verdict: ${last:-<none logged yet>}"
    systemctl is-active --quiet piratebox-fieldsync-firewall.timer && ok "re-evaluation timer active" || warn "re-evaluation timer not active"
elif grep -q 'chain eth0_mgmt' /etc/nftables.conf 2>/dev/null; then
    warn "an OLD single-chain field profile is installed - re-apply tools/fieldsync_firewall_apply.sh"
else
    info "field profile NOT installed: SSH, web/admin, DNS and mDNS answer on any Ethernet network"
fi
systemctl is-active --quiet nftables && ok "nftables.service active" || warn "nftables.service not active"

echo "== Uplink trust (FieldSync) =="
t=$(head -c 16 /run/piratebox-fieldsync/trust 2>/dev/null | tr -d '[:space:]')
info "trust word: ${t:-<none>}"
systemctl is-active --quiet piratebox-fieldsync && ok "FieldSync running" || warn "FieldSync not running"

echo "== mDNS =="
if systemctl is-active --quiet avahi-daemon 2>/dev/null; then
    if grep -Eq '^\s*(deny-interfaces=.*eth0|allow-interfaces=)' /etc/avahi/avahi-daemon.conf 2>/dev/null; then
        ok "avahi limited by interface"
    else
        warn "avahi announces this device's name on every network, including unfamiliar Ethernet"
    fi
else
    ok "avahi not running"
fi

echo "== Visitor side (from this box; local tests go via loopback routing) =="
code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://10.0.0.1/ 2>/dev/null)
[ "$code" = 200 ] && ok "portal home page answers on 10.0.0.1 ($code)" || warn "10.0.0.1 home page: $code"
code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://10.0.0.1/admin/ 2>/dev/null)
info "admin page on the visitor address answers $code (password-gated; plain HTTP)"
python3 - <<'PY'
import random, socket, struct
def query(server, name="example.com"):
    tid = random.randint(0, 65535)
    q = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0) + b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(3)
    try:
        s.sendto(q, (server, 53)); data = s.recv(512)
    except OSError as e:
        return f"no answer ({e.__class__.__name__})"
    an = struct.unpack(">H", data[6:8])[0]
    return f"{data[-4]}.{data[-3]}.{data[-2]}.{data[-1]}" if an else "no records"
r = query("10.0.0.1")
print(f"  [{'ok' if r == '10.0.0.1' else 'WARN'}]   captive DNS on 10.0.0.1: example.com -> {r}" + ("" if r == "10.0.0.1" else " (expected 10.0.0.1)"))
PY
aph=$(python3 -c 'import json;a=json.load(open("/run/piratebox/status.json")).get("ap_health");print("not installed" if a is None else a["state"]+" - "+a["summary"])' 2>/dev/null)
info "AP health: ${aph:-unreadable}"

echo "== Needs another device (cannot be proven from inside the box) =="
cat <<'TXT'
  - A phone on PirateBox Wi-Fi reaches the portal, chat, files, library, Situation Room, Live Display.
  - That phone has NO internet through PirateBox (e.g. https://example.com fails / captive page).
  - That phone cannot open SSH (port 22) on 10.0.0.1.
  - A laptop on the home LAN reaches SSH and /admin on the Pi's Ethernet address (trusted network).
  - With the field profile applied and an untrusted network: SSH, web, DNS and mDNS on eth0 are
    closed while FieldSync still downloads.
TXT
