# Mesh Communications Design

**Status (2026-12-04 PM):** software foundation implemented and tested
against **simulated** Meshtastic and MeshCore radios (real protocol frames,
mock device). **Not yet validated with real radio hardware.** Install is an
operator sudo step (`sudo ./setup_piratebox_mesh.sh`, §11); until then the
`/mesh/` page says the service isn't running. Website transmission is **off
by default** and stays off until an operator switches it on.

## 1. Goal

Bring-your-own-radio: plug an existing Meshtastic or MeshCore device (e.g.
the operator's Meshnology backpack node) into PirateBox's USB port, pick it
on `/admin/mesh.php`, and use the radio's own capabilities through the
PirateBox website - without PirateBox ever changing the radio's identity,
region, channels, keys, contacts, modem settings or firmware, and without
open Wi-Fi meaning open access to the transmitter.

## 2. Architecture

```
USB radio ──serial──► piratebox_mesh.py (daemon, user piratebox-mesh, group dialout, no network)
                         ├─ piratebox_mesh_proto.py   Meshtastic / MeshCore / Mock adapters → common events
                         ├─ piratebox_mesh_policy.py  transmission gate (authoritative)
                         ├─ /var/lib/piratebox-mesh/state.json     nodes, messages, tx records (0600)
                         ├─ /run/piratebox-mesh/public.json  0644  policy-filtered visitor view
                         └─ /run/piratebox-mesh/private.json 0640  operator view (www-data via group)
data/mesh/ (www-data) ◄── includes/mesh.php ──► /mesh/ (public)   /admin/mesh.php (operator)
   policy.json selection.json passes.json outbox.json attempts.json
```

Single writer per file: PHP writes `data/mesh/*`, the daemon writes its
state and `/run` files. The daemon reads the outbox and reports delivery
states back by outbox id.

## 3. Protocol adapters

| | Meshtastic | MeshCore (companion radio) |
|---|---|---|
| Wire format | `0x94 0xC3` + len16 BE + protobuf (`ToRadio`/`FromRadio`) | `<` (to radio) / `>` (from radio) + len16 LE + binary |
| Library | none - stdlib protobuf wire codec for the ~15 fields used | none - documented binary layout |
| Handshake | `want_config_id` → my_info, node DB, channels, LoRa config, metadata, `config_complete_id` | APP_START, DEVICE_QUERY, GET_CONTACTS, SYNC_NEXT_MESSAGE |
| Channel messages | yes (portnum TEXT_MESSAGE_APP) | yes (`<sender>: <text>`) |
| Direct messages | yes | yes (6-byte contact prefix) |
| SNR / RSSI / hops | yes / yes / yes (hop_start - hop_limit) | SNR (v3 frames) / no / path length |
| Channel utilization | yes (local node DeviceMetrics) | no (not exposed) |
| Delivery confirmation | Routing ACK by `request_id` (relay heard or recipient ack) | PUSH_SEND_CONFIRMED (direct messages only) |
| Max text (PirateBox) | 200 bytes | 130 bytes (channel: 160 - name - 2) |

Sources: Meshtastic `mesh.proto`/`portnums.proto` field numbers;
MeshCore Companion-Radio-Protocol wiki (fetched 2026-12-04; the wiki notes
it is moving to docs.meshcore.io and "may be outdated" - re-verify against
real firmware during hardware validation).

Capabilities are reported per protocol and the pages only show what the
connected radio supports.

## 4. What PirateBox will and won't send to a radio

`_guard()` in each adapter refuses every frame outside an allow-list
(tested for every config/reboot/reset command):

- **Meshtastic:** `want_config_id`, `heartbeat`, and a `MeshPacket` whose
  decoded portnum is TEXT_MESSAGE_APP. Never admin, position, pre-encrypted
  payloads, disconnect, or anything else.
- **MeshCore:** APP_START, DEVICE_QUERY, GET_CONTACTS, SYNC_NEXT_MESSAGE,
  GET_BATT_AND_STORAGE, and SEND_TXT_MSG / SEND_CHANNEL_TXT_MSG with
  TXT_TYPE_PLAIN only (never CLI-command text). Never SET_*, ADD/REMOVE/
  IMPORT_CONTACT, RESET_PATH, REBOOT, FACTORY_RESET, SEND_SELF_ADVERT,
  SEND_LOGIN, raw/control data.

**Secrets are dropped at parse time:** Meshtastic channel PSKs are never
read; MeshCore public keys are cut to the 6-byte prefix needed to address
a DM; the MeshCore BLE PIN is skipped. None reach state, status files or
pages (tested).

The serial port is opened exclusively with DTR/RTS deasserted where the
OS allows. Linux still raises DTR briefly on open; boards built for
Meshtastic/MeshCore are designed for host connections, but **whether a
given board resets on connect must be checked during hardware
validation**.

## 5. Discovery, selection, hotplug

- Discovery lists `/dev/serial/by-id` and reads USB descriptors from sysfs
  only - **no port is opened or probed**. Known radio USB IDs give a hint
  ("may be a mesh radio"), never an automatic choice.
- **ESP32-S3 supervisor protection:** its bridge serial (`5CBB028993`) is
  reserved: shown as such, not selectable, and refused by the daemon even
  if a selection file names it (tested).
- The operator picks device + protocol; the selection records the USB
  serial number, and the daemon only opens that exact device.
- Hotplug: the device list is re-read every 3 s; unplug → "Radio
  disconnected", replug → reconnect with backoff (5 s → 2 min).
- Multiple radios: the model already lists all devices; one active radio
  at a time today (second-radio support is a later extension).

**Supervisor fallback removed (2026-12-05):**
`piratebox_esp32_supervisor.py::_select_device_path()` used to fall back
to "the only other WCH USB_Single_Serial bridge" if its exact serial was
missing. Mesh radios such as the LilyGO T-Beam use the same WCH CH9102
chip, so with the supervisor unplugged it could have opened a radio and
written NDJSON to it. It now uses only its exact by-id device (bridge
serial `5CBB028993`); if that is absent it stays disconnected and logs
any other WCH device it is deliberately ignoring. Reconnection when the
real supervisor returns is unchanged (tested). Both daemons share the
reserved serial (equality tested).

**Serial-line handling (revised 2026-12-05, before first hardware test):**
the port is opened like the official Meshtastic Python library does it -
HUPCL cleared first (so closing never drops DTR and reboots the board),
then opened with DTR/RTS left at their defaults. An earlier version forced
both low after opening; pyserial applies DTR before RTS, which briefly
produced DTR=0/RTS=1 - the ESP32 auto-reset pattern. Both daemons
(mesh and the ESP32 supervisor) open ports with `exclusive=True` (shared
advisory lock), so neither can use a port the other holds (tested on a
pty). ModemManager and brltty, which probe or grab new serial devices,
are not installed on this box.

**Companion-app behaviour:** while connected, PirateBox *is* the radio's
companion client. Disconnect the phone's Bluetooth app first (one client
at a time). MeshCore delivers received messages to the client through a
queue (`SYNC_NEXT_MESSAGE`); messages PirateBox collects are not
re-delivered to the phone later. MeshCore channels other than 0 (Public)
are listed only once a message is heard on them, because the only
channel-listing command returns channel secrets.

