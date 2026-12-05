# PirateBox Live Display

Status (2026-12-04): **implemented and deployed** at `/display/`. Automated
tests and HTTP smoke tests pass; **not yet visually inspected in a real
browser** (no browser on the Pi; operator screenshots pending).

A fullscreen, automatically rotating, read-only information display for any
device on the PirateBox Wi-Fi: an old tablet, a spare monitor, a laptop, a
TV. It is the large-canvas sibling of the OLED rotation, built on the same
data the Situation Room, Status page, OLED and Captain's Log already use.

## 1. Files

| File | Role |
|---|---|
| `includes/live_display.php` | Builds one consolidated, allow-listed public JSON payload; file cache; map caption list; priority list |
| `public/display/index.php` | `?fetch=data`, `?fetch=maps` (JSON, gzip when accepted) or the small HTML shell |
| `public/display/display.js` | Everything on screen: screens, rotation, controls, settings, priority ribbon (vanilla JS, no libraries) |
| `public/display/display.css` | Fullscreen layout, screen layouts, responsive rules, per-theme personalities (on top of `assets/styles.css`) |
| `tools/test_live_display.php` | Privacy boundary, alert honesty, mesh public-only, safe rendering, shell render (48 checks) |

Entry points: a **Live Display** card on `/utility/` and an "Open as a Live
Display" link in the Situation Room header (opens the Situation profile).
Nothing was added to the homepage.

## 2. Architecture and resource use

- **One request per viewer every 30 s** (`?fetch=data`, ~33 KB, ~10 KB
  gzipped). The server builds the payload at most once per 10 s and shares
  it between all viewers through an atomic temp-file cache, so ten screens
  cost about the same as one. A build takes ~0.2 s of PHP, no daemon.
- **No new data collection.** Sources: `/run/piratebox/status.json`
  (status helper), UPS view (`includes/ups.php`, `home_power.php`), ESP32
  public export + `/var/lib/piratebox-history`, FieldSync cache, progression
  public export, mesh `public.json`, clock helper, map catalog.
- **Maps:** the caption list for the 678 catalogued maps (~225 KB, cached
  1 h server-side) is fetched once per page load; the browser loads **one
  map image at a time**, only when the Atlas screen is shown. No preloading.
- **Polling pauses when the tab is hidden**; rotation pauses too.
- All rendering, animation and timekeeping happen on the viewing device.
  The display uses the PirateBox clock (offset from the payload's
  `generated_at`), not the viewer's clock, and the configured timezone.
- No CDN, external fonts or frameworks; `scripts.js` is deliberately not
  loaded (its badge polling isn't needed here).

## 3. Screens

| Screen | Shows | When data is missing |
|---|---|---|
| Clock | Large dial clock with seconds arc, date, timezone, sunrise/sunset (calculated offline from configured coordinates), moon phase, clock source (NTP/RTC confidence) | Never skipped |
| Weather | Current observation, icon, humidity, wind (with rose), pressure, visibility, dew point, 12 hourly slots, freshness chip | "No weather downloaded yet" |
| Forecast | 7 day/night periods: icon, high/low, range bar, precipitation chance, detail line | Skipped if none |
| Emergency Watch | Official NWS alerts, severity-coloured, area, expiry, instructions, coverage freshness. Expired alerts are counted, never shown as active. Untrusted clock → "status unknown" section. No data → explicit "this does not mean there are no warnings" | Never skipped |
| World Watch | Equirectangular plot (quakes, GDACS, home), strongest quakes, GDACS current events, largest wildfires, tropical storms, NOAA R/S/G space weather | Skipped if none |
| News Briefing | One source per visit (Regional OPB, National NPR, International BBC), lead story + list, "General news - not an official alert" badge | Skipped if none |
| Mesh Watch | Disconnected state; when a radio is connected: protocol, public identity, channel utilisation, public-channel messages, recently heard nodes with SNR/hops (no positions) | Disconnected state shown |
| Environment | Five DS18B20 probes with 24 h sparklines, ambient light, ESP32 internal temperature; missing probes marked | Skipped if supervisor absent |
| System Health | Battery voltage + estimated % ("voltage estimate - calibration unverified"), source, CPU temp/load ring, memory, storage, uptime, visitors aboard/24 h, core services, undervoltage, auto-shutdown mode | Never skipped |
| Captain's Log | Name, level ring, title, traits, XP bar, OLED replica with mood line, achievements (locked hidden ones as ???), recent milestones, lifetime stats | Skipped if progression absent |
| FieldSync | Uplink → PirateBox → cache pipeline diagram (animated while syncing), last success, offline duration, per-source freshness bars | Always shown |
| Atlas | One map at a time, contained, caption with title, region, year, attribution and licence; prefers maps matching the configured country/state | Skipped if no maps |

Freshness vocabulary is the Situation Room's (fresh / cached / stale /
never downloaded / unavailable).

## 4. Profiles

| Profile | Rotation |
|---|---|
| Everything | all 12 |
| Situation Room | weather, forecast, alerts, world, news, clock, news |
| Command Center | system, environment, fieldsync, mesh, alerts, clock |
| Emergency Watch | alerts, weather, system, mesh, alerts, forecast, fieldsync, world |
| Ambient | clock, weather, atlas, captain, forecast, atlas, environment |
| Atlas | atlas only |
| Custom | any screens, each with its own duration (8-600 s) |

