# PirateBox Live Display

Status (2026-12-04): **implemented and deployed** at `/display/`. First pass
visually checked by the operator on a desktop browser (all 12 screens).
Second pass (§11) visually checked by the operator (all 13 screens, Midnight Sakura).
**Third pass (§12) deployed; awaiting the operator's visual check.**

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
| Environment | Air in the case (temperature, humidity, dew point), pressure with three-hour trend, connected DS18B20 probes, one shared card for disconnected probes, ambient light, ESP32 internal temperature; at most eight cards | Skipped if supervisor absent |
| Navigation | Satellite receiver state, satellites and signal per system, satellite time, PPS; speed, course and altitude only if made public; never coordinates or satellite directions | Skipped unless the receiver is talking |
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
| Command Center | system, environment, navigation, fieldsync, mesh, alerts, clock |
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

## 11. Second pass (2026-12-04 evening)

Driven by the operator's first real-browser review. Improvement, not a
redesign; profiles, controls, themes and the auto-hiding bar unchanged.

**Time.** The display (and the homepage clock) showed UTC: php-fpm's
`open_basedir` does not include `/etc`, so `piratebox_get_device_timezone()`
could not read `/etc/localtime` or `/etc/timezone`. It now falls back to the
**active FieldSync location's timezone** (home or operating) before UTC,
source `location`. One implementation for every page; DST comes from the IANA
rules. The display adds per-device **Local / UTC** and **12 / 24 h** settings;
it always shows the PirateBox clock (server offset), never the viewer's.
The clock screen shows the other zone underneath.

**Units.** Per-device override: *Same as PirateBox* (default), *Imperial*,
*Metric*: temperature, wind, distances, pressure, visibility, forecast wind
text, environment charts.

**Weather.** Hourly chart: temperature line with labels, precipitation-chance
bars, icons and local hour labels on one axis (up to 24 hours). Forecast:
one column per calendar day in the location's zone, with the day and night
periods stacked (icon, conditions, precipitation chance, wind), a shared
high/low range bar and the date. The server drops periods and hours that have
already ended (`expired_periods` counts them). FieldSync now keeps 48 hours
of hourly forecast plus wind, humidity and dew point, which NWS already
returns in the same response (needs the FieldSync reinstall); until then those
fields are null and simply not shown.

**World Watch.** A real basemap: Natural Earth 1:10m countries (public
domain), simplified, 126 KB (46 KB gzipped), built offline by
`tools/build_display_basemap.py` from the data already downloaded for the map
atlas. Served by `?fetch=basemap` with a one-day browser cache and ETag.
Map and markers share one coordinate system (x = lon, y = −lat), so they
cannot drift apart. Earthquakes: circles sized by magnitude, the top three
numbered to match the list. GDACS: diamonds coloured by level. Markers
within ~4° cluster with a count. Wildfires are classed **active** (not fully
contained, updated in the last 3 days), **not updated 3+ days** and
**contained**, and listed in that order.

**Regional Watch (new screen).** Regional map from the same basemap file
(land, state lines, lakes, major rivers, cities ≥ 40,000, coordinates in
0.01°, horizontal cos-latitude scale), 50/100/200 km (or mile) rings, home
marker, nearby fires (triangles by status and size) and earthquakes. Side
panels distinguish **LOCAL** (county-zone alerts), **STATEWIDE** alerts and
**REGION** hazards (within 400 km), plus current conditions and the top
regional (OPB) headline. Uses only data FieldSync already caches; the
payload section `regional` filters by the distances the providers already
compute. The bundled regional detail covers 127.5°W–114.5°W, 40.5°N–49.8°N;
outside it the map falls back to world coastlines (rebuild with `--region`).
No new source was added: NWS alert polygons, ODOT TripCheck and Oregon OEM
feeds are candidates for later (see §10), but each needs its own
reliability/licensing review and storage budget.

**Environment.** 4 × 2 grid: five enclosure probes, ambient light, the ESP32
chip, and a **battery cells: not measured yet** card. Each chart has y-scale
labels, a 24 h time axis, 24 h low/high, a trend per hour, a minimum span
(3 °C / 5 °F; 20 lx) so tenths of a degree don't look dramatic, and **line
breaks where nothing was recorded** (server buckets: 48 × 30 min, empty
bucket = null). Probes keep their identities; a probe still called
"Probe N" says "location not assigned yet", and any role name assigned later
flows through the existing label mapping.