## 6. Trust levels

| Role | How | Can |
|---|---|---|
| **Visitor** (default) | nothing | read channels the operator marked public; see node list only if enabled; submit a message **for review** (no RF) if moderation is on: 3/hour, queue ≤ 50, expires after 6 h |
| **Approved guest** | operator-issued pass code (≤ 72 h) | send on guest channels within limits; no DMs; revocable |
| **Trusted user** | pass code (≤ 90 days) | higher per-person allowance; optional DMs; global limits still apply |
| **Operator** | `/admin/` Basic Auth **and** management network | radio selection, master switch, channels/visibility, limits, passes, moderation, DMs, positions |

- **Pass codes:** 10 characters (≈ 50 bits) from a no-lookalike alphabet,
  shown once, stored only as salted HMACs. Redemption is limited to 5
  attempts / 10 min per address and 30 / hour overall.
- **Sessions:** a separate `PBMESH` cookie (HttpOnly, SameSite=Strict,
  path `/mesh/`, strict mode, id regenerated on redeem). A redeemed pass is
  bound to the redeeming address, so a copied cookie on another device is
  just a visitor. Address binding is an *extra* check, not the credential.
- **Open Wi-Fi + HTTP (reviewed):** anyone on the visitor Wi-Fi can sniff
  plain HTTP, including the admin Basic Auth password and a guest's
  cookie. Mitigations: (1) operator radio administration and private
  traffic (DMs, positions, all channels) are **refused from the visitor
  subnet** (`10.0.0.0/24`) unless the operator explicitly enables "allow
  radio administration from the visitor Wi-Fi" - use Ethernet/management
  instead; (2) "Stop website transmission" works from anywhere (safe
  direction); (3) guest/trusted sessions are address-bound, rate-limited
  and revocable, and the global limits cap the worst case even for a
  hijacked session; (4) visitors only ever see already-public traffic.
  Residual risk: a sniffer on the same Wi-Fi who also spoofs the victim's
  IP could use a guest's allowance until it is revoked. HTTPS for the
  admin area would close this properly (future: local CA or
  per-device certificate - see UPLINK-HARDWARE-ROADMAP.md §4).

