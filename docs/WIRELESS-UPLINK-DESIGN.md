# FieldSync Wireless Uplink - design

Status (2026-12-05): **software built and tested in isolation; nothing
installed or activated** (§9). wlan0 is still unmanaged; no NM change.
Earlier status (2026-12-04, late night): design updated after the
field-firewall and HTTPS-admin work. Scenario and first sketch:
PROJECT-REVIEW-2026-12.md §3. Prerequisites now in place in the repo:
the per-service field firewall (NETWORK-ISOLATION-VALIDATION.md) and HTTPS
administration (SECURE-ADMIN-DESIGN.md). Both still need their supervised
operator validation before this phase starts.

## 1. Facts checked on the box (read-only)

| Item | Finding |
|---|---|
| Onboard radio | `wlan0` (phy0, Pi 3 B+ CYW43455, 2.4 + 5 GHz), supports *managed* (station) mode; not rfkill-blocked |
| Ownership today | NetworkManager 1.52.1 has `unmanaged-devices=interface-name:wlan0;interface-name:pb-ap` (`99-piratebox.conf`); `wlan0` is down |
| Visitor AP | ALFA `pb-ap` (phy1), hostapd, untouched by this design |
| Regulatory | `country US` globally |
| Forwarding | IPv4/IPv6 forwarding 0; field profile adds `forward policy drop` |

Two separate radios means station and AP never share a channel - no
AP/STA concurrency compromise and no visitor disruption from scanning.

## 2. Architecture

```
  visitors ──Wi-Fi── pb-ap (ALFA, hostapd)   ── portal/web/DNS on 10.0.0.1, never routed
                                               │  forward policy drop, ip_forward 0
  uplink   ──Wi-Fi── wlan0 (onboard, NM)     ──┤  FieldSync outbound HTTPS only
           ──cable── eth0  (NM)              ──┘  management only on trusted networks
```

- **Owner:** NetworkManager manages `wlan0` (remove it from
  `unmanaged-devices`), with `wifi.scan-rand-mac-address=yes` and
  `ethernet.cloned-mac-address`/`wifi.cloned-mac-address=stable` per
  connection so the box is not tracked across hotels by its real MAC.
  `pb-ap` stays unmanaged.
- **Priority:** Ethernet route metric 100, Wi-Fi 600. FieldSync already
  probes one `uplink_interface`; it becomes an ordered list
  `["eth0", "wlan0"]` and probes the first with a usable route; status,
  OLED and Live Display show which one ("Wi-Fi: <name>").
- **Autoconnect:** only profiles the operator saved; `autoconnect-retries=2`
  so a dead network does not loop. Never joins an open network by itself.
- **DHCP privacy:** `dhcp-send-hostname=false` on Wi-Fi uplink profiles (and
  recommended on eth0 for field use) - today NM sends "piratebox" to every
  DHCP server.

## 3. Privileged boundary

**Revised 2026-12-05:** PHP on this box cannot run programs at all
(`disable_functions` includes `proc_open`, `exec`, ...), which is the
better hardening to keep - so there is **no sudoers line**. Instead:
PHP drops one JSON request (`{verb, req, at}`) into
`/run/piratebox-uplink/inbox/<16 hex>.json` (tmpfs, dir 0730 root:www-data
so the web user can create but not list), `piratebox-uplink.path`
(DirectoryNotEmpty) starts the oneshot `piratebox_uplink.py serve-inbox`
as root, which **deletes each request before acting**, rejects anything
older than 120 s, symlinks, junk names and over-size files, and answers in
`out/<id>.json` (0640 root:www-data, pruned after 10 min). PHP polls for
the answer. No daemon. The same verbs work over SSH
(`sudo piratebox_uplink.py <verb>` with JSON on stdin).

The original sudoers sketch, kept for the verb list:

| Verb | Input (validated) | Effect |
|---|---|---|
| `scan` | none | `nmcli -t -f SSID,BSSID,SIGNAL,CHAN,FREQ,SECURITY dev wifi list --rescan yes ifname wlan0`, at most once per 20 s; JSON out |
| `add` | SSID (1-32 bytes, no control chars), PSK (8-63 printable or 64 hex) or `null` for open | **as built:** the helper writes NM's keyfile itself (`/etc/NetworkManager/system-connections/pb-uplink-<uuid>.nmconnection`, created 0600 with O_EXCL, fsync, rename) and runs `nmcli connection load <file>` - so the passphrase is **never in any argv** (`nmcli connection add ... psk <x>` would show it in `ps`). SSID stored as a byte list (no escaping issues). Max 10 profiles; duplicate SSID refused |
| `up` / `down` / `forget` | profile UUID from `list` | `nmcli connection up/down/delete uuid` |
| `list` | none | saved profiles: UUID, SSID, autoconnect, last used - **never secrets** (`nmcli -s` is never called) |

- The passphrase travels: browser → **HTTPS** admin (enforced) → PHP → helper
  stdin. Never in argv (visible in `ps`), never logged, never in status
  JSON, never echoed back; PHP never writes it to disk; the form field is
  `autocomplete="off"` and the response contains no copy.
- The admin page refuses the `add` verb unless `piratebox_admin_channel()`
  is `encrypted` or `local` - plain-HTTP admin can scan and select saved
  networks, but cannot submit a password.
- Logs: helper logs verb + SSID hash only.

## 4. Firewall

