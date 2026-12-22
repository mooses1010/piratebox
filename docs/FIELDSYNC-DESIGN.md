# FieldSync Design

**Status (2026-12-04 PM):** software implemented and tested; providers
verified live against the real services from this box. **Installation
(system account, service, PHP open_basedir) is an operator sudo step**:
`sudo ./setup_piratebox_fieldsync.sh`. The optional field firewall profile
(§4) is written and namespace-tested but **not applied** - it needs a
supervised session. Until installed, the Situation Room and homepage chip
say "not set up yet" honestly.

> Offline first. Internet enhanced. Never internet dependent.

## 1. The physical experience

Open the Ethernet cap, plug into a network with internet, wait for the OLED
(or homepage chip) to say **SYNC COMPLETE**, unplug, carry on. No SSH,
laptop, commands or reboot. Everything downloaded stays readable over the
PirateBox Wi-Fi; visitors never get internet access through the box.

## 2. Architecture

```
eth0 ──► piratebox_fieldsync_net.py   (detect: link → address → gateway → DNS → captive → verified HTTPS)
           │
           ▼
         piratebox_fieldsync.py        (daemon: schedule, budgets, atomic cache, status)
           │   ├─ piratebox_fieldsync_providers.py  (one class per source, priority tiers)
           │   ├─ /var/lib/piratebox-fieldsync/state.json      durable meta + lifetime stats
           │   ├─ /var/lib/piratebox-fieldsync/data/<id>.json  one cache per provider
           │   ├─ /run/piratebox-fieldsync/status.json         live phase/progress (tmpfs)
           │   └─ /run/piratebox-fieldsync/trust               one word for the optional firewall helper
           ▼
         includes/fieldsync.php ──► /situation/, homepage chip, /admin/fieldsync.php, OLED (§11)
         data/fieldsync/config.json + requests.json  ◄── admin page (www-data)
```

- **One unprivileged daemon** (`piratebox-fieldsync` system user, hardened
  unit: `ProtectSystem=strict`, no capabilities, `MemoryMax=96M`,
  `CPUQuota=60%`, idle I/O). Measured: ~30 MB peak RSS, a full 11-source
  sync in 6.6 s / 113 KB (gzip) on the home connection.
- It **changes nothing** about networking, firewall, DNS, DHCP, hostapd,
  dnsmasq, the captive portal or the clock. `ip_forward` stays 0.
- Stdlib only (no new packages).

## 3. Uplink detection

