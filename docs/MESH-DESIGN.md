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

## 13. Plug-and-play discovery and identification (2026-12-05)

**Modes** (`data/mesh/selection.json`, written by admin):

| Mode | Behaviour |
|---|---|
| `auto` (default when no file exists) | Every USB serial device is listed without opening it. Devices on USB chips used by mesh radios (Espressif `303a`, Adafruit/nRF52 `239a`, Silicon Labs CP210x `10c4`, WCH CH34x `1a86`, RP2040 `2e8a`, Seeed `2886`) are identified one at a time; the first identified radio is connected. |
| `manual` | The operator's chosen device + protocol. Protocol "auto" runs the same identification on that one device (for a radio on an unusual USB chip). Legacy `{"enabled": true, ...}` files are read as manual. |
| `off` | Nothing is opened; any connection is closed. Legacy `{"enabled": false}` and "Release radio" mean off. |

The VID list only decides *which devices may be asked*; it never decides the firmware. The ESP32 supervisor (serial `5CBB028993`) and anything in `ignored` are never opened.

**Identification** (`Mesh.start_probe` / `probe_tick`), one exclusive-locked open per device:
1. Meshtastic stage, up to 22 s: the documented wake bytes + `want_config_id` (sent at 0/5/10/16 s, because opening a CP210x/CH34x port often resets the board). Identified when `my_info` or `config_complete` arrives.
2. MeshCore stage, up to 9 s: `DEVICE_QUERY` only. Identified only on a `DEVICE_INFO` reply that carries a model.
3. Order is reversed for a device previously identified as MeshCore.

**Probe safety:** both probes are read-only requests; the Meshtastic nonce is chosen so its frame contains no `<`, `>`, CR or LF (`proto.probe_safe`), so a MeshCore companion cannot frame it and no line-oriented console (MeshCore repeater/room-server CLI, Meshtastic text console) ever receives a complete line. Nothing is ever flashed, reset, or configured.

**Failure:** a device that answers neither is retried once after 90 s (slow-booting boards), then left alone until it is unplugged and plugged in again (key = by-id name + USB bus/dev number, which changes on replug). The admin page explains what was seen: no reply (charge-only cable, console off); MeshCore text without the companion interface (repeater, room server, BLE-only companion — needs "Companion radio (USB serial)" firmware); Meshtastic log text without API answers; or unknown. A busy port is retried after 60 s.

**Hand-off:** the identifying connection *becomes* the session (no second open, so no second reset). If the configuration download does not complete, the request is repeated every 20 s up to 6 times.

**Validated on hardware (2026-12-05 20:10–20:12):** switching admin to Automatic identified the Meshnology Meshtastic radio (CP2102) in 1 s and connected in 4 s. Unplug at the radio end → "disconnected (radio unplugged)"; replug → identified in 1 s, but the board rebooted after answering, so the configuration completed on the 4th request (≈65 s after replug). The supervisor was never opened. MeshCore identification is fixture-tested only.

**Safety review and tightening (2026-12-05 late, `0215a98`; daemon side needs `sudo ./setup_piratebox_mesh.sh`):**

- *USB IDs identify the USB bridge, not the firmware or even that it is a radio.* A CP2102 or CH340 is also used by GPS modules, Arduino clones, 3D printers and serial consoles. So the VID list no longer authorises opening anything by itself.
- **Known radios** (fingerprint `vid:pid:serial`, or `vid:pid:generic@<usb port path>` when the serial is generic - `0001`, all one character, shorter than 6, or a known default) reconnect automatically and receive **only their own protocol's** probe. Records from before fingerprints existed are migrated once by device name. Up to 30 fingerprints are remembered.
- **New devices are not opened** in automatic mode. They are listed as "new device - not opened" with an **Identify** button (`selection.json` `approve: [fp]`). An operator can opt in to identifying new devices on mesh-radio USB chips without asking (`auto_identify_new`, default off).
- **Approved new devices: listen first.** For 3 s PirateBox only reads. Meshtastic frames/log text → Meshtastic probe only; MeshCore console text (repeater, room server) → stop, never written to; NMEA/UBX GPS output → stop; silence or unknown → Meshtastic probe, then MeshCore.
- **Probe bytes:** besides `<`, `>`, CR, LF, the wake + request bytes may not contain SLIP END (0xC0), a UBX sync (`B5 62`), an `AT` prefix in any case, or the STK500 sync `"0 "`. This lowers the chance that a non-radio peripheral treats the bytes as a command; it is not a guarantee for arbitrary hardware.
- **Control lines:** Linux raises DTR and RTS when a port is opened, which resets many ESP32 / Arduino-style boards (that is the 'reboot after open' seen on the backpack radio). `HUPCL` is cleared so closing does not drop DTR again. Opening can still reset a board once, which is a further reason unknown devices are not opened without approval.
- **Never:** the ESP32 supervisor (reserved by serial `5CBB028993`), ignored devices, or more than one device at a time. A device that fails identification is not retried until it is replugged.

