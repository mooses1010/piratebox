# PirateBox project health & direction review (2026-12-04)

A deliberately **lightweight** review requested by the operator after the
FieldSync / Mesh / Live Display / theme work of early December. Not an
audit, not a refactor plan, not authorisation to implement what it finds.
It reconciles `docs/IMPLEMENTATION-ROADMAP.md` with what is actually
running, and points at gaps worth a decision.

**How to read the labels.** *Confirmed* = checked on the live box during
this review (commands, HTTP requests, files). *Doc* = taken from project
docs without re-checking. *Assumed* = inference; say so if acting on it.

---

## 1. Where the project stands, in one paragraph

PirateBox is a mature offline appliance with an unusually honest
self-description layer. The core (files, chat, bulletin, logbook, library,
maps, Field Tools, Normal/Emergency Mode, captive portal on the ALFA) is
stable and has been for months. December added a second identity on top:
an **information station** (FieldSync → Situation Room → Live Display) and
a **communications station in waiting** (Mesh, software-only). The
software is ahead of the hardware validation: power calibration, cutoff
behaviour, the RTC oscillator and the first real radio are the things
that limit how much of it can be trusted in the field. The biggest
non-hardware risks are discoverability (README and some pages lag the
features) and accumulated housekeeping (stale worktrees, stale roadmap
rows, a 2.7 GB dev-backup folder).

---

## 2. Area by area

### Core sharing: files, chat, bulletin, logbook
- **Working (confirmed):** all pages 200; upload storage guard; backup timer
  active with recent archives (`~/piratebox-data-backups`, 124 KB: there is
  very little community data yet, 0 uploaded files today).
- **Gap worth considering:** nothing structural. Restore has never been
  exercised end-to-end (by design manual-only; doc). A one-time supervised
  restore into a scratch directory would prove the backups are usable.
- **Leave alone:** chat/bulletin/logbook models and moderation; they fit
  the anonymous, local trust model.

### Homepage, navigation, onboarding, discoverability
- **Working (confirmed):** status line (clock, power, connections,
  FieldSync chip), two-sided landing, Live Display card (new), Utility
  index, Help.
- **Was poorly exposed, fixed in this pass:** Help didn't mention the
  Situation Room or Live Display (added).
- **Still poorly exposed:** `README.md` mentions none of FieldSync,
  Situation Room, Mesh or Live Display (grep: 0 hits). Field Tools and the
  Captain's Log are only reachable through Utility / OLED knowledge.
- **Quick win:** a README "What's new since December" section; a single
  line on Help for Captain's Log.

### Mobile usability & accessibility
- **Working (doc + tests):** responsive layouts, native `<details>` clock,
  skip link on Live Display, contrast tests (WCAG AA) for every theme
  including Christmas Harbor, reduced-motion and an animations switch.
- **Could not verify:** real screen-reader behaviour; real phone layouts of
  new pages (no browser on the Pi; operator screenshots are the evidence).

### Normal / Emergency Mode
- **Working (doc, mode script confirmed present):** software switch via
  `set_piratebox_mode.sh`; Emergency homepage prioritises essentials; Live
  Display and Situation Room both raise official information.
- **Awaiting hardware:** GPIO17 toggle switch is still not wired; SSID
  switching on mode change is design-only.

### Offline library, maps, search
- **Working (confirmed sizes):** library 282 MB; 678 map images (Atlas);
  search page 200.
- **Partially:** map acquisition intentionally stopped; the unmerged
  `worktree-atlas-themes-clock` branch holds an *older* version of the map
  fetcher's OOM fix (`474c079`) that `main` has since superseded; safe to
  delete once the operator agrees.
- **Leave alone:** the collection is "sufficient for now" by operator
  decision; grow it incrementally, never as a long-running job.

### Field Tools & Situation Room
- **Working (confirmed):** Situation Room 200, freshness labels, expired
  alerts excluded, statewide vs local separation.
- **Stale roadmap rows (confirmed):** "`date.timezone` php.ini fix -
  blocked" is resolved differently (location-timezone fallback,
  2026-12-04 evening); "NTP sync blocked by malformed timesyncd.conf" is
  fixed live (`NTP=time.cloudflare.com`, `NTPSynchronized=yes`).

### FieldSync
- **Working + physically validated (confirmed today):** Ethernet unplug →
  "offline, data cached" within seconds; replug → trusted home network
  recognised in 4 s; sync resumes; 12 providers; per-provider freshness;
  OLED "OK TO UNPLUG".
- **Awaiting operator:** the field firewall profile (written, rollback-
  timed, not applied).
- **Planned:** Wi-Fi uplink (§3), more regional sources (NWS alert
  polygons, ODOT, Oregon OEM), each needing its own source review.

### Live Display
- **Working (operator viewed all 13 screens):** three passes deployed;
  shared 10 s server cache; ~11 KB gzipped payload; offline basemaps.
- **Future potential:** a dedicated Pi-attached display (power budget!),
  per-screen "pin" for kiosk use, and an Emergency profile that the
  physical toggle can select automatically once GPIO17 is wired.