| State | Meaning |
|---|---|
| `no_link` | no carrier (cable out) |
| `no_address` | carrier, no IPv4 yet (DHCP pending/failed) |
| `no_gateway` | address but no default route via eth0 |
| `local_only` | gateway known but DNS/HTTP/HTTPS fail |
| `captive` | plain-HTTP check intercepted (NetworkManager's own `nmcheck.gnome.org` URL), or TLS verification failed while HTTP answered |
| `internet` | plain-HTTP check exact **and** certificate-verified HTTPS to a configured provider; or verified HTTPS alone (some networks block port 80) |

A cable alone is never "internet". Interface state is read directly
(SIOCGIFADDR ioctl, `/proc/net/route`, `/proc/net/arp`) - no subprocess.
(2026-12-05: the first version exec'd `ip -j` with a 3 s timeout; under
heavy SD-card I/O on the live box that exec stalled and a healthy uplink
was reported as "no address" for two minutes. A read that fails is now
"unknown" and the daemon keeps its last known state instead of treating
it as a network change.) The unit uses best-effort I/O priority 7 rather
than the idle class, which could be starved indefinitely. Timing: carrier is a `/sys` read every
5 s; a full probe (~0.4 s) runs on plug-in, every 10 s for the first two
minutes while DHCP settles, then every 60 s (300 s once online).

**Network trust.** Every Ethernet network is an untrusted field network
unless the operator saved it ("Trust the network on Ethernet now" on the
admin page). Identity = salted SHA-256 of interface + gateway IP + gateway
MAC; only fingerprints of *trusted* networks are stored, never raw
addresses/MACs and nothing about field networks. Today trust affects status
and (optionally) whether auto-sync runs; with the §4 profile installed it
also gates management services.

## 4. Network security

**Current live posture (inspected 2026-12-04):** eth0 is both the home
management link (the operator's SSH arrives from 192.168.1.0/24 on eth0) and
the future field uplink. `/etc/nftables.conf` has one rule (SSH only via
eth0/lo). On eth0, **SSH (22), HTTP/admin (80), DNS (53, dnsmasq on
0.0.0.0) and mDNS answer any network the cable is plugged into.** Admin is
nginx Basic Auth over plain HTTP. `ip_forward=0` (visitors cannot be routed
out) - good, unchanged.

**What FieldSync itself guarantees without any firewall change:** outbound
only; HTTPS only to the coded provider hosts (no redirect may leave https);
no visitor data, chats, files or logs are ever uploaded (the daemon has no
read access to them in practice and no code path that sends anything but
GET requests with a generic User-Agent).

**Proposed field profile** (`etc/nftables-fieldsync.conf`, superset of the
live file): eth0 inbound default-deny for new connections except DHCP
client replies, essential ICMP/ICMPv6 and replies; SSH/80/DNS/DHCP-server/
mDNS on eth0 pass through one chain `eth0_mgmt` whose single verdict is
`accept` on a trusted network and `drop` on a field network, swapped by a
root path-unit helper (`piratebox_fieldsync_firewall.sh`) from the one word
FieldSync writes. Forward policy drop as belt-and-braces. Verified by
loading it in an unprivileged network namespace (`unshare -rn nft -f`) and
swapping the verdict there - the live firewall was never touched.

**Lockout safety:** boot default for `eth0_mgmt` is `accept` (today's
behaviour). First application only via `sudo tools/fieldsync_firewall_apply.sh`:
backs up the live ruleset, `nft -c` checks, loads, and arms a 120 s
automatic rollback; `/etc/nftables.conf` on disk is untouched until
`--confirm` (so a reboot also restores). Confirm only after a *second*,
fresh SSH session works. Making the boot default `drop` is a later operator
decision once trust detection has proven itself at home.

**Not addressed here (recorded):** admin Basic Auth over plain HTTP on open
Wi-Fi is sniffable by other visitors; see MESH-DESIGN.md §6 for why mesh
operator actions are additionally restricted to the trusted management path.

## 5. Providers (verified 2026-12-04 from this box)

| Tier | id | Source | Needs | Every | Notes |
|---|---|---|---|---|---|
| 1 | `nws_alerts_local` | NWS `alerts/active?point=` | US + coords | 10 min | official |
| 1 | `nws_alerts_state` | NWS `alerts/active?area=` | US state | 15 min | official; Oregon-level emergencies |
| 2 | `nws_forecast` | NWS points → forecast, hourly, nearest station observation | US + coords | 60 min | Gresham → grid PQR 120,101, station KTTD |
| 3 | `nifc_fires` | NIFC WFIGS current incidents (ArcGIS, state filter, wildfires only) | US state | 2 h | |
| 3 | `nhc_storms` | NOAA NHC `CurrentStorms.json` | - | 2 h | |
| 3 | `usgs_quakes` | USGS 2.5_day GeoJSON, scoped by distance (≤150 km local, ≤600 km regional, M4.5+ global) | coords for scoping | 30 min | |
| 4 | `swpc` | NOAA SWPC R/S/G scales + recent alerts | - | 3 h | HF propagation context |
| 5 | `gdacs` | GDACS EVENTS4APP (136 KB, gzip) | - | 2 h | UN/EC; orange/red highlighted |
| 5 | `news_*` | RSS headlines + ≤300-char summaries + links (NPR, BBC World; OPB from the Oregon seed) | - | 2 h | labelled **not official** |
| 7 | `bulk_assets` | extension point | - | manual | disabled; never automatic |

All free, no keys. U.S. Government data is public domain; GDACS and news
are shown as headlines/summaries with source links only.

**Checked and not used yet:** Oregon state newsroom RSS (URLs now return
"not found"); ODOT TripCheck road conditions (requires a free
operator-registered API key - add as a provider once a key exists); the
GDACS full RSS (480 KB-1 MB, too heavy for short uplinks); OPB's main feed
(587 KB of full articles - the news-category feed is used instead).
County/city emergency feeds: Multnomah County / PublicAlerts have no
documented machine feed; official local warnings reach the box through NWS
(and WEA/EAS reach phones directly).

## 6. Sync engine

- **Priority:** tiers in order (alerts → weather → hazards → state/national
  → global/news → reference → bulk), so a brief connection gets the most
  important things first.
- **Due:** `now - last_success ≥ interval` and not in backoff. Manual "Sync
  now" ignores intervals/backoff (but never runs bulk unless enabled).
- **Independent failure:** exceptions are per provider; retry backoff
  2 min × 2ⁿ, capped at 6 h.
- **Atomic, preserving:** results are parsed and validated in memory, then
  written temp → fsync → rename. A failed, partial or aborted download never
  touches the existing cache. Carrier is checked between providers and
  between 64 KB chunks; on loss the session ends as `aborted` and
  everything already completed stays.
- **Bounded:** per-request byte caps (100 KB - 3 MB), gzip with a
  decompression cap, 20 s timeouts, a per-session budget (default 20 MB)
  and a cache quota (default 40 MB). Over-quota results are refused and the
  old copy kept.
- **SD-friendly:** content hash compare - unchanged results write nothing;
  `state.json` once per session; live status on tmpfs. Conditional requests
  (ETag/Last-Modified) are sent where the server supports them.
- **Untrusted content:** JSON/XML parsed with size caps; XML with entity
  declarations refused; all text reduced to plain text; URLs kept only if
  http(s); everything escaped again by PHP. Nothing downloaded is executed.
- **Interrupted downloads:** feeds are small, so recovery = refetch next
  time with the old copy intact. Range-resume for large files belongs to
  the tier-7 bulk extension point (not built - nothing large is fetched).
- **Clock:** the verified HTTPS `Date` header is compared with the local
  clock and the skew recorded (never applied - time stays the RTC/NTP
  system's job).

## 7. Situation Room (`/situation/`)

Sections: location header + sync status; official alerts; weather now;
forecast; hazards (earthquakes, wildfires, tropical storms, space weather);
global disasters; general news (labelled not official); sources & sync
table. Geographic filter chips: Everything / Local / State & region /
National / Global. Server-rendered; works without JavaScript or internet.

**Honesty rules** (tested in `tools/test_fieldsync_web.php`):
- Never downloaded → "does **not** mean there are no warnings".
- Zero active alerts → "none listed when last checked (time); this reflects
  the last download only". Stale/failing sources are called out.
- An alert is active only if its `ends`/`expires` is in the future **and**
  the clock is trusted (NTP or RTC, and skew ≤ 5 min vs. verified HTTPS).
  Otherwise it is listed under "Status cannot be confirmed". Cancelled
  messages are never active. Expired ones are collapsed separately, struck
  through.
- Freshness per source: Recently synchronized / Cached / Stale / Never
  downloaded / Unavailable (with the reason) / Turned off, plus "last update
  failed".
- Forecast periods already in the past are hidden; if all are, it says so.
- Emergency Mode: the alerts section is first anyway; local alerts open by
  default, and the homepage Emergency grid leads with a Situation Room card.

**Homepage chip** (status line, after power; clock and power untouched):
not set up / no information yet / internet available / synchronizing n/m /
synchronized X ago / partial / login page-restricted / Ethernet without
internet / offline - updated X ago / information outdated (>24 h). It turns
into a danger-coloured "N alerts for this area" only for alerts whose area
includes the configured location (statewide ones are in the tooltip and on
the Situation Room - no false alarm for a coast advisory when you are
inland).

## 8. Geographic configuration

Admin page: home and temporary operating location (country/state codes and
names, county, region, city, optional lat/lon, IANA timezone, label) and
which one is active. Nothing is inferred from IP geolocation. The
operating location is the hook for **Travel Mode** (TRAVEL-MODE-DESIGN.md)
and later GPS: a GPS reader only has to write the operating location's
coordinates and set it active - the providers already re-scope to it. The
existing physical Normal/Emergency switch is unchanged.

Timezone: the homepage clock keeps following the device's system timezone
(one time implementation). The Situation Room shows times in the active
location's zone, and the admin page warns when the two differ (fix over
SSH with `timedatectl set-timezone`).

The initial location (Portland/Gresham, Oregon) is only an **install-time
seed** (`etc/piratebox/fieldsync-initial-config.json`), copied once if no
config exists; code defaults have no location.

## 9. Tests

- `python3 tools/test_fieldsync.py` (30): engine (atomic preserve, priority
  order, independent failure, uplink loss mid-session, backoff, dedup,
  quota, bulk off, requests/trust, publishable status, config validation,
  trust word), HTTP with a real local server (https-only, size cap,
  budget, gzip + bomb, 304, abort, redirect downgrade), parsers, uplink
  state machine and privacy.
- `php tools/test_fieldsync_web.php` (45): honesty rules, clock trust,
  freshness, summary states, location validation, request file, page
  render + escaping, empty install.

## 10. Install / operate

```
sudo ./setup_piratebox_fieldsync.sh      # account, files, open_basedir, service (idempotent)
journalctl -u piratebox-fieldsync -f
python3 piratebox_fieldsync.py probe     # one connectivity check (any user)
```
The repo `piratebox_deploy.sh` now excludes `data/fieldsync/` and
`data/mesh/`; the installed copy needs re-installing to pick that up
(nothing tracked lives there, so deploys are already safe without it).

## 11. OLED / personality / Captain's Log

See PHYSICAL-CONTROL-UX-DESIGN.md and §"FieldSync on the OLED" in
OPERATIONAL-DECISIONS.md: the OLED reads `status.json` (world-readable) and
shows UPLINK DETECTED / INTERNET AVAILABLE / SYNC n/m / SYNC COMPLETE / PARTIAL
SYNC / OFFLINE - DATA CACHED, never above battery or hardware warnings.
Lifetime statistics (sessions, bytes, providers updated, offline time,
first/last sync) are kept in `state.json` and shown on the Situation Room.

## 12. Extension points

- New provider: subclass `Provider` (tier, category, official, needs,
  interval, byte cap, `collect()`), add to `registry()`.
- Bulk packs (tier 7): implement `collect()` with Range-resume into a
  `.part` file and atomic rename; keep `bulk=True` so it never runs
  automatically.
- Other uplinks: `uplink_interface` is configurable; see
  UPLINK-HARDWARE-ROADMAP.md.
- Mesh: MESH-DESIGN.md §9 - FieldSync never transmits; an operator can
  *choose* to send a condensed alert through the mesh queue later.

## 13. Fixes 2026-12-04 (late)

- **Offset-less timestamps are UTC.** GDACS publishes ISO times without a
  zone; `fromisoformat` treated them as the Pi's local time, so cached
  disasters appeared 8 h in the future ("just now"). `_utc_if_naive` now
  applies to ISO and RFC 822 parsing. Test:
  `test_offsetless_times_are_utc_not_local` (fails on the old code).
  Needs `sudo ./setup_piratebox_fieldsync.sh` to reach the daemon.
- **Firewall fail-open on stop.** The unit's `ExecStopPost` writes
  `stopped` to the trust file; the firewall helper maps it to accept
  (NETWORK-ISOLATION-VALIDATION.md §2).

## 14. Scheduling: periodic sync, profiles, quiet refreshes (2026-12-05)

**Bug found and fixed.** The daemon's due-check gate
(`state["next_due_check"]`) was pushed 60 s ahead on *every* 5 s tick while
online, so it was never reached again after the first session of a daemon
run. Real sessions happened only on cable plug, daemon restart or "Sync now"
(e.g. 20:39 sync, nothing all night, manual sync at 10:05). The gate now
re-arms only when the check actually runs. `TestScheduling` drives the real
tick loop for simulated hours, and its periodic test fails against the old
code.

**Profiles** (`config.json` `sync_profile`, admin FieldSync page):

| Source | Home | Field | Emergency |
|---|---|---|---|
| NWS alerts (zone/county, state) | 5 | 5 | 5 |
| USGS earthquakes | 5 | 10 | 5 |
| NWS current conditions + forecast (one provider) | 15 | 30 | 15 |
| GDACS disasters | 15 | 30 | 15 |
| NIFC wildfires, NHC storms | 30 | 60 | 30 |
| NOAA SWPC space weather | 30 | 60 | 60 |
| News feeds (each) | 30 | 60 | 120 |
| Bulk packs | manual only | | |

- `auto` (the default) uses Home on a trusted network and Field on any
  other. `manual` means no automatic sessions. `auto_sync=false` is
  treated the same as manual.
- An operator interval set on the admin page beats the profile; a blank
  field follows the profile. Providers not in the table keep their own
  `interval_min`.
- Minutes are in `SYNC_PROFILES` in `piratebox_fieldsync.py`. The admin
  help text repeats them; update both together.

Costs and limits:
- Every request is conditional (ETag / Last-Modified), so an unchanged
  source costs a tiny 304 response.
- Measured on the home network: the first full session was 82 KB; routine
  5-minute sessions are typically a few KB.
- Failures back off per source (2 min doubling to 6 h). There is never
  more than one session at a time, since the loop is single-threaded and
  sessions run inline. The per-session budget and storage quota are
  unchanged.

**Prominent vs routine.**
- A session is *prominent* when it is:
  - operator-requested;
  - the first one after internet appears, but not a daemon restart onto an
    existing connection;
  - or run when cached data is older than 6 h.
- Prominent sessions take over the OLED ("WAIT - KEEP PLUGGED IN", then
  "SYNC COMPLETE") and show "Synchronizing" on the site.
- Routine sessions are quiet:
  - the OLED view key is `connected` ("ONLINE - AUTO SYNC", never
    announced);
  - the web summary state is `updating` ("Updating in the background"),
    with no Live Display priority banner.
- "Regular Supply Runs" counts `stats.supply_runs` (prominent sessions with
  any success). It was migrated from `sessions_complete`, so it isn't
  unlocked by 5-minute refreshes.

**Status** `schedule` block:
- profile, and whether automatic sync is on for this network;
- next due time;
- `online_since` (this connection);
- syncs and bytes this connection;
- retries pending.

It is shown on the admin page (Automatic sync / Next sync / This connection
/ Lifetime) and, as words, times and counts only, on the Live Display
FieldSync screen.

Wi-Fi uplink:
- The same scheduler runs on whichever uplink is active.
- A Wi-Fi uplink is never trusted, so `auto` gives Field intervals there.

## 15. Session accounting (2026-12-06)

**Observation:** the journal showed "session complete" about once a minute, and the lifetime count was around 354.

**Cause:** accounting, not over-fetching. Each scheduled run checks only the sources that are due (alerts every 5 min, earthquakes every 5 min, and so on, staggered), and every run was counted and logged as a "session". Most runs fetched 0-14 KB, and conditional requests returned "unchanged".

**Change:**
- The per-connection counters are split: `sessions_this_connection` counts full syncs only (on connect, Sync Now, or stale data, i.e. "prominent" sessions); `routine_this_connection` counts routine source checks.
- `stats.sessions` keeps its old meaning (all runs) for continuity. Displays now show `supply_runs` (full syncs) next to "routine checks" (`sessions - supply_runs`), in admin, the Situation Room and Live Display (FieldSync screen, and Captain's Log "Word from shore").
- Routine runs are logged only when something changed or failed. Full syncs log their trigger.
- Intervals, conditional requests, back-off and alert freshness are unchanged. Achievements already used `supply_runs`, so they were not inflated.

## 16. Incomplete observations (2026-12-21)

**What happened.** NWS sometimes publishes a station's "latest observation"
with only some fields filled in: on 2026-12-21 the home station's 20:14
report had visibility and nothing else (no temperature, humidity, wind,
pressure or description), and NWS still served it as the latest 40 minutes
later. FieldSync replaced the stored observation with whatever "latest"
returned, so the complete 19:53 report was lost, and the Live Display showed
an empty current-conditions panel - with "calm" under the missing wind,
because its wording treated "not reported" like 0. Upstream gap plus two
old weaknesses (both from 2026-12-04), not a regression and not a cache
problem.

**What FieldSync does now** (`choose_observation()` in
`piratebox_fieldsync_providers.py`):

- A report counts as **complete** when it has a measured temperature.
- A complete latest report is used as before (`basis: "latest"`).
- An incomplete latest report does not replace a good one. The newest
  complete report **not older than 3 hours** is shown instead: the station's
  previous report, with its own time (`basis: "earlier"`), or the latest
  report from one of the **two nearest other airport stations** NWS lists
  for the forecast grid, with its own station name and time
  (`basis: "nearby"`). A tie keeps the home station. Either way the record
  names the incomplete report it stands in for (`skipped`: station, time).
- Nothing is merged or filled in: no field from the incomplete report, none
  from the forecast. With no complete report recent enough, the incomplete
  one is shown as it is, with its gaps.
- If the station does not answer at all, a complete stored report is kept
  while it is under 3 hours old (before, the observation was dropped).
- A stored report is reused only for the **same forecast point**; a new
  location starts afresh (no report from the old area at the new one).
- The nearby stations cost requests only when the latest report is
  incomplete (two small requests). The station list is read once and kept
  with the grid metadata (refreshed with it every 30 days).

**What the pages show.** Missing values read "not reported" (Live Display)
or are left out (Situation Room); only a measured 0 is "calm". A kept or
nearby report carries a note naming the incomplete report it replaces, and
its own observed time and age as before. The FieldSync sync time stays a
separate line ("synced ..."). Travel Mode hides this whole source, as before.

Tests: `tools/test_fieldsync.py` `NwsObservation` (9),
`tools/test_live_display.php` (payload and Situation Room),
`tools/test_display_fit.py` `WeatherWords` (wording, the real display.js).
