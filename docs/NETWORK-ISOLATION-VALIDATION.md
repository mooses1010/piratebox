# Network isolation and field-firewall validation

Status (2026-12-04): read-only review done; **supervised test pending**.
Automated snapshot: `tools/network_isolation_check.sh` (no root, changes
nothing).

## 1. What is live today (verified read-only 2026-12-04)

| Property | State | Evidence |
|---|---|---|
| Visitors routed to the internet | **No** - IPv4 and IPv6 forwarding are 0; no NAT rules; default route only via eth0 | `/proc/sys/net/*`, `ip route` |
| SSH from the visitor Wi-Fi | **Refused** (`iifname != {eth0, lo} tcp dport 22 reject`) | `/etc/nftables.conf` |
| Captive DNS on the visitor side | Wildcard to 10.0.0.1 (`example.com -> 10.0.0.1`) | check script DNS query |
| Portal on 10.0.0.1 | 200 | check script |
| Admin on 10.0.0.1 | 401 (password-gated, **plain HTTP** - see SECURE-ADMIN-DESIGN.md) | check script |
| SSH / web+admin / DNS / mDNS on **any** Ethernet network | **Open** - the field profile is not installed | listeners on 0.0.0.0/[::] |
| mDNS (avahi) | Announces the box's name on every network incl. unfamiliar Ethernet | `avahi-daemon.conf` has no interface limit |
| nftables forward policy | accept (kernel forwarding is off, so nothing is forwarded); the field profile adds `policy drop` | `/etc/nftables.conf` |
| FieldSync trust | `trusted` (home network recognised; replug retest passed 16:25) | `/run/piratebox-fieldsync/trust` |

## 2. The prepared field profile (`etc/nftables-fieldsync.conf`) - review

Good:
- Superset of the live file (keeps the SSH rule verbatim).
- eth0 inbound: only replies, DHCP client, essential ICMP/ICMPv6; SSH, HTTP,
  DNS, DHCP-server and mDNS go through one chain `eth0_mgmt` whose single
  verdict FieldSync's trust word flips (accept at home / drop in the field).
- `forward` policy drop on top of `ip_forward=0`.
- Boot default for `eth0_mgmt` is accept, so an absent FieldSync can never
  lock the operator out at boot.
- Apply script: `nft -c` syntax check, ruleset backup in `/root`, **120 s
  automatic rollback** via a transient systemd timer, `/etc/nftables.conf`
  untouched until `--confirm` from a second SSH session; reboot before
  confirm = old rules.

Fixed in this pass:
- **Stale-verdict lockout:** if FieldSync stopped or crashed after
  reporting `untrusted`, the chain stayed `drop` indefinitely - SSH closed
  even after returning home. Now the FieldSync unit writes `stopped` on
  every exit (`ExecStopPost`) and the firewall helper maps
  `stopped`/missing to **accept**. Tested with a fake `nft`
  (`tools/test_fieldsync_firewall.py`, 6 cases).

Known limitations (documented, not fixed):
- **Trust is a fingerprint, not authentication.** A field network that
  imitates the home router's MAC and gateway address would be treated as
  home. Acceptable for "don't expose SSH at a hotel"; not a defence against
  a targeted attacker on the same wire.
- Trust flips after the replug probe (≈4 s after DHCP in the 16:25 test):
  for those seconds on an untrusted network the previous verdict applies.
  On a *new* boot the default is accept until FieldSync's first report.
- Only eth0 is covered. A future `wlan0` uplink must be added to the same
  chain before it is enabled (SECURE-ADMIN-DESIGN.md phase 4).
- avahi is not limited by the firewall profile's chain on IPv6 multicast in
  all cases; simplest complete fix is `deny-interfaces=eth0` in
  `avahi-daemon.conf` (a separate, small operator change; `piratebox.local`
  on the home LAN would then stop resolving - decide first).
- Port 443 is not in the chain yet; add it with the HTTPS phase.

## 3. Supervised test procedure (operator present, Claude in tmux)

Preconditions: SSH session A inside tmux; a phone; this checkout on main;
`CURRENT-WORK.md` written; recorder started
(`tools/field_test_logger.sh ethernet 1200 5` in its own tmux session).

1. **Baseline** - Claude runs `tools/network_isolation_check.sh`, saves output.
2. **Apply** - operator, session A: `sudo tools/fieldsync_firewall_apply.sh`.
   The 120 s rollback clock starts.
3. **Prove management still works** - operator opens a *new* SSH session B
   from the home LAN within 120 s. Also open `http://<pi-ethernet-ip>/admin/`
   from the laptop. If either fails: do nothing; rules roll back by
   themselves at 120 s (or `sudo tools/fieldsync_firewall_apply.sh --rollback`).
4. **Confirm** - from session B: `sudo tools/fieldsync_firewall_apply.sh --confirm`.
   Claude verifies the chain verdict is `accept` (trust `trusted`).
5. **Visitor side** - phone on PirateBox Wi-Fi: portal, chat, files,
   Situation Room, Live Display load; `https://example.com` does **not**
   load (no internet through PirateBox); an SSH app to 10.0.0.1:22 is refused.
6. **Field simulation without leaving home** - operator, admin FieldSync
   page: "Forget trusted networks". Within one probe the trust word becomes
   `untrusted` and the chain `drop`. Expected: session A **stays connected**
   (established connections are accepted); a *new* SSH from the laptop
   **fails**; `http://<pi-ethernet-ip>/` fails; FieldSync still syncs
   (outbound allowed). Claude watches from session A.
7. **Return home** - press "Trust the network on Ethernet now" from the
   phone (visitor Wi-Fi admin still works) → `trusted` → `accept`; new SSH
   from the laptop works again.
8. **Fail-open check** - Claude: `sudo systemctl stop piratebox-fieldsync`
   is *not* in Claude's sudo grant, so the operator runs it after step 6's
   `drop`, and confirms new SSH works again within a second
   (`stopped` → accept); then `sudo systemctl start piratebox-fieldsync`.
9. **Reboot persistence** (optional, separate, coordinated): after a reboot
   SSH works before FieldSync starts (boot default accept).
10. Claude reruns the check script and records results in CHECKPOINTS.md.

Abort at any point: `sudo tools/fieldsync_firewall_apply.sh --rollback`
(before confirm) or restore `/etc/nftables.conf.pre-fieldsync.*` and
`sudo systemctl restart nftables` (after confirm). The physical console
(HDMI + keyboard) is the last resort.

## 4. Needs another device (cannot be proven from inside the box)

- Phone on PirateBox Wi-Fi: intended services reachable, no internet, no SSH.
- Laptop on the home LAN: SSH and admin reachable on the trusted network,
  unreachable once trust is forgotten.
- Over-the-air capture of the admin password on the open Wi-Fi is assumed
  from protocol (Basic auth over HTTP), not demonstrated; it should not be.