Default 20 s per screen (atlas, news, alerts and captain 24-25 s) unless
the duration is changed. "Skip screens with no data" is on by default;
Clock, Emergency Watch and System Health are never skipped. In Emergency
Mode the alert screen is interleaved into any profile.

## 5. Controls

- Controls appear on mouse move / tap / key press and hide after 4 s.
- Buttons: previous, pause/resume, next, screen picker, profile, settings,
  fullscreen, exit (to `/`).
- Keys: ←/→ or PageUp/PageDown, Space/P pause, F fullscreen, S settings,
  M screen picker, 1-9/0 jump, H or the exit button to leave, Esc closes.
- Touch: swipe left/right.
- URL parameters for kiosk setups: `?profile=ambient`, `?screen=atlas`,
  `?theme=nightsakura`, `?kiosk=1` (controls never steal clicks while hidden).
- Settings (stored per device in `localStorage` key `piratebox_display_v1`):
  profile, duration, theme override (independent of the site theme),
  motion (shared `piratebox_motion`), progress bar, title/position,
  skip empty, 24-hour clock, prefer local maps, custom rotation.

## 6. Priority and interruptions

`piratebox_display_priority()` (server side, same order as the OLED):

1. Critical hardware/power: status helper stale, battery low/critical,
   a real (non-dry-run) shutdown pending, undervoltage now, core service
   down, CPU ≥ 80 °C. Labelled **PIRATEBOX**.
2. Physical Emergency Mode. Labelled **MODE**.
3. Active Severe/Extreme official alerts. Labelled **OFFICIAL ALERT**.
4. FieldSync syncing (chip only, never interrupts).

The ribbon sits above every screen and theme decoration (up to 3 items).
Each new item interrupts rotation **once** (System Health for hardware,
Emergency Watch otherwise, held for twice the normal time); the seen keys
are remembered for 6 h per device so an unchanged alert does not keep
interrupting. If the display stops receiving updates for 2 minutes it says
so ("Display not receiving updates") instead of silently showing old data.

## 7. Security and privacy boundary

Public, unauthenticated, read-only. The payload is **built from an
allow-list**, never by passing source files through. Not exposed (each
covered by `tools/test_live_display.php`):

- trusted-network labels and fingerprints, addresses, gateways;
- alert source ids (hashed to 16 hex chars);
- mesh: non-public channels and their messages, node ids, positions, the
  transmit queue, limits/policy internals, keys (never present in the
  public export in the first place);
- DS18B20 ROM ids, SSH session counts, visitor identities;
- battery current and runtime (uncalibrated - only voltage and the
  voltage-based estimate, labelled as such).

All downloaded text (headlines, alerts, radio messages) is inserted with
`textContent`; `innerHTML` is used only by `icon()` for fixed SVG templates
compiled into the script. The page makes no POST requests and has no
control of any hardware, radio or service.

## 8. Themes

Every theme works through the shared tokens; theme decorations from
`styles.css` (petals, poles, compass rose, skyline, fog, hazard stripes)
remain visible behind the content. Display-only additions:

- **Sakura**: blossom-branch SVG over the clock dial, rounded paper panels,
  pink seconds arc, ✿ title marks.
- **Midnight Sakura**: starfield over the stage, glowing pink seconds arc
  and clock, luminous moon glyph, soft-glow panels, same branch by moonlight.
- **The Wired**: `[ TITLE ]_` blinking bracket heading, `//` panel titles,
  clipped-corner panels, phosphor grid, mono clock, "NODE TIME //
  SYNCHRONIZED"; room left for the telephone poles.
- **Terminal / Amber**: phosphor glow, scanline overlay, block cursor, dashed
  panels.
- **Mariner**: chart grid, brass double-rule panels, chronometer bezel with N
  mark, ⚓ title marks, maps mounted on chart paper.
- **Neo Tokyo**: magenta→cyan gradient borders, neon glow clock, neon
  progress bar.
- **Cascadia**: topographic contour overlay, ranger-plaque panel tops, ▲
  title mark.
- **MAGI**: clipped command panels, inverted orange title plates with
  blinking block, hazard-striped warnings, pulsing service lights, dashed
  dial.
- **High contrast**: ornaments removed.

All motion (transitions, cursor blinks, home ping, sync flow, atlas drift,
service pulses) stops under `prefers-reduced-motion` or the PirateBox motion
switch (Settings → "Decorative motion").

## 9. Validation (2026-12-04)

- Automated: `tools/test_live_display.php` 48/48; full regression 0 failing
  suites; PHP lint.
- HTTP on the Pi: shell 200 (4.3 KB), data 200 (33 KB, 10 KB gzip, ~0.2 s
  cold), maps 200 (678 entries), JS/CSS 200; live payload scanned for
  addresses, fingerprints, keys, current/runtime - none.
- JS: no engine on the Pi (none installed by policy); checked by bracket /
  string balance and helper-definition scans only. **The first real browser
  load is the operator's visual check.**
- Pi resources during development: ~320 MB available, load ~0.7, no
  undervoltage introduced by the feature (it adds no background process).

## 10. Future

- Named sensor roles (e.g. "Battery cell", "Enclosure") once probes are
  assigned - the environment card already has a label slot.
- Mesh public map once position sharing policy is decided.
- A dedicated HDMI display on the Pi itself would need a browser; that is a
  hardware/package decision (power budget, memory) for later.
- Optional server-sent push instead of polling if many displays are used.