- **Limitation:** JavaScript is only structurally checked on the Pi; real
  execution evidence comes from the operator's browser.

### Wi-Fi AP, captive portal, networking
- **Working (confirmed):** ALFA `pb-ap` is the production AP ("PirateBox");
  hostapd, dnsmasq, nginx, php-fpm, NetworkManager all active; DNS
  isolation between management and visitor paths.
- **Stale roadmap row (confirmed):** "Built-in wlan0 AP (production)" -
  wlan0 is now an idle managed-type interface, *unmanaged* by
  NetworkManager (`99-piratebox.conf`), which matters for §3.
- **Open (doc):** AP process-liveness blind spot (documented, not fixed);
  multi-hour multi-client ALFA soak not yet done.

### ESP32 supervisor & environmental sensors
- **Working (confirmed earlier today):** strict USB identity (no
  manufacturer fallback), exclusive lock, five DS18B20s, light sensor,
  history charts.
- **Pending:** physical role names for the five probes; a dedicated
  battery-cell probe.

### OLED, physical controls, hardware awareness
- **Working:** OLED pages incl. FieldSync; GPIO25 3-gesture button.
- **Awaiting hardware:** GPIO17 toggle, GPIO22/23/24/27 buttons.

### UPS & battery
- **Working:** telemetry live; voltage history; 10-minute supervised test
  passed (documented in `POWER-UPS-DESIGN.md` §10e).
- **Awaiting validation (unchanged):** shunt value (0.01 vs 0.05 Ω; data
  points to 0.01), current calibration, cell temperature probe, hardware
  cutoff + auto-restart behaviour, automatic shutdown (dry-run).
- **Confirmed today:** `throttled=0x50000` - no undervoltage *now*, but
  undervoltage has occurred since boot; intermittent dips on battery
  remain the main hardware concern.

### Personality, achievements, Captain's Log
- **Working:** progression, achievements incl. FieldSync, OLED personality,
  web Captain's Log, Live Display screen.
- **Leave alone:** it is well-balanced and good-humoured; resist adding
  more counters for their own sake.

### Themes
- **Working:** 19 themes in four groups (Classic, Colors, Retro &
  Specialty, Seasonal), all generated previews, contrast-tested.
- **Leave alone:** stop adding themes for a while; consistency now matters
  more than variety.

### Mesh (Meshtastic / MeshCore)
- **Software foundation installed:** service idle, website transmission off,
  guest trust tiers and moderated queue tested with simulated radios.
- **Awaiting hardware:** first receive-only test with the backpack radio
  (`docs/MESH-DESIGN.md` §11). Nothing has been transmitted.

### Pi 3 B+ resources
- **Confirmed now:** ~360-410 MB available of 905 MB (24 h history),
  swap 175 MB in use, load < 1, CPU 45-47 °C, storage 15 % used
  (94 GB free). No failed units.
- **Watch:** Claude sessions themselves use ~300-365 MB; heavy dev work and
  map processing remain the OOM risks, not PirateBox's services.

### Service reliability, recovery, maintenance, backups
- **Working:** systemd units for every daemon; data backup timer; dev
  backups before each deploy.
- **Housekeeping (confirmed):** 22 merged-and-idle worktrees under
  `.claude/worktrees/`; `~/piratebox-backups` is 2.7 GB and growing (the
  newest full-site copy alone is 1.2 GB because it includes the library).
  A retention rule (e.g. keep the last 5 code snapshots, exclude the
  library) would stop silent growth.

### Documentation & roadmap
- **Working:** CLAUDE.md routing, CHECKPOINTS discipline, design docs per
  subsystem.
- **Drift (confirmed):** the roadmap rows named above, theme count (says
  13), README coverage. The roadmap is 1,247 lines; section 3 (library
  rounds) dominates and buries the live subsystems.

---

## 3. Future feature recorded: FieldSync Wireless Uplink

> **Superseded detail (2026-12-04 night):** the current design, updated after
> the field-firewall and HTTPS-admin work, is **docs/WIRELESS-UPLINK-DESIGN.md**.
> This section keeps the original scenario.