**Internal vs external radios (operator decision, 2026-12-05):** a future radio built into PirateBox (e.g. Seeed XIAO / Heltec) is configured by the operator, with the radio's own tools, as long name **PirateBox**, short name **PBOX**; it keeps its own node ID. Any plugged-in radio keeps its own identity, settings, channels and keys - **PirateBox never renames or reconfigures a radio.** The admin "Mark as PirateBox's internal radio" button only stores a label (`selection.json` `internal: [fp]`); the feed exposes `link.placement` so the UI can say which radio is being viewed and, later, which identity would transmit. **Superseded 2026-12-10 by §20:** the designation is now the radio's own reported identity, and the old by-fingerprint list is no longer trusted.

**Multi-radio readiness:** devices, probe records (`probed`), known radios (`state["radios"]`, keyed by device id), channel approvals (`protocol:node_id:index:name`) and every stored message (`proto`, `radio`, `ckey`) are already per radio. The engine connects one radio at a time; running one `Mesh` engine per device, each with its own state file, is the planned extension. Meshtastic and MeshCore traffic is never bridged.

## 14. Public channel classification

Frequency/preset decides who can hear whom; **channels** are separate conversations with their own keys. A message is not public because the radio could decode it.

| Protocol | "Standard public channel" (shown to visitors by default) |
|---|---|
| Meshtastic | PSK is the one-byte default key `0x01` **and** the channel name is empty or equals the modem preset name (e.g. LongFast), with a non-custom preset. |
| MeshCore | The channel secret equals the published Public key `8b3387e9c5cdea6ac9e5edbaa115cd72`. |

Everything else — including Meshtastic "simple" one-byte keys, unencrypted channels and MeshCore hashtag channels, all of which anyone *could* read — is shown to visitors only if the operator approves that exact radio/index/name in admin. Approvals for one radio never carry over to another. Keys are reduced to a class (`default`, `simple`, `hashtag`, `none`, `custom`) inside the protocol adapter; the secret itself is never stored or published.

Classification is fixed **when the message is received** (`std`, `ckey` on the stored record), so history stays correct after the radio is changed, reconfigured or disconnected. The daemon marks each publishable message `"public": true`; every web reader (`piratebox_mesh_feed`, Live Display) drops anything without it (fail closed). Direct messages, private channel messages, keys, node DB, positions and radio identity never enter `public.json` unless their own visibility switch allows it.

Policy keys: `auto_public_standard` (default true), `public_channel_keys` (operator approvals), `show_sender_names_public` (default true — the name the sender broadcast with the message; does **not** enable the node list, IDs or positions). The old index-based `public_channels` list is no longer honoured.

## 15. Communications app, storage and future transmission

**`/mesh/`** is a tabbed app (Overview, Messages, Channels, Nodes, Map, Telemetry, Activity, Radio). The PHP page server-renders the latest 100 public messages and a sanitised feed in a `JSON_HEX_*` script block; `/mesh/mesh.js` (vanilla, ~36 KB, `textContent`-only rendering) draws the tabs and polls `?fetch=feed&since=<seq>` every 10 s while visible. Unread counts per channel are kept in the viewer's localStorage. Without JavaScript all sections show in order. Mesh Watch on Live Display remains the separate ambient view. Linked from the homepage "Also on this network" row and the Utility page.