## 7. Transmission protection

Enforced twice: by PHP when submitted (immediate feedback), and by
`piratebox_mesh_policy.decide()` in the daemon **at the moment of
transmission**, using the daemon's own record of what was actually sent.
Hiding buttons is never the control.

Defaults (10-minute window, all operator-tunable within hard bounds):

| Rule | Default |
|---|---|
| Website transmission master switch | **off** |
| Channels open to guests / readable by visitors | none until chosen |
| Per guest | 3 |
| Per trusted user | 6 (or per pass) |
| All guests combined | 10 |
| Everyone except operator | 15 |
| Extra capacity reserved for operator | +5 |
| Max message size | 150 bytes (and the radio's own cap) |
| Duplicate suppression | identical text+channel for 10 min |
| Minimum spacing between website messages | 20 s |
| Per-person cooldown | 30 s |
| Pause guests / non-operators above channel use | 25 % / 40 % (Meshtastic reports it) |
| Guest airtime budget | 20 s (estimated with the Semtech time-on-air formula from the radio's preset; LongFast ≈ 0.85 s per 50-byte message) |
| Approved-but-unsent expiry | 60 min |
| One transmission per daemon tick; no automatic retries by PirateBox | (the radio firmware does its own retransmission) |

**Honest delivery states:** pending review → queued (in PirateBox) →
submitted (written to USB) → accepted (radio says it took it to transmit)
→ acknowledged (protocol confirmation: Meshtastic routing ACK - "relayed
by the mesh" vs "acknowledged by recipient"; MeshCore send-confirmed for
DMs) or failed (policy refusal with reason, expiry, radio error). Unplug
after submission is reported as "outcome unknown", never as failure or
success. The UI states that "accepted" does not prove reception.

**Autonomous radio traffic** (beacons, telemetry, relaying, adverts) is
the radio firmware's own behaviour and is explicitly labelled as outside
PirateBox's control on both pages.

## 8. Privacy

DMs, private channels, positions and the radio's own identity are
operator-only unless the operator enables a specific public view. Nothing
is uploaded anywhere (the service has no network access at all:
`RestrictAddressFamilies=AF_UNIX`, `IPAddressDeny=any`). Bounded history:
500 channel messages, 200 DMs, 300 nodes, 300 tx records; state written at
most once a minute.

## 9. FieldSync ↔ Mesh interoperability (Phase 8: boundaries only)

The two subsystems share **no code path that transmits automatically**:

- FieldSync never writes to the mesh outbox. Nothing downloaded (alerts,
  weather, news, disasters) is broadcast automatically.
- **Extension point - operator-selected relay:** a future "Share on mesh"
  button on a Situation Room alert would create a normal *operator*
  outbox entry containing a condensed text (e.g. `NWS: Flood Warning
  Multnomah until 18:00`), subject to every rule in §7. One click, one
  message; no subscriptions, no auto-forwarding.
- **Extension point - receiving compact info:** a parser could recognise
  a documented compact format (e.g. `#PBX1 WX ...`) in received *public*
  channel messages and show them in the Situation Room as "reported over
  mesh - unverified", never as official information.
- **No protocol bridging:** Meshtastic and MeshCore traffic are never
  forwarded into each other. Peer-to-peer PirateBox exchange would use
  its own explicit, rate-limited, opt-in format with loop protection
  (message ids + hop counter + per-origin rate limit) - design later.

## 10. Tests

- `python3 tools/test_mesh.py` (23): protobuf codec; guards refuse every
  config/reboot/reset command and CLI text; secrets dropped; full
  simulated sessions for both protocols; ACK/NAK mapping; garbage input;
  policy (safe defaults, clamping, per-person/combined/global limits,
  operator reserve, spacing, dedupe, channel use, size, DM rules, expiry,
  airtime); daemon (supervisor port never opened even if selected, nothing
  opened without selection, serial mismatch, off-by-default, public view
  filtering, file modes, pending/rejected never sent, unplug = unknown).
- `php tools/test_mesh_web.php` (46): policy parity with the daemon,
  operator network gate, pass lifecycle (hashing, binding, revoke,
  expiry, brute force), submissions/limits/moderation, honest labels,
  page rendering and escaping, admin over Wi-Fi hides private data.

## 11. Install / operate

```
sudo ./setup_piratebox_mesh.sh     # account, files, data dir (safe policy), www-data group, open_basedir, service
python3 piratebox_mesh.py discover # list USB serial devices (opens nothing)
python3 piratebox_mesh.py simulate meshtastic --data-dir /tmp/x --state-dir /tmp/x/s --run-dir /tmp/x/r --seconds 20
```
Then on `/admin/mesh.php` from the management network: choose the radio
and protocol (or a simulated radio), mark public/guest channels, and only
then consider switching website transmission on.

**Hardware validation checklist (operator present; no transmission
needed):** plug in the backpack radio; confirm discovery hint; select it;
confirm identity/firmware/region/channels match the radio's own app;
confirm no settings changed afterwards (compare in the vendor app);
confirm whether the board resets on connect; unplug/replug. A first
transmit test only with the operator's explicit approval, on a private
test channel.

## 12. Live activity and visibility controls (2026-12-05, after the first physical radio)

**Stored list vs heard.**
- A Meshtastic radio hands over its whole stored NodeDB on connect. The
  test radio had 201 nodes, many last heard days ago.
- PirateBox tags each node event `via: radio_db | live`.
- `heard_live` (PirateBox's own clock) is set only for packets heard while
  connected: node info, position, telemetry, text, or anything else.
- The stored list is never counted as activity or shown publicly as
  "active".

**Activity** (daemon `state.activity`, 48 hourly rows of
`[packets, messages, distinct nodes]`, counts only):
- nodes heard in 15 min / 1 h / 24 h / ever;
- packets in 1 h / 24 h; messages in 24 h;
- last packet time; link uptime.

A restart mid-hour reseeds the distinct-node set from `heard_live`, so it
doesn't double count.

**Visibility policy** (`piratebox_mesh_policy.py` and `includes/mesh.php`,
parity-tested):

| Key | Default | Exposes |
|---|---|---|
| `show_stats_public` | **on** | anonymous counts above, channel use, own airtime, radio power source |
| `show_history_public` | **on** | 24 hourly bars (packets, distinct nodes) |
| `show_radio_settings_public` | off | region + modem preset |
| `show_channel_names_public` | off | names of all channels (messages still only for `public_channels`) |
| `show_identity_public` | off | this radio's node name |
| `show_nodes_public` | off | nodes heard live in the last 24 h: name, short, PirateBox's last-heard, SNR, hops |
| `show_node_ids_public` | off | adds `!xxxxxxxx` IDs to that list |
| `show_positions` + `position_precision` | off, `area` | rounded positions: area 0.1° (~10 km), approx 0.01° (~1 km), exact |

Never shown to visitors, whatever the settings:
- direct messages;
- messages on channels not in `public_channels`;
- keys / PSKs (dropped at parse time).

Live Display never shows positions. The admin page labels each option
"anonymous" or "identifying" and states exactly what it exposes.

**Parsing added:**
- live `POSITION_APP` (lat/lon, range-checked);
- `TELEMETRY_APP` device metrics: battery (101 = external power), voltage;
- for the radio's own packets, channel utilization and airtime.