**System Health.** Load comes from `sys_getloadavg()` (a system call, so
`open_basedir` doesn't block it) and storage from the web root, which is on
the same SD partition as `/`. Undervoltage is split into **right now** and
**since boot** from the decoded throttle bits. Auto-shutdown says plainly
that dry-run only logs and will not power off. 24 h charts: battery voltage
(existing history), CPU temperature and available memory. The history
sampler now records `pi_cpu_temp`, `pi_mem_avail_mb` and `pi_load1` every
5 minutes (needs the history reinstall; charts say so until data exists).
Still no battery current, power or runtime.

**Polish.** Alerts keep the full official text (description ≤ 4000,
instruction ≤ 1500 characters). Text that doesn't fit scrolls once within
the screen's time; with motion off it stays put and the card points to the
Situation Room. Long zone lists are summarised ("… and N more areas").
Atlas: caption sits below the map, not on it; maps 20+ years old are marked
**Historical map · year — borders and names may have changed**. FieldSync:
source names wrap instead of truncating, each source shows a status word,
and a legend explains the bars; "safe to unplug" / "keep the cable
connected" is stated.

**Profiles.** Regional Watch added to Everything, Situation Room, Command
Center and Emergency Watch. Saved custom rotations keep working (unknown
names were already filtered on load).

**Payload.** `revision: 2`. About 45 KB (11 KB gzipped), built in ~0.1 s,
still shared through the 10 s cache.

**Tests.** `tools/test_live_display.php` 62 checks (adds ended forecast
periods, fire status, regional radius, throttle decoding, gap-preserving
series); `tools/test_home_clock.php` 38 (location timezone fallback);
`tools/test_history_sampler.py` 20 (Pi signals).

## 12. Third pass (2026-12-04 night)

Targeted fixes from the operator's review of all 13 screens; no redesign.
The auto-hiding control bar is unchanged (it was only visible in the
screenshots because the operator was stepping through screens).

- **Clock:** smaller face (52vh) so date, zones, sun times and the source
  note fit; the other-zone line shows its own weekday/date whenever its
  calendar day differs from the local one (e.g. after 16:00 PST UTC is
  already tomorrow), otherwise "same day".
- **Hourly weather:** whole-degree reference lines with labels; precipitation
  in a fixed 0/50/100 % band on every screen; an hour with no reported
  probability is drawn as a hatched outline labelled "n/a", never as 0 %.
- **Forecast:** each day/night part shows its own temperature, a larger icon
  and condition text, the rain bar beside its percentage, and wind. The
  official NWS sentence is shown as written; when the display uses other
  units it says "Official NWS wording · temperatures in °F, wind in mph".
- **Emergency Watch:** NWS descriptions that use the `* WHAT... * WHERE...
  * WHEN... * IMPACTS...` convention are split into labelled sections; text
  without that pattern is shown unchanged. Instructions become a
  "Precautions" section. Every word is kept; if the server had to shorten
  very long text (> 4000 / 1500 characters), a `truncated` flag makes the
  card say so and point to the Situation Room.
- **Regional Watch:** label placement with collision avoidance: the home
  label is placed first and always wins; distance-ring labels go to the
  south-east of each ring; cities are tried in population order at four
  positions (right, left, above, below) and are dropped rather than drawn
  over another label. Works for any configured location because it uses
  only projected boxes, no hand-placed offsets. Active-fire names join the
  same collision set.
- **World Watch:** stronger land contrast; 6° of padding at both date-line
  edges so markers there are drawn whole; Antarctica below 62°S trimmed to
  give inhabited areas more room (same projection, no distortion); labels
  near the right edge flip inward; side lists shortened by one row so
  panels don't cut items.
- **News:** secondary headlines 1.32em with a two-line summary for the first
  two and weekday/time + age.
- **Environment:** light axis floored at 0 lx; card header as a two-column
  grid so names, roles and readings align.
- **System Health:** storage worded "N available of M" plus "x % not
  available: files plus the filesystem's own reserve" (matches `df`:
  total - available includes the ext4 reserve). CPU temperature and memory
  history now populate (history installer was run).
- **FieldSync:** the Internet node names the uplink and its actual state
  ("reachable over Ethernet", "Ethernet: login page / restricted",
  "no cable plugged in").
- **Settings:** checkbox rows sit beside their label, selects share a
  height, and the theme list shows names instead of ids.
- **Christmas Harbor:** wreath-and-bow clock, a string of lights across the
  top of the stage (twinkle stops with reduced motion / animations off),
  gold-edged panels with a cranberry crown, star-flanked titles,
  evergreen-tinted basemaps; snow and the harbour come from the site theme.

**Homepage entry.** A compact, fully clickable card between the two landing
sides and the upload form (Normal Mode); a plain link in Emergency Mode's
"Also on this network" row so essentials stay first. The "N rotating
screens" figure is read from `display.js`'s `SCREENS` table
(`includes/display_entry.php`), so it can't go stale. Help lists Live
Display and the Situation Room.