**Goal.** At a hotel (or a friend's house), the operator opens an
authenticated admin page, scans for nearby Wi-Fi, picks the network, enters
its password, and PirateBox runs its normal FieldSync over that uplink,
then keeps serving everything offline after leaving.

**Feasibility (high level, read-only checks today).**
- *Radio:* the Pi 3 B+ onboard radio (`wlan0`) is idle and supports station
  mode; the ALFA (`pb-ap`) stays the dedicated AP. Two radios means no
  AP/station channel-sharing compromise. **Feasible.**
- *Ownership:* `wlan0` is currently *unmanaged* in NetworkManager
  (`/etc/NetworkManager/conf.d/99-piratebox.conf`). Enabling it as an
  uplink is a system networking change requiring the operator, a rollback
  plan and a supervised test (same discipline as the ALFA migration).
- *Power:* station mode on the onboard radio is a modest load; scanning
  should be on request only. Fits the UPS budget (assumed; measure).

**Design shape (not implemented).**
1. **Scan on request only** (admin button; passive where possible). Show
   SSID, signal, band, channel, security; never auto-join anything.
2. **Connection profiles** created only by the operator, stored by
   NetworkManager (root-only `system-connections`, 0600). PirateBox code
   never stores or echoes the passphrase; the web layer only passes it once
   to a narrow privileged helper.
3. **Uplink selection:** Ethernet first, then approved Wi-Fi;
   `uplink_interface` already exists in FieldSync as an extension point;
   the probe chain (link → address → gateway → internet → captive) is
   reused unchanged.
4. **Captive portals:** detected and reported, never bypassed. Practical
   workflow: show "this network needs a login"; the operator completes it
   from their phone *on the hotel network*, or a temporary admin-only
   "portal helper" page proxies one URL. The second option needs its own
   security review and is not assumed.
5. **Trust:** every Wi-Fi network starts untrusted; the field firewall
   profile applies to `wlan0` too (no SSH/admin/DNS on the uplink).
   Trusted-network fingerprints for Wi-Fi would use the BSSID+gateway pair,
   stored hashed, like Ethernet.
6. **No sharing:** no forwarding/NAT from `pb-ap` to `wlan0`, ever by
   default; visitors never get internet through PirateBox.
7. **Status:** the FieldSync chip, OLED and Live Display already have the
   states; they gain "Wi-Fi: <network>" wording.

**The HTTP problem - must be solved first.** The admin site is plain HTTP
on an open access point; a hotel Wi-Fi password typed into it would cross
the visitor network unencrypted. Options, in order of preference:
- enter credentials only over **Ethernet / SSH** at home (profiles prepared
  in advance; the field flow only *selects* a saved profile) - zero new
  exposure, covers the hotel case if the operator knows the network ahead;
- a **local HTTPS admin endpoint** with a self-signed certificate pinned by
  the operator's own devices (warning-click once), admin-only;
- a WPA2-protected **operator SSID** on the ALFA alongside the open one
  (hardware supports multiple BSS; more hostapd complexity).
Mesh radio administration has the same constraint (it is already
Ethernet-only for this reason), so one solution should serve both.

**Prerequisites:** field firewall applied and validated on Ethernet;
operator decision on the HTTPS/credential approach; a supervised
`wlan0`-ownership change with rollback.

---

## 4. Recommendations

### Quick wins (small, low risk)
1. README "What's new" section listing FieldSync, Situation Room, Live
   Display, Mesh (software), themes. *(Done in this pass.)*
2. Correct stale roadmap rows: wlan0 AP, NTP, `date.timezone`, theme
   count. *(Done in this pass.)*
3. Remove the 22 merged worktrees and the superseded unmerged one.
   *(Done 2026-12-04 late after verifying each; see CHECKPOINTS.)*
4. A retention rule for `~/piratebox-backups` that excludes the library.
   *(Done: `tools/dev_backup.sh`, OPERATIONAL-DECISIONS "Dev backup retention".)*
5. Assign the five probe role names (pure config once physical locations
   are known).

### Meaningful next development phases
1. **Field firewall, supervised** - unblocks everything that touches
   untrusted networks, including Wi-Fi uplink.
2. **Secure admin channel decision** (HTTPS or operator SSID) - unblocks
   Wi-Fi uplink credential entry and remote mesh administration.
   *(Recommendation: local HTTPS admin endpoint; phase 0 warning banner
   done - SECURE-ADMIN-DESIGN.md.)*
3. **FieldSync Wireless Uplink** (§3), after 1 and 2.
4. **AP liveness monitoring** - the documented blind spot. *(Implemented
   2026-12-04 late, install pending: `setup_piratebox_ap_health.sh`.)*
5. **Regional sources** for Regional Watch (NWS polygons, ODOT, OEM), one
   at a time with source review.

### Hardware-dependent work
- Mesh receive-only test, then a supervised first transmission.
- Shunt / current calibration; cell temperature probe; hardware cutoff and
  auto-restart; then automatic shutdown out of dry-run.
- Undervoltage on battery (HAT 5 V rail / pogo pins).
- RTC oscillator-stop investigation.
- GPIO17 toggle and momentary buttons; SSID switching.
- ALFA multi-hour multi-client soak.
- GPS for Travel Mode and location-aware FieldSync.

### Longer-term possibilities
- PirateBox ↔ PirateBox summary exchange (signed bundles, no bridging).
- Condensed FieldSync alerts over mesh, operator-approved only.
- A Pi-attached ambient display running Live Display.
- Ownership transfer / inheritance mechanisms (ARCHITECTURE §15-16).

### Already good enough - leave alone
- Core sharing pages and their privacy model.
- The theme system and the existing 19 themes.
- Progression / Captain's Log balance.
- Field Tools scope (UTM/MGRS deliberately out).
- The honest-status philosophy (freshness labels, "simulated", "dry-run").