The field profile's management chains are keyed by interface today
(`iifname "eth0"`). Before `wlan0` is enabled:
- add `wlan0` to the same rules (an `uplink` interface set `{ "eth0", "wlan0" }`);
- FieldSync's trust report gains the interface; Wi-Fi networks are
  **always untrusted** unless the operator marks one (fingerprint = BSSID set
  + gateway MAC, hashed);
- SSH is never opened on `wlan0`, even when trusted (Ethernet stays the
  wired recovery path). (The post-boot SSH window was removed 2026-12-05;
  the firewall helper's own fingerprint check applies to eth0 only.)
- The namespace test (`tools/test_fieldsync_firewall_netns.py`) gains a
  `wlan0` veth and the same assertions before anything ships.

## 5. Captive portals

FieldSync already classifies "captive" (HTTP probe redirected). For Wi-Fi:
- show "This network needs a login" on admin, OLED and Live Display;
- **no automatic portal bypass, no auto-clicking "accept"**;
- practical operator path: the operator's phone joins the hotel network
  *directly*, completes the portal there - many portals then admit only
  that phone, so the realistic fallback is a hotel Ethernet port or a
  phone hotspot. A proxied "portal helper" page is not planned (it would
  route visitor-originated traffic through the box).

## 6. Failure and recovery

- Wrong password / no DHCP / no internet: NM gives up after 2 retries; the
  admin page shows the stage that failed (association, address, internet,
  captive) from FieldSync's existing probe chain.
- Neither uplink: unchanged offline operation; cached data stays; OLED
  "OFFLINE - DATA CACHED".
- A bad profile can always be removed over Ethernet/SSH (`nmcli connection
  delete`) or from HTTPS admin.
- Disabling the feature entirely = put `wlan0` back into `unmanaged-devices`
  (one line, reversible), which is also the rollback of the enabling change.

## 7. Resource budget

Station mode on the onboard radio: a few tens of mA; scanning only on
request. No new daemon (NM already runs). FieldSync's sync budget limits
data use per session regardless of uplink.

## 8. Implementation sequence (next phase, each step supervised)

1. Field firewall applied and validated (pending).
2. HTTPS admin installed, enrolled, enforced (pending).
3. Firewall: `uplink` interface set incl. `wlan0`; namespace tests extended.
4. `piratebox-uplink` helper + sudoers line + tests with a fake `nmcli`.
5. FieldSync: ordered uplink list, interface in status/trust report.
6. Admin page: scan / saved networks / add (HTTPS-only) / connect / forget.
7. Supervised change: `wlan0` managed by NM (backup `99-piratebox.conf`,
   rollback = restore + `systemctl reload NetworkManager`); verify `pb-ap`
   untouched and visitors connected throughout.
8. Real test with a phone hotspot (known, controllable), then a public network.

## 9. Built 2026-12-05 (not installed, not activated)

| Piece | File | Tested by |
|---|---|---|
| Root helper: status / scan / list / add / up / down / forget / serve-inbox | `piratebox_uplink.py` | `tools/test_uplink_helper.py` (fake nmcli; 13 tests: passphrase never in argv/output/answers, keyfile 0600 + contents, open networks never autoconnect, only own `pb-uplink-` profiles controllable, validation, keyfile escaping, scan dedupe/hidden SSIDs dropped/20 s rate limit, everything refused while wlan0 unmanaged, inbox expiry/junk/symlink handling, PHP round trip) |
| Exchange dirs + path/service units | `etc/tmpfiles.d/piratebox-uplink.conf`, `etc/systemd/system/piratebox-uplink.{path,service}` | |
| Web side | `includes/uplink.php`, `public/admin/uplink.php` (linked from admin) | PHP round trip in the same test |
| FieldSync: optional secondary uplink | `wifi_uplink_interface` (default `None` = unchanged); used only while eth0 has no internet; never trusted, never given the trust list, never writes the trust file; status `uplink.kind` = ethernet/wifi | `tools/test_fieldsync.py` TestSecondaryUplink (6) |
| Firewall: wlan0 never a management path | `etc/nftables-fieldsync.conf` (inbound: replies, DHCP/RA, ICMP errors only; no mDNS out) | `tools/test_fieldsync_firewall_netns.py`: wlan0 closed in every eth0 state; outbound + reply over wlan0 works |
| Install / enable / disable | `setup_piratebox_wifi_uplink.sh` | `enable` refuses unless HTTPS-only admin is enforced, the field firewall with wlan0 rules is loaded and the AP is healthy; rolls itself back if pb-ap/hostapd are disturbed |

Admin page behaviour: shows "not enabled" and the three prerequisites
until enabled; then status, saved networks (Connect/Disconnect/Forget),
scan (onboard radio only) and Add. **Add is refused unless the request
arrived over HTTPS (or on the box)** - checked server-side, and the
passphrase is never echoed, logged or written outside NM's 0600 keyfile.

Checked live (read-only): hostapd and dnsmasq use `pb-ap`; `wlan0` is
idle in managed mode and unmanaged by NM; NM's Wi-Fi radio switch is
enabled; rfkill shows no block on either radio. (The header comment in
`99-piratebox.conf` still calls wlan0 "the production AP radio" - stale
since the ALFA migration; `enable` rewrites only the setting line.)

Supervised enabling sequence (after HTTPS enforcement and the firewall
test): `sudo ./setup_piratebox_wifi_uplink.sh install` → `... enable`
(watch visitors stay connected) → add a phone hotspot over HTTPS admin →
unplug Ethernet → FieldSync shows "Wi-Fi", syncs → `disable` to roll back.