**Nodes:** visitors see (if enabled) only nodes PirateBox heard over the air in 24 h; the admin explorer lists everything with search, filters (heard by PirateBox / 15 min / radio's list only / with position) and sortable columns, and shows hardware model, role, MQTT origin, "position heard" vs stored.

**Map:** uses the Live Display's local Natural Earth basemap (region layer when everything fits the Pacific Northwest box, world otherwise); SVG with pan/zoom; solid markers = position heard by PirateBox in 24 h, hollow = older record; PirateBox's configured location is a diamond. Positions are only what nodes broadcast, rounded by the privacy setting (10 km default); nothing is inferred from signal. Hidden unless the operator enables positions. Operator map: see §16.

**Storage** (`/var/lib/piratebox-mesh`, not web-readable):

| File | Contents | Limits / writes |
|---|---|---|
| `messages.json` | channel messages (incl. private, admin-only), direct messages | standard-public ≤1000 / 30 d; other channel ≤200 / 7 d; DMs ≤100 / 7 d; written ≤ once per 20 s when changed |
| `state.json` | nodes, hourly activity (48 h), connection log (60), known radios, stats | written every 5 min |

Writes are atomic (temp + rename). Dedupe: Meshtastic packet id + sender; MeshCore sender + text + channel within 2 s. Admin "Clear selected" writes `data/mesh/control.json` with a one-time id; the daemon applies it once.

**Future transmission (design only — website TX stays OFF):** the existing outbox/approval/rate-limit path (§4–§6) remains the only route. Planned: per-channel permissions keyed by `ckey` (not index), admin-only sending first, then explicitly authorised guests with per-user, combined and airtime budgets, delivery/ack states, and the existing kill switch. No unrestricted visitor-to-LoRa gateway, no automatic protocol bridging.

## 16. Application layout, operator map and preview (2026-12-05 late, `0215a98`)

**Shell:** `includes/mesh_app.php` renders the shared page for `/mesh/` and the admin preview: header with a status strip (listening / quiet / starting up / disconnected / no radio / service not running, radio label, public channel, receive-only), eight tabs (4×2 grid on phones), and a boot JSON feed. `/mesh/mesh.js` renders the tabs; `/mesh/mesh-map.js` is the shared map.

- **Overview:** 3-column dashboard - state card, public channel(s) with unread, nodes heard 15 min / 1 h / 24 h, packets/hour, public messages/24 h, channel use, link uptime, radio power, last 5 public messages, 24 h packet chart.
- **Messages:** conversation list (grouped by radio, "earlier" channels kept from history), conversation header with live indicator, day separators, grouped consecutive messages, avatar initials, per-message details (path, SNR, RSSI, node ID if permitted), "New" divider, unread badges (viewer's localStorage), auto-scroll only when at the bottom, "N new messages ↓" jump button, listening/empty/disconnected states. Receive-only is one line; pass redemption and "your messages" are collapsible.
- **Channels:** one card per channel (public standard / opened by operator / restricted), radio, reception, stored and unread counts, last message, website sending; "Open conversation". Frequency/preset card separate; the explanation is collapsible.
- **Nodes:** if permitted - search, filters (15 min / 1 h / direct / with position), sort, table on desktop and cards on phones, expandable details, signal bars, "via internet" for MQTT. Only nodes PirateBox heard in 24 h. If not permitted - anonymous counts and a distinct-nodes chart.
- **Telemetry / Activity:** metric cards, SVG charts with axis scale, time labels, unit, latest/avg/peak, hover/tap readout; hours PirateBox was not listening are hatched and never drawn as zero; 12 h / 24 h / 7 days, with 7 days disabled until more than 24 h is held (history is now 168 hourly rows). Public message counts only - private-channel message counts are not published.
- **Radio:** link state, internal/external, protocol, name/model/firmware/region/preset (if permitted), uptime, how it connected, capability chips, a companion-app explanation.

**Operator map** (`/admin/mesh-map.php`, behind `/admin/` auth, refused from the open Wi-Fi unless HTTPS): exact positions from `private.json`, solid = position heard by PirateBox in 24 h, dashed = older or radio-list only, clustering, fit/recenter, node list, details with distance from PirateBox, and each node's own bounded position history (≤24 points / 7 days, a point only after ~100 m movement or 30 min) as a toggleable track. No lines between different nodes, no inferred positions. JSON refresh every 60 s (`?fetch=nodes`, `no-store`).

**Visitor map:** same module with `exact: false`; positions arrive already rounded by the daemon (`public_position`), so the browser never receives exact coordinates.

**Preview** (`/admin/mesh-preview.php`): an in-memory sample status (names prefixed "Sample ·", a hostile-looking name, a very long message, a radio-less gap in history) passed through `piratebox_mesh_feed()`; preview mode does not poll and nothing is stored.

**Not done / next:** browser visual review by the operator (no browser tool on the Pi); first real public message on hardware; simultaneous radios (one engine per device); MeshCore hardware test.

## 17. Transmission binding, and the multi-radio plan (2026-12-06)

**Implemented (simulated radios only; website transmission stays OFF):**

- Every outbox entry is **bound to one radio** at submission. The binding
  is `entry.radio = "<protocol>:<node id>"`, read from the private status;
  the web server is in the `piratebox-mesh` group.
- If no radio is connected, **nothing is queued**: the submission is
  refused with "No radio is connected, so nothing was queued."
- `policy.decide()` fails an entry, and never redirects or replays it,
  when:
  - it has no binding;
  - the connected radio is a different radio;
  - it was approved before the current connection began. This means a
    reconnect never releases messages that were waiting while the radio
    was away.
- Existing safeguards are unchanged:
  - moderation;
  - per-person, global, guest and airtime limits;
  - dedupe and expiry;
  - an allow-listed text-frame builder (no arbitrary serial commands);
  - "outcome unknown" when a radio drops after hand-off;
  - the master switch, OFF by default.
- Delivery states implemented:
  - outbox: `pending_review` / `approved` / `rejected` / `expired` /
    `deleted`;
  - daemon: `queued` / `submitted` / `accepted` / `acknowledged` /
    `failed`, plus "outcome unknown".
- Tests: `tools/test_mesh.py` (`Policy.test_radio_binding_fails_closed`
  and updated engine flows) and `tools/test_mesh_web.php` (refusal with
  no radio; binding recorded).

**Planned, not implemented this pass: simultaneous radios.** *(Implemented 2026-12-10: see §21.)* The data
model is already keyed per radio (§13): known radios, channel keys
`protocol:node_id:index:name`, and stored messages carrying `proto`,
`radio` and `ckey`. The next step:

- Run one `Mesh` engine per adopted device inside the same daemon
  process. Each engine gets:
  - its own state file (`state-<radio key>.json`);
  - its own message history, transport, adapter, backoff and outbox
    filter (`entry.radio`).
- A shared discovery pass assigns devices to engines.
- The public and private status become `{"radios": [...]}`, while the
  current single-radio fields are kept for the active or first radio, so
  the existing pages keep working.
- Internal and external placement stays per fingerprint
  (`selection.internal`).
- Never bridge between radios. Never rename or reconfigure an external
  radio.

This was deliberately deferred so the reliability of the one validated
radio path isn't risked while the physical radio is unplugged and can't
be re-validated (see CHECKPOINTS 2026-12-06).

## 18. Interface-quality fixes (2026-12-06)

- **Blank admin map, root cause:** mixed content. The HTTPS admin vhost serves only `/admin/` and `/assets/` and redirects the rest to HTTP, so `/mesh/mesh-map.js` and `/display/basemap.json` were blocked. Moved to `/assets/mesh-map.js`, `/assets/mesh.js` and `/assets/basemap.json`. The visitor page uses the same files.
- The admin map adds search (name or ID) and a filter: all / recent / heard by PirateBox / stored list only. Stored-list positions now have their own marker (dashed, muted) and are never labelled with a time.
- The overview is laid out as three independent rows (see UI-FOUNDATION.md).
- Preview scenarios (`/admin/mesh-preview.php?scenario=active|disconnected|quiet|private`) are built in memory per request and never stored. They use the same `mesh_app.php` and `mesh.js` as `/mesh/`. Tests check that each renders, is labelled as a sample, and that unknown scenarios fall back to `active`.
- No change to privacy settings, transmission (still off), radio configuration or the daemon.

## 19. Dedicated internal radio: Heltec WiFi LoRa 32 V3 (2026-12-10)

PirateBox's own permanent radio, replacing reliance on the operator's backpack radio.

- **Hardware:** Heltec WiFi LoRa 32 V3 (ESP32-S3, SX1262, US 915 MHz, integrated OLED), Meshtastic 2.7.26.54e0d8d Beta.
- **USB:** CP2102 bridge `10c4:ea60`, USB serial `0001` (factory default, **not unique**), `/dev/ttyUSB0`, `/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0`, Pi port `1-1.1.2` (direct on the Pi's internal hub) until 2026-12-13; now `1-1.1.3.1` on an external hub (see the USB arrangement bullets below).
- **Configuration:** done by the operator with the Meshtastic phone app over Bluetooth, per the §13 rule that PirateBox never configures a radio. Target settings: long name PirateBox, short name PBOX, region US, LongFast preset, role CLIENT, Bluetooth on, Wi-Fi and MQTT off, GPS and position broadcast off, standard LongFast channel unchanged, own node ID kept. PirateBox's public feed confirms the standard LongFast channel. The node ID, names, Bluetooth name and other settings are hidden from the public feed by policy and were not read back by Claude (no admin access, no Meshtastic CLI installed). The operator should record them from the phone app or `/admin/mesh.php`.
- **Discovery:** found and connected by automatic mode with no code change, **without an Identify approval**. The fingerprint for a generic serial is `10c4:ea60:generic@<usb port>`, which matched a record left by an earlier CP2102 radio (very likely the backpack radio) on the same port.
- **Commissioning faults found:**
  - A faulty USB cable caused a reboot loop and three USB drop-outs in five minutes. A charge-only replacement did not enumerate at all. The supervisor's data cable fixed it, and the radio has been stable since.
  - A radio reboot (for example, saving settings from the phone) was logged as "radio unplugged", and the daemon re-identified the device from scratch. Fixed: the `rebooted` event keeps the device record and resets the handshake retry counter (`test_radio_reboot_keeps_session_not_reported_unplugged`).

**Limitations (not changed in this commissioning):**
- ~~Internal/external association is per USB port, not per radio.~~ **Resolved 2026-12-10 (§20):** the designation is the radio's verified node ID.
- **One radio at a time.** With the dedicated radio connected, another radio plugged in is listed but not opened. It is used only if the dedicated radio is unplugged, set to ignored, or another radio is selected manually.
- **USB arrangement (confirmed 2026-12-10, closeout):** no external USB hubs are attached. Two devices are plugged directly into the Pi's own USB ports (both behind the Pi's onboard hub chips):
  - the Heltec, at USB port `1-1.1.2`, `/dev/ttyUSB0`;
  - the MT7612U Wi-Fi adapter, at `1-1.2`.

  The ESP32 supervisor is intentionally disconnected for now; this is not a fault.
- **USB arrangement (2026-12-13, after enclosure test fitting):** both devices moved onto a USB hub (Genesys `05e3:0610`) on an extension cable, at hub `1-1.1.3`: the Heltec at `1-1.1.3.1` (`/dev/ttyUSB0`), the MT7612U at `1-1.1.3.3`. The hub's power arrangement is not verified (see `HARDWARE-INTEGRATION-DESIGN.md` §15).
  - **Expected consequence, by design (§13, §20):** the Heltec's serial is the generic `0001`, so its discovery fingerprint is `10c4:ea60:generic@<port>`. On the new port it is a new device (`…@1-1.1.3.1`) and automatic mode lists it as "new device - not opened" until the operator chooses **Identify** once on `/admin/mesh.php`. Identity, designation (`internal_radios`) and history are keyed by the node ID and are unaffected; after Identify the radio reattaches to its own store as internal with no other step. Any future move to a different port or hub needs the same one-time Identify.
- **Power:** plugging the radio in produced one undervoltage event on the Pi (inrush). There have been no further events since.

**Status: milestone complete (2026-12-10).** The radio is installed and running under daemon 2.0:
- designated internal by its verified identity `meshtastic:!e06e0dd4`;
- recovers automatically from radio reboots;
- receiving and reporting history and telemetry.

Physical hardware validation covers exactly this one radio, on a direct Pi port.

## 20. Internal radio by verified identity (2026-12-10)

**Why:** the dedicated Heltec's CP2102 reports the generic USB serial `0001`, so its fingerprint is `10c4:ea60:generic@<USB port>`. A designation stored as that fingerprint followed the **port**, not the radio.

**Two separate questions, two separate mechanisms:**

| Question | Answered by | Based on |
|---|---|---|
| *May PirateBox open this USB device?* (discovery approval) | known-radio fingerprints, Identify approvals, `auto_identify_new` (§13, unchanged) | USB vendor/product, serial, and for generic serials the port: a hint, never identity |
| *Which radio is this?* (identity) | the radio's own report over the serial API during **this** connection | Meshtastic `my_info` node number (`!e06e0dd4`), MeshCore public-key prefix |

**Identity key:** `"<protocol>:<node id>"` (e.g. `meshtastic:!e06e0dd4`), the same key that already binds outbox entries (§17). Validated by `RADIO_KEY_RE` / `piratebox_mesh_valid_radio_key()`.

**Designation:** `selection.json` `internal_radios: ["<key>"]`. Generic: no node ID is written in application code. It is a list, so later multi-radio engines can each look up their own radio, but the admin page keeps one entry for now ("designate" replaces).

**Placement** (`link.placement` in both feeds):

| Value | When |
|---|---|
| `null` | No radio is connected. |
| `unverified` | Connected, but the radio has not reported its identity in this connection yet: just after opening, after a reboot (identity is cleared and re-read), or a malformed report. |
| `internal` | The reported key is in `internal_radios`. |
| `external` | Everything else, including a different radio on the internal radio's old port. |

**Transmission:**
- `policy.decide()` fails any entry unless `radio.internal is True`, in addition to the §17 binding.
- The website refuses to queue unless the connected radio's placement is `internal`.
- A radio on a previously trusted port, an unverified radio, and an external radio therefore cannot carry website messages.
- Website transmission itself stays OFF (unchanged).

**Admin (`/admin/mesh.php`, management network only):**
- *Designate this radio*: the key is taken from the daemon's private status for the radio connected **now**. It never comes from the form, the port or the serial number. Refused while the identity is unverified.
- *Remove designation*: works while the radio is disconnected.
- An "Internal radio" section lists the designation with the name, short name and last-seen time from the identity registry.

**Migration (conservative):**
- The old `internal: [fingerprint]` entries are kept only for display and confer nothing.
- The daemon logs once that a by-port designation exists and is not trusted.
- When the radio on such a port is connected, the admin page explains this and offers *Designate*. Designating removes the old list, and *Forget it* removes it without designating.
- The daemon never writes a designation itself.

**Identity registry:** `state.json` `identities`, keyed by identity key. It holds name, short name, firmware, model, region, preset, first and last seen, and last USB device, up to 30 entries; designated radios are never evicted. A log line is written when a remembered USB fingerprint carries a different radio than last time. On each connection the journal (admin-only) gets one `radio reports: <key> | <placement> | <name> (<short>) | firmware ... | <region> | <preset> ...` line.

**Supervisor:** unchanged. Reserved by serial and never opened, whatever is designated (tested).

**Tests:**
- `tools/test_mesh.py` (Discovery):
  - same radio on another port;
  - different radio on the designated port;
  - identical generic serials;
  - reboot re-verification;
  - restart persistence;
  - unknown or malformed identity;
  - legacy migration;
  - supervisor;
  - an external radio cannot transmit even when the binding matches.
- `tools/test_mesh.py` (Policy): only the verified internal radio transmits.
- `tools/test_mesh_web.php`:
  - submissions refused for external or unverified radios;
  - designate takes the identity from the status, not the form;
  - replace, remove, malformed refusal, unverified refusal;
  - legacy display and forget;
  - refused from the visitor Wi-Fi.

**Known limitations:**
- **One radio at a time** (§17 plan unchanged).
- **Colliding by-id names:** two identical generic CP2102 radios produce the same `/dev/serial/by-id` name, so Linux exposes only one of them there. Discovery by `by-id` cannot see the second until multi-radio discovery also uses `by-path`.
- **Bluetooth name:** the advertised name is not reported over the serial API. It could not be read from the Pi, because the Pi's Bluetooth is soft-blocked and enabling it is an operator decision.

## 21. Several radios at once (2026-12-10)

**Status:** implemented on branch `multi-radio`. Web parts are deployed by `piratebox_deploy.sh`. The daemon parts need `sudo ./setup_piratebox_mesh.sh`, which installs the new `piratebox_mesh_hub.py`. **Validation:** physical validation with the one real radio only. Every two-radio, MeshCore-plus-Meshtastic and identical-serial scenario is **simulated** (`tools/test_mesh_hub.py`, mock radios behind a fake sysfs tree in a temp directory; nothing touches hardware or production state).

**Architecture.** `piratebox_mesh.py daemon` now runs a `Hub` (`piratebox_mesh_hub.py`):

- **One process, one engine per radio.** Each engine is the existing `Mesh` class, one per USB radio, so the existing protocol adapters, probing and retry logic are reused unchanged. No thread or process per radio.
- **Isolation.** An engine only ever sees its own device. A radio that fails, reboots, is incompatible or is unplugged never closes, reopens or delays another. Each engine's `tick()` is wrapped, so an exception closes only that radio.
- **Limits.**
  - `MAX_LIVE = 4` radios open at once. Further devices are listed as "awaiting capacity" and are not opened.
  - `MAX_DORMANT = 6` disconnected radios' histories are held in memory.
  - Status is written every 2 s. Disconnected radios' status is recomputed at most once a minute.
- **Modes.** Automatic mode opens every eligible device, using the unchanged discovery-approval rules (§13). Manual mode is exactly one chosen device, as before. "Off" opens nothing.

**USB enumeration with identical serial numbers.**

- **Discovery source.** Discovery now walks `/sys/class/tty`, not `/dev/serial/by-id`. udev gives two CP2102 boards with serial `0001` the *same* by-id name, so only one of them was visible.
- **Device names.**
  - A device with a **generic** serial (`0001`, short, repeated characters) is always named `<by-id name>@<USB port>`, e.g. `…_0001-if00-port0@1-1.1.2`.
  - Unique serials keep the by-id name.
  - A name never changes because another device came or went.
- **Opening.** A device is opened at `/dev/<tty>`, after re-checking its USB device number and serial number.
- **Retry key.** The per-attachment retry key is `<tty>@<busnum-devnum>`, which changes on every re-plug.
- **Ports locate, identities trust.** The port only *locates* a device and drives discovery approval for generic serials. It never establishes identity (§20).

**Identity and history.**

- **Pre-attach.** An engine starts without a store. Once the radio reports `<protocol>:<node id>` over its serial API *in this connection*, the hub attaches it to `<state>/radios/<slug>/`. That store holds the radio's own nodes, messages, activity, telemetry, connection log and TX ledger.
- **Following the radio.** History follows the radio to any port or hub. A different radio on the old port gets its own store.
- **Same radio twice.** The same identity on two USB devices (e.g. CP2102 and native USB of one board): the second connection is closed.
- **Shared registry.** Known-device fingerprints, the identity registry, public refs (`r1`, `r2`, …) and an HMAC salt live in `<state>/hub.json` (0600).
- **Migration.**
  - The old single-radio `state.json` / `messages.json` cannot be attributed to one radio, so it is **copied** (originals untouched) into a read-only archive store, shown as "Earlier history".
  - Fingerprints and identities carry over.
  - Runs once.

**Status files (schema 3).**

- **Compatibility.** The top level is unchanged: it is the **primary** radio, which is the internal radio when connected, otherwise the oldest connected one. Single-radio pages and older readers keep working.
- **New fields.**
  - `radios`: one public/private status per radio, with `ref`, `label`, `designation` (`internal` / `external` / `archive`) and `live`.
  - `primary`.
  - `combined`: de-duplicated counts. A node heard by two radios counts once; packets are never summed, because one transmission heard twice is one packet.
- **Opaque dedupe keys.** Public messages carry `mkey` and nodes carry `nkey`: salted 12-hex HMACs of protocol + sender/node + packet id. They de-duplicate across radios without publishing node IDs.
- **Public labels.** Labels are generic ("PirateBox radio", "Radio 2 (Meshtastic)") unless `show_identity_public` is on.

**Transmission (website TX stays OFF).** Strengthened for later:

- **Bound to one radio.** Every outbox entry is bound to one radio identity (`radio`). Only that radio's engine processes it; no fallback, no redirect.
- **Bound to one channel.** Channel messages are now also bound to the exact channel `ckey` = `<protocol>:<node id>:<index>:<name>`. `policy.decide` fails the entry if that channel is missing or has changed (same index, different channel).
- **Internal radio only.** `piratebox_mesh_submit` picks the connected, verified **internal** radio explicitly from `radios`. With only external radios connected, nothing is queued.
- **No bypass.** External radios never inherit internal authorization. A reconnect re-verifies identity before anything is sent (§20).
- **No forwarding.** Nothing is forwarded between radios or protocols.

**Interfaces.**

- **Admin `/admin/mesh.php`.**
  - With two or more radios, a **Radios** table: name, designation, protocol, identity, firmware/model, connection state and since, USB port and tty, region/modem, channel use, own TX airtime, nodes heard per hour, and a per-radio **Make internal** button.
  - *Designate* now takes the radio's identity from the form, but accepts it only if that identity is connected and verified right now. With two radios and no choice, it refuses.
  - The single-radio page is unchanged.
- **Admin map.** One marker per protocol + node across radios, with "Heard by" naming the radios. A position heard by either radio is kept.
- **Visitor `/mesh/`.**
  - With two or more radios, a selector in the status strip offers **All radios** or a single radio. One radio: no selector, unchanged.
  - **All radios** view:
    - Channels are per radio ("LongFast · PirateBox radio"); same-named channels on different radios are never merged.
    - A message heard by both radios is shown once, with "heard by 2 radios".
    - Nodes are united by `nkey`, with "Heard by".
    - Heard counts are the daemon's de-duplicated totals. Packet counts are not summed.
    - Telemetry, activity charts and radio details state which radio they show.
    - A Radios card on Overview and Radio lists each radio (internal / additional / earlier history, protocol, listening / history only).
  - Unread counts are kept per view. Disconnected radios' history is shown as "history only", never as live.
  - All existing privacy policies apply to each sub-feed, because the same `piratebox_mesh_feed_one()` builds each one.
- **Live Display Mesh Watch.**
  - With two or more radios: one compact line per radio (internal / additional, protocol, listening or not, channel use, heard per hour), de-duplicated node counts, and public messages from all radios (shown once, labelled by radio).
  - Single radio: the screen is unchanged.
  - Still public data only; never positions, DMs or private channels.

**Resources (measured 2026-12-10).**

- **Simulated.** Four simulated radios for 120 simulated seconds: about 1.2 MB extra RSS over the single-radio harness, and 4.5 s CPU. That figure includes the mock radios generating traffic, so it is an upper bound for the daemon itself. Store size is about 7 KB for 4 × 300 nodes.
- **Live daemon** (old single-radio version, before install): 24 MB RSS, about 5% CPU. Limits remain `MemoryMax=64M`, `CPUQuota=30%`.
- **No extra cost per radio** beyond its serial port: no extra threads, processes or dependencies.

**Validation levels (closeout, 2026-12-10).**

| Level | What it covers |
|---|---|
| Implemented | Everything above. |
| Verified on real hardware | Only the dedicated Heltec, alone, on a direct Pi port: discovery, identity, internal designation, migration, reception, status and feeds. |
| Simulated only | Two or more radios, MeshCore together with Meshtastic, identical CP2102 boards, moving radios between ports and hubs (`tools/test_mesh_hub.py`). |

**Earlier history and the single radio (closeout fix):**
- The migrated archive is not a radio. One radio plus the archive is the normal single-radio view: no selector and no Radios table.
- That radio's status continues the earlier history as one timeline. The archive and the radio's own store never overlap in time.
- New message numbers continue after the archive's.
- Nothing on disk is merged or changed.

**Deferred (future possibilities, not open work):** physical multi-radio testing, more radios, MeshCore expansion, simultaneous protocols, website-originated transmission, bridging, further communications features, Bluetooth naming, USB hub experiments.

**Remaining limitations.**

- **Physical validation needs real hardware.** Only one physical radio exists. Two radios at once, MeshCore together with Meshtastic, two identical CP2102 boards, and moving the internal radio between ports and hubs are simulated only, and need physical checks when the hardware is available.
- **Same port and name after replug.** Two boards with identical generic serials that are swapped between two ports swap device names. Identity (and therefore history and designation) still follows each radio.
- **Website TX** remains disabled. Only the internal radio could ever send.
- **Charts in "All radios".** Hourly charts are per radio (the primary's in "All radios"). A combined hourly chart would need per-hour de-duplication in the daemon.


## 22. Homepage entry point (2026-12-13)

**Purpose:** discoverability, not a dashboard.

- **Placement:** Normal Mode only, beside the Live Display card (between the landing sides and the upload form). The two share the same card styling (`.home-display-card`) and sit in an `auto-fit` grid, so they are side by side on wide screens and stacked on phones and captive-portal browsers. Emergency Mode keeps Mesh as a plain link in "Also on this network", now translated.
- **Code:** `includes/mesh_entry.php`. `piratebox_mesh_home_summary()` is pure and tested; `piratebox_render_mesh_card()` renders the card.
- **Shown:**
  - title, a one-line description, and a status line with a dot: *Radio listening* / *Radio connecting…* / *Radio offline - earlier activity still viewable* / *Not available right now*;
  - while listening, and only if `show_stats_public` is on: "N nodes heard in the last hour". This is the anonymous, de-duplicated count `/mesh/` already shows visitors;
  - "Public channel · Receive-only · Works offline". "Receive-only" disappears only if the daemon reports `web_tx_enabled: true` explicitly.
- **Never shown:** names, node IDs, positions, message text, radio settings, telemetry. The card reads `public.json` only; no `private.json`.
- **Resources:** rendered server-side once per page load (one read of the small public status and policy files). No JavaScript, no polling.
- **Hidden** when the mesh feature is not installed.
- **Tests:** `tools/test_landing_layout.php` covers placement, state mapping, the policy gate, fail-safe receive-only, malformed input, and en/es keys.

## 23. Message history flicker fix (2026-12-13)

**Symptom:** with the radio connected, the Messages tab alternated every poll (10 s) between the stored LongFast message and "No messages yet" / "Listening on LongFast".

**Root cause (client only, `mesh.js` `poll()`):**
- The request's kind was decided by `multi()`, which excludes the earlier-history archive. With one radio, it sent an incremental `since=<newest seq>`.
- The answer's kind was decided by `radios.length > 1`, which counts the archive. With radio + archive that is 2, so it went down the "rebuild everything" path.
- An incremental answer with no new messages therefore replaced the shown history with nothing. `maxSeq` fell to 0, and the next poll (`since=0`) brought the history back.

The server feed and daemon were correct throughout: 12 consecutive full fetches all carried the message, and `since=2` correctly returned an empty delta.

**Fix:**
- One decision (`fullReq`) sets both the `since` value and how the answer is applied.
- If a second real radio appears in an incremental answer, nothing is replaced; a full resync is requested instead.
- An answer without a `messages` array is rejected before anything shown changes.
- Full answers still replace the history, so deletion, retention expiry and privacy changes apply as before.

**Tests:** `tools/test_mesh_web.php` "flicker" checks: the production-shaped empty delta, plus the request/answer coupling. The structural checks fail on the old script.

**Validation limit:** no JavaScript engine is installed on the Pi. Validation was a Python line-for-line port of the poll logic, replayed against live production responses. Old logic: 0/1/0/1 messages per poll. Fixed: 1 every poll, and an injected incomplete answer kept the history. The script was not executed in a browser.

## 24. Public node list (2026-12-15)

**Operator decision:** names, short names and non-sensitive details of recently heard nodes may be public. This uses the existing `show_nodes_public` switch on `/admin/mesh.php` ("Nodes heard recently"). The shipped default stays **off**; only the operator's saved policy turns it on, and unticking it hides the names again (open pages drop them at their next update).

**Shown when on** (nodes PirateBox heard in the last 24 h, newest first, at most 100):
- name, short name, last-heard time (PirateBox's clock), SNR/RSSI, hops or "direct" / "via internet", hardware model, role;
- battery level or external power, if the node broadcast it.

**Still separate and off:** node IDs (`show_node_ids_public`), positions (`show_positions`), this radio's name, region and preset, other channel names. Live Display never receives positions, whatever the policy. Never public: direct messages, private channels, keys, position tracks.

**Recently heard is not "reachable":**
- The list is grouped "Heard in the last hour" / "Earlier in the last 24 hours". "Active now" was reworded to "heard in the last 15 minutes".
- The radio's stored list appears only as a number, labelled as history.
- Signal is labelled as the last radio leg PirateBox received.

**Visitor Nodes tab (`mesh.js`):**
- *Layout bug fixed:* in the private view the hourly chart was added beside its card instead of inside it (`add()` returns the parent), which gave an empty container and a one-third-width chart.
- 25 nodes first, then "Show all". Nodes without a received name are still separate rows (keyed by the opaque `nkey`).
- The 10 s update redraws only the list, so the search text, sort menu and keyboard focus survive. No new requests.
- Narrow tablets drop the Power column (it is in Details); phones use stacked rows with full names.

**Live Display "Heard by PirateBox":** up to 12 nodes, newest first, with short name, name, age, path, hardware and signal; older than an hour is dimmed. Rows that do not fit are left out whole. "Nothing heard" and "not shared" are now different messages (`nodes_visible`).

**Hardware names:** the daemon names five boards and reports others as `code N`. `includes/mesh_hw.php` maps the number using the upstream `HardwareModel` enum. Unknown numbers stay `code N`.

**Languages:** the Nodes tab and the display panel are in English and Spanish (`mesh.nodes.*` in `data/i18n/`). The rest of both pages is still English only.

**Tests:** `tools/test_mesh_nodes_js.py` runs the real `mesh.js` and `display.js` through the Duktape library the OS already ships (`tools/jsdom_lite.py`, no install). It checks content, both languages, the private view, polling and focus. `--live` renders the running site's public feeds. It does not check layout: there is still no browser on the Pi.

**Live check with real nodes (2026-12-15):**
- The operator switched the list on; 47 entries, no positions or node IDs in either feed, transmission off.
- *Found and fixed:* PirateBox's own radio was listed as "heard" (it reports its telemetry over USB), which also showed its name while `show_identity_public` is off. `piratebox_mesh_heard_nodes()` drops Meshtastic entries with no SNR, RSSI, hops or route.
- *Known, not changed:* the daemon's anonymous counts still include the own radio, so they can read one higher than the list.
- The operator's saved policy also has `show_radio_settings_public` on (region, preset, firmware).

## 25. Message times say their day (2026-12-19)

The overview's "Latest public messages" showed only a clock time, so a week-old message looked like today's. A follow-up message from the same sender showed no time at all.

- `stamp()` in `mesh.js`: "Today, 2:29 PM", "Yesterday, 1:00 AM", "Dec 17, 9:28 PM"; the year is added if it is not the current one. Days are calendar days in PirateBox's zone, not 24-hour steps, so clock changes do not shift them.
- Zone: the configured one, as before. 12/24 hours: the visitor's browser; there is no site-wide setting (Live Display's own switch applies only there). Words: `mesh.nodes.at_today` / `at_yesterday`, English and Spanish.
- **Newest first, on the overview only.** It is a summary. The Messages tab keeps its oldest-to-newest order, separators and grouping; its separators and details gain the year for another year.
- The same time with its day is used for "Link uptime ... since", "Radio link up", "Connected" and a channel's "Last message".
- **Without JavaScript, and on `/admin/mesh.php`, times were UTC** without saying so. `piratebox_mesh_date()` uses PirateBox's zone.
- Live Display needed no change: its message times are relative ("2 days ago").

Tests: class `Times` in `tools/test_mesh_nodes_js.py` (midnight, both clock changes, new year, 12/24 hours, Spanish), `tools/test_mesh_web.php`.
