# Field Validation Plan (2026-12-05)

Supervised physical tests for FieldSync, Mesh and power, run **one at a
time with the operator**. Nothing here is automatic. Each test lists what
the operator does, what to watch, what is recorded, and how to recover.

Recorder for every test: `tools/field_test_logger.sh <name> [seconds] [interval]`
(read-only; writes `~/piratebox-field-tests/<name>-<ts>.log`).

## 0. Install the stabilisation fixes (operator sudo; no physical action)

```
cd ~/piratebox
sudo ./setup_piratebox_esp32_supervisor.sh   # fallback removed, exclusive open; restarts the supervisor
sudo ./setup_piratebox_fieldsync.sh          # /proc-based probe, IO priority
sudo ./setup_piratebox_mesh.sh               # safer serial open, MeshCore channels, IO priority
```
Then Claude verifies: supervisor reconnected to `…5CBB028993` (export
`connected: true`, fresh), FieldSync and Mesh running, installed files ==
repo. The supervisor restart briefly marks sensors stale (seconds).

## 1. Ethernet unplug / replug (FieldSync offline + recovery)

**Important:** this Pi's internet - and the operator's SSH/Remote Control
link to Claude - both run over the same Ethernet cable. Before starting,
make sure the Claude session survives a dropped link (running inside
`tmux`/`screen`, or reconnectable). If it doesn't, the test still works:
the recorder runs on its own and the next session reads its log.

1. Claude starts the recorder: `tools/field_test_logger.sh ethernet 900 5`.
2. Operator: note the OLED. Expected within one rotation: **FIELDSYNC page:
   SYNC COMPLETE / OFFLINE - DATA CACHED** wording as applicable.
3. Operator: **unplug the Ethernet cable** (cap open is fine).
4. Watch (phone on the PirateBox Wi-Fi):
   - OLED FieldSync page → **OFFLINE - DATA CACHED**, "Data N m ago".
   - Homepage chip → "Offline - updated N min ago"; clock and battery
     indicator unchanged.
   - `/situation/` still shows alerts/forecast/news with cached/recent
     labels; nothing says "no alerts" because of the outage.
   - Chat/bulletin/files unaffected.
5. Wait ~3 minutes. **Replug the cable.**
6. Expected within ~10-30 s: OLED takes over with **UPLINK DETECTED** →
   **INTERNET AVAILABLE**; if any source is due, **SYNC n/m** with
   "WAIT - KEEP PLUGGED IN" then **SYNC COMPLETE / OK TO UNPLUG**. The
   network is recognised as trusted "Home" again.
7. Claude analyses the log: carrier timeline, state transitions, trust
   word, page availability/latency during the outage, offline-seconds
   statistic, sync recovery, memory.

Recovery: none needed - plugging back in restores everything; if SSH does
not return within a minute, check the cable/link LEDs.

**Result 2026-12-04 (16:02-16:17, log `~/piratebox-field-tests/ethernet-20261204-160235.log`):
PASS with one bug found and fixed.** Unplug 16:05:53 → FieldSync
`no_link` immediately, homepage chip "Offline - updated 9 min ago" by
16:06:08; homepage and `/situation/` served HTTP 200 on every 5 s sample
(≤ 230 ms) for the whole outage; operator saw the OLED offline/uplink/
complete states as expected. Replug: NetworkManager lease 16:08:52,
`internet` 16:08:54, sync check 16:08:55 (nothing due). **Bug:** home
came back as *untrusted* until the next 5-min probe (16:13:57) - the ARP
cache is flushed on link loss, so the gateway MAC was unknown at the
first probe. Fixed in `11472ef` (re-read after the connectivity checks);
needs `sudo ./setup_piratebox_fieldsync.sh`, then repeat test 1 to
confirm. Separately, the operator's Android phone (joined 16:04, before
the unplug) could not open `piratebox/` or `10.0.0.1`: hostapd/DHCP
succeeded and one system request reached nginx at 16:04:20, but no
browser request ever arrived - the phone sent them elsewhere (most likely
mobile data, because the Wi-Fi has no internet). Not caused by the
Ethernet test; see the CHECKPOINTS entry for the follow-up check.