**Bug caught by tests before deploy:** the display page did not load the
i18n helper; the new translated theme names would have produced a 500.

## 13. Final polish pass (2026-12-04 late)

The last substantial visual pass for the current feature set; later work
only for new data sources or real bugs.

- **Transitions:** `show()` now marks *every* current child of the stage as
  leaving (not just the first) and keeps at most one leaving screen, and a
  leaving screen becomes `visibility:hidden` when its fade ends. Rapid
  manual navigation could previously leave an old screen (World Watch)
  visible under the new one (News) - the operator's screenshot.
- **Forecast:** day and night halves are separate tinted blocks (warm/gold
  vs blue) with a ☀/☾ header and temperature, a larger icon that takes the
  spare height (≤12 vh; 7 vh portrait), short forecast, rain line and wind.
  Missing halves say why ("Daytime has ended", "Night forecast not issued
  yet"). Official wording and unit notes unchanged.
- **Emergency Watch:** the STATEWIDE badge implied whole-state coverage. Each
  alert now carries a scope chip from its own area: *THIS AREA · <county>*
  when it touches the configured county, otherwise *ELSEWHERE IN <state>*,
  plus an explicit "Affected area:" line. The panel says it is the
  statewide *feed*.
- **Regional Watch labels:** generic, priority-ordered placement. The home
  label tries the side with least collision; ring labels try SE/SW/NE;
  each city tries four adjacent positions; important cities (≥300 k people
  or capitals) fall back to a leader line in 8 directions at 3 distances,
  preferring directions away from home; anything still colliding is
  dropped rather than overlapped. Simulated for Gresham: all 15 cities
  placed, Portland and Vancouver without leaders. No place-specific code.
- **World Watch:** names wrap to two lines; rows show the event's own time
  (`weekday hh:mm · N h ago`); any time more than 10 min in the future
  shows "time not certain". Root cause of "just now" GDACS events was in
  FieldSync (offset-less UTC parsed as local) - fixed there.
- **Captain's Log:** up to 18 achievements, newest earned first, then
  locked; dense grid when more than 10; "+ N more … all on the Captain's
  Log page" when capped. Stats moved to their own row below the panels,
  with bottom padding.
- **FieldSync:** duplicate "Safe to disconnect. Safe to unplug…" removed;
  one sentence per state.
- **System Health:** extra bottom padding; new **Visitor Wi-Fi** block from
  `ap_health` (layers with dots, "only a connected device proves the
  network can be joined"); a down/degraded AP becomes a hardware warning
  in the priority list (seen on HDMI/Ethernet displays).
- **Emergency Mode:** the stage's decorative overlay animation stops.
- Tests: `tools/test_live_display.php` 84 checks. JavaScript was
  structure-checked only (no JS engine on the Pi); visual check pending.


## 14. Phase 5 corrections (2026-12-04 night) - feature-complete

From the operator's screenshots of all 13 screens. No new screens; Live
Display is feature-complete for this phase.

- **Christmas Harbor:** the harbour scenery is lower (≤130 px / 15 vh) and
  at half opacity; footers, Captain's Log stats and Atlas captions sit on
  an 84 % page-colour backing above the scenery (z-index 3); screens start
  20 px lower so the garland lights clear the headings. The backing is a
  shared rule, so every theme's footers gained the same contrast.
- **Local Weather:** the hourly plot has a minimum height and the screen
  shrinks spacing below 900 px tall, so the source/freshness line fits.
- **System Health battery:** one source line from one rule - charging →
  External, discharging → Battery, terminated charge → External, near-zero
  current → "Not confirmed (battery idle)" with a note why. The old
  contradictory "power source not confirmed" + "External - inferred" pair
  is gone. Uncalibrated current is still never shown as a number.
- **Atlas rotation:** each map gets a rank from its catalog title and size
  (`piratebox_display_map_rank`): "(text)" pages, index maps and map keys
  are excluded from the automatic rotation (6 of 678); physical, relief,
  ocean and world maps ×2; maps from 1960 or earlier ×1.6; administrative
  ×0.8; report figures (defence industry, order of battle, quoted report
  maps) ×0.4; small images ×0.5. Nothing is removed from the library and
  manual browsing is unchanged. 55 % of the weighted rotation is now rank ≥2.
- **Controls:** the bar stayed visible after a mouse click because of
  `:focus-within`. Now it shows on activity or hover, and stays only for
  keyboard focus (`:has(:focus-visible)`, which older browsers skip
  harmlessly); it auto-hides otherwise and never covers footers for long.
- Tests: `tools/test_live_display.php` 96 checks. Visual result not seen by
  Claude; the operator's next screenshots are the check.

## 15. Fitting (2026-12-18)

**Problem.** Text size came from the window but stopped growing at 34 px, so only a 4K screen had room to spare; at 1080p and 1440p the same content was about 27 % larger relative to the screen. Heights were percentages of the whole window, so alert banners, browser bars and theme scenery were never subtracted. Some grids (World Watch) could grow past the stage, which hid their lower panels.

**Rule.** `fit()` in `display.js` sizes every screen to the space it has:
1. `--ld-vh` is 1 % of the height left for the screen. It equals 1vh when nothing takes extra space. Screen styles use `calc(N * var(--ld-vh, 1vh))`, never plain `vh`.
2. The largest text size at which nothing is cut off, within the limits of the viewing preference (§17).
3. Below the preference's lower size (0.8x in Automatic), secondary lines are dropped first (`.ld-tight`), then whole list rows, counted as "+N more", and only then does text shrink further (not under 10.5 px). Alerts for this area are never dropped.

**When it runs:** when a screen is drawn, when the stage changes size (window, fullscreen, banners) and once when fonts load. No timer. A data refresh keeps the text size if it still fits.

**Alert banners:** titles are always whole; the area list is one line (two for a single banner). Still three banners at most, now with "+N more official alerts in effect". Emergency Watch carries the details.

**A new screen** needs no size work if its boxes are listed in `FIT_BOXES` whenever they clip their own content.

**Validation:** real Chromium (temporary, removed afterwards), all 14 screens, live data with 7 severe alerts and made-up long ones, at 1920x1080, 1920x950, 2560x1440, 2560x1300, 3840x2160, 1366x768 and 1080x1920, plus the Wired, Neo-Tokyo and Christmas themes. Nothing cut off at those sizes. Phones are much better than before, but with several alerts or in landscape the densest screens (System, World, Mesh, Captain) still do not fit.

## 16. Voyage Computer screen (2026-12-18)

`R.voyage`: speed, distance, elapsed time, course dial and altitude across the top; elevation over distance and the
remaining figures below. Offered only when the operator made trips public and one is in progress (or PirateBox is
moving). Without the motion permission only distance, times and the neutral figures are drawn. Navigation leaves its
Motion panel out while this screen has those figures. It uses the shared fit step (§15) and may grow up to 1.5 times.
Checked in a temporary Chromium at 1080p, 1440p and 4K, each with and without two official alert banners, with ordinary
and very large figures: nothing cut or overlapping. The other screens except Atlas (unchanged) were checked again at the same sizes.

## 17. Viewing distance and refinements (2026-12-18)

**Viewing distance** (display settings): *Automatic* (default), *Desktop* (text 12 % smaller everywhere, more on screen) or *TV* (screens with room grow up to about 1.5x, and lists lose rows before text shrinks). It is kept in this browser's `localStorage` with the other display settings and never sent to PirateBox, so every display has its own. `?view=tv` sets it from a bookmark. There is still one layout: `VIEWS` in `display.js` only gives `fit()` (§15) its limits. Automatic now grows sparse screens to 1.15x instead of 1.2x, and News, Emergency Watch and the Captain's Log less than that.

**Optional detail:** elements marked `.ld-extra` (summaries of the later headlines, older log entries) appear only when all of them fit at the chosen size.

**Local Weather:** current conditions take less height. Temperature and precipitation have separate bands; hours, icons, chance and wind have their own row below the bars.

**Emergency Watch**
- The text area of a card is a real scroll area: wheel, touch, a thin scrollbar, or the arrow keys when it has focus.
- It scrolls by itself after 4 s, at most 0.6 lines a second, rests at the end and starts over. A text too long for one showing continues the next time the screen comes round.
- A card in use is left alone until 10 s after the last touch. The rotation and data refreshes wait too. Other cards keep moving.
- Positions are kept by alert, so new data does not move the text. The screen now refreshes with each poll (before, only on the next showing).
- The timer (25 times a second, in the viewing browser) runs only while a card on screen has more text than it can show. With reduced motion there is none, and manual scrolling still works.
- On wide screens the banners are left out here, because the cards say the same; an Extreme alert without a card keeps its banner. Other screens are unchanged.
- Alerts for this area now always come first, also before the server's limit of 12.
- Long area lists are shortened in the heading and complete in the text.

**Navigation:** every reading has a tile and the tiles share the height; the privacy notice is a footer with its own space.

**Mesh Watch radio name:** it is private on purpose. `show_identity_public` is off by default and controls only PirateBox's own radio; the list of heard nodes has its own switch (`show_nodes_public`), which is why other names are visible. Switch: Admin > Mesh radio > Channels & visibility > "This radio's name". Instead of "Name hidden" the screen now says "PirateBox's own radio ... name kept private", the same fact the public Mesh page already shows. No name, ID or position was added to the feed.

