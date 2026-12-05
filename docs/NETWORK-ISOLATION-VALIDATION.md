# Network isolation and field-firewall validation

Status (2026-12-05): profile redesigned (no fail-open), **blind post-boot
SSH window replaced by the helper's own home check**, validated with real
packets in a network namespace (17 states); **supervised test on the real
box pending** (§3).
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
| HTTPS admin | built, not installed (SECURE-ADMIN-DESIGN.md §6-8) | `setup_piratebox_admin_tls.sh status` |

## 2. The field profile (`etc/nftables-fieldsync.conf`), revised 2026-12-04 late night

Three chains on eth0 only; the visitor side (`pb-ap`) is never touched:

| Chain | Covers | trusted | untrusted / nolink | no report, same cable session | no report, new cable session | no report, fresh boot |
|---|---|---|---|---|---|---|
| `eth0_ssh` | SSH 22 | accept | drop | hold last real verdict | own check: home → accept, else drop | same |
| `eth0_mgmt` | web+admin 80/443, DNS 53, DHCP-server 67, mDNS 5353 in | accept | drop | hold | own check | own check |
| `eth0_mdns_out` | our own mDNS announcements out of eth0 | accept | drop | hold | own check | own check |

**2026-12-05 - the 10-minute post-boot window is gone.** It existed so a
broken FieldSync could not lock the operator out, but it opened
*password* SSH (rate-limited) to **any** Ethernet network for 10 minutes
after every boot in which FieldSync stayed silent - e.g. a hotel. The
helper now recognises a trusted network by itself: it computes the same
fingerprint FieldSync uses (`sha256(salt|eth0|gateway|gateway MAC)[:20]`,
salt and the operator-trusted list read from FieldSync's `state.json`)
from the kernel's route/neighbour tables, nudging ARP with one 1-byte
datagram to the gateway's discard port if needed. Verified on the real
box (read-only): it recognises the home network as "Home", the same
verdict as FieldSync. Consequences:
- at home, a dead FieldSync no longer matters: eth0 opens within ~30 s;
- anywhere else nothing opens without a positive trust decision;
- boot default is now **closed** until the first helper run (timer 20 s
  after boot, or FieldSync's first report), not rate-limited-open;
- no new authority: the fingerprints are the ones the operator trusted,
  and anyone able to edit `state.json` could already write "trusted" to
  the trust file;
- recovery away from home with FieldSync broken = visitor Wi-Fi admin
  (which needs FieldSync) or the HDMI console. Accepted: that combination
  is rare, and SSH to a hotel network is the risk being removed.

Plus `forward` policy drop on top of `ip_forward=0`, and the existing
`iifname != {eth0, lo} tcp dport 22 reject` rule kept verbatim.

**Fail-open removed.** The previous revision mapped a stopped FieldSync
(`stopped` / missing trust file) to *accept*. SSH on this box uses password
authentication, so that meant: FieldSync crashes at a hotel → SSH and admin
open to the hotel network. A stopped service is now never treated as
trust. "No report" holds the last real verdict only while
`/sys/class/net/eth0/carrier_changes` is unchanged (the same cable plugged
into the same network since that verdict); any unplug/replug invalidates
it. The helper runs on every trust-file change (`.path`) and every 30 s
(`.timer`), so a stale verdict cannot outlive FieldSync.

**Recovery paths that do not depend on the current SSH session:**

| Situation | Path |
|---|---|
| Profile just applied, something wrong | Automatic: transient systemd timer restores the saved ruleset after 120 s unless `--confirm` (from a *second* SSH session) |
| Field network wrongly untrusted / home not recognised | **Visitor Wi-Fi admin** (`http(s)://10.0.0.1/admin/fieldsync.php` → "Trust the network on Ethernet now"): pb-ap is outside the profile |
| FieldSync broken (no reports), at home | Automatic: the helper's own home check opens eth0 (≤30 s) |
| FieldSync broken, away from home | HDMI + keyboard console (or get home) |
| Everything else | HDMI + keyboard console; `sudo systemctl disable --now piratebox-fieldsync-firewall.{path,timer}` and restore `/etc/nftables.conf.pre-fieldsync.*` |

**Tested with real packets, unprivileged:**
`tools/test_fieldsync_firewall_netns.py` builds a user + network namespace
with veth `eth0` and `pb-ap`, loads the real profile with `nft`, runs the
real helper, and sends real TCP/UDP from a "LAN" and a "visitor" namespace
for 17 states (trusted, untrusted, nolink, FieldSync silent at a strange
network and at home with the ARP entry flushed, held across a replug,
garbage word, missing file, corrupt state.json, hostile label, ...).
It also proves the visitor side is unchanged in every state and nothing
is forwarded.

**Known limitations (documented, not fixed):**
- Trust is a fingerprint (gateway MAC + network), not authentication. A
  network imitating the home router would be treated as home. Fine for
  "don't expose SSH at a hotel"; not a defence against a targeted attacker
  on the same wire.
- After a replug the box is closed until FieldSync re-recognises home
  (≈4 s in the 16:25 retest).
- **DHCP still sends the hostname** `piratebox` to every network
  (`ipv4.dhcp-send-hostname` = NM default). Optional fix:
  `nmcli connection modify <eth0 profile> ipv4.dhcp-send-hostname no
  ipv6.dhcp-send-hostname no` (operator decision; home router would then
  list the box without a name).
- avahi itself still runs on eth0; the profile blocks its traffic in both
  directions on untrusted networks. `deny-interfaces=eth0` in avahi would
  remove `piratebox.local` on the home LAN too - not done.
- Only eth0. A Wi-Fi uplink must join the same chains first
  (WIRELESS-UPLINK-DESIGN.md §4).
- HTTPS does not open anything: 443 is in `eth0_mgmt` like 80.

## 3. Supervised test procedure (operator present, Claude in tmux)

Preconditions: this Claude session inside tmux; a phone on PirateBox
Wi-Fi; a laptop on the home LAN able to SSH; `CURRENT-WORK.md` written;
recorder in its own tmux session
(`tools/field_test_logger.sh ethernet 2400 5`); HDMI console reachable as
a last resort.

| # | Who | Action | Expected |
|---|---|---|---|
| 1 | Claude | `tools/network_isolation_check.sh` → baseline file | profile "not installed" |
| 2 | Operator, session A | `sudo tools/fieldsync_firewall_apply.sh` | prints `eth0 ssh now: accept`, `admin now: accept` (home trusted); 120 s rollback armed |
| 3 | Operator, laptop | **new** SSH session B within 120 s; open `http://<pi-lan-ip>/admin/` | both work. If not: wait - rules roll back at 120 s |
| 4 | Operator, session B | `sudo tools/fieldsync_firewall_apply.sh --confirm` | path + timer enabled; Claude sees helper log "trusted" |
| 5 | Operator, phone | portal, chat, files, Situation Room, Live Display; `https://example.com`; SSH app to 10.0.0.1 | site works; example.com does not load; SSH refused |
| 6 | Operator, phone admin | FieldSync → "Forget trusted networks" | within one probe: trust `untrusted`; Claude (session A, established) stays connected; **new** SSH from laptop fails; `http://<pi-lan-ip>/` fails; avahi `piratebox.local` stops resolving on the laptop; FieldSync still syncs (outbound) |
| 7 | Operator, phone admin | "Trust the network on Ethernet now" | `trusted` → new SSH and LAN admin work again (proves the Wi-Fi recovery path) |
| 8 | Operator, session A | **while untrusted** (repeat 6): `sudo systemctl stop piratebox-fieldsync` | trust file `stopped`; verdict **held** at drop (no fail-open); new SSH still fails |
| 9 | Operator | unplug Ethernet 5 s, replug (FieldSync still stopped, home forgotten in step 8) | carrier changed → own check finds no trusted fingerprint → "no valid trust - closed" |
| 9b | Operator, phone admin then session A | FieldSync is stopped, so first `sudo systemctl start piratebox-fieldsync`, phone: "Trust the network on Ethernet now", then `sudo systemctl stop piratebox-fieldsync`; unplug 5 s, replug | own check recognises home → helper log "own check recognised trusted network 'Home'"; new SSH from laptop works within ~30 s (proves at-home recovery without FieldSync) |
| 10 | Operator | `sudo systemctl start piratebox-fieldsync`, then step 7 | trusted again |
| 11 | Operator, separate coordinated step | `sudo systemctl kill -s KILL piratebox-fieldsync` (crash) | same as 8; systemd restarts it; trust returns within ~30 s |
| 12 | Optional, coordinated | reboot | eth0 closed for the first ~20 s, then open (FieldSync report or own check); visitors unaffected; no SSH at any point to an untrusted network |
| 13 | Claude | rerun the check script; IPv4/IPv6 forwarding still 0; record in CHECKPOINTS.md | |

Steps 8-11 leave session A as the only SSH; established connections are
always accepted, so it survives. If session A drops anyway: step 7 from the
phone restores access.

Abort: before confirm `sudo tools/fieldsync_firewall_apply.sh --rollback`
(or wait 120 s); after confirm `sudo systemctl disable --now
piratebox-fieldsync-firewall.path piratebox-fieldsync-firewall.timer`, copy
back `/etc/nftables.conf.pre-fieldsync.*`, `sudo systemctl restart
nftables`.

## 4. Needs another device (cannot be proven from inside the box)

- Phone on PirateBox Wi-Fi: intended services reachable, no internet, no SSH.
- Laptop on the home LAN: SSH and admin reachable on the trusted network,
  unreachable once trust is forgotten.
- Over-the-air capture of the admin password on the open Wi-Fi is assumed
  from protocol (Basic auth over HTTP), not demonstrated; it should not be.