Optional 1b (later): unplug **during** a sync (operator presses "Sync now"
on /admin/fieldsync.php and unplugs while the OLED shows SYNC n/m) to
confirm completed sources stay and the partial session never replaces
good data. Small feeds finish in seconds, so this is timing-sensitive.

## 2. First real mesh radio (backpack device) - **receive only, no RF from PirateBox**

Preconditions (Claude checks): mesh service running; policy
`web_tx_enabled: false`; no channel open to guests.

1. Operator: on the phone app, note the radio's name, region, modem
   preset, channels, and a couple of known nodes (for comparison).
   **Disconnect the phone's Bluetooth connection to the radio.**
2. Operator: plug the radio into a Pi USB port with a **data** cable.
3. Claude: `python3 piratebox_mesh.py discover` - confirm a new by-id
   entry, its USB IDs/hint, that the supervisor's port is still reserved,
   and that the ESP32 supervisor stays connected.
4. Operator (from the management network, not the visitor Wi-Fi):
   `/admin/mesh.php` → select the device + protocol (Meshtastic or MeshCore)
   → Connect.
5. Watch: does the radio reboot on connect (screen/LED)? Expected: no.
   Admin page shows identity, firmware, region/preset, channels, nodes
   - compare with the phone notes. Messages heard on the public channel
   appear (operator-only until a channel is marked public).
6. Hotplug: unplug the radio for ~10 s, replug. Expected: "Radio
   disconnected" → reconnects by itself to the same device.
7. Operator: **Release radio** on the admin page, unplug, reconnect the
   phone app, and confirm in the app that **no settings changed**
   (name, region, preset, channels, keys, position settings).

**Before plugging in - which ecosystem is the radio running? (2026-12-05)**

| | Meshtastic | MeshCore |
|---|---|---|
| Firmware needed for USB | stock firmware: the USB serial API is always on | a **Companion USB** build. A *Companion BLE* build does not speak the companion protocol over USB - PirateBox will show "connected, no answer". Check in the MeshCore app / flasher which variant is installed; **do not reflash for this test** |
| What PirateBox sends on connect | `want_config` (a read request); never `set_*`/admin messages | `APP_START`, `DEVICE_QUERY`, contact/message reads; never channel-listing (it returns secrets) or any `SET_*` |
| What it reads that is secret | channel PSKs and admin keys arrive in the config stream - dropped at parse time (`piratebox_mesh_proto.py`), never stored or shown | full public keys / channel secrets are never requested |
| Phone app | disconnect Bluetooth first; the radio allows one client | same; messages PirateBox collects from the queue will **not** appear later on the phone |
| Select as | protocol "Meshtastic" | protocol "MeshCore" |

Checks added for both:
- **Device identity:** step 3 records the by-id name and USB serial. Some
  cheap CH340 boards report **no** serial number; such a radio is
  identified by model only, so a different board of the same model would
  match the selection. Note it if `serial` is `null`.
- **ESP32 supervisor:** before and after plugging the radio in,
  `/run/piratebox-esp32` must show the supervisor connected on
  `...5CBB028993-if00` (reserved; it never opens another device).
- **Nothing public by default:** with policy defaults, `/mesh/` and Live
  Display's Mesh Watch show only "radio connected", no node names, no
  messages, no positions, until the operator marks a channel public.

**Result 2026-12-05 (Meshtastic 2.7.26, Meshnology backpack, CP2102):**
steps 1-6 passed after three fixes (see CHECKPOINTS 2026-12-05 16:40).
Step 5: the radio most likely resets on first port open; the first
configuration request is lost and the 20 s retry succeeds. Step 7 (settings
unchanged, checked in the phone app after Release) still to do. Practical
notes: use a known **data** cable (a charge-only cable shows no USB event at
all); plug the radio into the existing VIA hub - working cables into the
Pi's tightly packed ports knocked the ALFA off USB and coincided with the
UPS I2C failure.

Not part of this test: any transmission. A first transmit test later
needs the operator's explicit go-ahead, a private test channel, and the
master switch turned on only for that test.

## 3. Supervised battery endurance test

Run 1 (10 min) passed 2026-12-04 - POWER-UPS-DESIGN.md §10e. Charge
terminated ~19:57 the same evening (§10f); **run 2 (30 min) is ready** when
the operator is present: recorder `tools/battery_test_logger.py battery2
2400 2 5` (own tmux session), watcher `tools/battery_test_watch.py <log> 7`.
Original readiness notes: docs/CHECKPOINTS.md (2026-12-05 entry).
Prerequisites: charge has plateaued (voltage ~4.18-4.20 V and current no
longer falling), shunt question at least bounded, operator present for
the whole 10 minutes, autoshutdown stays in dry-run.

## 4. Field firewall profile review (not applied; supervised test later)

**Superseded procedure:** docs/NETWORK-ISOLATION-VALIDATION.md (2026-12-04) has the current review, the fail-open fix and the step-by-step supervised test. The notes below are kept as history.

**What it does** (`etc/nftables-fieldsync.conf`): eth0 inbound
default-deny for new connections except DHCP client replies, essential
ICMP/ICMPv6 and replies; SSH (22), HTTP/admin (80), DNS (53), DHCP-server
(67), mDNS (5353) on eth0 go through `eth0_mgmt`, whose single verdict is
`accept` (trusted network) or `drop` (field network / no link), swapped by
a root path-unit helper from FieldSync's one-word trust file. Forward
policy drop (belt-and-braces; `ip_forward=0` already). Visitor side
untouched.

**What is exposed on eth0 today** (checked 2026-12-05): SSH 22 and nginx 80
(admin with Basic Auth over HTTP) to any network the cable is plugged
into. dnsmasq is configured `interface=pb-ap` with a 10.0.0.x DHCP range,
so it does not serve DNS/DHCP on eth0 (from configuration; an on-wire
check from another LAN host is still owed). OpenWebRX (8073) is
localhost-only. So the profile would newly block nothing used at home.

**Trusted-network identification - limits:** the fingerprint is a salted
hash of interface + gateway IP + gateway MAC. It recognises the home
network reliably, but it is **not authentication**: anyone who knows the
home router's IP and MAC (visible to everyone on the home LAN) could build
a network that looks "trusted". Treat trust as convenience (management
access at home), not as security against a targeted attacker.

**Rollback mechanism:** apply = back up live ruleset → `nft -c` check →
load → transient systemd timer restores the backup after 120 s; disk
config untouched until `--confirm` (a reboot also restores). Confirm only
from a second, fresh SSH session.

**Known limitations to decide on before confirming:**
1. *FieldSync stopped while the verdict is `drop`* (field network, or the
   few seconds after replugging at home before the network is recognised)
   → SSH and admin stay closed on eth0 until FieldSync recovers or a
   reboot (boot default is `accept`). SSH over the visitor Wi-Fi is
   blocked by design, so recovery is reboot or local console. Option:
   a small watchdog that reopens management if FieldSync's status goes
   stale for > 5 min (fails open at home *and* in the field - operator
   decision).
2. *Replug at home*: management closes for the ~5-15 s until the probe
   recognises "Home". Harmless but noticeable.
3. `flush ruleset` replaces every nftables table. Today only `inet filter`
   exists; anything added later at runtime would be removed.
4. The path unit relies on systemd noticing the trust file being
   replaced by rename; verify during the supervised test that a
   trusted/untrusted change actually flips the verdict.
5. `--rollback` is for before `--confirm`; after confirming, the previous
   file is kept as `/etc/nftables.conf.pre-fieldsync.<ts>`.
6. Admin over plain HTTP remains sniffable on the visitor Wi-Fi regardless
   of this profile (MESH-DESIGN §6; HTTPS for /admin/ is the real fix).

**Supervised test outline (when scheduled):** operator at the box with a
second SSH session ready; `sudo tools/fieldsync_firewall_apply.sh`; from a
second session confirm SSH; from another LAN device confirm the web UI;
Claude checks `nft list chain inet filter eth0_mgmt` = accept (trusted
Home); either `--confirm` or let it roll back.
