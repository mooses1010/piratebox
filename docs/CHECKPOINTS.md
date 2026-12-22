# Approved checkpoints

Running list of operator-approved, tested, known-good commits for the
Offline Utility Library project. Each entry is a point it's safe to roll
back to (`git checkout <hash>` or restore the matching backup under
`~/piratebox-backups/`). Updated after each stage is approved.

| Stage | Commit | Backup |
|---|---|---|
| Utility Stage 1 (scaffolding, nav) | `e428b57` | `~/piratebox-backups/utility-phase1-pre-20260901-044929/` |
| Emergency Mode foundation | `620c05a` | `~/piratebox-backups/emergency-mode-phase1-pre-20260901-052052/` |
| Stage 2: Radio Reference | `1ead465` | `~/piratebox-backups/radio-reference-phase1-pre-20260901-053341/` |
| Stage 3: Emergency / Outage Reference | `8cdfb28` | `~/piratebox-backups/emergency-ref-stage3-pre-20260901-060133/` |
| Stage 4: First Aid Reference | `58cd348` | `~/piratebox-backups/firstaid-stage4-pre-20260901-061123/` |
| Stage 5: Maps / Location Framework | `99049d8` | `~/piratebox-backups/maps-stage5-pre-20260901-061942/` |
| Stage 6: Local Information | `4d86072` | `~/piratebox-backups/localinfo-stage6-pre-20260901-062636/` |
| Deployment/mode-switch automation | `1149f4e` | (infrastructure only, no site content) |
| Stage 7: Document Library | `d615346` | `~/piratebox-backups/library-stage7-pre-20260901-064228/` |
| Stage 8: Global Offline Search | `e1f19bd` | `~/piratebox-backups/search-stage8-pre-20260901-064643/` |
| Stage 9: Utility Landing / Emergency Polish | `9e14b53` | `~/piratebox-backups/polish-stage9-pre-20260901-065258/` |
| Stage 10: Accessibility/Resilience/Performance Audit | `0bab1f7` | `~/piratebox-backups/audit-stage10-pre-20260901-065552/` (docs only, no site changes) |
| Stage 11: Hardware Integration Design | `80046c1` | (design doc only, no site/system changes) |
| Stage 12: Future Power / UPS Design | `2dc8700` | (design doc only, no site/system changes) |
| Stage 13: Identity/Transparency/About (incl. Stage 15 Connection Help) | `2081c4b` | `~/piratebox-backups/identity-stage13-pre-20260901-071759/` |
| Stage 14: Main-Page Onboarding | `afabb4e` | `~/piratebox-backups/onboarding-stage14-pre-20260901-072201/` |
| Stage 16: PirateBox ID / Found Device / Recovery | `8266484` | `~/piratebox-backups/recovery-stage16-pre-20260901-072524/` |
| Deploy-script data-loss fix (recovery-messages.json exclude) | `a4478f1` | (infra fix) |
| Stage 17: Local Info / Content Audit | `7924e01` | `~/piratebox-backups/audit-stage17-pre-20260901-073340/` |
| Stage 18: Global Search Expansion (verification only) | `0190a70` | (no site changes) |
| Stage 19: "Take This With You" Export System | `87c4307` | `~/piratebox-backups/export-stage19-pre-20260901-075834/` |
| Stage 20: PirateBox Manifest ("What's On This PirateBox?") | `b241a4e` | `~/piratebox-backups/manifest-stage20-pre-20260901-094955/` |
| Stage 21: Stats/Metrics/Appliance Status | `7579ff9` | `~/piratebox-backups/stats-stage21-pre-20260901-095339/` |
| Stage 22: Community Bulletin Board | `0b046eb` | `~/piratebox-backups/bulletin-stage22-post-20260901-101015/` (post-stage, not pre - see OPERATIONAL-DECISIONS.md Stage 22 process note) |
| Stage 23: Voluntary Check-in Board (evaluated, deferred) | `90a93ba` | (docs only, no site/system changes) |
| Stage 24: Resilience Audit - Low-Storage Guard | `f8557af` | `~/piratebox-backups/resilience-stage24-pre-20260901-104616/` |
| Stage 25: Backup / Restore for Live Community Data | `7024d96` | (tools/systemd only, no var/www/html changes - no live deploy needed) |
| Stage 26: Versioning - VERSION auto-stamp on deploy | `ebc1b5f` | (deploy script only, no var/www/html changes; not yet live - pending `setup_claude_automation.sh` re-run) |
| Stage 27: Build/Maintenance Pipeline Consolidation | `11dda03` | `~/piratebox-backups/pipeline-stage27-post-20260901-111137/` (post-stage, not pre - see OPERATIONAL-DECISIONS.md) |
| Stage 28: RTC / Time Readiness (audited, design only) | `a246bae` | (docs only, no site/system changes) |
| Stage 29: Physical Control UX Design | `d94a9d1` | (docs only, no site/system changes) |
| Stage 30: Accessibility Audit (verification only) | `bf984d7` | (no site changes) |
| Stage 31: Content Profiles (deployment-scenario reordering) | `571fefe` | `~/piratebox-backups/content-profiles-stage31-pre-20260901-113046/` |
| Stage 32: Final Expansion Review / Wrap-Up (Stages 13-32 complete) | `7dc04a0` | (audit only, no site changes) |

Live box mode should be **Normal** when unattended between test sessions.

**Resolved 2026-09-01:** `worktree-stage24` has been fast-forward-merged
onto `main` (`main` now at `334f7f1`, identical commit to
`worktree-stage24`'s tip). Verified directly: `git status` clean, and a
full `diff -rq` of the primary checkout's `var/www/html` against the
live deployed `/var/www/html` shows zero code/content differences -
only the already-documented deploy-excluded live files (`VERSION`,
QR codes, `chat.json`/`messages.json`/`recovery-messages.json`,
`uploads/`) differ, exactly as designed. Nothing was pushed to the
`origin` GitHub remote (unchanged project practice).

Of the Stage 32 follow-up checklist, item 1 (this fold) is now done.
Items 2-5 (`setup_claude_automation.sh` re-run, the
`piratebox-status.service` fix, the backup timer install, and
`fake-hwclock`) were each attempted this session via `sudo -n` /
directly and confirmed still blocked - all four genuinely require the
operator's own interactive password (and, for `fake-hwclock`, an
explicit package-install go-ahead), exactly as documented; none of this
session's automation covers them. Items 6 (populate Local Information)
and 7 (the `purge_uploads.sh` gap) remain as-is - the former needs the
operator's real-world data, the latter is a deliberately-deferred future
maintenance item, not touched here per instruction to not start new
work.

**Commissioning completed 2026-09-01:** items 2-4 done interactively
(operator ran each command, verified after each step) -
`setup_claude_automation.sh` re-run (deployed scripts now match the
repo, `VERSION` auto-stamping confirmed live), the `piratebox-status.
service` fix applied (status helper now succeeds, `status.json`
populating), and the `piratebox-backup.timer` installed (already
produced a real automated backup). `fake-hwclock` (item 5) remains
deliberately not installed - operator may add a hardware RTC instead.
Items 6-7 remain untouched, as before.

| Post-Stage-32 feature | Commit | Backup |
|---|---|---|
| Privacy-preserving connection statistics | `7493974` | `~/piratebox-backups/connstats-pre-20260901-124144/` |
| Canonical human-facing URL (`http://piratebox/`) | `e3863ba` | `~/piratebox-backups/piratebox-url-pre-20260901-130355/` |
| Travel Mode (privacy-preserving local info suppression) | `a6f5143` | `~/piratebox-backups/travel-mode-pre-20260901-160913/` |
| Stage 29 Implementation: Physical Shutdown Button (GPIO25) | `1fa83ee` | (no `~/piratebox-backups/` snapshot - no `var/www/html` changes, no live deploy involved; see `docs/OPERATIONAL-DECISIONS.md` for the staged discovery/bring-up/dry-run discipline that substituted for one) |
| Stage 29 Real-Hardware Confirmation: full power-cycle test of the shutdown button, on standalone wall-brick power | `33846ce` | (docs-only commit; no site/system changes - see `docs/OPERATIONAL-DECISIONS.md` for the post-boot verification results, including the open undervoltage finding against that specific power brick) |
| Field Tools / Offline Reference Instruments (time/date, unit conversion, coordinates - `docs/FIELD-TOOLS-DESIGN.md`) | `aafc652` | `~/piratebox-backups/fieldtools-pre-20260902-031945/` |
| Field Tools: open_basedir time-source fix | `58ef5bb` | (no backup - `piratebox_status_helper.sh`/web-tree fix only, see `docs/OPERATIONAL-DECISIONS.md`) |
| Architecture/Philosophy Formalization (Core/Operational/Optional, privacy, ownership, self-awareness - `docs/ARCHITECTURE.md`, `docs/CAPABILITY-REGISTRY.md`) | `d0ec128` | (docs only, no site/system changes) |
| Device Memory / Unattended-Operation Design (`docs/DEVICE-MEMORY-DESIGN.md`) | `f1326f0` | (docs only, no site/system changes) |

**Operator step completed 2026-09-02:** the `58ef5bb` commit's one
pending manual step - installing the updated `piratebox_status_helper.
sh` to `/usr/local/bin/` (root-owned, no dedicated installer script,
outside Claude's `sudo` automation) - was done by the operator
(`sudo install -m 0755 -o root -g root ...` + `sudo systemctl restart
piratebox-status.timer`), verified in a later session: installed copy
byte-identical to repo source, service ran successfully, live
`/run/piratebox/status.json` now carries a real `time_source` block
with honest values, the Time page renders the "available" branch, zero
new warnings, all services/timer active, zero failed units. See
`docs/FIELD-TOOLS-DESIGN.md` §9 and `docs/OPERATIONAL-DECISIONS.md`
for the full record. No code changed - documentation-only follow-up.

| Autonomous phase, increment 1 | Commit | Backup |
|---|---|---|
| Self-Awareness Implementation + Physical Transport/Input Safety Design (`includes/capability_state.php`, `/utility/about/`, admin Capabilities & Health section) | `636fd49` | `~/piratebox-backups/self-awareness-pre-20260902-052640/` |
| Fix: capability_state.php storage check hit open_basedir (off-by-one path depth) - found live immediately after deploying above, fixed and redeployed same session | `44e2f42` | (same backup as above covers this too - no new pre-change snapshot needed for a same-session fix) |
| Capability/Provider Distinction + Reference Content Foundation + Device Memory (first slice) (`docs/REFERENCE-CONTENT-DESIGN.md`, `includes/reference_packs.php`, `includes/device_memory.php`) | `8bdc981` | (no `~/piratebox-backups/` snapshot - continuation of the same autonomous-run checkpoint above, no destructive change) |
| "Since Last Review" Boundary (`data/review-boundary.json`, `mark_reviewed` admin action, `piratebox_device_memory_since()`) | `007323f` | (no `~/piratebox-backups/` snapshot - continuation of the same autonomous-run checkpoint above, no destructive change) |
| Graceful Self-Diagnosis, first slice (`piratebox_diagnose_capability()`) | `990a4b8` | (no `~/piratebox-backups/` snapshot - continuation of the same autonomous-run checkpoint above, no destructive change) |

**Autonomous run summary (2026-09-02, `92f2ab4`..`990a4b8`):** four
increments (self-awareness + physical transport/input safety design;
capability/provider distinction + reference content foundation +
device memory first slice; "since last review" boundary; graceful
self-diagnosis first slice), each tested, deployed, and live-verified
before the next began, per the operator's explicit "test/deploy/
verify/document/commit/continue - do not stop at boundaries"
instruction. One pending operator step remains, deliberately not
requested mid-run (batched): installing the updated
`piratebox_status_helper.sh` (adds `time_source` - already pending
since `58ef5bb` - and now also `boot_events`/`undervoltage_daily`) to
`/usr/local/bin/`. See `docs/OPERATIONAL-DECISIONS.md` for the full
per-increment record.

| Connection-Stats Persistence Bug Found + Fixed (systemd sandboxing - `etc/systemd/system/piratebox-status.service` gains `ReadWritePaths=/var/www/html/data`) | `cc19d89` | (no `~/piratebox-backups/` snapshot - no `var/www/html` changes; see `docs/OPERATIONAL-DECISIONS.md` for the full root-cause account) |

**Operator step completed 2026-09-02 (partial):** the pending
`piratebox_status_helper.sh` install above was run
(`sudo install ... && sudo systemctl restart piratebox-status.timer`).
Verified: installed copy byte-identical to repo source, `time_source`
correctly live, no service regressions. **Verifying it also surfaced a
real, more serious, pre-existing bug** - see the row directly above.
**New pending step, not yet requested of the operator mid-run
(batched):**

```
sudo install -m 0644 -o root -g root /home/moose/piratebox/etc/systemd/system/piratebox-status.service /etc/systemd/system/piratebox-status.service
sudo systemctl daemon-reload
sudo systemctl restart piratebox-status.timer
```

**Operator step completed 2026-09-02 (closed) - persistence fix
live-verified:** the operator ran the command above; installed unit
confirmed byte-identical to repo source. At the device's own next
hourly boundary (its clock runs a few minutes behind wall-clock - no
RTC, NTP unavailable by design on this offline device, an already-
documented gap, not new), `data/connection-stats.json` appeared for
the first time ever with a correct entry, zero journal errors on that
run or any run since, zero failed units, all 168 test assertions still
passing, no community data touched. `piratebox_get_connection_stats()`
exercised against the live deployed tree confirms the admin/public
read path renders it correctly. `data/device-history.json` itself
still awaits its own first qualifying edge event (boot or undervoltage
onset) to be independently confirmed - reasoned-fixed by the same
change, not yet directly observed - see `docs/OPERATIONAL-DECISIONS.md`
and `docs/DEVICE-MEMORY-DESIGN.md` §15 for the full account. No further
operator step pending from this fix.

| Guestbook reframed as "Logbook" (terminology only - `messages.php` route/`data/messages.json`/field names/action IDs all unchanged; message field made optional) | `db06c6d` | `~/piratebox-backups/logbook-rename-pre-20260902-071428/` |

**Deployed and live-verified 2026-09-02:** dry-run previewed exactly
the 14 intended `var/www/html` files (independently confirmed via an
itemized `rsync --dry-run -i`, cross-checked against `git diff --stat`);
real deploy ran clean, `VERSION` stamped to `db06c6d` matching `HEAD`
exactly. Live: nav/home/Help/"What can I do here?"/admin all render
"Logbook"; the three pre-existing real `data/messages.json` entries
(`Stage1-Verify`, `EmergencyMode-Verify`, `Final-Regression`) still
present and rendering completely unchanged - no migration, no data
touched; zero failed units; no new nginx/PHP errors since deploy (one
unrelated, already-known `open_basedir` warning in the error log
predates this deploy by ~3.5 hours and had zero new occurrences after
it - confirmed stale, not introduced here). The optional-message
behavior and CSRF/blank-submission/ID-increment correctness were
verified pre-deploy against an isolated scratch copy, not live data,
per the no-testing-on-community-data rule - see
`docs/OPERATIONAL-DECISIONS.md` for the full account.

| Implementation-focused audit, increment 1: World Reference Map CANDIDATE -> INSTALLED (Natural Earth public-domain data, static SVG, always-visible Maps &amp; Location Reference section) | `1db5fab` | `~/piratebox-backups/world-map-pre-20260902-073511/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `1db5fab` matching `HEAD` exactly. Live:
`/utility/maps/files/world-reference-map.svg` serves as
`image/svg+xml` at the expected ~183KB; the Maps &amp; Location
Reference page's new "World Reference Map" section renders it with
correct caption/source citation; `/utility/about/`'s live
self-awareness table shows `World Reference Map: INSTALLED (1)`,
computed from the real file, not hand-set; zero failed units; no new
nginx/PHP errors since deploy. Travel-Mode-visibility (stays shown
while the operator's own regional map catalog correctly hides) was
verified against an isolated scratch copy before deploy, not by
toggling the live operator setting merely to re-test something already
confirmed. Full four-suite regression: 171 assertions, 0 failures. See
`docs/OPERATIONAL-DECISIONS.md` for the full provenance/sourcing
account.

| Implementation-focused audit, increment 2: storage self-diagnosis gap closed (`piratebox_classify_storage()`, reuses the existing 2x-reserve threshold) + two stale-doc fixes (self-diagnosis, since-last-review) | `9c7fd10` | `~/piratebox-backups/storage-diagnosis-pre-20260902-074044/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `9c7fd10` matching `HEAD` exactly. Live:
admin page still correctly gated (401, not 500 - no crash); live
capability check against the deployed tree confirms `storage` correctly
reads `AVAILABLE`/`null diagnosis` against this device's real free
space (114GB of 123GB); zero failed units; no new nginx/PHP errors
since deploy. Full four-suite regression: 181 assertions, 0 failures.

| Implementation-focused audit, increment 3: Reference Library navigation coherence fixes (utility/index.php Maps card, README's Maps/Search bullets, FIELD-TOOLS-DESIGN.md status banner - all text-only) | `bcd061e` | `~/piratebox-backups/nav-coherence-pre-20260902-074337/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `bcd061e` matching `HEAD` exactly. Live
Utility Library card text confirmed updated; zero failed units; no new
nginx/PHP errors since deploy. Text-only change - regression suite
unaffected by design, re-run anyway and still 181/181.

| Roadmap reconciliation: `docs/IMPLEMENTATION-ROADMAP.md` created, historical intent recovered from 159 commits + 64 decision-log entries + live hardware state | `d4e6082` | (docs only, no site/system changes) |

| Roadmap item 1: `purge_uploads.sh` now removes `bulletin.json`/`recovery-messages.json` too (gap open since Stage 25/32, never fixed until now) | `1708cfd` | (no `~/piratebox-backups/` snapshot needed - not a `var/www/html` change) |

**Operator step completed 2026-09-02 (closed):** the install command
above was run. Verified: `diff /home/moose/piratebox/purge_uploads.sh
/usr/local/bin/purge_uploads.sh` byte-identical, executable
(`-rwxr-xr-x`), root-owned. No further step pending from this fix.

| Roadmap item 2: Physical wiring self-description (`data/gpio-wiring.json`, `includes/hardware_wiring.php`, new admin "Physical wiring" section - `docs/ARCHITECTURE.md` §17's named gap) | `008dd17` | `~/piratebox-backups/wiring-selfdesc-pre-20260902-080134/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `008dd17` matching `HEAD` exactly. Live:
admin page still correctly gated (401, no crash); wiring data file
reads correctly via the deployed tree (8 rows, shutdown button
correctly shows wired); zero failed units; no new nginx/PHP errors
since deploy. Full five-suite regression: 202 assertions, 0 failures.

| Deep field library, increment 1: Radio depth expansion (7 new guides - dB/dBm, SDR, simplex/repeater, polarization, connectors, phonetic alphabet, Morse code; content audit in `docs/IMPLEMENTATION-ROADMAP.md` §3a) | `d92a416` | `~/piratebox-backups/radio-depth-pre-20260902-094039/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `d92a416` matching `HEAD` exactly. Live
`/utility/radio/` confirmed 200 with the three new table-based guides
(Feed Lines, NATO Phonetic Alphabet, Morse Code Reference) present;
zero failed units; no new nginx/PHP errors since deploy. Search index
rebuilt to 99 entries. Full five-suite regression: 202/202.

| Deep field library, increment 2: United States Reference Map (`us-reference-map.svg` - 50 states + DC, CONUS + Alaska/Hawaii insets; new "national" scope reference pack) | `7efe098` | `~/piratebox-backups/us-map-pre-20260902-094742/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `7efe098` matching `HEAD` exactly. Live:
`us-reference-map.svg` serves as `image/svg+xml` at the expected size;
Maps page shows the new section; `/utility/about/` shows `United
States Reference Map: INSTALLED (1)`, computed live; zero failed
units; no new nginx/PHP errors since deploy. Full five-suite
regression: 206/206.

| Deep field library, increment 3: Electrical Quick Reference (Ohm's Law + AWG ampacity tables, Field Tools Units page) | `1e7f8c1` | `~/piratebox-backups/electrical-ref-pre-20260902-095048/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `1e7f8c1` matching `HEAD` exactly. Live
`/utility/fieldtools/units/` confirmed 200 with the new section and
NEC caution text present; zero failed units; no new nginx/PHP errors
since deploy. Search index at 101 entries. Full five-suite regression:
206/206 (unaffected by design - static content, no new calc logic).

| Deep field library, increment 4: Original-Source Document Library (USGS Topo Map Symbols, NIST SP432 Time/Frequency, NOAA/NASA Cloud Chart - 6.4MB, each individually verified public domain) | `c64c71b` | `~/piratebox-backups/doc-library-pre-20260902-100205/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `c64c71b` matching `HEAD` exactly. Live:
all three PDFs serve as `application/pdf` at their exact byte sizes;
Document Library page shows all three; `/utility/about/` shows
`Document Library: INSTALLED (3)`, computed live; zero failed units;
no new nginx/PHP errors since deploy. `tools/check_library_catalog.py`
clean (3/3 agree). Full five-suite regression: 206/206.

| Deep field library, increment 5: Original Signal Identification (8 signal types, `radio/signal-identification.json` - explicit non-SigIDWiki-derived framework, transparent about the licensing decision on-page) | `cdd0682` | `~/piratebox-backups/signal-id-pre-20260902-100552/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `cdd0682` matching `HEAD` exactly. Live
`/utility/radio/` confirmed 200 with the new "Signal Identification"
section, a specific entry (CW), and the SigIDWiki transparency note
all present; zero failed units; no new nginx/PHP errors since deploy.
Search index at 112 entries. Full five-suite regression: 206/206.

| Deep field library, increment 6: Document Library cross-linking (`includes/library_links.php`, metadata-driven via `catalog.json`'s `related_pages` field; 4 subject pages + reverse links + search keyword fix) | `f04dbeb` | `~/piratebox-backups/library-crosslink-pre-20260902-101556/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `f04dbeb` matching `HEAD` exactly. Live:
all five pages (Maps, Field Tools Time, Emergency, Radio, Document
Library) confirmed showing their cross-link box; zero failed units; no
new nginx/PHP errors since deploy. Full five-suite regression:
206/206.

| Deep field library, increment 7: CDC/FEMA/EPA documents (Make Water Safe During an Emergency, Family Emergency Communication Plan, Reduce Your Smoke Exposure - 6 docs / ~8.4MB total library) | `a613784` | `~/piratebox-backups/cdc-fema-epa-docs-pre-20260902-102250/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `a613784` matching `HEAD` exactly. Live:
all three PDFs serve at exact byte sizes; Emergency Reference page
shows all three inside their correct topics; `/utility/about/` shows
`Document Library: INSTALLED (6)`, computed live; zero failed units;
no new nginx/PHP errors since deploy. Full five-suite regression:
206/206.

| AWG ampacity table reviewed against an authoritative source (no numbers changed - already correctly using the conservative NEC breaker-sizing convention; caveat text sharpened) | `56040f1` | `~/piratebox-backups/awg-review-pre-20260902-102513/` |

**Deployed and live-verified 2026-09-02:** dry-run clean, real deploy
clean, `VERSION` stamped to `56040f1` matching `HEAD` exactly. Live
`/utility/fieldtools/units/` confirmed the new precise caveat text
present; zero failed units; no new nginx/PHP errors since deploy. Full
five-suite regression: 206/206.

| Deep field library, increment 11: Radio connector diagram (`connectors.svg.php` - original PirateBox-authored schematic comparing the 5 connector types already in the Feed Lines & Connectors guide's table; closes roadmap item 5's connector half) | `e9bc4d3` | *(none taken under the usual `~/piratebox-backups/` naming - built on an isolated worktree branch by a background session per its own policy against merging/deploying from there; the operator merged `worktree-continue-deep-library` into `main` and ran the deploy directly. `56040f1`/`27b7db1` above remains the most recent backed-up rollback point; the merge was a pure fast-forward, so rolling back to `27b7db1` is still a clean `git checkout` if ever needed)* |

**Deployed and live-verified 2026-09-02 (merged from a worktree branch,
deploy run by the operator; verified in this follow-up recovery
pass):** `main` confirmed fast-forwarded to `e9bc4d3`
(`git merge-base --is-ancestor e9bc4d3 HEAD` true, `HEAD` equals
`e9bc4d3` exactly, tree clean). Live `includes/VERSION` stamped to
`e9bc4d3`, matching `HEAD`. Both changed files
(`public/utility/radio/connectors.svg.php`,
`public/utility/radio/index.php`) confirmed byte-identical between the
repo and the live `/var/www/html` tree. Live `/utility/radio/` (200)
contains the new diagram markup and the Feed Lines & Connectors guide;
`connectors.svg.php` requested directly also returns 200 with valid
`<svg>` markup (served as `text/html` since it's a `require`-included
partial, not a standalone asset - identical behavior to the
pre-existing `spectrum.svg.php`, not a regression). Zero failed units;
nginx error log's last entry predates this deploy (pre-existing,
already-documented `open_basedir` warning from `fieldtools_time.php`,
unrelated). Full five-suite regression: 206/206.

| Deep field library, increments 12-15: Radio antenna diagram, Maps navigation depth (5 entries + declination/UTM-MGRS diagrams), First Aid (DoD FM 4-25.11), food/water safety (FDA), electrical symbols + measurement concepts, watch/warning terminology, ground-to-air signals, new Computing & Networking category (10 entries), SI Prefixes reference | `ee5bfbb` | *(none taken under the usual `~/piratebox-backups/` naming - built across 4 commits on an isolated worktree branch by a background session per its own policy against merging/deploying from there; the operator merged `worktree-deep-library-continue2` into `main` and ran the deploy directly. `e9bc4d3`/`6f52726` above remains the most recent backed-up rollback point; the merge was a pure fast-forward, so rolling back to `6f52726` is still a clean `git checkout` if ever needed)* |

**Deployed and live-verified 2026-09-02 (merged from a worktree branch,
deploy run by the operator; this entry's verification was performed in
a follow-up recovery pass):** `main`/HEAD confirmed at `ee5bfbb`, tree
clean. Live `includes/VERSION` stamped to `ee5bfbb`, matching `HEAD`
exactly. Every changed file across all four increments (Radio,
Maps x2 diagrams, First Aid, Emergency x2 additions, Field Tools Units
x2 additions, Computing page, Utility index, Search page, and both new
library catalog/reference-pack JSON files) confirmed byte-identical
between the repo and the live `/var/www/html` tree, including both new
retained PDFs (DoD FM 4-25.11 and the FDA factsheet, both byte-for-
byte identical live). Live-verified over HTTP against the real
deployed site (not a dev server): `/utility/radio/` shows both the
antenna diagram and the watch/warning terminology guide;
`/utility/maps/` shows all 5 new reference entries plus both new
diagrams inline; `/utility/firstaid/` shows the FM 4-25.11 Document
Library cross-link; `/utility/emergency/` shows both the FDA
cross-link and the ground-to-air-signals diagram;
`/utility/fieldtools/units/` shows the electrical symbols diagram,
Multimeter & Measurement Basics, and the new SI Prefixes table;
`/utility/computing/` returns 200 with all 10 entries; the Utility
Library index shows the new Computing nav card; `/utility/about/`
correctly shows "Computing & Networking Reference: INSTALLED (10)",
computed live, not hardcoded. `tools/check_library_catalog.py` clean
(8/8 agree). Zero failed units; live search index confirmed at 134
entries. Full five-suite regression: 206/206.

| Deep field library, increments 16-17: Help/About discoverability + de-duplication, Glossary architecture (26 terms), Ten Essentials outdoor/field topic | `804c3ce` | *(none taken under the usual `~/piratebox-backups/` naming - built across 2 commits on an isolated worktree branch by a background session; the operator merged `worktree-deep-library-continue3` into `main` and ran the deploy directly. `ee5bfbb` above remains the most recent backed-up rollback point; the merge was a pure fast-forward)* |

**Deployed and live-verified 2026-09-02 (merged from a worktree
branch, deploy run by the operator; verified in this follow-up
recovery pass):** `main`/HEAD confirmed at `804c3ce`, tree clean. Live
`includes/VERSION` stamped to `804c3ce`, matching `HEAD`. Every
changed file (`help.php`, `index.php`, glossary page + data, emergency
topics/sources, reference-packs.json, search-index.json) confirmed
byte-identical between repo and live tree. Live-verified over HTTP
against the real deployed site: `help.php` shows the new "Two
different questions" pointer and no longer shows the stale
"planned/in progress" capability bullets; `/utility/about/` still
links back to Help (4 occurrences); `/utility/glossary/` returns 200
with `dhcp`/`cidr`/`polarization`/`declination` entries all present;
`/utility/emergency/` shows the new `ten-essentials` topic; live
search index confirmed at 161 entries with DHCP/CIDR/Polarization/
Declination all present in its titles. `tools/check_library_catalog.py`
clean (8/8). Zero failed units. Full five-suite regression: 206/206.

| Deep field library, increments 18-19: Reference -> Tool principle, Morse Code Converter, tool audit, IPv4 Subnet Calculator (36 new deterministic tests) | `d943d6e` | *(none taken under the usual `~/piratebox-backups/` naming - built across 2 commits on an isolated worktree branch by a background session; the operator merged `worktree-deep-library-continue4` into `main` and ran the deploy directly. `804c3ce` above remains the most recent backed-up rollback point; the merge was a pure fast-forward)* |

**Deployed and live-verified 2026-09-02 (merged from a worktree
branch, deploy run by the operator; verified in this follow-up
recovery pass):** `main`/HEAD confirmed at `d943d6e`, tree clean. Live
`includes/VERSION` stamped to `d943d6e`, matching `HEAD`. Every
changed file (`morse.php`, morse page, `subnet_calc.php`, subnet page,
search-index.json) confirmed byte-identical between repo and live
tree. Morse Code Converter live-verified over real HTTP with raw curl
POST (no JS involved): PIRATEBOX->Morse, SOS round-trip, "HI THERE"
word-separator handling, "CQ DX?" standard punctuation, and "AB#C"
unknown-character handling (preserved bracketed) all correct; Radio
page links to it; search index confirms "Morse Code Converter" present
(163 entries). IPv4 Subnet Calculator live-verified the same way:
192.168.1.10/24 standard case, 10.0.0.5/255.255.255.0 dotted-netmask
input, /31 (no broadcast, 2 usable addresses, RFC 3021 noted) and /32
(single host) edge cases, and a malformed-IP error message, all
correct; Computing page links to it (3 cross-linked entries); search
index confirms "Subnet Calculator" present. `tools/
check_library_catalog.py` clean (8/8). Zero failed units. Full
five-suite regression: 242/242.

| Deep field library, increments 20-23: Frequency/Wavelength Calculator, Ohm's Law Solver, Coordinate Converter no-JS retrofit, Checksum/Hash Calculator, global/non-US balance audit + World Electrical Power Standards | `b70c5ed` | *(none taken under the usual `~/piratebox-backups/` naming - built across 5 commits on an isolated worktree branch by a background session; the operator fast-forward merged `worktree-deep-library-continue5` into `main` (`d943d6e` -> `b70c5ed`) and ran the deploy directly, reapplying the Travel Mode quarantine with mode OFF. `d943d6e` above remains the most recent backed-up rollback point)* |

**Deployed and live-verified 2026-09-02 (merged from a worktree
branch, deploy run by the operator; verified in this follow-up
recovery pass):** `main`/HEAD confirmed at `b70c5ed`, tree clean. Live
`includes/VERSION` stamped to `b70c5ed`, matching `HEAD`. Every
changed file (`freq_wavelength.php`, `ohms_law.php`,
`checksum_tool.php`, coordinates page, units page, search-index.json)
confirmed byte-identical between repo and live tree. Live-verified
over real HTTP with raw curl POST (no JS involved): Frequency/
Wavelength (146 MHz -> 2.053 m, correctly banded VHF); Ohm's Law
(V=12, I=2 -> R=6 &#8486;, P=24 W); Coordinate Converter's new no-JS
path (40.6892,-74.0445 -> 40&deg;41'21.12" N, 74&deg;2'40.20" W);
Checksum tool's text panel (SHA-256/MD5 of "abc" match known test
vectors) and its path-traversal rejection (`../../../../etc/passwd`
correctly refused); World Electrical Power Standards table present on
the Units page. Search index confirms all four tool names present
(166 entries). `travel-mode.json` confirmed `{"travel_mode": false}`,
consistent with the operator's report. `tools/
check_library_catalog.py` clean (8/8). Zero failed units. Full
five-suite regression: 282/282.

| Deep field library, increment 24: Beaufort Wind Scale, International Emergency Numbers, glossary Weather category | `188f7c5` | *(none taken under the usual `~/piratebox-backups/` naming - built on an isolated worktree branch by a background session; the operator fast-forward merged `worktree-deep-library-continue6` into `main` (`b70c5ed` -> `188f7c5`) and ran the deploy directly, reapplying the Travel Mode quarantine with mode OFF. `b70c5ed` above remains the most recent backed-up rollback point)* |

**Deployed and live-verified 2026-09-02 (merged from a worktree
branch, deploy run by the operator; verified in this follow-up
recovery pass):** `main`/HEAD confirmed at `188f7c5`, tree clean. Live
`includes/VERSION` stamped to `188f7c5`, matching `HEAD`. Every
changed file confirmed byte-identical between repo and live tree.
Live-verified over real HTTP: `/utility/emergency/` shows both new
topics with their tables rendering correctly (Beaufort "0 - Calm"
row, International Emergency Numbers' "European Union" row both
present); `/utility/glossary/` shows the new Weather &amp; Environment
category with both new terms; live search index confirmed at 170
entries with both new topic titles present; `/utility/about/`
correctly shows "Glossary: INSTALLED (28)", computed live.
`travel-mode.json` confirmed `{"travel_mode": false}`. `tools/
check_library_catalog.py` clean (8/8). Zero failed units. Full
five-suite regression: 282/282.

| Admin panel auth readiness (discoverability fix) + Outdoor & Field Reference (knots/hitches) + discoverability audit | `1b757ff` | *(none taken under the usual `~/piratebox-backups/` naming - built across 2 commits on an isolated worktree branch; the operator fast-forward merged `worktree-deep-library-continue7` into `main` (`188f7c5` -> `1b757ff`) and ran the deploy directly, then completed both required operator actions: ran `setup_admin_password.sh` to create the first admin account, and reinstalled the updated `piratebox_status_helper.sh` to `/usr/local/bin/`)* |

**Deployed and live-verified 2026-09-02 (merged from a worktree
branch, deploy + both operator actions completed by the operator;
verified in this follow-up recovery pass):** `main`/HEAD confirmed at
`1b757ff`, tree clean. Live `includes/VERSION` stamped to `1b757ff`,
matching `HEAD`. `piratebox_status_helper.sh` confirmed byte-identical
between the repo and the installed `/usr/local/bin/` copy. Live
`/run/piratebox/status.json` confirmed the new `admin_auth.configured:
true` field is present and correct (htpasswd file confirmed non-empty,
44 bytes, by `ls -la` only - content never read). Live `/admin/` now
correctly returns 401 (auth actively enforced, not the old always-
locked-out empty-file state). `/utility/about/`'s Operational layer
count correctly went from "2 of 9" (pre-checkpoint) to "3 of 9"
working, reflecting `admin_panel` now classifying as `AVAILABLE` -
without ever naming the capability on the public page. Outdoor & Field
Reference live-verified: `/utility/outdoor/` returns 200 with all 8
knots/hitches present; About page shows "Outdoor & Field Reference:
INSTALLED (8)," computed live; live search index confirmed at 178
entries. `tools/check_library_catalog.py` clean (8/8). Zero failed
units. Full five-suite regression: 287/287.

| QR order fix, Document Library round 2 (4 new documents), Related Documents completeness audit, EPA redundancy deferral | `6c25dea` | *(none taken under the usual `~/piratebox-backups/` naming - built across 4 commits on an isolated worktree branch; the operator fast-forward merged `worktree-deep-library-continue8` into `main` and ran the deploy directly, then approved and installed poppler-utils)* |

**Deployed and live-verified 2026-09-02:** `main`/HEAD confirmed at
`6c25dea`, tree clean. Live `includes/VERSION` stamped to `6c25dea`,
matching `HEAD`. QR order confirmed live: `qr-wifi.png` renders before
`qr-url.png` in the page source, with "Connect to the...Wi-Fi" and
"Open PirateBox" captions both present; canonical `http://piratebox/`
payload unchanged. All 4 newly retained documents (FM 3-25.26, NTIA
frequency chart, OSHA electrical safety, UK Preparing for Emergencies)
confirmed downloadable (200, `application/pdf`) and each one's
category-level cross-link confirmed live on Maps, Radio, Field Tools
Units, and Emergency respectively. `tools/check_library_catalog.py`
clean (12/12). Live search index at 182 entries. About page correctly
shows "Document Library: INSTALLED (12)", computed live. Zero failed
units. Full five-suite regression: 287/287. Separately: `pdfinfo`/
`pdftotext`/`pdfimages` (poppler-utils 25.03.0) confirmed installed
and working - the standing tooling blocker on first-aid/land-nav
diagram extraction is closed.

| Deep-library pass: 5 new documents (EPA water disinfection, FM 5-125 rigging, NIST SP811 SI units, NOAA severe weather, OSHA 3075 electrical), first-aid/land-nav/knot diagram extraction, Outdoor cross-link bugfix | `05c8d1b` | *(none taken under the usual `~/piratebox-backups/` naming - built across 5 commits on an isolated worktree branch; the operator fast-forward merged `worktree-deep-library-continue9` into `main` and ran the deploy directly)* |

**Deployed and live-verified 2026-09-02:** `main`/HEAD confirmed at
`05c8d1b`, tree clean. Live `includes/VERSION` stamped to
`05c8d1be8b2b656299987ffd0505f9d169f9296d`, matching `HEAD` exactly.
Repo/live byte identity confirmed on catalog.json, search-index.json,
and all three changed page templates (firstaid/maps/outdoor index.php)
via `diff -q` - all identical. Document Library catalog confirmed at
17/17 (`tools/check_library_catalog.py` clean), retained-document
footprint confirmed at 41MB on disk. All 5 newly retained documents
(EPA Emergency Disinfection of Drinking Water, FM 5-125 Rigging
Techniques, NIST SP811 SI Units Guide, NOAA Thunderstorms/Tornadoes/
Lightning guide, OSHA 3075 Controlling Electrical Hazards) confirmed
downloadable live (200, `application/pdf`) via the real nginx/php-fpm
stack, not a dev server. Category-level Related Documents cross-links
confirmed live: EPA + NOAA on Emergency, FM 5-125 on Outdoor, NIST +
OSHA 3075 on Field Tools Units. New figures confirmed live: 5
first-aid diagrams on `/utility/firstaid/`, 1 land-navigation terrain-
features diagram on `/utility/maps/`, 6 knot-diagram blocks (5 unique
images, one reused) on `/utility/outdoor/` - including the corrected
FM 5-125 catalog cross-link (the earlier `#bowline`-fragment bug was
fixed and re-verified live). Live search index at 187 entries. About
page correctly shows "Document Library: INSTALLED (17)", computed
live. Zero failed units. Full five-suite regression: 287/287. Core
services (nginx, php8.4-fpm, hostapd, dnsmasq) all active; homepage
200.

| OLED bring-up: I2C1 enabled, SSD1306 physically verified, `piratebox-oled.service` implemented and live | `c5d4e99` on `worktree-oled-i2c-bringup` (not yet merged to `main`) | *(no `~/piratebox-backups/` snapshot taken - this is a physical hardware bring-up in a live interactive session, not a content/code deploy through `piratebox_deploy.sh`. The four changed/new files were installed directly from the worktree via `sudo install` at the operator's hand, one command at a time: `/usr/local/bin/piratebox_oled_daemon.py` (new), `/usr/local/bin/piratebox_status_helper.sh` (updated), `/etc/systemd/system/piratebox-oled.service` (new), `/var/www/html/includes/capability_state.php` (updated) - followed by `daemon-reload` and `enable --now`. The git branch itself remains unmerged; `includes/VERSION` on the live site therefore still reflects the pre-OLED commit until the branch is eventually merged and deployed through the normal flow - a cosmetic tracking gap, not a functional one, called out explicitly rather than silently left)* |

**Live-verified 2026-09-03, directly on this Pi (not a repo/live diff -
files were installed by hand, per above):**
- **I2C enablement:** `dtparam=i2c_arm=on` uncommented in `/boot/
  firmware/config.txt` (backed up first as `config.txt.pre-i2c-bak`),
  confirmed persistent across a real reboot. The `i2c-dev` kernel
  module (missing initially - the config.txt line alone only brings up
  the bus adapter, not the `/dev/i2c-*` nodes) loaded via `modprobe`
  and persisted via `/etc/modules-load.d/i2c.conf`, no second reboot
  needed for that half. `/dev/i2c-1` confirmed present, `crw-rw----
  root:i2c`.
- **Hardware verified, not assumed:** `i2cdetect -y 1` found the OLED
  at `0x3C`, nothing else on the bus; bus 2 (internal, not physically
  exposed) confirmed empty as a non-conflict sanity check. A real frame
  (full-white flash, then a bordered test pattern) was written via
  `luma.oled` and **visually confirmed by the operator** on the
  physical screen before any daemon/service was built - an address
  response alone was deliberately not treated as proof.
- **Pre-existing abnormal episode investigated first, per instruction:**
  immediately before this bring-up, the operator reconnected the OLED
  wiring live (Pi powered on), then SSH became extremely slow and the
  GPIO25 hold-to-shutdown did not trigger, ending in a hard power
  cycle. On the next boot, before resuming I2C work: `piratebox-
  button.service` came back up clean and healthy - no evidence of a
  defect in it. No previous-boot journal was available to examine the
  actual stall (`journalctl --list-boots` showed only the current boot
  - `/var/log/journal` exists but was never actually initialized for
  persistent storage on this system, a pre-existing gap, so the
  volatile journal was lost on the hard power-cut). `vcgencmd
  get_throttled` read `0x50005` on that fresh boot - **active
  under-voltage and throttling, confirmed again by 4 separate kernel
  "Undervoltage detected!" events in the first ~4 minutes of uptime** -
  a real, currently-open power-supply-headroom issue, previously
  flagged during the original GPIO25 bring-up
  (`docs/CAPABILITY-REGISTRY.md`), now recurring seriously enough to
  plausibly explain the stall (CPU throttling starving process
  scheduling, not a software defect). Filesystem/systemd/dmesg
  otherwise completely clean. **Explicitly not attributed to the OLED**
  - the condition was present on this same boot before the OLED daemon
  was even running, and the display's own current draw is a few mA.
  Still unresolved on this power source as of this checkpoint.
- **`piratebox-oled.service`:** installed, enabled, active. Journal
  shows a single clean startup (`Started`, `OLED initialized
  successfully`) with zero warnings or errors in the minutes following.
  Runs as the existing `piratebox-gpio` account with
  `SupplementaryGroups=i2c` (no `usermod` needed - granted at the
  systemd-unit level, not the account's real `/etc/group` membership).
- **Display content confirmed live and correct by direct operator
  observation:** all four pages (Status/Time/Network/Health) cycling
  correctly on the physical screen, matching
  `docs/PHYSICAL-CONTROL-UX-DESIGN.md` §1's design.
- **`status.json` confirmed carrying the new `hardware.
  oled_service_active: true` field**, correctly separated from the
  Core `services` object. **About page's live capability count moved
  from 3/9 to 4/9 Operational capabilities available** - the expected,
  and only, visible confirmation on the public page, which deliberately
  never names individual capabilities.
- **Nothing else disturbed:** `piratebox-button.service` (shutdown
  button) confirmed active and unaffected throughout; `hostapd`/
  `dnsmasq`/`nginx`/`php8.4-fpm` all confirmed active; heatsink fans are
  purely hardware-wired (physical pins 4/6, no GPIO/software
  involvement) and were never touched by any I2C configuration (I2C
  only uses physical pins 1/3/5/14).
- Full five-suite regression: 287/287 (run against the worktree before
  live installation, `capability_state` suite specifically 55/55, no
  assertion broke by the new `oled` classification logic).

**Merged to `main` and deployed 2026-09-03 - this is now the durable
known-good recovery point for the OLED bring-up**, not just a worktree
checkpoint. `worktree-oled-i2c-bringup` (`c5d4e99`, `31248d8`) fast-
forward merged cleanly into `main` (`2821af7` -> `31248d8`, no
divergence, no conflicts). `sudo /usr/local/bin/piratebox_deploy.sh`
run from `main` - Travel Mode quarantine re-applied (mode OFF), web
tree synced. Live `includes/VERSION` now correctly stamped to
`31248d8ab8a98045c0a0b3c1345bf92e5396381e`, matching `HEAD` exactly.
Re-verified after merge+deploy, not assumed carried over from the
pre-merge checks: `capability_state.php` byte-identical repo/live;
`piratebox_oled_daemon.py`, `piratebox_status_helper.sh`, and the
`piratebox-oled.service` unit file (all installed by hand before the
merge, from the worktree) all confirmed byte-identical to their
now-merged `main` copies - **zero deployment drift**.
`piratebox-oled.service` still active/enabled, same PID, journal still
clean (the deploy only touches `var/www/html/` - it does not and
should not restart unrelated services). `piratebox-button.service` and
all four Core services (hostapd/dnsmasq/nginx/php8.4-fpm) confirmed
active. Full five-suite regression re-run post-deploy: 287/287. Live
About page's capability count still correctly reads 4/9 Operational.
Homepage 200. The worktree and its branch were then removed
(`git worktree remove` + `git branch -d`) - safe, since every commit
on it is now reachable from `main`.

**Remaining known-open, deliberately not addressed by this pass:**
undervoltage/throttling remains active on this power source
(`vcgencmd get_throttled` still reads `0x50005` post-merge, unchanged) -
this is a hardware power-supply-headroom issue, explicitly preserved
as open/degraded per instruction, not something this checkpoint
resolves. See `docs/CAPABILITY-REGISTRY.md`'s "Undervoltage / power-
quality monitoring" entry for the full history.

| Deep bookshelf pass, round 5: 12 new documents (navigation/celestial, electronics x5, radio, math/physics x2, materials/chemistry, computing/networking x2, mechanical), 2 figure extractions, new `materials-chemistry` category | `c0af00e` on `worktree-library-round5` (not yet merged to `main`) | *(no `~/piratebox-backups/` snapshot - content/code pass, to be merged and deployed via the normal `piratebox_deploy.sh` workflow)* |

**Pre-merge state, 2026-09-03:** built and fully tested on an isolated
worktree branch across two commits (`f331e0e`, `c0af00e`). Explicitly
did NOT touch the OLED implementation, the undervoltage/power finding,
or RTC/time-confidence work - all three correctly out of scope for
this pass. catalog.json validated, `tools/check_library_catalog.py`
clean (36/36), search index rebuilt (206 entries), full five-suite
regression 287/287, all 12 new documents and both new figures smoke-
tested via `php -S` against the worktree (all downloads 200, all
Related Documents cross-links render on their target pages, both
figure images 200, new `materials-chemistry` and previously-empty
`pi-linux-networking` category chips render). One real licensing
rejection recorded (USDA Complete Guide to Home Canning - grant-funded
cooperative work, no explicit PD/reproduction statement found) rather
than assumed retainable. Library footprint: 36 documents, ~271 MB
total (was 24 documents, ~67 MB, at the start of this pass) - see
`docs/IMPLEMENTATION-ROADMAP.md` §3l for the full document-by-document
record. Merge/deploy and live re-verification recorded separately once
completed.

**Closing this out (2026-09-03): round 5 WAS in fact fast-forward
merged (`ebf59a3` -> `c54415d`) and deployed via `piratebox_deploy.sh`
in the same session, with a full post-merge live re-verification
(VERSION match, zero deployment drift including the 128MB Bowditch
file, 287/287 regression, all 12 documents + both figures 200 via the
real nginx/php-fpm stack, Core/OLED/button services all confirmed
active) - this follow-up note was simply never added back to this
file at the time. Recorded now so this entry doesn't read as
permanently unfinished; `c54415d` is the correct known-good point, not
just the pre-merge worktree tip.

| Deep bookshelf pass, round 6 (global source + RF depth + mining Bowditch) + trust statement + lightweight multilingual foundation (EN/ES) | `043ab8f` on `worktree-round6` (not yet merged to `main`) | *(no `~/piratebox-backups/` snapshot - content/code pass, to be merged and deployed via the normal `piratebox_deploy.sh` workflow)* |

**Pre-merge state, 2026-09-03:** built and fully tested on an isolated
worktree branch across two commits (`bf90905` trust/i18n, `043ab8f`
library round 6). Explicitly did NOT touch the OLED implementation,
the undervoltage/power finding, RTC/time work, the AWUS036ACM
migration, or the GPIO shutdown button - all correctly out of scope.
Library: 2 new documents (UK National Risk Register 2025, NEETS
Module 11), 2 new figures mined from the already-retained Bowditch
(not a new download) added to the Maps page. Site-level: a subtle
trust statement in the shared footer linking to a new Trust &
Transparency section on the Help page, every claim in it verified
against actual configuration (no HTTPS anywhere in nginx, no
setcookie() calls prior to this change, aggregate-only connection
stats, non-hardware-derived device ID, local-only captive portal) -
not assumed from the desired architecture; and a bounded English/
Spanish multilingual foundation (`includes/i18n.php`, flat JSON
dictionaries, manual-choice-wins locale precedence) applied to nav
labels, the Emergency Mode banner, the footer, and the Help page's
Connect + Trust sections - not a full site translation. catalog.json
validated, `tools/check_library_catalog.py` clean (38/38), search
index rebuilt (208 entries), full five-suite regression 287/287
(unaffected by the shared navbar.php/footer.php change - confirmed via
9 spot-checked diverse pages all still 200 with no PHP warnings). See
`docs/IMPLEMENTATION-ROADMAP.md` §3m and `docs/OPERATIONAL-
DECISIONS.md` ("Trust/Transparency Statement + Lightweight
Multilingual Foundation") for the full record. Merge/deploy and live
re-verification recorded immediately below, in the same session this
time.

**Closing this out (2026-09-03, from round 7): round 6 WAS in fact
fast-forward merged onto `main`** (`bf90905` -> `043ab8f`, both
directly reachable from `main`, no separate merge commit needed) and
deployed - `19a4e01` (the docs commit right above) is the current
round-7 worktree's own fork point, confirming round 6's content is
genuinely live. The promised merge/deploy follow-up note for round 6
itself was simply never appended to this file at the time - the same
gap pattern as round 5's, just one round later. Recorded now so this
entry doesn't read as permanently unfinished, though the original
post-merge live re-verification details from that session were not
captured and aren't reconstructed here; round 7's own pre- and
post-merge verification appears below.

| Deep bookshelf pass, round 7 (Mechanical/Electronics/Materials reference pages + OLED personality mode + Utility hub i18n) | `0491710` on `worktree-round7` (not yet merged to `main`) | *(no `~/piratebox-backups/` snapshot - content/code pass, to be merged and deployed via the normal `piratebox_deploy.sh` workflow)* |

**Pre-merge state, 2026-09-03:** built and fully tested on an isolated
worktree branch across five commits (`038082b` Mechanical, `5ff1f7c`
Electronics + Radio SWR/microwave, `d555be6` OLED personality mode,
`d313835` Materials & Chemical Safety, `0491710` Utility hub i18n).
Explicitly did NOT touch the undervoltage/power finding, RTC/time
work, the AWUS036ACM migration, enclosure design, or add any new Field
Tools/calculators - all correctly out of scope. Three new reference
pages closing the round's most obvious gaps: `/utility/mechanical/`
(8 entries, 2 figures from Basic Machines + 1 from Tools and Their
Uses), `/utility/electronics/` (6 entries, 1 figure from NEETS Module
7), `/utility/materials/` (6 entries; 2 new OSHA QuickCards downloaded
- GHS Pictograms, SDS structure - alongside the pre-existing NIOSH
Pocket Guide). Two new Radio guides (SWR/impedance matching, microwave/
waveguide) grounded in already-retained NEETS Modules 10-11. A bounded
OLED personality/idle layer added to `piratebox_oled_daemon.py` -
gated by `personality_allowed()` on every tick, verified directly
against this Pi's own live (still-open) undervoltage condition to
confirm it correctly suppresses all frivolous behavior under a real
degraded state, not just a synthetic one; not yet installed on the
running Pi (requires the operator's own `sudo install` step). Utility
hub page (`/utility/`) gained a full Spanish translation layer (~40
new i18n keys) on top of round 6's foundation - all four locale-
selection paths re-verified against the live page. One document
researched and DEFERRED rather than force-added: the DOT/PHMSA
Emergency Response Guidebook (2024), blocked by an Akamai bot wall on
its primary host and an AWS WAF challenge on its ReliefWeb mirror -
worth a future attempt via a different route, not repeatedly hammered
this round. catalog.json validated, `tools/check_library_catalog.py`
clean (40/40, was 38/38 at round start), search index rebuilt (232
entries, was 224), full five-suite regression 287/287 throughout
(unaffected by any of this round's changes - confirmed after each
commit, not just once at the end). All three new pages, all four new/
changed PDFs, and the i18n-translated hub page smoke-tested via
`php -S` (all 200, Related Documents cross-links render, both locales
render correctly). Library footprint: 40 documents, ~281 MB (was 38
documents, ~281 MB - the two new OSHA QuickCards are small enough not
to move the rounded total). Merge/deploy and live re-verification
recorded immediately below, in the same session.

**Closing this out (2026-09-03): round 7 WAS merged and deployed, with
full post-merge live re-verification, in the same session.** The
operator ran the merge and deploy by hand from the primary checkout
(this pass's own worktree isolation could not reach it) -
`git merge --ff-only worktree-round7` (`19a4e01` -> `7fad203`, no
divergence, no conflicts), then `sudo /usr/local/bin/
piratebox_deploy.sh`, then a manual install of the updated OLED daemon
(`sudo install` + `systemctl restart piratebox-oled.service`). A
follow-up session then independently verified the result rather than
trusting the operator's report at face value: live
`/var/www/html/includes/VERSION` reads
`7fad203efe49c6930be4d16bd204dcc372aabf82`, matching `HEAD` exactly
(the operator had first checked the wrong path, `/var/www/html/
VERSION`, which has never existed in this project - the real location
is `includes/VERSION`, confirmed against this file's own §1 in the
project's `CLAUDE.md`). Byte-compared 18 round-7 files (the OLED
daemon, all 3 new PHP pages, catalog.json, search-index.json, both
i18n dictionaries, all 6 mechanical/electronics/materials data files,
radio guides/sources, both new OSHA PDFs, and 4 figure images) between
repo and live paths - **zero deployment drift**. Full five-suite
regression re-run post-deploy: 287/287. `tools/
check_library_catalog.py`: 40/40. Homepage, `/utility/`, `/utility/
mechanical/`, `/utility/electronics/`, `/utility/materials/`, both new
OSHA PDFs, and the lever figure all confirmed 200 via the real nginx/
php-fpm stack; Materials page content and its Document Library
cross-link to the NIOSH entry confirmed rendering. OLED daemon
confirmed byte-identical live, and its journal showed the old process
stopping cleanly via SIGTERM and the new one starting clean, with its
own startup log line now announcing the personality-mode feature -
direct proof the new code is what's actually running. All four Core
services (hostapd/dnsmasq/nginx/php8.4-fpm) plus
`piratebox-oled.service` and `piratebox-button.service` confirmed
active and enabled, zero failed units. `vcgencmd get_throttled` still
reads `0x50005` with `undervoltage_now: true` in `status.json` -
unchanged, confirming round 7 neither caused nor worsened the
pre-existing, already-acknowledged power condition. The worktree and
its branch were then removed (`ExitWorktree`, after independently
confirming `main`, `worktree-round7`, and `HEAD` were all identical at
`7fad203` - no work was at risk) - `git worktree list` and `git branch
--list` both confirmed clean afterward. `main` left clean with no
uncommitted changes.

| Round 8: UX discoverability + lightweight theme system + OLED instrument-panel polish + NTP root-cause diagnosis + bounded reference growth | `56048bc` on `worktree-round8` (not yet merged to `main`) | *(no `~/piratebox-backups/` snapshot - content/code pass, to be merged and deployed via the normal `piratebox_deploy.sh` workflow)* |
| Round 9: theme selector regression fix (Priority 0) + bounded reference/search/i18n work | `9e6d9f3` on `main` | *(no `~/piratebox-backups/` snapshot - content/code pass, merged via `git merge --ff-only` from `f4e4812` and deployed via `piratebox_deploy.sh`)* |

**Pre-merge state, 2026-09-03:** built and fully tested on an isolated
worktree branch across seven commits (`56ecd40` round-7 checkpoint
closure, `5f4df54` theme system, `33c0de5` landing page, `6d001ff` NTP
diagnosis, `ca98468` OLED polish, `8bfe6a3` reference growth,
`56048bc` trust/accessibility). Explicitly did NOT touch the
undervoltage/power finding, RTC hardware, the AWUS036ACM migration, the
enclosure, or add any new Field Tools/calculators - all correctly out
of scope. Landing page gained a "Two Ways to Use This PirateBox"
section (Connect & Share / Explore & Reference) without listing every
Utility category, absent in Emergency Mode by design. A five-theme
system (Default/Terminal/Amber/Low Light/Pirate) was added entirely
client-side (localStorage + a `data-theme` attribute, no cookie, no
server state) on top of `:root` CSS custom properties converted from
the previously-hardcoded palette - WCAG contrast computed (not
eyeballed) for every theme, one real failure found and fixed (Pirate's
warning color, 3.85:1 -> 4.99:1). The OLED's four serious pages gained
header-bar icons, a heartbeat tick, a Wi-Fi bars glyph, an
always-on (non-personality-gated) client-count pulse, per-service
status dots, a storage bar, a boxed undervoltage warning, a brief
page-change wipe transition, and a new always-on mode-transition
banner - personality mode's own gating (round 7) is unchanged and was
re-verified against this Pi's real, current `0x50005` condition. The
operator-reported wrong clock was root-caused to a malformed,
duplicated hostname in `/etc/systemd/timesyncd.conf`'s `NTP=` line
(confirmed via failed DNS resolution on the exact corrupted string) -
`eth0` has real, working Internet connectivity, contradicting an
earlier audit's assumption; the fix is a one-line `sed` + service
restart, documented as a genuine operator-sudo gate rather than
attempted from this session. Reference growth was deliberately bounded:
two citation upgrades in the Computing page (RFC 20 for ASCII, NEETS
Module 13 as a secondary for USB/serial), the ERG deferral re-checked
against a genuinely different host (also blocked, confirming the
pattern) rather than re-attempted, and one UK global-source candidate
evaluated and rejected on fitness (not licensing) - no new catalog
documents added, catalog stays at 40/40. `tools/check_library_
catalog.py` clean, search index rebuilt byte-identical (232 entries,
no reference.json changes), full five-suite regression 287/287
throughout (confirmed after every commit). All key pages (landing,
Utility hub, all three round-7 reference pages, Computing, Search,
Maps, Help, Chat, Bulletin, Logbook, Status) smoke-tested 200 via
`php -S` with zero PHP fatal/parse errors; both locales and the theme
switcher's five options confirmed rendering. Merge/deploy and live
re-verification (including installing the updated OLED daemon) to be
recorded separately once completed, per the same operator-gated
workflow round 7 used.

**Closing this out (2026-09-03): round 8 WAS merged, deployed, and its
NTP fix applied, with full post-merge live re-verification, in the
same session.** The operator ran the same operator-gated sequence
round 7 used, from the primary checkout: `git merge --ff-only
worktree-round8` (`7fad203` -> `149acac`, no divergence, no
conflicts), `sudo /usr/local/bin/piratebox_deploy.sh`, then installed
the updated OLED daemon (`sudo install` + `systemctl restart
piratebox-oled.service`). Separately, the operator applied round 8's
own NTP diagnosis: `sudo sed -i` correcting `/etc/systemd/
timesyncd.conf`'s malformed `NTP=` line, then `systemctl restart
systemd-timesyncd`.

A follow-up session then independently verified all of it rather than
trusting the operator's report at face value:
- **Provenance**: live `/var/www/html/includes/VERSION` reads
  `149acaca4acf706911a0e6a215fb5de2f3bbc73b`, matching `main`'s `HEAD`
  exactly.
- **Zero deployment drift**: byte-compared every round-8 changed file
  (styles.css, scripts.js, index.php, help.php, navbar.php, theme.php,
  both i18n dictionaries, both computing data files, catalog.json,
  search-index.json) between the repo and its live path - all
  identical.
- **NTP fix confirmed live, not just reported**: `timedatectl status`
  now reads `System clock synchronized: yes`; `/etc/systemd/
  timesyncd.conf`'s `NTP=` line now reads the corrected
  `time.cloudflare.com` (no more duplication);
  `/run/piratebox/status.json`'s `time_source.ntp_synchronized` is now
  `true` - exactly the "zero PirateBox code changes needed" result
  round 8's diagnosis predicted. `rtc_detected` remains honestly
  `false` - no hardware RTC exists or is claimed anywhere.
- **OLED**: `/usr/local/bin/piratebox_oled_daemon.py` confirmed
  byte-identical to the repo's round-8 copy; journal shows a clean
  restart with no errors/warnings/tracebacks since install.
  `personality_allowed()` was re-run against this Pi's own real,
  current `status.json` (imported directly from the live installed
  file, not a copy) and still correctly returns `False` - personality
  mode remains suppressed under the real, unchanged `0x50005`
  undervoltage condition. The Health page's boxed warning was
  confirmed to actually render against that same live data. The
  operator separately, physically observed the new OLED display and
  reported the redesign "looks really cool" - real-hardware visual
  acceptance, not just a code-level check.
- **Landing page, themes, i18n**: `/`'s "Two Ways to Use This
  PirateBox" section, its Connect & Share / Explore & Reference cards
  and links, all five theme `<option>`s, the Spanish landing section
  (`?lang=es`), and the new Help page trust item all confirmed
  rendering via the real nginx/php-fpm stack (not just `php -S`).
- **All six services** (`hostapd`/`dnsmasq`/`nginx`/`php8.4-fpm`/
  `piratebox-oled.service`/`piratebox-button.service`) confirmed
  active and enabled, zero failed units. Travel Mode confirmed `OFF`
  live, matching the deploy's own "quarantine re-applied (mode: OFF)"
  report.
- Full five-suite regression re-run post-deploy: 287/287.
  `tools/check_library_catalog.py`: 40/40 - the round-8 computing
  citation upgrades were data-only (no new catalog documents), and the
  live catalog confirms exactly 40.

This closing record itself lands as one more commit on
`worktree-round8` (docs-only, no change anywhere under `var/www/html/`
- per the project's own VERSION semantics, this does not need a
redeploy, and `VERSION` correctly continues to name `149acac`, the
commit actually reflected in the live web tree, until some future real
content/code change is deployed). Once that commit is fast-forwarded
into `main` and confirmed reachable, the worktree and its branch are
safe to remove - no further live verification needed, since nothing
under `var/www/html/` changes.

## Round 9: closed post-power-outage, `9e6d9f3` on `main`

**Priority 0 - theme selector regression, root-caused and fixed:**
the operator reported real use didn't match round 8's own passing
verification: picking a theme changed the dropdown's own text but not
the page, and the choice was lost on the next page load. Root cause
(full trace in `docs/OPERATIONAL-DECISIONS.md` "Round 9: Theme
Selector Regression"): `/etc/nginx/sites-available/default` set no
`Cache-Control` on `/assets/` at all, so a browser that had visited
before round 8 could keep silently serving its OLD cached
`scripts.js`/`styles.css`. Fix: a `location ^~ /assets/` block with
`Cache-Control: no-cache`, forcing revalidation on every use. New
`tools/test_theme_system.php` (18 assertions) covers the structural
invariants a browser test would need true.

**Real-browser verification: PASSED.** One false alarm along the way
(an operator report right after this round's commit, later traced to
testing from a stale/old browser tab - not a reproducible defect; no
extra debugging work happened chasing it, since the corrective prompt
describing it was never actually sent). The operator then ran fresh
tests directly against both supported origins, `http://10.0.0.1/` and
`http://piratebox/`: selecting a theme visibly changes the page, all
five themes are visibly distinct, on both origins. Recorded here as
the actual, final confirmation this bug is fixed - the deterministic
suite established every statically-checkable precondition, but the
operator's own browser test is what proved it works.

**A genuine discrepancy - found before the outage, independently
re-confirmed after it, still open:** the operator reported running
`sudo cp etc/nginx/sites-available/default
/etc/nginx/sites-available/default`, `nginx -t` (passed), and
`systemctl reload nginx`. This was checked twice - once during the
original round-9 closure pass (byte diff + `curl`), and again from
scratch during the post-power-outage recovery below - and both times:
**the live `/etc/nginx/sites-available/default` does NOT contain round
9's `location ^~ /assets/` block.** It is byte-for-byte the pre-round-9
112-line file, not the round-9 134-line one, and `/assets/scripts.js`
serves with no `Cache-Control` header at all (confirmed via `curl -sI`
against both `http://127.0.0.1/` and `http://10.0.0.1/`). The live
file's own mtime (13:35:17 PDT) lands 8 seconds *before* this round's
`piratebox_deploy.sh` run (`VERSION` timestamp 13:35:25 PDT) - so the
`cp` step did run at roughly the right time, but whatever it copied
was not round 9's `etc/nginx/sites-available/default` content. Cause
not established (possibly a stale/wrong working directory in the
operator's manual step). **This does not call the real-browser
theme-verification result into question** - that test passed because
the underlying JS/CSS/PHP mechanism (verified by
`tools/test_theme_system.php`) was always correct; the missing header
only affects whether a *returning* visitor's cached browser picks up a
*future* deploy promptly. It does mean the specific preventive fix
this round diagnosed is **still not live**. Nginx config changes are
outside this session's sudo automation (only `piratebox_deploy.sh` and
`set_piratebox_mode.sh` are NOPASSWD) and outside general system-config
authority per `CLAUDE.md` - **this remains a genuine open operator
action**, not something to silently mark done.

**Round 9's content/code work, independently re-verified after the
outage:** `main` HEAD and `/var/www/html/includes/VERSION` both read
`9e6d9f3` - full match, no drift. Spot-checked `var/www/html/` files
(both i18n dictionaries, search-index.json, materials reference/
sources) byte-identical repo vs. live. Full five-suite regression plus
the theme suite re-run from scratch: 305/305 (55+27+162+21+22+18).
`tools/check_library_catalog.py`: 42/42. Materials and Search pages
both confirmed live 200 via the real nginx/php-fpm stack. Travel Mode
confirmed `OFF` live (`{"travel_mode": false}`).

**Post-power-outage recovery (2026-09-03, same day):** an unexpected
household power outage hit mid-write of what would have been this
same closing commit, in the `round9` worktree
(`.claude/worktrees/round9`, branch `worktree-round9`). Four git loose
objects (the commit and its tree/blob dependencies) were left as
zero-byte files on disk - `git fsck` confirmed corruption, and that
worktree's branch ref (`b4daf1c...`) is unreadable. **No round-9 code
or content was lost**: the worktree's own `HEAD` reflog cleanly ends at
`9e6d9f3`, identical to `main`'s HEAD and to the operator's own
pre-outage account of the worktree tip - the interrupted commit was
purely this closing docs entry, nothing under `var/www/html/`. Its
intended text survived as an uncommitted, uncorrupted working-tree file
(`docs/CHECKPOINTS.md` in the round9 worktree, since working-tree files
are plain files, not git objects) and was used as a starting point here
- but every substantive claim in it (the nginx discrepancy above, the
regression/catalog counts, VERSION/drift, live 200s) was independently
re-verified from scratch post-outage rather than trusted as-is, per
this project's own recovery discipline. A full recursive diff of the
round9 worktree against `main` turned up nothing else uncommitted
besides this one file. Session/services health after the resulting
cold boot: `systemctl --failed` empty; all six services (`hostapd`/
`dnsmasq`/`nginx`/`php8.4-fpm`/`piratebox-oled.service`/
`piratebox-button.service`) active and enabled; `timedatectl` reports
`System clock synchronized: yes` with NTP active (`RTC time: n/a` -
still no hardware RTC, as expected, unchanged, not touched);
`vcgencmd get_throttled` reads `0x50005`, the same known pre-existing
undervoltage condition as prior rounds - acknowledged, not attempted,
per standing instruction. With containment established (all real
round-9 commits reachable from `main`; nothing else uncommitted in the
worktree), the `round9` worktree and its branch are safe to remove via
the normal worktree-cleanup procedure.

**Do not begin Round 10 from this entry** - the live nginx discrepancy
above is a real open item for the operator, not a blocker recorded as
if it were code work still to do.

## ALFA Migration Round: production AP commissioned on the AWUS036ACM, real client validated (2026-09-03)

**`b669cca`** - the durable known-good recovery point for the ALFA as
production PirateBox AP. Full evidence chain in
`docs/OPERATIONAL-DECISIONS.md` "ALFA Migration Round"; architecture
context in `docs/EXTERNAL-AP-ARCHITECTURE-DESIGN.md` (status banner
updated to reflect this).

Operator explicitly approved commissioning the ALFA, deliberately
accepting the known-marginal power supply (the power-aware gate's own
item 6 anticipates exactly this choice) rather than waiting for the
separate multi-hour soak evidence bar, which remains genuinely open
(see below). Three real bugs were found and fixed live in previously-
staged, never-before-executed code - none in the underlying
architecture: the udev `pb-ap` rename rule's `ATTRS{}`/`DRIVERS==`
ancestor mismatch (fixed with `ENV{}` matching, confirmed live via the
kernel's own `renamed from wlan1` log line); the migration script's
fake hostapd "validation" step, which actually started a real,
unbounded, foreground hostapd and hung indefinitely on a *valid*
config (removed - the script's own post-start checks are more
meaningful anyway, now hard failures instead of warnings); and
`dhcpcd.conf`'s static `10.0.0.1/24` never being moved off `wlan0`,
which left the Pi holding that address nowhere once `wlan0` went fully
down (fixed in both the migrate and rollback scripts). A fourth,
independent gap was found during validation, not part of the staged
migration work at all: a live-only, untracked `/etc/nftables.conf` SSH-
protection rule (`iifname "wlan0" tcp dport 22 reject ...`) had been
silently broken by the interface change - the design doc had wrongly
claimed no nftables configuration existed in this project; fixed, now
tracked in the repo for the first time, rewritten as `iifname != {
"eth0", "lo" }` so it survives any future radio change without a rule
update.

**Real client validation, independently verified server-side while the
client stayed connected:** a phone associated to the open `PirateBox`
SSID on `pb-ap`, got a real DHCP lease (`10.0.0.206`, full DORA
sequence in `dnsmasq`'s log), and loaded `http://piratebox/` (the real
site, not a placeholder). Confirmed server-side: a real, authenticated,
associated station in `iw dev pb-ap station dump`; `status.json`
showing `wifi_clients: 1` and `visitor_ap: {interface: "pb-ap",
provider: "external"}`; `capability_state.php`'s live classification
correctly reading `"external AWUS036ACM (pb-ap)"`; the operator's own
visual confirmation that the OLED's NETWORK page showed the client.
`wlan0` confirmed down/idle throughout - reserved for future use, not
repurposed, not a second AP/uplink/management network. nftables
confirmed protecting SSH via the fixed rule while both Ethernet SSH
sessions stayed unaffected throughout the entire round, including
through two script hangs and a firewall reload. Zero kernel/USB/
`mt76x2u` errors; `vcgencmd get_throttled` unchanged at `0x50005` (the
same known pre-existing, ALFA-independent condition) across the whole
round.

**What this checkpoint is NOT**: the power-aware migration gate's full
evidence bar (extended multi-hour soak, *simultaneously* associated
multiple clients, sustained ordinary traffic, continuous monitoring for
new power/kernel transitions beyond the known baseline) remains **not
met** - today's validation was one client, briefly connected, mostly
idle. That is recorded as a separate, deliberately-scheduled, supervised
future round in `docs/IMPLEMENTATION-ROADMAP.md`'s ALFA row - not a
blocker on this checkpoint being a genuine, working, real-client-
validated production migration today.

Regression: not re-run this round (no PHP/test-suite-covered code
changed beyond `capability_state.php`'s already-tested provider
classifier from an earlier round, deployed but not modified here).

| Host/Management DNS Isolation Fix | `d719ef0` | (system config only - `/etc/dhcpcd.conf`, `/etc/dnsmasq.conf`, new `/etc/NetworkManager/conf.d/98-piratebox-dns-ownership.conf` - no `~/piratebox-backups/` snapshot taken, these aren't `var/www/html` content; live configs applied directly via sudo, one file at a time, each validated before the next) |

**Incident:** Claude Code running on the Pi lost API access (`curl
https://claude.ai` / `https://api.anthropic.com` failed with
`Connection refused`) even though `eth0` connectivity was fully healthy
(`ping 1.1.1.1` worked, default route via `192.168.1.1` was correct).
`getent ahostsv4` showed both hostnames resolving to `10.0.0.1` -
PirateBox's own visitor-side captive wildcard address on `pb-ap`, not a
real public IP. `/etc/resolv.conf` was found containing only
dhcpcd-generated comments, no `nameserver` lines.

**Root cause, two independent bugs that combined:** (1) dhcpcd's
`resolv.conf` hook is global, not per-interface - even though
`denyinterfaces eth0` already kept dhcpcd from managing `eth0` itself,
every dhcpcd event (a restart, a lease renewal, `pb-ap` coming up/down)
unconditionally rebuilt `/etc/resolv.conf` from dhcpcd's own DNS
knowledge, which is nothing on this box (`eth0` denied, `pb-ap`'s
static block is an AP address, not a DNS source) - silently overwriting
NetworkManager's real `eth0`-learned nameservers (`192.168.1.100`,
`1.1.1.1`) with an empty file. (2) dnsmasq answers DNS queries arriving
via loopback (`127.0.0.1`) regardless of `interface=pb-ap` - a
documented quirk, confirmed live with a raw DNS query straight at
`127.0.0.1:53` (bypassing `/etc/resolv.conf` entirely) returning
`10.0.0.1` for `claude.ai`. With `/etc/resolv.conf` empty, glibc's
resolver falls back to `127.0.0.1`, landing on dnsmasq's
`address=/#/10.0.0.1` visitor wildcard - explaining exactly how the
Pi's own host resolution reached PirateBox's captive DNS.

**Permanent fix** (the temporary manual `nameserver 192.168.1.100` /
`nameserver 1.1.1.1` lines written into `/etc/resolv.conf` during
initial recovery were explicitly NOT treated as the fix - removed by
NetworkManager's own regeneration during validation): `nohook
resolv.conf` in `/etc/dhcpcd.conf` (dhcpcd never touches
`/etc/resolv.conf` again, on any event); `except-interface=lo` in
`/etc/dnsmasq.conf` (dnsmasq never answers a loopback query again,
regardless of `/etc/resolv.conf`'s state); a new
`/etc/NetworkManager/conf.d/98-piratebox-dns-ownership.conf` setting
`rc-manager=file` (NetworkManager becomes the sole, deterministic
writer of `/etc/resolv.conf`, not an autodetected default that could
silently change behavior if `resolvconf` or `systemd-resolved` are ever
installed/enabled later for an unrelated reason). `bind-interfaces` for
dnsmasq (binding literally to `pb-ap`'s own address instead of the
default dynamic wildcard-bind-with-packet-filter) was considered for
additional hardening but deliberately not applied - live logs from the
ALFA migration round show dnsmasq starting before the ALFA adapter
enumerates, which the current dynamic-bind mode tolerates as a
non-fatal warning; `bind-interfaces` could turn that into a hard dnsmasq
start failure at boot. `except-interface=lo` alone already closes the
actual vulnerability without that boot-ordering risk.

**Live validation, both sides independently, including a full
NetworkManager+dhcpcd+dnsmasq+hostapd restart cycle** (not merely
working because of the leftover temporary manual `resolv.conf`
content - confirmed by watching NetworkManager itself regenerate the
file from its own DHCP-learned lease after a config reload, replacing
the manual content with `# Generated by NetworkManager` + the same
correct nameservers): management side - `getent ahostsv4` resolves
`claude.ai`/`api.anthropic.com` to their real public IP; `curl
https://claude.ai` and `curl https://api.anthropic.com` complete real
HTTPS handshakes (403/404 from the server, not `Connection refused`);
`eth0` SSH and the default route via `192.168.1.1` unaffected
throughout. Visitor side - `pb-ap` remains the production AP
(`hostapd`/`dnsmasq` active, `iw dev pb-ap info` shows `type AP`);
direct queries against `10.0.0.1:53` still resolve `piratebox`,
external-looking names, and captive-portal-hijack targets
(`connectivitycheck.gstatic.com`) all to `10.0.0.1` as intended;
`http://10.0.0.1/` and `http://10.0.0.1/.well-known/captive-portal`
both return `200`; the nftables SSH-from-wireless rejection rule
(`iifname != {"lo","eth0"} tcp dport 22 reject`, fixed during the ALFA
migration round) unchanged. `systemctl --failed` empty throughout; zero
new kernel/USB/`mt76x2u` errors across the entire restart cycle (one
transient `pb-ap` carrier-loss/reacquire during the hostapd restart
step was dhcpcd's normal ARP duplicate-address-detection delay,
self-healed within ~5s, not a regression).

**Project integration:** `installer_pi_zero_trixie.sh` updated so a
fresh install can't recreate this bug from day one - it never
previously excluded `wlan0`/`pb-ap` from NetworkManager or denied
`eth0` to dhcpcd, meaning a fresh install already had the ownership
conflict latent. `tools/migrate_visitor_ap_to_alfa.sh` and
`tools/rollback_visitor_ap_to_onboard.sh` (both STAGED, not installed)
gained a post-restart check verifying `/etc/resolv.conf` still has real
nameservers and host resolution hasn't started answering from
`10.0.0.1`, since both scripts restart dhcpcd - the same event class
that caused this incident.

**What this checkpoint is NOT:** a reboot was not performed to validate
persistence across a full power cycle - the operator explicitly said
not to reboot solely for ceremony, and service-level restart testing
(NetworkManager, dhcpcd, dnsmasq, hostapd, each independently and in
sequence) was judged equivalent for this fix, since the fix is
configuration-based (hooks/exclusions dhcpcd and dnsmasq read at every
start, not one-time runtime state that only a fresh boot would
exercise). If a genuine reboot-only failure mode is ever suspected, that
remains to be checked separately, with the operator's go-ahead.

| Two-QR PirateBox Onboarding Restored | `692b825` | (site/installer config only - `help.php`, `styles.css`, `installer_pi_zero_trixie.sh`, `piratebox_deploy.sh`, `.gitignore`, `README.md` - no `~/piratebox-backups/` snapshot taken; deployed via the normal `piratebox_deploy.sh` workflow, QR PNGs regenerated live via `qrencode` separately since they're gitignored generated assets, not part of the rsync payload) |

**What changed:** reversed the QR-card portion of the same-day one-QR
simplification (`7c044fd`) after the operator reviewed the deployed
one-QR Help page in person and preferred the previous two-code layout.
Full reasoning in `docs/OPERATIONAL-DECISIONS.md` "Two-QR PirateBox
Onboarding Restored" - the simplification's own entry is left intact
as history, not rewritten. Both QR cards are back in `help.php`
("JOIN PIRATEBOX" / Wi-Fi QR / "OPEN &gt; piratebox/" fallback text,
alongside "OPEN PIRATEBOX" / URL QR), `installer_pi_zero_trixie.sh`
generates both again, and `piratebox_deploy.sh`/`.gitignore` track both
filenames as generated-not-committed. The one thing kept from the
simplification, per instruction: the plain-text `OPEN > piratebox/`
fallback under the join QR, now explicitly deliberate redundancy
alongside the second QR rather than a substitute for it.

**Asset audit:** confirmed the live `qr-url.png` from before the
simplification still physically existed on disk (deploys are
additive-only, so it was never deleted when the simplification landed)
- not silently relied on. Both `qr-wifi.png` and `qr-url.png` were
regenerated fresh live with the installer's exact `qrencode -s 6 -m 2
"<payload>"` invocation, so the live assets are provably current, not
resting on an orphaned leftover.

**Payloads unchanged, standards-compatible:** `WIFI:T:nopass;S:PirateBox;;`
and `http://piratebox/` - no combined Wi-Fi+URL trick, no external QR
service. `piratebox/` remains the canonical printed hostname; `10.0.0.1`
stays a documented fallback only.

**Verified:** `php -l` clean on `help.php`; `bash -n` clean on
`installer_pi_zero_trixie.sh` and `piratebox_deploy.sh`; full PHP
regression suite unchanged at 313/313; `tools/check_library_catalog.py`
unchanged at 42/42 (help.php has no dedicated unit tests - confirms no
other code broke). No QR decoder is installed on this system and none
was installed without an operator go-ahead (project rule, same
standard as the original simplification round) - payload correctness
is by construction (the exact literal strings were passed directly to
`qrencode`) plus visual inspection of both regenerated codes (clean
finder patterns, high contrast, visually distinct from each other).

**Deployed and live-verified** via `piratebox_deploy.sh` (real, not
dry-run): `includes/VERSION` stamped `692b825` (this checkpoint's
commit); both QR PNGs regenerated live with the installer's exact
`qrencode` invocation (`qr-url.png`'s bytes came back byte-identical to
the pre-existing orphaned file, `qr-wifi.png` likewise matched its
prior content - confirming both were already correct, now provably
regenerated rather than merely assumed). Live checks: `http://10.0.0.1/
help.php` returns `200`; both `assets/qr-wifi.png` (364 bytes) and
`assets/qr-url.png` (321 bytes) return `200`; live markup shows exactly
two `.qr-row` cards, "JOIN PIRATEBOX"/"OPEN PIRATEBOX" labels, and the
`OPEN &gt; piratebox/` fallback intact; live `styles.css` has `.qr-label`
(not the old `.qr-join-label`); the rest of the Help page's sections
(Connection Status, Using PirateBox, What is PirateBox?, trust
statements, etc.) all still present and unaffected. No headless browser
is available on this Pi to render a pixel screenshot - not treated as a
blocker per instruction; markup/asset/layout validation stands in for
it, operator can visually confirm afterward. Unrelated-regression
sweep: `systemctl --failed` empty; `hostapd`/`dnsmasq`/`nginx`/
`php8.4-fpm`/`NetworkManager`/`dhcpcd` all active; management-side DNS
(`claude.ai` resolution, confirming the separate Host/Management DNS
Isolation Fix above is undisturbed) and the visitor captive portal
(`http://10.0.0.1/` → `200`) both still correct.

## OLED Silly Mode: expressive personality display, deployed and live-verified (2026-09-04)

**`f2b8c58`** - the durable known-good recovery point for OLED Silly
Mode. Full design/rationale in `docs/OPERATIONAL-DECISIONS.md` → "OLED
Silly Mode" (including a live-fixed pre-existing bug: `piratebox-
oled.service`'s `PrivateTmp=yes` had always hidden the real
`/tmp/piratebox/mode` from this daemon, so Emergency Mode was never
actually observable by it until this round).

A user-toggleable (`piratebox-silly {on,off,status}`, default off every
boot), substantially more expressive face/personality display state -
explicitly a display state, never a third operational mode alongside
Normal/Emergency. Mandatory priority: emergency > fault (missing/stale
status, any Core service down) > warning (the known chronic `0x50005`
undervoltage - Silly Mode still runs, with a persistent corner badge) >
ok. Replaces the earlier always-on "Personality Mode" (round 7/8, which
in practice never fired on this Pi's own chronic-undervoltage
condition) rather than keeping two unrelated personality systems.
Twelve original expressions plus an evolved pirate-flourish/quip beat;
reacts to client join/leave, idle duration, and SSH activity (a single
cheap `/proc/net/tcp` read, no session logging) - all on the existing
3s redraw cadence, no new polling.

**Tested:** `tools/test_silly_mode.py` (28 assertions, stdlib
`unittest`), full five-suite PHP regression (313/313, unaffected -
touched no PHP), `systemd-analyze verify` and a tmpfiles.d dry-run both
clean.

**Deployed and live-verified same day.** Operator ran the deploy by
hand (outside this session's sudo automation, same pattern as every
prior OLED update): the tmpfiles.d rule, the daemon, the service unit,
and the new CLI. Independently re-verified after: all four deployed
files byte-identical to the repo copies; `piratebox-oled.service`
`active (running)`, clean restart, new startup log line confirming the
new code; `/tmp/piratebox` and the bind-mount fix confirmed working in
practice - the operator ran `piratebox-silly on` and **visually
confirmed the face display on the physical OLED**, which could only
happen through the fixed private-tmp bind. Zero new `mt76`/USB/kernel
errors; `vcgencmd get_throttled` unchanged at `0x50005` (correctly the
`"warning"` tier, matching the badge the operator described seeing);
all other services, `systemctl --failed`, `http://10.0.0.1/`, and the
nftables SSH-protection rule all confirmed unaffected. Silly Mode left
**ON** at the operator's own choice.

## PirateBox Progression: persistent personality/history system, deployed and live-verified (2026-09-04)

**`b835e36`** - the durable known-good recovery point for Progression.
Full design/rationale in `docs/OPERATIONAL-DECISIONS.md` → "PirateBox
Progression" (deliberately non-spoiling - hidden achievements and exact
rare-event triggers are not summarized there or here).

Expands OLED Silly Mode into a persistent XP/level/title/achievement/
lifetime-statistics layer, in its own module (`piratebox_
progression.py`) imported by the OLED daemon behind a try/except - a
missing/broken Progression degrades to Silly Mode working exactly as
before. Runs every tick regardless of Silly Mode's own toggle (lifetime
stats are facts about the device, not about the cosmetic display);
only celebratory reveals are gated by the existing priority model
(emergency > fault > warning > ok) and queued if the display isn't in
the right branch when something unlocks. Every reward is cosmetic -
never unlocks or gates a core capability. Anti-farming
(cooldowns/daily caps) and privacy (aggregate-only client counts, no
MAC/IP/identity ever touched) both by construction. Includes a
rarity-tiered event engine (common/uncommon/rare/legendary/secret) and
a currently-empty `HARDWARE_SIGNALS` extension registry for the
DS3231/INA226/BME280/DS18B20/BH1750/RGB/GPS hardware already purchased/
planned but not commissioned.

**Tested:** `tools/test_progression.py` (52 assertions, stdlib
`unittest`), `tools/test_silly_mode.py` re-confirmed (28/28, updated
for the new unified render-spec interface), full PHP regression
(313/313, unaffected), a full `main()`-loop integration smoke test (41
ticks, fake device, zero exceptions), `systemd-analyze verify` and a
tmpfiles.d dry-run both clean.

**Deployed and live-verified same day.** Operator ran the deploy by
hand (tmpfiles.d rule, the daemon, the new progression module, the
service unit, the CLI - all via `sudo`, outside this session's
automation). Independently re-verified after: all five files
byte-identical to the repo; `piratebox-oled.service` `active
(running)` with a journal line confirming Progression actually loaded;
`/var/lib/piratebox-oled` permissions exactly as designed
(`piratebox-gpio:gpio`, 0750/0640) and confirmed on real `ext4` SD-card
storage (`/dev/mmcblk0p2`), not tmpfs - this data will survive a
reboot. Live content cross-checked byte-for-byte against the
operator's own `piratebox-silly stats` output, including a real
achievement (external radio commissioning) unlocked from genuine
already-existing state and a personality weight observed nudging from
real SSH-session detection during the verification window itself. Zero
new `mt76`/USB/kernel errors; `vcgencmd get_throttled` unchanged at the
pre-existing `0x50005`; all other Core services, `systemctl --failed`,
`http://10.0.0.1/`, and the nftables SSH-protection rule all confirmed
unaffected. Silly Mode left **ON**, Progression now live and
accumulating, at the operator's own choice.

## ESP32-S3 hardware/sensor supervisor + BH1750 migration, deployed and live-verified (2026-09-07)

**`86f256a`** - the durable known-good recovery point for the full
ESP32-S3 supervisor subsystem. Full design in `docs/ESP32-SUPERVISOR-
DESIGN.md`; full build/validation/incident record in
`docs/OPERATIONAL-DECISIONS.md` (several entries, same day).

Commissioned an ESP32-S3-N16R8 dev board as a dedicated low-level
hardware/sensor supervisor (PlatformIO/Arduino firmware, NDJSON
protocol over its "COM" port, task-watchdog-protected loop), a Pi-side
daemon (`piratebox_esp32_supervisor.py`, stable `/dev/serial/by-id/`
discovery, reconnect/staleness/reboot handling, its own cached
export), and a capability-driven registry (`temp_internal` from day
one, `bh1750` once physically migrated). Then physically migrated the
BH1750 ambient light sensor from the Pi's own I2C bus to the ESP32's
(GPIO8/9), switching `HARDWARE_SIGNALS`' `ambient_lux` over via a
drop-in replacement module (`piratebox_esp32_bh1750.py`) - the Pi's
original `piratebox_bh1750.py` is unchanged and kept for rollback
reference, but nothing imports it anymore.

Two real faults were found, diagnosed from evidence, and fixed during
this work (not glossed over - see `docs/OPERATIONAL-DECISIONS.md` for
the full account of each): (1) an electrical wiring fault during the
physical BH1750 move left the ESP32 completely unresponsive even at
the ROM bootloader level - diagnosed by ruling out USB/Pi-power causes
via direct evidence, fixed by the operator correcting the physical
wiring, board confirmed undamaged; (2) a missing `open_basedir` PHP-FPM
entry silently hid the new Environment UI section with no error -
found by comparing CLI vs. real-request rendering, fixed in the
tracked `php.ini` and guarded with a new regression test so a future
new export can't repeat it unnoticed.

**Tested:** `tools/test_esp32_supervisor_protocol.py` (29),
`tools/test_esp32_bh1750_migration.py` (7), `tools/test_esp32_
supervisor_web.php` (28), `tools/test_deploy_environment_sensors.py`
(13, one new assertion added) - all passing, plus a full project-wide
regression pass (400 Python + 418 PHP tests) with zero regressions
anywhere else in the suite.

**Deployed and live-verified**, independently confirmed by both the
operator and this session after each step: `piratebox-esp32-
supervisor.service` and the redeployed `piratebox-oled.service` both
`active (running)`; live export shows `connected: true`, `stale:
false`, `capabilities: ["temp_internal", "bh1750"]`, real fluctuating
sensor readings (not static/fake values), `malformed_lines: 0`; the
Pi's own I2C bus (`i2cdetect -y 1`) correctly shows no device at
`0x23` (migration complete on the Pi side) while OLED (`0x3c`), EEPROM
(`0x57`), and RTC (`0x68`, `UU`) remain healthy and unaffected; the
`/utility/environment/` page renders both the Ambient Light and
Hardware Supervisor sections with real live data. Zero new USB/kernel
errors across the entire round; `vcgencmd get_throttled` unchanged at
the pre-existing `0x50005` throughout - this subsystem does not touch,
and did not affect, the Pi's own separately-tracked power condition.
Requires the externally-powered USB hub in the current prototype
topology (`docs/ESP32-SUPERVISOR-DESIGN.md` §13).

## Repository migrated to a standalone canonical remote + Git LFS adopted, closeout verified (2026-09-07)

**`af031c6829508aa9b98e442915338478f39f09b4`** - the durable known-good
recovery point for the repository's new identity, coming after the
full DS18B20 five-probe implementation and physical commissioning
(`docs/OPERATIONAL-DECISIONS.md`'s DS18B20 entries, same day) and
before any hardware-awareness/integration work begins. Full story,
verification evidence, and the reasoning behind every decision:
`docs/OPERATIONAL-DECISIONS.md` → "Repository migrated off the
upstream fork network to a standalone canonical remote; Git LFS
adopted for one oversized asset".

**In one line:** `origin` is now `git@github.com:mooses1010/piratebox.git`
(canonical, pushable) instead of the read-only upstream project;
`upstream` (`teklynk/piratebox`) remains for reference only with its
push URL deliberately disabled; one oversized library PDF (Bowditch's
"American Practical Navigator", 127.68 MiB) was migrated into Git LFS
across all of `main`'s history, which intentionally rewrote every
commit hash. `CLAUDE.md`'s old "never push to origin" rule has been
corrected to match — pushing to `origin` is now the normal workflow.

**Independently re-verified as part of this checkpoint** (not just
taken from the operator's own terminal output): a fresh `git fetch
origin` shows `origin/main` byte-identical to local `main`'s HEAD;
`git lfs fsck` clean; `git lfs ls-files` shows exactly the one migrated
file; a full scan of every blob reachable from `main` found nothing
else near GitHub's 100 MB limit (next largest ~24.6 MB); every
pre-existing `worktree-*` branch confirmed still a valid ancestor of
the rewritten history (none orphaned); every commit hash referenced in
this file and in `docs/OPERATIONAL-DECISIONS.md` still resolves except
one pre-existing, already-documented casualty from an unrelated 2026
power-outage incident (not caused by this rewrite); full regression
suite (458 Python tests, 41 PHP assertions) green; no CRLF
contamination introduced anywhere in source files. One real defect was
found and fixed during verification: the Bowditch PDF's working-tree
copy had been left as a bare 134-byte LFS pointer instead of the real
file despite the LFS object being present locally - fixed
non-destructively with `git lfs checkout` (working-tree only, no
commit, no history change, `git status` still clean afterward).

The temporary 2 GB `/swapfile` created to survive `git pack-objects`
being OOM-killed during the initial large push on this 1 GB Pi was
already gone by the time of this verification pass - only the
pre-existing ~0.9 GB `zram` swap remains active. Three repo-local
(not global) Git pack settings (`pack.threads=1`,
`pack.windowMemory=20m`, `pack.packSizeLimit=50m`,
`core.compression=1`) were kept in place as a standing safeguard
against repeating the OOM on this hardware - evaluated, not blindly
carried over; see the linked entry for the reasoning.

## PirateBox-wide hardware-awareness integration, deployed and live-verified (2026-09-08)

**`dfe9be76946e9da6f352880b40e5ef07201973b5`** - the durable known-good
recovery point for the ESP32 supervisor/BH1750/DS18B20 stack no longer
being an isolated experiment: a shared sensor-health vocabulary, real
admin capability rows, a commissioned-identity model for DS18B20
probes, OLED fault-tier integration, and one new Progression
achievement. Full design: `docs/ESP32-SUPERVISOR-DESIGN.md` §21. Full
evidence/verification record: `docs/OPERATIONAL-DECISIONS.md`'s
matching entry.

**In one line:** the admin capability table, `/utility/environment/`,
the OLED's fault/warning tier, and Progression all now genuinely know
about this hardware and degrade/react sensibly - without inventing any
role-specific safety threshold, since no DS18B20 probe has a physical
role yet.

**Deployed and independently live-verified**, not just implemented:
all 7 changed/new Python files byte-identical to `/usr/local/bin/`
with correct ownership/permissions; both `piratebox-esp32-
supervisor.service` and `piratebox-oled.service` restarted with clean
journals (no exceptions) and log lines directly confirming the new
code paths executed; a real, pre-existing, unrelated deployment gap
(`StateDirectory=piratebox-esp32` present in source since the prior
phase but never actually deployed to the live systemd unit) was found
via the first live commissioning attempt failing, diagnosed, and
fixed; all five DS18B20 probes' permanent physical identities
(established by the prior phase's live warming-test correspondence)
recorded durably via `tools/ds18b20_commission.py commission`; the
admin capability classification, the Environment page (zero ROM
leakage, confirmed by grep against the live HTML response), and the
new Progression achievement (genuinely unlocked - `ds18b20_full_bus_
confirmed: true` in the daemon's own durable state, achievement count
12 -> 13 visible on the live Captain's Log page) all independently
re-checked against the real running system. Zero regressions: I2C bus
(OLED/EEPROM/RTC) unaffected, all four Core services active,
`vcgencmd get_throttled` still the same pre-existing `0x50005` (not
misrepresented as new), zero failed units throughout. 538 Python tests
(73 new) + 452 PHP assertions (21 new), full regression clean.

## Lightweight sensor history / historical graphing, deployed and live-verified (2026-09-08)

**`18e27af222c651e6251f7abfe873d3b51580e482`** - the durable known-good
recovery point for bounded sensor history and the Environment page's
new historical graphs. Full design: `docs/ESP32-SUPERVISOR-DESIGN.md`
§22. Full evidence/verification record:
`docs/OPERATIONAL-DECISIONS.md`'s matching entry.

**In one line:** PirateBox can now answer "what have the sensors been
doing over time," not just "what are they saying now" - a small,
bounded, flat-JSON, no-database time-series feature (never Grafana/
Prometheus/InfluxDB), sampled every ~5 minutes by a new timer (not a
third always-running daemon), with honest gaps and zero new sensor
polling.

**Deployed and independently live-verified**, not just implemented: a
new one-time installer (`setup_piratebox_history.sh`) installed the
sampler, its systemd timer, and the one `open_basedir` grant PHP needs
to read the new store; the timer's first real run recorded all 7
current signals (confirmed via its own journal line and by reading
each per-signal file directly - real values, not placeholders); the
Environment page's new `?history=1` endpoint returns real data for all
three graph groups with zero ROM addresses in any response (grepped);
32 KB total storage footprint after the first sample, matching the
design doc's sizing estimate; zero regressions anywhere (Core services,
ESP32 supervisor, OLED, I2C bus, the known chronic undervoltage
condition, Captain's Log's achievement count all unaffected). 588
Python tests (50 new) + 493 PHP assertions (41 new), full regression
clean.


## PHP security update: CVE-2026-109618 / CVE-2026-109619 (php2shell), deployed and live-verified (2026-10-21)

**`0e6e050`** on `main` (merge of `4ce668d`) - the durable rollback
point for the php8.4 8.4.24-1~deb13u1 -> 8.4.27-1~deb13u1 security
update (Debian DSA-6574-1, `trixie-security`). Config backups:
`~/piratebox-backups/php-cve-2026-109618-19-pre-20261021-130116/` (the
backup from the final successful run; two earlier same-day backups
from intermediate runs during this task also exist and are harmless to
keep). Full technical narrative, including the two real bugs found and
fixed in the tooling itself while validating it against the live box
(a `grep -q`/`pipefail`/SIGPIPE race in the repository check, and a
CLI-vs-FPM ini-scan-directory mismatch in the post-upgrade
verification): see `docs/OPERATIONAL-DECISIONS.md`'s matching entry.

**In one line:** two critical (CVSS v4.0 9.2 each) unauthenticated-RCE
PHP core vulnerabilities, disclosed 2026-10-21 and reachable on every
`*.php` endpoint PirateBox serves (nginx forwards all of them to FPM,
no auth required), patched via Debian's own official security channel
- no third-party PHP repository, no Debian release change, no PHP
major-version change - plus a defense-in-depth `session.upload_progress`
drop-in that costs the site nothing (the upload progress bar is
browser-side `xhr.upload.onprogress`, never PHP's session feature).

**Deployed and independently live-verified**, not just scripted: the
package upgrade touched exactly the 6 installed `php8.4-*` packages
(0 removed, 0 unrelated installs, confirmed both via the real
`apt-get` transaction and a separate live `--simulate` check in the
new test suite); all 6 of PirateBox's locally-modified `php.ini`/
`www.conf` values (`open_basedir`, `memory_limit`, the 120M/130M
upload sizing, `max_execution_time`, `max_file_uploads`) survived the
upgrade intact; `php-fpm8.4 -t` passed before the one `php8.4-fpm`
restart; `session.upload_progress.enabled=Off` was confirmed via a
real HTTP request through the live `nginx` -> FPM socket (not a CLI
re-check, which would have been fooled by SAPI ini-scan-directory
differences - see the OPERATIONAL-DECISIONS.md entry); 45/45
functional checks passed (captive portal detection for all four
platforms, landing/chat/bulletin/messages/help pages, all 16 utility
sections, 3 JSON API endpoints, the admin Basic-Auth gate staying
closed, the exact multipart-POST request shape the CVEs lived in, and
all 4 required services); `hostapd`, `dnsmasq`, the `pb-ap` visitor AP,
`piratebox-oled`, and the ESP32 supervisor were all confirmed
unaffected; `systemctl --failed` empty throughout. 36 new Python
regression tests (1 of them a live, read-only check against the real
box), full suite clean.

## Replacement Pi 3B+ + Waveshare UPS HAT (D): migration validated, UPS monitoring deployed and live-verified (2026-12-03)

**`d663ee2`** on `main` (merge of `02ec247`) - rollback point for the
UPS integration. Web tree deployed and live-verified (`VERSION` stamped
`d663ee2`, clean). Root side installed by the operator at 21:48
(`sudo ./setup_piratebox_ups.sh`; previous files backed up to
`~/piratebox-backups/ups-hat-d-pre-20261203-214803/`) and verified: all
five `/usr/local/bin` files byte-identical to the repo, `status.json`
carries the `ups` block, OLED restarted cleanly, HTTP 45/45, no failed
units. Because the battery monitor isn't answering on I2C yet, every
surface shows `UNAVAILABLE` / `UPS: NO DATA` - honestly, never a
fabricated reading. **Rollback:** copy the backup directory's files back
into `/usr/local/bin` and `systemctl restart piratebox-oled` (or just
delete `/usr/local/bin/piratebox_ups.py`: the helper then publishes
`"ups": null` and everything reverts to pre-UPS behaviour); web side,
redeploy `fcac104`'s tree. Design record:
`docs/POWER-UPS-DESIGN.md` §5-§11; decision record:
`docs/OPERATIONAL-DECISIONS.md` (2026-12-03 entry); undervoltage
findings: `docs/POWER-INTEGRITY-DIAGNOSIS.md` §14.

**Hardware migration - validated over SSH:** replacement Pi 3B+ Rev 1.3
(serial `…62a5ebf4`) boots the transferred SD card cleanly; zero failed
units; `hostapd`/`dnsmasq`/`nginx`/`php8.4-fpm`/`piratebox-oled`/
`piratebox-button`/`piratebox-esp32-supervisor` and all three timers
active; ALFA AWUS036ACM (`0e8d:7612`, mt76x2u) enumerated and renamed
`pb-ap` by its VID:PID udev rule (MAC-independent), AP up on ch 6;
ESP32 supervisor connected with all 5 DS18B20 probes reading; RTC
DS3231 present and agreeing with NTP to the second; HTTP smoke test
45/45. Nothing on the box was keyed to the old board's MACs/serial
(device ID is random by design). Two notes, neither a fault: eth0 has a
new DHCP lease (`192.168.1.94`; earlier docs show `.187`) because its
MAC changed with the board; and the kernel logged `rtc-ds1307: SET
TIME!` at boot - the DS3231's oscillator-stop flag was set at some
earlier moment (likely during the transfer), cleared by the driver, and
the time it held was correct. Worth a glance at the next reboot's
kernel log: it should not recur.

**Power, measured (details `docs/POWER-INTEGRITY-DIAGNOSIS.md` §14):**
`get_throttled` stayed `0x0` - sticky undervoltage bit never latched -
across ~45 min on battery alone, the operator plugging a charger into
the HAT's USB-C (~21:48-21:50; no reboot, AP/ESP32/SSH unaffected), and
then a 5-min 4-core 100% CPU load, which only set the soft temperature
limit (60 °C, 1400 -> 1200 MHz). Steps 1-2 and 4-6 of the procedure
below have therefore effectively been seen once already, but without
UPS telemetry; the procedure is still needed once the monitor answers,
mainly for the calibration check.

### Operator-assisted test procedure (do NOT run without coordinating)

Prerequisite: the battery monitor answers -
`python3 /usr/local/bin/piratebox_ups.py` prints a voltage (if not,
do `docs/POWER-UPS-DESIGN.md` §10's physical checks first). Then, from
an SSH session on **eth0** (the wired link stays up on battery - the
switch/router are on their own power), with a phone joined to
`PirateBox`:

**0. Baseline, on external power (~2 min).**
```
vcgencmd get_throttled
python3 /usr/local/bin/piratebox_ups.py
python3 -c "import json;print(json.load(open('/run/piratebox/status.json'))['ups'])"
```
Expect: `throttled=0x0`; flow `charging` or `idle`; source `external`.
Note the voltage and the current.

**1. Disconnect external power at the UPS HAT's USB-C only.** Leave the
USB hub's own adapter plugged in for this first run, so only the UPS
transition is being tested. Start a watcher first, in its own SSH
window:
```
while :; do date +%T; vcgencmd get_throttled; python3 /usr/local/bin/piratebox_ups.py | sed -n 3,5p; sleep 5; done
```

**2. Confirm uninterrupted operation (watch ~5-10 min).** SSH session
must not drop; `uptime` must not reset. Within ~1 min the watcher
should show flow `discharging`, and within ~60 s of that,
`status.json`'s `ups.inferred.power_source` = `battery` and an
`on_battery` event in `data/device-history.json`.

**Calibration check (settles the two unverified flags):** *(2026-12-03
round 4: prefer the differential USB-load reference in
`docs/POWER-UPS-DESIGN.md` §10d step 2. The band below is only a
plausibility check.)* with Wi-Fi up
and the phone connected, battery-side power should be roughly
**2.5-5 W** (~0.7-1.3 A at 3.7-3.9 V).
- About 1/5 of that (~0.15-0.25 A) -> the shunt is really 0.01 Ω, not
  0.05 Ω: set `SHUNT_OHMS = 0.01` in `piratebox_ups.py`.
- Current **positive** while discharging -> sign inverted: flip the sign
  in `interpret_registers()`.
- If it looks right: set `SHUNT_SCALE_VERIFIED` and
  `SIGN_CONVENTION_VERIFIED` to `True`. (Runtime estimates then appear
  automatically.)

**3. Check services while on battery.**
- Phone: still associated; `http://piratebox/` loads (captive portal
  path); upload page loads.
- `tools/verify_piratebox_http.sh` -> 45/45.
- OLED: Health page shows `UPS x.xxV ~NN% ON BAT`; a BATTERY glance page
  appears more often.
- ESP32: `python3 tools/diagnose_esp32_supervisor.py` -> CONNECTED.
- `vcgencmd get_throttled` -> record the value.

**4. Reconnect USB-C.** Within ~1 min: flow `charging` (or `idle` if
full), `external_power_restored` event, SSH still up, no reboot.

**5. Confirm charging and stability (~5 min).** Current positive (into
the battery) and roughly steady; `systemctl --failed` empty;
`journalctl -k --since "-15 min" | grep -iE "voltage|usb .*(disconnect|reset)"`
empty.

**6. Flags.** `vcgencmd get_throttled` should still be `0x0`. Any
non-zero value: record it with the timestamp from the watcher - bit 16
(`0x10000`) set means undervoltage happened during a transition.

**Optional second run - the realistic outage:** repeat 1-5 but also
unplug the **USB hub's adapter**. This tells whether the ESP32 stays up
when the hub loses its own supply (it may reset or drop - that's what
this run is for; the supervisor's staleness handling reports it
honestly either way).

Stop immediately and reconnect power if: SSH drops, the OLED goes
blank, or the watcher shows voltage below 3.5 V.

## UPS HAT (D) round 4: OLED/RTC reconnected, full hardware configuration validated (2026-12-03)

**No code or configuration deployed** - documentation plus one new
read-only tool (`tools/monitor_power_stability.py` + its test). The
live code rollback point stays **`d663ee2`** (entry above). The live web
tree is unchanged since then: `VERSION` `d663ee2`, and every commit
after it touches only `docs/` and `tools/`.

**State recorded (boot of 22:58:34 PST):** operator reconnected the
OLED/RTC distribution board (HAT untouched). `i2cdetect -y 1`: 0x2d,
0x3c, 0x43, 0x57, 0x68 `UU`. 5-min run (150 samples, 2 s):
`get_throttled` `0x0` throughout, 0 kernel undervoltage events, INA219
150/150 ok, `status.json` `AVAILABLE` 150/150, battery 3.59-3.65 V
charging, RTC reads 150/150, USB tree unchanged. ESP32 CONNECTED (5/5
probes), HTTP 45/45, `systemctl --failed` empty, OLED daemon no errors.
UPS surfaces (status page/JSON/CSV, history, admin data, OLED Health +
BATTERY) verified, current still marked unverified, runtime withheld.
One RTC note: `SET TIME!` at boot with correct time
(`docs/RTC-TIME-READINESS-DESIGN.md` §13).

**Next:** `docs/POWER-UPS-DESIGN.md` §10d - operator-assisted Wi-Fi load
test, then this file's on-battery procedure above with the §10d
differential calibration reference, then a supervised endurance run.

## Homepage power indicator, deployed and live-verified (2026-12-03)

**`145fa67`** on `main` (merge of `7c0e6ae`), with a wording follow-up
merged on top (see `git log`). **Rollback point** for the indicator:
the pre-deploy copies of the three changed live files are in
`~/piratebox-backups/home-power-indicator-pre-20261203-231857/`. Copy
`public/index.php` and `public/assets/{scripts.js,styles.css}` back into
`/var/www/html/public/`. The new `includes/home_power.php` is then
unused and harmless (the deploy is additive-only), or redeploy
`6e567f5`'s tree.

**Verified live:** repo vs `/var/www/html` diff clean; `VERSION`
stamped by the deploy. `/?fetch=power` returns 200 JSON with
`Cache-Control: no-store`. The homepage shows "External power · Battery
charging · ~33%" from live UPS data. Emergency Mode was switched on
briefly with the granted `set_piratebox_mode.sh`: the indicator renders
above the emergency hero, then the box was set back to `normal`
(confirmed). HTTP smoke test 45/45. Full regression suite clean (PHP +
Python, including the new `tools/test_home_power.php`, which covers
every state: charging, battery, low, critical, full, uncertain,
unreliable, unavailable, stale). No screenshots - no browser on the Pi.
Design: `docs/POWER-UPS-DESIGN.md` §12.

## Low-battery graceful shutdown: web side deployed, root side awaiting operator install (2026-12-03)

**State:** code merged to `main`. The web side (homepage/Stats/admin
awareness) is deployed and falls back honestly while the root side
isn't installed: the admin card says "Status unknown (protection not
reporting)". The root side - `piratebox_ups.py`,
`piratebox_ups_shutdown.py`, `piratebox_oled_daemon.py`,
`set_piratebox_ups_autoshutdown.sh` and the config - needs the
operator's `sudo ./setup_piratebox_ups.sh`. **Protection is NOT armed**
until §13a of `docs/POWER-UPS-DESIGN.md` is done and mode is set to
`enabled`.

**Rollback:** `sudo set_piratebox_ups_autoshutdown.sh disabled`
(immediate, no restart needed). Full: restore the files the installer
backs up to `~/piratebox-backups/ups-hat-d-pre-<timestamp>/` and
`systemctl restart piratebox-oled`. Without `piratebox_ups_shutdown.py`,
`piratebox_ups.py` publishes `autoshutdown.state = "error"` and acts on
nothing.

## Low-battery shutdown: real test-shutdown passed, on-battery check stopped early (2026-12-03/04)

**State:** the root side is installed, mode **`dry-run`** (not enabled),
and §13a steps 1-3 are done. Details: `docs/POWER-UPS-DESIGN.md` §13b.
- **Test shutdown (23:41:04):** the real poweroff ran and recovery by
  HAT off/on worked. Clean as far as retained evidence shows (the
  journal is volatile, so it is not a log): no ext4 journal replay,
  ext4 `errors_count` 0, `fsck.fat` clean, timesyncd clock saved at
  23:41:08, nothing left pending.
- **Post-reboot (boot 23:42:50):** all five I2C devices, UPS
  `AVAILABLE`, `0x0`, no failed units, HTTP 45/45, ALFA AP up.
- **On battery:** stopped after 68 s (23:49:24-23:50:32) at the 3.50 V
  low-warning stop rule. The loaded voltage was 3.50-3.54 V, and the
  homepage showed "~12 %" (vs "~45 %" while charging). The transition,
  flow detection, dry-run `monitoring` and the reconnect back to
  `armed` all behaved correctly. 480/480 samples `0x0` and UPS-ok.

**Not ready to enable:** the pack must be charged and step 4 repeated
for the full 10 min first.

**Also found + fixed in code:** ESP32 identity stayed empty after a
Pi-only reboot (ESP32-SUPERVISOR-DESIGN.md §25), so the supervisor now
retries `get_info`. The fix is on `main` and **not yet installed**: it
needs `sudo ./setup_piratebox_esp32_supervisor.sh`. RTC `SET TIME!`
recurred without handling, time still correct
(RTC-TIME-READINESS-DESIGN.md §13a). Next: coin-cell voltage.

**Rollback:** unchanged from the previous entry
(`sudo set_piratebox_ups_autoshutdown.sh disabled`). ESP32 daemon:
reinstall from the previous commit (`301933d`), the only daemon file
changed.

## End of session 2026-12-03/04: state at 00:15 PST and where to start next

**Live state (read-only check, boot 23:42:50, up ~30 min):**
- `main` = `origin/main` (this commit). Web `VERSION` `301933d`: later
  commits change only docs and the ESP32 daemon; the daemon is installed
  separately and matches the repo.
- **UPS:** `AVAILABLE`; 3.736 V; +0.16 A charging (unverified scale);
  source `external`; alert `normal`.
- **Charge estimate:** "~46-47 %" is the charging-voltage estimate,
  which reads high. Under load the same pack showed ~12 % at 23:50.
- **Autoshutdown:** **`dry-run` / `armed`**, not enabled.
- **Power and buses:** `get_throttled` `0x0`, 0 kernel undervoltage
  lines; I2C 0x2d/0x3c/0x43/0x57/0x68; USB 7 devices, no disconnects
  this boot.
- **Services:** HTTP + captive portal 45/45, `pb-ap` AP on channel 6,
  status JSON API 200. Homepage reads "External power · Battery charging".
- **Daemons:** OLED and ESP32 supervisor active (identity restored,
  5/5 probes + BH1750), 0 failed units; NTP synced, RTC detected.

**Charging trend (history store, 5 min):**
- 22:52 3.616 V → 23:40 3.708 V: about +0.1 V/h while charging at
  0.13-0.20 A.
- After the 68 s battery dip (3.512 V at 23:49): 23:54 3.732 →
  00:09 3.736 V, flat.
- If the shunt scale (0.05 Ω) is right, 0.15-0.2 A into a 10.6 Ah pack
  is roughly a 2-3 day full charge. If it is the vendor's 0.01 Ω, it is
  5x that current, roughly overnight. **This is unresolved until
  calibration.** Don't expect "full" by morning.
- No charging abnormality seen: no undervoltage, no read errors, smooth
  voltage rise. A slow-but-normal charge and a current-limited charge
  look the same with the data available.

**Temperatures:**
- DS18B20 Probes 1-5 at 26.0-26.9 °C, stable over their history; ESP32
  die 36-40 °C; Pi SoC 45 °C.
- **No battery temperature is measured.** The HAT has no cell
  thermistor readout (POWER-UPS-DESIGN.md §9), and no probe is on the
  cells. The probe readings are enclosure/ambient temperatures and do
  **not** establish that the cells are at a safe temperature while
  charging. A probe on the cells is the fix (§8).

**What was done today (details in the entries above and the linked docs):**

| Item | Status | Where |
|---|---|---|
| Replacement Pi 3B+ installed, migrated | done, live-verified | entry "Replacement Pi 3B+ + Waveshare UPS HAT (D)" |
| Waveshare UPS HAT (D) + 2x 53G (1S2P) | installed | POWER-UPS-DESIGN.md §5-§6 |
| Pogo-pin troubleshooting (rounds 2-3) | recovered by cleaning + reseat | POWER-UPS-DESIGN.md §10a-§10b |
| Shared I2C bus, all 5 devices (round 4) | validated, 150/150 | POWER-UPS-DESIGN.md §10c |
| Undervoltage | `0x0` since round 3; cause unattributed, Wi-Fi load-step test pending | POWER-INTEGRITY-DIAGNOSIS.md §14-§17 |
| UPS telemetry, history, OLED, Stats/admin | implemented + deployed + live-verified; current scale/sign **unverified** | POWER-UPS-DESIGN.md §7, §9 |
| Homepage power indicator | deployed + live-verified | POWER-UPS-DESIGN.md §12 |
| Graceful low-battery shutdown | implemented, 41 unit tests (**simulated** low-battery only); real poweroff path **physically** validated by `test-shutdown`; **not enabled** (dry-run) | §13, §13b |
| Battery transition test | **shortened, 68 s**: transitions/flow/monitoring correct; pack at ~12 % loaded | §13b |
| ESP32 identity recovery fix | installed + verified (retry path unit-tested only) | ESP32-SUPERVISOR-DESIGN.md §25 |
| RTC `SET TIME!` recurrence | open: time kept; OSF flag unreadable via `hwclock` | RTC-TIME-READINESS-DESIGN.md §13a |

**Never done (do not describe as done):** real low-battery shutdown under
physical discharge, current calibration, measured capacity/runtime,
UPS hardware output cutoff, automatic restart on power return.

**Tomorrow, in order:**
1. **Establish reality** (CLAUDE.md §1), then review the overnight
   charging history: `/var/lib/piratebox-history/ups_battery_{voltage,current}.json`
   (5-min raw tier), plus `get_throttled`, `dmesg | grep -i voltage` and
   UPS read errors over the whole night.
2. **Has charging terminated?** Look for constant-voltage behavior near
   ~4.1-4.2 V and the current tapering to near zero. Until the shunt
   scale is known, judge it by voltage plateau + current *trend*, not
   absolute amps. If it is still rising slowly, keep charging; don't
   test on a partial pack.
3. **Repeat §13a step 4** (supervised 10 min on battery, dry-run,
   `tools/monitor_power_stability.py` + the 30 s sampler used tonight).
   Stop rule unchanged: approaching 3.50 V or anything unexpected.
4. **Operator decision on enabling** (§13a step 5) only after step 3
   passes. It stays an explicit operator confirmation.
5. **Current calibration:** the differential 0.5 A load-tester method in
   POWER-UPS-DESIGN.md §10d step 2. Code flags change only after a clear
   result, with operator approval.
6. **Capacity/runtime:** supervised endurance run (§10d step 6), stopping
   at the first debounced LOW or 3.5 V. Replace the generic curve only
   from measured data.
7. **UPS hardware output cutoff + automatic restart:** investigation only.
   This involves the undocumented MCU auto-restore write and needs an
   operator decision plus a new narrow sudoers grant (§8, §10d step 7).
   No register writes without that.
8. **RTC:** measure the CR2032 on the module and check its seating.
   Separately, decide whether a forced read-only `i2cget -f -y 1 0x68
   0x0f` (status register; the driver owns 0x68) is acceptable to read
   OSF directly. Note the driver clears OSF at probe, so after boot it
   will read 0 anyway. The boot-time `SET TIME!` line is the only OSF
   evidence this kernel driver exposes.
9. **Optional:** a probe on the cells, for real battery temperature
   (item above); and making the journal persistent (decision log
   2026-12-04: more SD writes, a system-config change, operator's call).

## Morning 2026-12-04: assessment, charging investigation, battery test deferred

**No code or configuration deployed.** One repo-only tool fix:
`tools/diagnose_rtc_ds3231.sh` now reports OSF from the driver's probe
log. It is run by hand, not installed anywhere. The live rollback
points are unchanged (entries above). Web `VERSION` is still `301933d`.

**What actually happened overnight (POWER-UPS-DESIGN.md §13c):** an
orderly shutdown at ~00:17:05, right after the end-of-session
checkpoint. Then **off until 10:07:33**, with the hub supply off too
(ESP32 power-on reset). **Operator-confirmed: deliberate shutdown and
charging power disconnected overnight, so there was no overnight
charge. This is expected, not a charging fault.** Battery
3.748 V → 3.756 V (both while charging). Uptime at assessment: 5 min.

**Health at 10:12-10:19 (all pass):** `0x0`, 0 undervoltage lines; I2C
5/5; USB 7 devices unchanged; ESP32 CONNECTED with identity, BH1750 and
5/5 probes (25.8-26.1 °C), die 38.5 °C; Pi 45 °C; OLED ok; AP ch 6;
HTTP 45/45; homepage "External power · Battery charging · ~51 %"; 0
failed units; autoshutdown `dry-run`/`armed`. RTC `SET TIME!` again,
time kept (−0.39 s).

**Battery now:** 3.76 V charging, +0.17-0.20 A derived (0.05 Ω scale,
unverified); estimate "~50-51 %" is the charging-voltage reading and
reads high. By last night's loaded behaviour the real state is
probably **~15-25 %**. Not terminated; not tapering.

**Measured this morning:** a 60 s CPU load step cut the derived charge
current from +0.178 to +0.056 A, and it fully recovered afterwards.
System load comes straight out of the charge current.

**Shunt 0.01 vs 0.05 Ω:** power balance, path resistance and voltage-rise
rate all point to **0.01 Ω** (real currents ~5x the displayed values).
This is not settled and **calibration is unchanged.** It still needs
§10d step 2 (0.5 A load tester) or a marking check on R20/R21.

**Battery test (§13a step 4): deferred**, the pack is at last night's
state. Rerun at **≥ ~3.95 V charging**. Keep the box up and on USB-C
meanwhile: the 5-min history store is now the charging log.

**Open, carried forward:** ESP32 `get_info` retry still not exercised
live (both ends were power-cycled this time, so identity came normally).
Coin cell measurement. Current calibration. Endurance run. Output
cutoff/auto-restart (investigation only). Cell-temperature probe.

**Operator decisions (2026-12-04, late morning):** USB-C charging
reconnected. Wait for sufficient charge before §13a step 4. Autoshutdown
stays **`dry-run`** until then. Calibration stays **unmodified** until
physically verified (§10d step 2 or the R20/R21 marking). All services
run normally, and the existing history store records charging progress. No
further stress tests, reboots or hardware changes for now.

## Afternoon 2026-12-04: maps finalised, five themes, FieldSync foundation (deployed web; service not yet installed)

**Recovered from the disconnected session:** the box had OOM-rebooted at
~14:10 during the map fetch (three ~20 MP decodes in parallel). No fetch or
monitor processes were running afterwards. One unmerged commit (OOM fix)
was merged; 655 fetched maps were in state but only 416 catalogued.

**Live rollback points (all deployed + pushed):**
- `0a169d9` Map Library finalised: 678 maps, 851 MB, catalog + missing-file
  handling. Backup: `~/piratebox-backups/maplib-final-pre-20261204-143734/`.
- `6acbce8` five specialty themes. Backup: `~/piratebox-backups/themes2-pre-*`.
- FieldSync web merge (this entry): Situation Room, homepage chip, admin
  page. Backup: `~/piratebox-backups/fieldsync-web-pre-*`.

**Not live yet (operator sudo):** `sudo ./setup_piratebox_fieldsync.sh`
(account, service, open_basedir). Field firewall profile is written and
namespace-tested only (`tools/fieldsync_firewall_apply.sh`, 120 s rollback).
Installed deploy script still lacks the new `data/fieldsync/`, `data/mesh/`
excludes (nothing tracked there, so safe meanwhile).

## Late afternoon 2026-12-04: Mesh Communications foundation + OLED FieldSync (web deployed)

- `227326b` (merge) deployed: `/mesh/`, `/admin/mesh.php`, utility-index
  cards for Situation Room and Mesh, mesh CSS, i18n. Backup:
  `~/piratebox-backups/mesh-web-pre-*`. Regression: 0 failing suites.
- Not live yet (operator sudo): `sudo ./setup_piratebox_mesh.sh`,
  `sudo ./setup_piratebox_fieldsync.sh`, `sudo bash tools/update_progression.sh`
  (OLED FieldSync page + achievements).
- Mesh validated only against simulated radios; no RF transmitted.

## 2026-12-05 stabilisation session (software deployed; daemon installs pending)

- `d9bf01c` merged + deployed + pushed: ESP32 supervisor fallback removed
  (exact bridge only, exclusive open); mesh serial open made reset-safe,
  exclusive, MeshCore channels; FieldSync probe reads /proc + ioctl (live
  bug: `ip` exec stalled under SD I/O → false "no address" for 2 min);
  units use best-effort IO prio 7. Regression: 0 failing suites.
- Verified live: all repo-managed files in /usr/local/bin and units match
  the repo except the three daemons fixed today (pending installs) and the
  deploy script (new data/fieldsync, data/mesh excludes). Home trust
  processed 15:40 and persistent (status trusted "Home", trust word
  "trusted"). "Word from Shore" achievement unlocked 15:39:29. ESP32
  supervisor, 5 DS18B20 + BH1750 + internal temp, RTC (detected, NTP
  synced), UPS telemetry all fresh. throttled 0x0. Only OOM this boot: the
  14:34 map fetch (no reboot).
- Battery readiness: NOT ready. 4.14 V, +0.12 A as calibrated (0.05 Ω),
  rising ~0.02 V/h. Integrated charge over covered samples = 1.07 Ah at
  0.05 Ω vs 5.35 Ah at 0.01 Ω; a 3.60→4.14 V rise on a 2P 53G pack needs
  several Ah, which favours 0.01 Ω (current likely ~5x higher than shown).
  Evidence only - calibration unchanged.
- Next physical tests: docs/FIELD-VALIDATION-PLAN.md §0 (installs), §1
  (Ethernet), §2 (mesh radio, receive only).

## 2026-12-04 16:05-16:09 supervised Ethernet unplug/replug (physical test 1)

- PASS: offline detection, cached homepage/Situation Room served
  throughout, OLED states observed by operator, recovery to `internet`
  2 s after DHCP. Details: docs/FIELD-VALIDATION-PLAN.md §1 result.
- Bug found + fixed (`11472ef`): trusted home network reported untrusted
  for up to 5 min after replug (gateway MAC not yet in ARP cache).
  Pending: operator reinstall of FieldSync, then a short repeat of test 1.
- Open: operator's Android phone (Galaxy, Android 17) associated and got
  DHCP but none of its browser requests reached nginx. Next check: phone
  with mobile data off (or tap "Sign in to network"), type
  `http://10.0.0.1/` in full.

## 2026-12-04 16:21 replug trust, second fix (`7f37e9d`, deployed web; FieldSync reinstall pending)

- Operator's 2nd unplug/replug (16:17:32-16:18:47) with `11472ef` installed
  still came back untrusted: on this LAN the internet checks use IPv6 and
  DNS goes to 192.168.1.100, so nothing resolved the IPv4 gateway's MAC.
  Probe now nudges ARP (one empty UDP datagram to gateway:9) and re-reads.
- Phone access issue: operator traced it to a browser permission on the
  phone; resolved, not a PirateBox fault.
- Found from the phone's log lines: shared `assets/scripts.js` unread-badge
  polls used relative URLs -> 404 on every page outside `/` (pre-existing
  since 2026-02-12). Fixed and deployed; `/chat.php?fetch=1` = 200 JSON.

## 2026-12-04 16:23-16:25 replug retest with `7f37e9d` installed - PASS

- Unplug 16:23:43 -> `no_link`, chip "Offline" by 16:23:53. Replug had a
  contact bounce (link up 16:25:04, down, up 16:25:08); DHCP lease
  16:25:09; **`internet (trusted: Home)` 16:25:13** - 4 s, versus up to
  5 min before the fix. Homepage and /situation/ HTTP 200 on every 2 s
  sample. Log: ~/piratebox-field-tests/replug-20261204-162304.log.
- Physical test 1 (Ethernet offline/recovery + home trust) is complete.
  Next: FIELD-VALIDATION-PLAN §2 (mesh radio, receive only).

## 2026-12-04 16:42-16:53 first supervised battery run (10 min, normal load) - PASS with findings

- 4.177 V charging -> 4.008 V on unplug -> 3.996 V after 10 min. Raw
  shunt +13.5 mV: 1.08 W at 0.05 Ω vs 5.39 W at 0.01 Ω; all evidence
  points to 0.01 Ω (calibration unchanged; load-tester check still owed).
  Sign convention behaved as predicted.
- 7 brief Pi undervoltage events on battery (8 in 27 min on external
  earlier); 3 isolated INA219 no-ACKs (one at charger reconnect). No
  service/USB/ESP32 disruption; temps flat; autoshutdown dry-run only.
- Details: docs/POWER-UPS-DESIGN.md §10e. Recorder: tools/battery_test_logger.py.

## 2026-12-04 ~17:25 Live Display deployed

- `/display/` (12 screens, 7 profiles), Utility card, Situation Room link.
  tools/test_live_display.php 48/48; regression 0 failing; HTTP smoke OK;
  live payload privacy scan clean. Visual browser check pending (operator).
- Still deferred and unchanged: mesh radio receive-only test
  (FIELD-VALIDATION-PLAN §2), UPS shunt/calibration check, undervoltage
  investigation, auto-shutdown activation (dry-run), field firewall
  supervised test, cell temperature probe, RTC oscillator-stop check.

## 2026-12-04 ~17:45 Live Display second pass deployed

- Local time everywhere (FieldSync location zone fallback; homepage clock
  now PST too), units/zone prefs, hourly chart, day+night forecast,
  Natural Earth world + regional basemaps, Regional Watch, 4x2 environment
  with scaled gap-aware charts, System Health load/storage/undervoltage
  now-vs-boot, alert full-text scroll, atlas caption + historical label.
- Tests: live display 62, home clock 38, history sampler 20; regression
  0 failing. Live payload privacy scan clean.
- Operator sudo pending: setup_piratebox_history.sh (CPU/memory/load
  history), setup_piratebox_fieldsync.sh (48 h hourly + wind/humidity).
- Deferred hardware items unchanged (mesh radio, shunt calibration,
  undervoltage, auto-shutdown, power cutoff/restart, cell probe, RTC
  oscillator, field firewall).

## 2026-12-04 ~18:30 Live Display third pass, homepage card, Christmas Harbor, project review

- Deployed (merge after `1c71293`): Live Display polish (clock date
  rollover, hourly scales + 0-100 % rain band with n/a, forecast parts,
  NWS alert sections, regional label collision avoidance, world date-line
  padding, news, lux floor, storage wording, uplink wording, settings);
  homepage Live Display card + Emergency link + Help entries; Christmas
  Harbor theme (seasonal group, opt-in).
- Tests: live display 71, landing layout 33, theme system 414, regression
  0 failing. Live privacy scan clean. All pages 200.
- Review recorded: docs/PROJECT-REVIEW-2026-12.md (incl. FieldSync
  Wireless Uplink design note). Stale roadmap rows corrected.
- Dev backup before deploy: ~/piratebox-backups/ld3-pre-20261204-180551
  (1.2 GB full-site copy; candidate for the retention rule).
- Deferred hardware items unchanged.

## 2026-12-04 20:30 PST - Live Display final pass, AP health, secure-admin foundation (`df085a1`)

**Deployed** (VERSION df085a1, 20:28:44): Live Display final polish
(transitions, forecast day/night, alert scope chips, regional label
placement with leaders, World Watch wrapping/event times, Captain's Log
all achievements, FieldSync wording, Visitor Wi-Fi block), Christmas
Harbor harbour art, admin Wi-Fi warning banner. Pages 200, admin 401,
display feed 46 KB / 0.17 s, privacy scan clean (no MACs, keys, network
labels). Emergency Mode switched on and off with 0 visitors connected:
homepage hero, display priority `emergency_mode`, back to normal within
the 10 s display cache. Regression: 52 suites, 0 failed.

**In repo, needs operator sudo:**
- `sudo ./setup_piratebox_ap_health.sh` - AP health in status.json
  (until then admin says "Not reported", Live Display omits the block).
- `sudo ./setup_piratebox_fieldsync.sh` - GDACS UTC fix + fail-open
  `ExecStopPost`.

**Housekeeping:** 23 worktrees and 24 branches removed after verifying
each merged or superseded (`worktree-atlas-themes-clock` 474c079,
superseded by 6483a97/7e3c1f4; reflog-recoverable). Remote `origin` had
only `main`. No tags existed. Dev backups: two empty dirs removed;
`ld3-pre-20261204-180551` marked KEEP (offline-asset copy); first
code-only snapshot `ld4-pre-20261204-202835` = 12 MB vs 1.2 GB.
Awaiting operator: slim `mesh-web-pre-20261204-152901` (~1.15 GB).

**Battery:** charge terminated ~19:57 (4.204 V, current → 0, relaxing to
4.184 V by 20:19). Undervoltage dips rose after termination (6 in ~25 min
on external power). Run 2 (30 min) ready - POWER-UPS-DESIGN §10f.

**Rollback:** `git revert -m1 df085a1` + redeploy; or restore
`~/piratebox-backups/ld4-pre-20261204-202835` (code-only - maps/library
were not touched by this deploy).

## 2026-12-04 night - Phase 5: Live Display final corrections, field firewall redesign, HTTPS admin built

**Deployed `c70a5e2`** (21:15 PST, code-only backup `p5-pre-20261204-211503`).
Live: pages 200, admin 401, display feed 0.19 s, `/admin-cert/` says HTTPS
not set up yet, privacy scan of the display feed clean, mode normal, AP
health ok (no client - not confirmed), 0 failed units. Regression: 55
suites, 0 failed.

**Verified installed from the previous phase:** AP health (`ap_health`
"ok" in status.json) and FieldSync reinstall (files match, `ExecStopPost`
present, trust `trusted`).

**Live Display (deployed, visual check pending):** Christmas scenery and
lights clear text; weather source line fits; one truthful battery source
line; Atlas rotation ranked (text pages excluded from rotation, 6 of 678);
controls no longer pinned by mouse focus. Feature-complete.

**Field firewall (repo only, NOT applied):** fail-open on FieldSync stop
removed; hold-within-cable-session / closed; SSH rate-limited for 10 min
after boot; real-packet namespace test (15 states). Supervised procedure:
NETWORK-ISOLATION-VALIDATION.md §3.

**HTTPS admin (repo + deployed web parts, nginx/certs NOT installed):**
`setup_piratebox_admin_tls.sh`, name-constrained local CA, :443 for
/admin/ only, `/admin-cert/` enrolment page, OLED ADMIN CERT page (needs
`tools/update_progression.sh`), hardened admin session cookie (admin
sessions now use `PBADMIN`; anyone signed in must reload once). Tests:
real nginx + curl (33), installer flow incl. restore (21), OLED (4),
admin channel (30).

**Undervoltage:** 33 events this boot; 15-min 1 Hz run shows no CPU-load
correlation after charge termination (POWER-UPS-DESIGN §10g).

**Rollback:** `git revert -m1 c70a5e2` + redeploy, or restore
`~/piratebox-backups/p5-pre-20261204-211503`. Nothing in nginx, nftables,
NetworkManager or SSH was changed on the box.

## 2026-12-05 afternoon - autoshutdown enabled, provisional 0.01 ohm calibration, runtime range, power journal (branch `power-cal`)

- Operator enabled automatic shutdown (`set_piratebox_ups_autoshutdown.sh enabled`); verified live: enabled, armed, dry_run false, no stale pending/trigger. 65 s pending->trigger on 2026-12-05 audited = intended 5-of-6 policy (POWER-UPS-DESIGN §14d, test RealDischarge20261205); trigger events now record their evidence.
- Calibration: provisional 0.01 ohm default (36.7 Wh integrated vs 38.5 nominal), override/revert via `/etc/piratebox/ups-calibration.conf` (`shunt_ohms=0.05`). Flow thresholds unchanged (expressed in shunt mV). History sampler records raw `ups_shunt_mv`; Environment chart converts old + new to the active calibration.
- Usable-before-shutdown % from the observed curve while discharging; runtime RANGE (never one number) after 10 min on battery at a similar load. Homepage, Stats, admin, Environment, Live Display, OLED RUNTIME page.
- Power journal (`piratebox_power_journal.py` + `piratebox-power-journal.service`): boot/orderly-stop markers, previous-boot verdict into power_events.
- Undervoltage analysis (§15), hardware cutoff plan (§17, no MCU writes), discharge baseline `docs/data/battery-discharge-2026-12-05.csv`.
- Tests: full suite 0 failed (new: test_power_journal.py, test_ups_history_merge.php, glance runtime page, ups/shutdown additions).
- **Root-side install pending:** `sudo ./setup_piratebox_ups.sh` (UPS module, shutdown module, sampler, OLED daemon+glance, journal). Until then the web side shows the live module's output (calibration fields absent -> labels fall back to "calibration unverified", no runtime).
- Rollback: `git revert` the merge; files the installer replaces are backed up under `~/piratebox-backups/ups-hat-d-pre-*`.

## 2026-12-05 evening - HTTPS guard, firewall own-check, Wi-Fi uplink software, mesh/backup review (branch `secure-uplink`)

- UPS install verified (all 9 files + journal unit match; calibration provisional 0.01; autoshutdown enabled/armed; journal first record 14:26:39; raw shunt history from 14:29). No undervoltage since 14:00 (charging, ~3.58 V).
- HTTPS: HTTP guard + `/tls-check` + admin maintenance notes (SECURE-ADMIN §10). nginx part pending `sudo ./setup_piratebox_admin_tls.sh install`.
- Firewall profile (still not applied): own home check (verified read-only against the real home network: "Home"), boot default closed, wlan0 rules; netns test all pass.
- Wi-Fi uplink: helper/inbox/units/setup script/admin page/FieldSync secondary uplink - built + tested, nothing installed (WIRELESS-UPLINK §9).
- Mesh: discovery read-only check (only the reserved ESP32 port present), tests pass; per-ecosystem notes added to FIELD-VALIDATION-PLAN §2.
- Backup `mesh-web-pre-20261204-152901`: library + maps (1.15 GB) identical by size to `ld3-pre-20261204-180551` (KEEP) and live; only 3 code files differ (in git). Not slimmed - awaiting operator approval.
- Tests: full suite 0 failed. Rollback: revert the merge; nginx via `setup_piratebox_admin_tls.sh` keeps backups.

## 2026-12-05 15:27 - seasonal default theme + homepage battery panel (`a28b454`)
- Christmas Harbor is the default every December (local midnight Dec 1 -> Jan 1, PirateBox's zone and clock; year < 2026 = clock not trusted = no seasonal default). A saved visitor choice always wins. Public site + Live Display. Tests in `test_theme_system.php`.
- The homepage power indicator is now a `<details>` panel: gauge, source, measured voltage, runtime only when published, provisional current/power, safe-shutdown state, warnings, "no battery sensor yet", link to Stats. Works without JS. Tests in `test_home_power.php`.
- Operator browser check pending: Christmas default on a device with no saved theme; panel on desktop + phone.

## 2026-12-05 16:40-19:00 - first physical mesh radio, receive only (`a4c3aad`, `62c1d44`, `2e492a8`)
- Radio: operator's Meshnology backpack, **Meshtastic 2.7.26.54e0d8d**, node "Meshtastic 180b", US / LongFast. USB: CP2102 `10c4:ea60`, serial `0001` (generic CP210x default - not unique), `/dev/ttyUSB0`, by-id `usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0`, VIA hub port `1-1.1.2.2`. ESP32 supervisor stayed reserved and was never opened.
- First cable was power-only (no USB event at all on three ports); a data cable worked.
- **Bug 1 (fixed, `a4c3aad`):** EPERM opening ttyUSB0 despite `dialout`. The unit's `DeviceAllow=char-ttyUSB` is resolved from /proc/devices at service start; usbserial was not loaded until the radio appeared. Now `/etc/modules-load.d/piratebox-mesh.conf` loads usbserial + cdc_acm at boot, the unit orders after systemd-modules-load, and the daemon explains EPERM.
- **Bug 2 (fixed, `62c1d44`):** the single `want_config` sent on open went unanswered; the daemon sat in "connecting". A standalone read-only probe sending the same frames got the full config in 4.3 s (249 frames: 200 node_info, 10 config, 16 moduleConfig, 8 channel slots, 3 live packets, 12 KB debug text). The daemon now repeats the same request every 20 s, at most 6 times. On every service start since, try 1 was missed and try 2 succeeded within ~4 s (the radio most likely resets when the port is first opened).
- **Bug 3 (fixed, `2e492a8`):** the 201 nodes from the radio's stored NodeDB looked the same as nodes actually heard. Node events now carry their source; `heard_live` (PirateBox clock) is set only for packets heard while connected; admin shows the count and a column. Meshtastic battery 101 is stored as `ext_power` and shown as "external power".
- Validated on hardware: discovery, selection, connect, identity/firmware/region/preset/channels/201 nodes in admin (operator confirmed against the phone app), unplug -> "disconnected" -> automatic reconnect (18:46:20 -> 18:46:42), visitor pages + Live Display feed expose no node IDs/names/channels/keys with default policy, website TX off throughout. PirateBox sent only want_config + heartbeat. Mesh service ~21 MB RSS, ~1% CPU.
- Not yet done: operator check that the radio's settings are unchanged after Release (plan §2 step 7); no channel marked public; no messages heard yet; MeshCore untested (no MeshCore radio).
- **Hardware incident during the test:** plugging a second (Genesys) hub into the Pi's tight USB ports at 17:31 knocked the ALFA off USB twice (auto-recovered in ~3 s each time - existing hotplug recovery worked) and **the UPS INA219 (0x43) has answered every poll with EIO since 17:32**. The OLED is on the same bus. The Pi runs normally on the charger; battery telemetry and automatic shutdown protection are unavailable (`no_data`) until fixed. Suspected mechanical (stack/pogo contact shifted while handling cables); not reseated yet - needs a coordinated look with the charger connected. **Do not run on battery until UPS telemetry is back.**

## 2026-12-05 19:00-19:35 - autonomy pass: FieldSync scheduling, mesh activity/visibility, seasonal ranges (`feba989`, `c5a3c8b`, this commit)
- **FieldSync root cause:** the due-check gate was re-armed on every 5 s tick, so automatic sync ran once per daemon run (explains no sync overnight). Fixed; profiles auto/home/field/emergency/manual; quiet routine refreshes; schedule on admin + Live Display. **Live-validated:** installed 19:25; restart session 19:25:40 (quiet, 82 KB); first periodic session **19:30:39** by itself (2 KB, all unchanged); OLED view for it = "ONLINE - AUTO SYNC" (no takeover); supply_runs unchanged (11).
- **Mesh:** activity counting + live position/telemetry parsing + visibility policy (anonymous on, identifying off) + Mesh Watch/`/mesh/`/admin. **Live:** reconnected 19:25:46 on the first try; within minutes 9 distinct nodes heard over the air vs 201 in the radio's stored list; radio reports external power, own airtime 0.97 %. Public feed shows counts only (no names/IDs/positions) with default policy. Website TX OFF.
- **Seasonal:** table is now date ranges `[theme, start MM-DD, end MM-DD)` with New-Year wrap and first-match; December behaviour unchanged (live pages still carry `data-season-theme="christmas"`).
- **UPS:** I2C failed 17:32 -> recovered by itself between 18:54 and 18:59 (after cables were moved); 3.95 V charging, auto-shutdown armed, no undervoltage since. Mechanical remount planned by the operator; no battery tests until then.
- Health 19:31: all services active, no failed units, mem avail 294 MB, swap 152 MB, CPU 48 C, throttled=0x50000 (historic only), history 916 KB, root 12 % used, clock synced. RSS: fieldsync 35 MB, mesh 21 MB, oled 30 MB.
- Tests: full suite 0 failed (fieldsync 51, oled 8, mesh 34, mesh web 57, display 100, theme 434, fieldsync web 50).

## 2026-12-05 20:15 — Mesh communications app + plug-and-play radios (`mesh-comms`)

- **Merged/deployed:** `c54d655` (web side deployed 20:05:59; daemon installed by operator 20:07). Follow-up: early-message reclassification (daemon; needs `sudo ./setup_piratebox_mesh.sh`).
- **Hardware-validated:** Automatic mode identified the Meshnology Meshtastic radio (CP2102) in 1 s, connected in 4 s; unplug detected; replug identified in 1 s and completed configuration on the 4th request (~65 s; board rebooted after answering). ESP32 supervisor never opened. LongFast auto-classified as the standard public channel from the radio's own config.
- **Not yet seen on hardware:** a real public LongFast message on `/mesh/` (no public traffic since 20:07; one non-public text was heard and correctly not shown). MeshCore: fixtures only.
- **Rollback:** `~/piratebox-backups/pre-mesh-comms-pre-20261205-200558`; revert `c54d655`; set admin mode to Off.
- Health 20:13: all services active, 0 failed units, mem avail 242 MB, swap 169 MB, CPU 47 C, throttled=0x50000 (historic), mesh RSS 23 MB. UPS 3.99 V charging, auto-shutdown armed. FieldSync home profile: 19 automatic sessions this connection, 273 KB, no retries pending.
- Tests: full suite 0 failed (mesh 48, mesh web 65, display 101, theme 434).

## 2026-12-05 20:56 — Mesh app redesign, operator map, safer discovery (`0215a98`)

- **Deployed (web):** `0215a98` at 20:56:24. `/mesh/` 8-tab redesign; `/mesh/mesh-map.js`; `/admin/mesh-map.php` (exact positions + tracks; 401 without login, refused over the open Wi-Fi unless HTTPS); `/admin/mesh-preview.php` (sample data in memory only). All pages 200, no PHP warnings.
- **Awaiting operator install (daemon):** `sudo ./setup_piratebox_mesh.sh` - fingerprint-based reconnect, Identify/approval for new devices, 3 s passive listen, extra probe-byte exclusions, 168 h activity history with not-collected hours, public message counts only, position history, internal/external label. Until then the live feed shows `link` empty and 24 h history (web side handles both).
- **Expected after install:** the backpack radio is migrated from its `radios` record to a known fingerprint and reconnects without Identify. Verify.
- **Not validated:** browser rendering (no browser tool on the Pi - operator visual review needed, desktop + phone, a few themes); a real public LongFast message (0 public messages since 20:07); MeshCore hardware.
- **Rollback:** `~/piratebox-backups/pre-mesh-ui-pre-20261205-205618`; revert `0215a98`.
- Health 20:57: 0 failed units, mem avail 288 MB, swap 220 MB, CPU 47 C, throttled=0x50000 (historic), mesh RSS 16 MB, root 12 % used; UPS 4.03 V charging, auto-shutdown armed; FieldSync home profile, 45 sessions all complete, last 20:57, no retries pending.
- Tests: full suite 0 failed (mesh daemon 52, mesh web 81).

## 2026-12-05 22:05 - UPS blinking charge LED; supervised charger replug (docs only)

- At 21:50, after about 8 h 10 min of charging from 3.36 V, charging stopped abruptly at 4.09 V without tapering, and the blue LED blinked. A charger replug at about 22:02 gave a solid LED, and charging resumed at about 0.67 A (provisional). This is likely a charger safety timer (unverified). Details are in `docs/POWER-UPS-DESIGN.md` section 18.
- The UPS I2C (INA219) dropped out for 22:01:39-22:03:53 at the unplug and recovered on its own. This is the same pogo-pin/power-path pattern as before; check it at the remount.
- Nothing was written to the MCU, and no power settings, calibration or autoshutdown settings were changed. No reboot.

## 2026-12-06 08:43 - Local Information populated and deployed (dab5332, merge 3651883)

- Regional pack `us-or-portland-metro`: 202 entries, each with a source and verified date of 2026-12-06. By category: emergency 19, medical 18, shelter 6, utilities 11, weather 3, radio 115 (99 ORRC repeaters, 8 NOAA NWR, 8 other), transport 6, community 11, preparedness 13. 39 entries have coordinates.
- Live checks:
  - `/utility/local/` returns 200 (331 KB, 55 KB gzipped).
  - Exports return 200 for HTML, CSV and JSON.
  - Search returns local entries.
  - Admin redirects to HTTPS enrolment over HTTP, as designed.
  - The basemap returns 200.
- Full suite: all suites pass, including the new test_local_info (66 checks).
- Rollback: snapshot `~/piratebox-backups/pre-local-info-pre-20261206-084253`. The deploy is additive, so remove the new files by hand if a rollback is needed.
- Browser-level visual check NOT performed; there is no browser on the Pi. This is pending operator review.

## 2026-12-06 08:57 - Mesh transmit binding deployed (web); daemon install pending

- Website submissions are bound to the connected radio. With no radio connected, nothing is queued. The daemon policy fails entries that are unbound, bound to another radio, or approved before the current connection. There is no redirection and no replay after a reconnect. Website transmission remains OFF, and nothing was sent over the air.
- The web side is deployed. The daemon side (`piratebox_mesh.py`, `piratebox_mesh_policy.py`, `piratebox_mesh_proto.py`, including the `0cb0e44` changes) needs the operator to run `sudo ./setup_piratebox_mesh.sh`. The installed daemon is still older.
- Physical radio: the Meshnology CP2102 dropped off USB at 2026-12-05 22:14:54, about 12 minutes after the charger replug. It started to re-enumerate at 22:14:55, never finished, and is still absent. No natural public LongFast text message has been observed yet.
- Health:
  - The UPS was idle and charged at 4.18 V, with autoshutdown monitoring.
  - throttled=0x50000: no undervoltage right now, but 180 kernel undervoltage events in the last 10 h, after charge termination. This is the known §15 pattern, unresolved.
  - FieldSync is completing automatic sessions about once a minute (light refreshes).
  - All core services are active. Memory available: 253 MB.
- Full suite: 0 suites failed.

## 2026-12-06 09:52 - Interface quality phase deployed (683338d, merge c70aee3)

- Deployed to the website after snapshot `~/piratebox-backups/ui-quality-pre-pre-20261206-095154`. Root causes, changes and limits are in docs/UI-FOUNDATION.md.
- Live checks:
  - HTTP 200 with no PHP warnings on: home, Emergency, Local Information, Mesh, Situation Room, Live Display, First Aid, chat, exports.
  - `/assets/mesh.js`, `/assets/mesh-map.js` and `/assets/basemap.json` return 200 over the HTTPS admin vhost. This is the fix for the blank admin map.
  - The same pages return 200 in Emergency mode; the mode was set back to normal.
- Full suite: 0 suites failed. Includes the new `tools/test_ui_foundation.php` (56 checks), plus 85 Local Information checks and 87 Mesh web checks.
- **Not visually verified:** no browser on PirateBox (operator's decision).
- **Pending operator install:** `sudo ./setup_piratebox_fieldsync.sh`. The FieldSync daemon's accounting and log change is in the repo but not installed. The web displays already read the new fields when present.
- **Health:** UPS available, 4.18 V, idle, autoshutdown monitoring. throttled=0x50000 (historical undervoltage only). No failed units. 211 MB available. The mesh daemon matches the repo. The backpack radio is not connected.

### Screenshot checklist for the operator
Desktop (about 1400 px wide) and phone, in Christmas Harbor and one other theme (Default or Wired):
1. `/utility/emergency/`: the red "If someone is in danger" box first, then the tiles. Tap "Earthquake": the topic opens. "Original source documents" is collapsed at the bottom.
2. `/utility/local/`: Quick contacts in 3 tiers. The search bar sticks without covering headings. Repeater filter/sort. Map legend checkboxes; hollow markers are approximate. The "Take this with you" cards. The back-to-top link.
3. `/mesh/`: the overview shows the status and channel cards in one row and the metric strip 3+ across. No bullets, no stray borders under card titles. Snow falls behind the cards.
4. `https://<admin>/admin/mesh-map.php`: the map draws with stored positions. Try search and the filter.
5. `/admin/mesh-preview.php`: all four scenario buttons.
6. `/admin/local-info.php`: filters and pages; edit an entry and check the phone rows (cancel without saving if you prefer). Collapsed add and import sections.
7. `/admin/fieldsync.php` and `/situation/` footer: "full syncs" vs "routine checks" (shows the new per-connection split after the FieldSync install).
8. Any page in Christmas Harbor: scroll to the bottom; the last content clears the harbour.

## 2026-12-06 - UI correction pass (see UI-FOUNDATION.md §6)
- **Live Display blank:** the global `[hidden]` rule removed the hidden ribbon from the `.ld-app` grid, and the stage fell into a zero-height row. Fixed with a scoped `[hidden]` and named grid areas.
- **Mesh layout:** `add()` returns the parent, but it was used as if it returned the child (bug predates the first pass). Fixed with `put()`, converting 53 call sites.
- Page fixes: Local Information urgency per number, chips, tiles and freshness wording; Emergency contact chips; Situation Room card height; map error states.
- `tools/test_ui_foundation.php`: 113 checks, 24 of which fail on `c18e727`.

## 2026-12-06 - Refinement phase + shared offline maps (branch geo-refine)
- Previous desktop visually reviewed checkpoint: **1cdac25**.
- Shared offline maps (OFFLINE-MAPS-DESIGN.md), the coordinate picker, Mesh metric grid and charts, Emergency 911 action and 2x2 lines, Local Information columns and wrapping, Situation Room date-paired forecast with a units note, wildfire grouping, the Mesh bridge-chip gate, and JS shadowing lint.
- Tests: `tools/test_geo.php` (new), plus additions to `test_local_info.php` and `test_mesh.py`. All structural; nothing visually verified.
- The mesh daemon change needs `sudo ./setup_piratebox_mesh.sh`.

## 2026-12-06 - Session closeout (branch closeout)
- **Fixed and live-verified:** 502 for Spanish first visits and `?lang=` links. Locale resolved once per request; `tools/test_i18n_locale.py` added.
- **Prepared, not installed:** nginx gzip drop-in (measured 29% transfer for the map packs). Needs sudo; see the roadmap §0.
- **Live crawl, no defects:** Normal (350 pages), Spanish (300), Emergency (250). Mode restored to normal.
- **Checked against the repo:** installed scripts (33) and nginx sites match. The deploy script is behind by two defensive excludes.
- 14 merged local branches deleted; no worktrees; snapshot `~/piratebox-backups/closeout-pre-pre-20261206-142859`.
- Consolidated status: IMPLEMENTATION-ROADMAP.md §0. Undervoltage trend: POWER-INTEGRITY-DIAGNOSIS.md §18.
- Not visually verified (no browser, by operator decision).

## 2026-12-10 - Dedicated mesh radio commissioned (branch radio-commission, merge 36aa87e)
- **Radio:** Heltec WiFi LoRa 32 V3, Meshtastic 2.7.26.54e0d8d, CP2102 `10c4:ea60` serial `0001` (generic) on Pi port `1-1.1.2`. Configured by the operator on the phone app. Auto-discovered and connected with no code change (MESH-DESIGN.md §19).
- **Incident:** a bad USB cable caused a reboot loop and three USB drop-outs. A charge-only replacement did not enumerate. Running on the ESP32 supervisor's cable since 19:45; stable, with no USB errors after that.
- **Fix:** a radio reboot is no longer reported as an unplug (`piratebox_mesh.py`, plus a regression test). Mesh tests: 55 OK.
- **Full suite:** 60 of 62 pass. Both failures also fail on `b224b9f`, so they are not caused by this change:
  - `test_geo.php`: a synced news headline starting "Warning:" trips the page-warning regex (data-dependent false positive).
  - `test_glance.py`: `ModuleNotFoundError: piratebox_temp_unit` (import path).
- **Pending operator install:** `sudo ./setup_piratebox_mesh.sh` (daemon fix).
- **Health:** throttled `0x50000` (one undervoltage at radio plug-in, 19:45:51). UPS 3.92 V, charging about 0.65 A. 51 °C. Mesh daemon 17.7 MB RSS, about 1.3% CPU. ESP32 supervisor offline (its cable is on the radio).

## 2026-12-10 (later) - Internal radio by verified identity; test baseline restored (merge 5aeef47)
- **Radio:** Heltec V3 `meshtastic:!e06e0dd4`, named PirateBox / PBOX by the operator, firmware 2.7.26.54e0d8d, US, LongFast, CLIENT. CP2102 `0001` on Pi port `1-1.1.2`, directly on the Pi, using the ESP32 supervisor's cable. Stable since 19:45. Reboot fix installed (daemon restarted 20:04).
- **Internal designation** is now `selection.json` `internal_radios` (identity), not the USB port. Website transmission additionally requires the verified internal radio. Old by-port marks are shown, never trusted (MESH-DESIGN.md §20).
- **Tests:** full suite **62/62**. Mesh daemon 65 tests, mesh web 108 checks, geo 78 checks, glance 57 tests.
- **Web deployed.** Pending operator steps:
  1. `sudo ./setup_piratebox_mesh.sh`
  2. *Designate this radio* on `/admin/mesh.php`. Until then the radio shows as external, and website transmission (OFF anyway) cannot use it.
- **Received:** 18 nodes heard live in the last hour (38 ever) out of 208 stored; 61 packets in 24 h; channel utilization about 3%. **No public LongFast messages received yet.**
- **Open:**
  - The ESP32 supervisor has been disconnected all boot (its cable is on the radio), so ESP32 temperature and light readings are unavailable.
  - Bluetooth name not determined: not reported over serial, and the Pi's Bluetooth is soft-blocked.
  - Throttled `0x50000`, from one undervoltage at radio plug-in.

## 2026-12-10 (night) - Several mesh radios at once (merge 1854507)
- **Implemented:**
  - Hub daemon: one engine per USB radio, max 4.
  - Per-identity history stores; single-radio history is copied to an "Earlier history" archive.
  - Collision-safe sysfs enumeration: generic serials are named `<by-id>@<port>`.
  - Status schema 3: `radios`, `primary`, de-duplicated `combined`.
  - Outbox bound to radio and exact channel (`ckey`).
  - Admin Radios table and per-radio designate; admin map merges nodes across radios.
  - Visitor radio selector / "All radios" view; Mesh Watch radio strip. All of these appear only with 2+ radios.
  - See MESH-DESIGN.md §21.
- **Tests:** full suite **63/63** (new `test_mesh_hub.py`: 20 **simulated** scenarios). Mesh engine 66 tests, mesh web 127 checks, Live Display 110 checks.
- **Web deployed** (VERSION 1854507). Pages and feeds were checked live against the still-installed single-radio daemon: `radios: []`, unchanged single-radio behaviour.
- **Pending operator step:** `sudo ./setup_piratebox_mesh.sh`. It installs `piratebox_mesh_hub.py` and the new daemon; on first start the hub copies the earlier history into the archive store.
- **Radio:** `meshtastic:!e06e0dd4` connected and internal. 14 nodes heard per hour, 148 packets in 24 h, channel use about 2%, own airtime 0.44%. **No public LongFast messages received yet.** No USB or serial errors since the 20:30 daemon start.
- **Health:** throttled `0x50000` (the one plug-in undervoltage, no new events). UPS 3.94 V, charging 0.43 A (1.7 W). 49 °C. 311 MB memory available. Daemon 24 MB RSS.
- **Not physically validated:** a second radio, MeshCore + Meshtastic, identical CP2102s, port moves. No JavaScript engine is installed on the Pi, so the new JavaScript was checked only structurally (brackets/strings) and not visually in a browser.

## 2026-12-10 (closeout) - Dedicated internal radio complete
- **Radio:** `meshtastic:!e06e0dd4`, PirateBox / PBOX, firmware 2.7.26.54e0d8d, US, LongFast. Designated internal by verified identity.
- **Daemon:** 2.0 (multi-radio hub), installed by the operator at 21:14. It created the earlier-history archive and reconnected the radio automatically. No restarts, and no USB, serial or undervoltage events since.
- **USB:** no external hubs. The Heltec is on Pi USB port `1-1.1.2` (`/dev/ttyUSB0`), the MT7612U Wi-Fi adapter on `1-1.2`. The ESP32 supervisor is intentionally disconnected.
- **Fix:** the archive is no longer treated as a second radio, and the single radio's status continues the earlier history. Web parts are deployed; the daemon part needs `sudo ./setup_piratebox_mesh.sh`.
- **Tests:** full suite **63/63**.
- **Reception:** receiving; channel use 1.6%, own airtime 0.29%. **No public LongFast messages received since commissioning.**
- **Health:** throttled `0x50000` (the plug-in event only). UPS 3.99 V, charging 0.48 A (1.9 W), autoshutdown armed. 49.9 °C, 323 MB available. Daemon 27 MB RSS, 3.3% CPU.
- **Deferred:** physical multi-radio testing, MeshCore, website TX, bridging, Bluetooth naming, USB hubs.

## 2026-12-13 - Post-enclosure USB reconnection
- **USB:** Pi → extension → Genesys hub `05e3:0610` (`1-1.1.3`). On it: Heltec CP2102 `1-1.1.3.1` (`/dev/ttyUSB0`, root:dialout), ALFA MT7612U `1-1.1.3.3` (`pb-ap`). Ethernet `1-1.1.1`. ESP32 supervisor intentionally disconnected. Hub power not verified.
- **Radio:** not opened after the move because its port-bound fingerprint (generic serial `0001`) is new; by design. Needs one operator **Identify** on `/admin/mesh.php`. Designation `meshtastic:!e06e0dd4` and the per-identity history (last packet 14:20 before the move) are intact.
- **Fix:** ESP32 supervisor idle loop no longer spins at 100% CPU while the bridge is absent. Needs `sudo ./setup_piratebox_esp32_supervisor.sh`.
- **Tests:** full suite **63/63** (supervisor tests 51 → 54; new loop test fails on the old code).
- **Health (boot 15:36):** throttled `0x0` (no undervoltage this boot), no USB disconnects/resets/errors beyond the normal MT7612U driver-load reset. AP ok on channel 6, hostapd/dnsmasq active, no failed units. UPS **on battery all boot** (discharging ~1.7-2.1 A, 6.9-8.3 W, 4.0 V, 85 %), autoshutdown enabled and monitoring. 47-48 °C, ~520 MB available.

## 2026-12-13 - Homepage Mesh entry
- **Implemented:** Mesh Communications card beside Live Display on the Normal Mode homepage (status line, optional anonymous heard-per-hour count, Receive-only); Emergency link translated. MESH-DESIGN §22.
- **Radio:** operator approved Identify at 15:59 on the new hub port; reconnected as `meshtastic:!e06e0dd4`, placement `internal`, history continued (no new store). Supervisor idle fix installed (supervisor ~0.2% CPU).
- **Tests:** full suite **63/63** (landing layout 79 checks, +~40 for the card).

## 2026-12-13 - Mesh Messages flicker fix
- **Root cause:** `mesh.js` poll asked incrementally (archive excluded) but applied the answer as full history (archive counted) → history emptied on alternate polls. Server, daemon and stored history were correct.
- **Fix:** one request kind drives both; mid-session second radio triggers a full resync; incomplete answers are ignored. MESH-DESIGN §23.
- **Tests:** full suite **63/63** (mesh web 136; the 4 new structural checks fail on the old script). Replay of the poll logic (Python port) against live production feeds: old 0/1 alternating, fixed stable. No JS engine on the Pi; not browser-executed.


## 2026-12-15 - Public mesh node list
- **Implemented:** Nodes tab and Live Display "Heard by PirateBox" for nodes heard in the last 24 h (MESH-DESIGN §24); private-view chart/empty-card layout bug fixed; hardware names; en/es. Web only: no daemon, policy-default or transmission change.
- **Switched on by the operator (2026-12-15)** and checked against the live feeds; the own radio was then removed from the list (MESH-DESIGN §24).
- **Tests:** full suite **64/64** (new `test_mesh_nodes_js.py` executes the page scripts; mesh web 140).
- **Not validated:** appearance in a real browser.


## 2026-12-16 - Progression reliability
- **Implemented:** see `docs/PROGRESSION-RELIABILITY.md`. Web and backup parts live on merge/deploy; the daemon part needs `sudo bash tools/update_progression.sh`, which rescues unsaved progress first and rolls the code back on failure.
- **Tests:** new `test_progression_reliability.py` (27). The update script was rehearsed against the old daemon in a sandbox, including a forced rollback.
- **Not validated:** the new daemon on the real OLED, a real reboot and a real low-battery shutdown.


## 2026-12-16 - Voyages, standing orders and personality
- **Implemented:** see `docs/VOYAGES-AND-ORDERS.md`. Web part live on deploy; the daemon part needs `sudo bash tools/update_progression.sh`.
- **Tests:** new `test_rpg.py` (27) and `test_rpg_web.py` (4, runs the real page and Live Display script). The new daemon ran on a copy of the live save: XP, achievements and history intact.
- **Not validated:** a real voyage, a real shutdown during one, the new scenes on the real OLED, page layout in a real browser.


## 2026-12-17 - BME280 enclosure climate and sensor recovery
- **Live:** firmware `0.3.0`, Pi modules and web pages (`be4e3fd`). See `docs/ESP32-SUPERVISOR-DESIGN.md` §26, live results in §26f.
- **Tests:** 68 of 69 files pass; new `test_bme280.py` (28) and `test_climate_web.php` (59). `test_progression_reliability.py` has 3 failures (XP total 3015 instead of 2825) that also occur on the previous `main` (`4251699`); not investigated here.
- **Rollback:** web `~/piratebox-backups/bme280-pre-pre-20261217-225818/`; firmware `0.2.0` and the previous Pi modules `~/piratebox-esp32-firmware-backups/pre-update-20261217-225240/`.
- **Not validated:** hot unplugging on real hardware, the three-hour trend, page layout in a real browser.

## 2026-12-18 - GNSS receiver (REYAX RYS352A)
- **Live:** firmware `0.4.0`, Pi modules, service unit and web pages (`4fad5c7`). Real 3D fix, PPS steady. See `docs/GNSS-DESIGN.md`, measurements in §6.
- **Tests:** all test files pass, including `test_progression_reliability.py`. New: `test_gnss.py`, `test_gnss_web.php`, `test_gnss_js.py`.
- **Rollback:** web `~/piratebox-backups/gnss-pre-pre-20261217-234837/`; firmware `0.3.0`, previous Pi modules and service unit `~/piratebox-esp32-firmware-backups/pre-update-20261217-235258/`.
- **Not validated:** firmware `0.4.1` on the board, fix loss, unplugging and real movement on hardware, the logged-in admin page, page layout in a real browser, the physical OLED page.

## 2026-12-18 - GNSS firmware 0.4.1 and operator page access
- **Live:** firmware `0.4.1`; the setup status clears from `partial` to `ok` by itself. One malformed supervisor line at startup, none after.
- **Operator confirmed by eye:** public Navigation page and the Live Display Navigation screen.
- **Fixed:** the operator page could not read the private position file because PHP's `open_basedir` did not list it. The operator ran `tools/allow_gnss_position_file.sh`; file mode stays 0640. Operator page confirmed by eye: position, offline map, motion, altitude and sky plot.
- **Rollback:** firmware `0.4.0` and modules: the newest `~/piratebox-esp32-firmware-backups/pre-update-*`; php.ini: the `.pre-gnss.*` copy beside it.
- **Not validated:** fix loss, unplugging and real movement on hardware, the physical OLED page.

## 2026-12-18 - Live Display fitting
- **Live:** web `00908e9` (only `display/display.css` and `display/display.js` changed). Account: `docs/LIVE-DISPLAY-DESIGN.md` §15.
- **Tests:** all 73 test files pass (`test_geo.php` failed once on a shadowed name, fixed and passed). New: `test_display_fit.py`. Layout checked in a temporary Chromium, removed afterwards.
- **Rollback:** `~/piratebox-backups/ld-fit-pre-pre-20261218-005532/`.
- **Not validated:** the operator's own monitor and TV; phones in landscape or with several alerts still lose content on the densest screens.

## 2026-12-18 - Voyage Computer
- **Live:** web `aba3e95`; supervisor and OLED modules from the same commit, installed by the operator with `tools/update_voyage_computer.sh`. Firmware unchanged (`0.4.1`). Account: `docs/VOYAGE-COMPUTER.md`.
- **Tests:** all 77 test files pass. New: `test_trip.py`, `test_trip_daemon.py`, `test_trip_web.php`, `test_trip_js.py`. Layout checked in a temporary Chromium, removed afterwards.
- **Verified live:** real fix, altitude steadied by pressure, 0 m counted in a minute at rest; progression kept (3060 XP, level 12, 21 achievements); public pages and feeds give no trip figures by default; private file still 0640. Supervisor uses 1.66667 % of one core and 17 MB, OLED daemon 0.716667 % and 32 MB.
- **Rollback:** services `sudo bash tools/update_voyage_computer.sh --undo /var/lib/piratebox-esp32/update-20261218-021119`; Captain's Log and OLED files in `/var/lib/piratebox-oled/update-20261218-021121/`; web `~/piratebox-backups/voyage-pre-pre-20261218-020748/`.
- **Not validated:** any real journey (distance, climb, battery and mesh figures), a trip started from the live admin page, the operator's own screens, the physical OLED trip page.

## 2026-12-18 - Live Display refinements
- **Live:** web `69b3216` (`includes/live_display.php`, `display/display.css`, `display/display.js`). Account: `docs/LIVE-DISPLAY-DESIGN.md` §17.
- **Tests:** all 77 test files pass; `test_display_fit.py` now also covers the viewing preference and alert scrolling. Layout, wheel and touch scrolling checked in a temporary Chromium, removed afterwards.
- **Verified live:** files match, pages answer, no failed services, radio name still private, no node IDs or coordinates in the display feed.
- **Rollback:** `~/piratebox-backups/ld-refine-pre-pre-20261218-031426/`.
- **Not validated:** the operator's own monitor and TV; dragging the scrollbar with a mouse (the test browser has none); Firefox and Safari.

## 2026-12-18 - Timekeeping (website; services still to be installed)
- **Live:** web only. Until the operator runs `sudo bash tools/update_timekeeping.sh`, systemd-timesyncd still keeps the clock, and the pages say so. Account: `docs/TIMEKEEPING.md`.
- **Tests:** all 81 test files pass. New: `test_clock.py`, `test_chrony_policy.py` (real chronyd without clock control; run once from an unpacked package, since chrony is not installed), `test_clock_web.php`, `test_clock_js.py`. Layout checked in a temporary Chromium, removed afterwards.
- **Rollback:** web `~/piratebox-backups/timekeeping-pre-pre-20261218-035040/`.
- **Not validated yet:** the real satellite offset, the installer, network loss, a cold boot without network, the OLED line.

## 2026-12-18 - Timekeeping services installed
- **Live:** chrony keeps the clock; systemd-timesyncd removed. Supervisor, status helper and OLED files match the repo. Web `409bd29`. Installed by the operator with `tools/update_timekeeping.sh`.
- **Verified live:** network time in use, two servers, satellites standing by and passed on, about 7 ms apart; RTC 5 ms apart; socket `0600 piratebox-gpio`; no time service offered to the network; no failed units; pages answer; admin page needs login and HTTPS; public status files hold no position; progression kept (21 achievements, level 12). `test_chrony_policy.py` passes with the installed package.
- **Rollback:** `sudo bash tools/update_timekeeping.sh --undo /var/lib/piratebox-clock/update-20261218-035532`.
- **Simulated only:** takeover by satellites and handing back, holdover, wrong or missing sources, receiver restarts, RTC-backed start, DST and midnight.
- **Accepted as complete by the operator (2026-12-18); physical checks deferred to future use:** real network loss and return, cold boot without network (RTC error at power-on), coin cell voltage and seating. OLED line not yet confirmed by eye. How to read the results later: `docs/TIMEKEEPING.md` "Checks left for later".

## 2026-12-18 - Disaster recovery: portable backups, installer, guide (repository only)
- **Live:** nothing. No deployment, installation or restart; the project folder on PirateBox was left at `059bce7`. Account: `docs/DISASTER-RECOVERY.md`.
- **New:** `recovery/backup.py`, `install.py`, `layout.py`, `check.py`, `maps.py` with `maps-manifest.json`; example units in `recovery/activate/`. A replaced ESP32 is named in `/etc/piratebox/hardware.conf`; scripts accept `PIRATEBOX_USER`. Defaults are unchanged.
- **Tests:** all 83 test files pass in a separate copy. New: `test_recovery_backup.py`, `test_recovery_install.py` (invented data, temporary folders, recorded commands). `check.py` compared the tables read-only with the running box: no difference.
- **Not validated:** a real installation, a restore of real data, replacement hardware, a real NAS. Acceptance list: guide, part 10.
- **Rollback:** revert the commit; the live system does not use any of it.

## 2026-12-18 - Message for an ESP32 that is on USB but unusable (installed)
- **Cause found:** a loose splitter left the USB bridge chip in a wrong mode; only unplugging it helped. Account: `docs/ESP32-SUPERVISOR-DESIGN.md` §28.
- **New:** the supervisor reports it (`usb_unusable`); Environment, Navigation, admin page and Live Display say to unplug the cable for 10 seconds. No automatic resets.
- **Installed by the operator 2026-12-18 17:11**, web `4373027`. Undo: `sudo bash tools/update_esp32_usb_message.sh --undo /var/lib/piratebox-esp32/update-20261218-171136`.
- **Tests:** all test files pass in a separate copy, including the real main loop with an invented `/sys` and serial port.
- **Not validated:** the real fault with the new code; it cannot be caused on purpose.

## 2026-12-18 - Optional 20x4 LCD: software, preview, guide (repository only)
- **Live:** nothing. No deployment, installation, restart or I2C access; the hardware has not arrived. Account: `docs/LCD-20X4.md`.
- **New:** `piratebox_lcd*.py`, `/admin/lcd.php`, `piratebox-lcd.service` (not enabled), `piratebox-lcd-preview.socket`, `tools/install_lcd.sh`, `docs/lcd-preview.html`. `piratebox_progression.py` passes on three more visitor-safe mesh figures. Recovery: `lcd = no` by default.
- **Install later (operator):** `sudo bash tools/install_lcd.sh preview` (no display needed); everything else after the acceptance checklist.
- **Tests:** all test files pass in a separate copy; new `test_lcd.py`, `test_lcd_web.php`. Simulated display only.
- **Not validated:** anything electrical, the I2C overlay, the installer script and units as root, the look of the real glass.
- **Rollback:** revert the commit; the live system does not use any of it.

## 2026-12-18 - 20x4 LCD live on the real hardware
- **Live:** `piratebox-lcd.service` enabled and showing; bus 7 in `config.txt`; web and programs `25876d7`. Wired without level shifter, everything at 3.3 V: VCC pin 17, GND pin 20, SDA pin 29, SCL pin 31; address 0x27. Never move VCC to 5 V in this wiring.
- **Verified live:** contrast, four rows and symbols (by the operator); heart, live pages and rotation sent without an I2C error; service under 1 % of one core, 17 MB. OLED, ESP32, mesh, Wi-Fi and web services never restarted; UPS monitor, RTC, satellites, climate and light sensors answer; progression kept (level 12, 21 achievements). Probes are absent because their harness was unplugged on 2026-12-17.
- **Fixed on the real hardware:** the backpack's light pin reads low; a page update could hide a power dip. New: heart on request, `trial --hold`, `install_lcd.sh bus-now`.
- **Undervoltage:** two dips of 4 s during parallel test runs on battery, none since. Cause not separated from the known supply problem.
- **Not validated:** LCD current and the 3.3 V rail (meter), bus and service after a reboot, farewell at shutdown, unplugging, heat and cold.
- **Rollback:** `sudo bash tools/install_lcd.sh deactivate` or `remove`; previous files `/var/lib/piratebox-lcd/update-20261218-203047`, `/boot/firmware/config.txt.before-lcd-20261218-203108`.
- **Operator's acceptance (2026-12-18):** the heart passed by eye on the real LCD; brightness, contrast and readability satisfactory. **3.3 V stays as the hardware configuration**; no move to 5 V.
- **Pending:** current draw, supply voltage under load, long-term electrical reliability. Start and shutdown behaviour is checked at the next natural reboot or shutdown; none is to be forced. No further LCD development for now.

## 2026-12-18 - LCD: light protections separated, 60 seconds instead of ten minutes
- **Cause:** one dip of the 5 V supply (20:48:47, 6 s) switched the light off for ten minutes, as designed; LCD, wiring and service were fine.
- **New:** "battery low" and "5 V supply low" are separate switches, both on by default. The 5 V wait is 60 s of healthy supply (10-1800 s); a dip within two minutes of the light's return doubles it, up to five minutes, so the light cannot blink. `/admin/lcd.php` says why the light is off and when it returns. Stealth, night hours, Emergency Mode and critical battery behave as before; the automatic shutdown is untouched.
- **Tests:** `test_lcd.py`, `test_lcd_web.php` pass; the web test no longer depends on this box's own LCD.
- **Installed by the operator 2026-12-18 20:59**, web and programs `a9e5a62`; only the LCD service restarted. The new wait has not yet been seen at a real dip.
- **Open:** the supply itself, to be dealt with during enclosure assembly (operator).

## 2026-12-18 - Touch panel, onboard menus and control lock: software ready, NOT activated
- **New:** menus for five touch buttons on the LCD, trips from the box itself, lock with an unlock sequence, OLED answers, `/admin/panel.php` (lock, live buttons, preview, settings), installer with undo. `docs/TOUCH-PANEL.md`.
- **Nothing is live yet.** To install: `sudo bash tools/install_touch.sh install`. The input service stays off until the wiring checklist (section 4) is done.
- **Tests (simulated):** `test_touch.py` 66, `test_touch_web.php` 47, `test_touch_js.py` 3; the LCD, OLED, trip, button and recovery tests pass.
- **Also fixed:** the OLED's smiles were drawn upside down.
- **Roll back to:** `6f2122a`.

## 2026-12-19 - Mesh message times say their day
- **Changed:** overview messages read "Today / Yesterday / Dec 17", newest first; follow-up messages show their time; "since" times say their day; pages without JavaScript and `/admin/mesh.php` use PirateBox's zone instead of UTC. `docs/MESH-DESIGN.md` §25.
- **Web files only**, no service restarted. **Roll back to:** `af7cfb5`.

## 2026-12-19 - Flair for the 20x4 LCD: ready, NOT installed
- **New:** levels Normal, Flair, Maximum Flair; pictures for all 13 pages, 56 animations, 22 page turns, events, gallery on `/admin/lcd.php` and in `docs/lcd-preview.html`, menus on the box, `tools/install_flair.sh` with undo. `docs/LCD-FLAIR.md`.
- **Nothing is live yet.** To install: `sudo bash tools/install_flair.sh install` (restarts only `piratebox-lcd`; stays Normal).
- **Verified in simulation:** Normal gives the same 36,400 pictures as `7813d3c` in four example situations; every animation fits the eight characters; load in section 7 of the guide. **Not seen on the real glass yet.**
- **Roll back to:** `7813d3c`.

## 2026-12-19 - Twelve-key touch keypad (MPR121): software
- **Flair was installed the same day at 17:47**; the LCD has run on it since without transfer errors.
- **New:** `piratebox_mpr121.py`, menus, lock and preview for twelve keys, guided measurement, live figures and thresholds on `/admin/panel.php`, labels on `/admin/panel-labels.php`, `tools/update_lcd.sh` (then `install_keypad.sh`) with undo. `docs/TOUCH-PANEL.md`.
- **Software installed 2026-12-19 at 20:39; nothing is wired**, no keypad is read.
- **Verified in simulation only:** driver against a simulated chip; five-button sessions give the same pictures as `a3dc05c`.
- **Roll back to:** `a3dc05c`.

## 2026-12-19 - LCD: modes for a weak 5 V supply
- **New:** Adaptive (default), Strict (as before), Disabled; figures on `/admin/lcd.php`; `piratebox_lcd_power.py`. `docs/LCD-20X4.md` "Weak 5 V supply".
- **Installed the same day at 20:39**, together with the keypad software.
- **Verified:** rules against simulated supplies and a recorded day of real dips; the sensor file and the cost on the real Pi. The light itself not yet.
- **Roll back to:** `85b4849`.

## 2026-12-20 - Flair for the OLED
- **New:** Normal, Flair, Maximum Flair; 53 activities, 29 scenes, 58 expressions, illustrated pages, 13 page turns, parts in 35 LCD animations, `/admin/oled.php` with live picture, preview and gallery, OLED menu on the LCD, `tools/install_oled_flair.sh` with undo, `tools/oled_sim.py`. `docs/OLED-FLAIR.md`.
- **Installed by the operator the same day at 02:52.**
- **Verified in simulation:** Normal gives the same pictures, XP and dice as `c68e0c3` through warnings, emergency, fault and button presses; the real program for hours on a simulated display; the installer with two kinds of failure. 92 of 93 other test files pass; `test_fieldsync_firewall_netns.py` fails the same two checks on `c68e0c3`. On the real OLED only the speed of the bus.
- **Roll back to:** `c68e0c3`.

## 2026-12-20 - Safe shutdown: ready, NOT installed
- **New:** "Shut down safely" in the panel's Power menu, last texts on LCD and OLED, last stage that tells when the files are closed, reason in the power journal, "Switching off" on the admin page, `tools/install_safe_shutdown.sh` with undo. `docs/SAFE-SHUTDOWN.md`.
- **Not live yet.** To install: `sudo bash tools/install_safe_shutdown.sh install` (restarts `piratebox-button`, `piratebox-lcd`, `piratebox-oled`). The keypad stays unwired and off.
- **Corrected:** the UPS HAT (D) cannot cut its output by software; `POWER-UPS-DESIGN.md` section 17 had assumed so.
- **Verified in simulation only**, no real shutdown. All 96 test files pass; the installer was tried with four kinds of failure. Low-battery protection unchanged.
- **Roll back to:** `3391bc7`.

## 2026-12-21 - Web security settings and Travel Mode for FieldSync: live, HTTPS not enforced
- **New:** shared files served as sandboxed downloads (pictures, sound, video inline), security headers everywhere, pace limit on admin, public session cookie HttpOnly/SameSite=Lax/strict, SSH-tunnel admin route, Travel Mode hiding the home area on FieldSync pages and in the Local pack (`docs/WEB-SECURITY.md`, `TRAVEL-MODE-DESIGN.md` section 8).
- **Installed by the operator at 17:12** (`tools/install_web_security.sh`; backup `~/piratebox-backups/web-security-20261221-171232`); web deployed 17:15 (`VERSION` = `d180c6c`).
- **Verified live:** public pages, all captive probes and the captive-portal API, upload and download through the real form (HTML as sandboxed download, PNG inline, bytes identical), staging and PHP in uploads refused, HTTP admin still open (certificate page, then password), HTTPS admin 401 with the CA, no HSTS, no 429s, clean nginx/PHP logs; Travel Mode rendered from the deployed code with live data: no home names or coordinates on any public page, saved setting unchanged (off). Not verified: a real browser, logged-in admin screens and previews (operator).
- **HTTPS admin is NOT enforced**; not pushed to GitHub yet (operator's order: after enforcement).
- **Roll back:** `sudo tools/install_web_security.sh rollback`; web: `7ab146e`.

## 2026-12-21 - Phase 1 complete: HTTPS admin enforced
- **Operator:** browser verification done (admin over HTTPS, OLED/LCD previews, Live Display, radio, library, uploads), test files removed, `setup_piratebox_admin_tls.sh enforce` run, admin password changed (17:25).
- **Verified live:** HTTP `/admin/` on 10.0.0.1, the LAN address and piratebox.local answers 302 to HTTPS with no password challenge (also for `.php` with credentials sent); HTTPS admin 401 with a verified certificate for piratebox, piratebox.local, 10.0.0.1 and the LAN address; requests from the box itself (the SSH-tunnel route, `127.0.0.1`) still reach HTTP admin with the password; no HSTS; public site on all three addresses, all seven captive probes and the captive-portal API unchanged; no 429s during real use; all services active, no failed units, nginx error log clean apart from deliberate tests.
- **Roll back:** HTTP admin: `sudo ./setup_piratebox_admin_tls.sh unenforce`; web security settings: `sudo tools/install_web_security.sh rollback`; web pages: `7ab146e`.

## 2026-12-21 - Phase 2 complete: community boards and Emergency Mode reliability
- **New:** shared board storage, permanent IDs, `<` kept, per-device flood limits, expired-session recovery with text kept, duplicate guard, unread badges, per-item moderation with undo (files too), device-zone times, one upload limit with styled feedback; Emergency Mode saved across restarts, admin Mode page, conflict rules; backups cover the new data. `docs/COMMUNITY-BOARDS.md`, `docs/EMERGENCY-MODE.md`.
- **Installed by the operator at 18:37** (`tools/install_emergency_mode.sh`; backup `~/piratebox-backups/emergency-mode-20261221-183656`): mode Normal, saved, no transition logged; boot restore enabled (first runs at the next natural start, not tested by reboot), request watcher active.
- **Web deployed 18:40** (`VERSION` = `f7c129e`), 32 files, all byte-identical; Travel Mode stayed OFF. Code snapshot of the replaced files: `~/piratebox-backups/pre-phase2-web-20261221-184012.tar.gz`; fresh data backup taken first.
- **Verified live:** all public pages 200; counts feed sessionless, 304 when unchanged; JSON feeds carry no private fields; the September logbook entry shown in PDT (its own offset); stale-token posts to logbook, chat, Lost & Found and upload answer with text kept and save nothing; form token endpoint; hidden-upload paths 403; admin and the new admin pages 401 over loopback HTTP and HTTPS, visitor-side HTTP admin 302 to HTTPS; services, OLED, LCD active, no failed units, no new nginx errors.
- **Operator browser acceptance passed (2026-12-21):** logbook post with `<3`, hide/undo/restore/delete in Community moderation, upload with the "Shared:" notice and file hide/restore, Mode page over HTTPS (Normal, saved, switch "Not wired"). Live evidence afterwards: the deleted test entry's ID is not reused (logbook counter 2, highest live ID 0), counts feed reports `last` 1.
- **Phase 2 complete;** pushed to `origin/main`. Box left in **Normal Mode**, saved.
- **Deferred hardware acceptance test:** Emergency Mode persistence through a real power cycle (boot restore service enabled, not yet exercised by a restart).
- **Roll back:** Emergency Mode: `sudo tools/install_emergency_mode.sh rollback`; web: deploy `73e088c` (data needs no conversion; hidden posts would show again).


## 2026-12-21 - Phase 3 complete: readability, phones, accessibility; weather observation reliability
- **New:** contrast fixed in the shared theme tokens for all 19 themes (268 failing pairs before, 0 of 2488 after), admin areas reachable from a phone, chat above the iPhone keyboard, 44 px touch targets, no sideways scrolling, line length on wide screens, visible focus, skip links, labels, upload progress for screen readers, upload stripe obeys reduced motion. `docs/READABILITY.md`. Checks: `tools/check_contrast.py`, `tools/check_pages.py`, `tools/test_readability.py`.
- **Weather (found by the operator during acceptance):** an incomplete NWS observation (visibility only) no longer replaces a good one; the newest complete report within 3 hours of its own observation time is shown (same station's earlier one, or one of the two nearest other airports) with its own station, time and a note naming the report it replaces; nothing merged or taken from the forecast; missing wind reads "not reported", a measured 0 "calm". `docs/FIELDSYNC-DESIGN.md` section 16. Not a regression; the upstream gap cleared by itself the same evening.
- **Web deployed 20:38** (`0dd6148`, 25 files) and **21:06** (`0900ebe`, 4 weather files), byte-identical; snapshots `~/piratebox-backups/pre-phase3-web-20261221-203747.tar.gz`, `pre-weather-web-20261221-210612.tar.gz`. **FieldSync installed by the operator 21:08** (`setup_piratebox_fieldsync.sh`; program files byte-identical to the repo; PHP-FPM not reloaded). First weather sync on the new code at 21:19: nearby stations stored, complete latest report used (`basis` latest), observation 20:37 shown with its station and time, forecast 14 periods, alerts unchanged (12 active); the stand-in path is so far exercised by tests only.
- **Verified:** automated - contrast, 60 pages in Normal and Emergency Mode (isolated) with empty and full boards, full regression of 105 suites; live - public pages, new markup, Live Display data, admin 401 over HTTP and HTTPS, old and new FieldSync data formats read by the live code, services healthy, Normal Mode kept, no data changed.
- **Operator acceptance:** desktop browser checks passed. **Deferred, not manually verified:** phone, tablet and physical-keyboard checks (automated results accepted; issues found in normal use to be reported later).
- **Phase 3 complete;** pushed to `origin/main`. Box in **Normal Mode**, saved.
- **Roll back:** web: deploy `c62a793` for Phase 3 without the weather change, or `404b89c` for before Phase 3 (and remove `includes/admin_nav.php`); FieldSync: reinstall from `404b89c` with `setup_piratebox_fieldsync.sh` (stored observations carry two extra fields the old code ignores).

## 2026-12-21 - Handoff before the touch keypad wiring
- **State:** `main` = `origin/main`; web `VERSION` `0900ebe`; Normal Mode, saved; all services healthy. The operator shuts the box down to wire the MPR121 to **bus 1** (deliberate change from bus 7; bus 7 is the fallback). Keypad software installed, `touch.conf` `approved=no`, `bus=7`, service disabled - unchanged.
- **Correction:** safe shutdown is **installed** (2026-12-20 04:16, files identical to the repo); the 2026-12-20 entry above predates that. Its first real run is this shutdown.
- **Next session:** `docs/HANDOFF.md` (first read-only checks after power-up, keypad acceptance on bus 1, larger OLED arriving 2026-12-22; Phase 4 not approved).

## 2026-12-21 - After the power cycle: first real safe shutdown, keypad found on bus 1
- **Safe shutdown (first real run):** power journal `stop` 21:28:31, reason `command`, 3.83 V charging, autoshutdown armed; next `boot` 21:35:58 says `previous: orderly`, the first orderly stop since the five unexpected ones of 13-18 December. The last stage reached and the farewell texts cannot be read back (journal volatile, the power journal does not record stages); a `command` shutdown shows no goodbye by design. What the LCD showed: operator's observation.
- **Clock after a full power loss:** RTC set the system clock at 21:35:53; chrony selected a network source 15 s after start, initial offset about 160 ms; RTC agrees with system time. Oscillator-stop flag (`SET TIME!`) seen again: 4 of 4 recorded boots - "keeps time, power-loss flag seen" as in `TIMEKEEPING.md`, not a new fault.
- **Emergency Mode boot restore (first real run):** `piratebox-mode-restore` ran at 21:35:59 ("restored at start-up: normal"); status Normal, saved by admin 18:37; no transition logged. Normal -> Normal only: Emergency persistence through a power cycle stays untested.
- **Health:** no failed units, all PirateBox services active, UPS block fresh (`AVAILABLE`, no errors); `throttled=0x50000` with three kernel undervoltage messages in the first 3 minutes - the known chronic supply condition (`POWER-INTEGRITY-DIAGNOSIS.md`), not new.
- **Keypad:** `piratebox_touch.py find --wired` (reads three registers at 0x5A-0x5D, writes nothing; no `i2cdetect`): `bus 1, address 0x5a: an MPR121`. Before and after: RTC ticking, UPS reads fresh and plausible, OLED and LCD active, no I2C kernel errors. Operator then set `bus=1` in `touch.conf` (21:43); `approved=no`, service disabled.

## 2026-12-21 - Keypad on bus 1: bare-board acceptance passed; through the lid still open
- **Config verified:** `touch.conf` `approved=no`, `panel=mpr121`, `bus=1`, `address=0x5a`; `piratebox-touch` disabled; "Use the panel" off; thresholds not changed (8, the placeholder). Every run used `watch`/`test --wired` with the service stopped; a read-only monitor sampled every 5 s (UPS read age and voltage, RTC minus system time, OLED/LCD state, OLED Flair pictures/s and bus share, `get_throttled`, kernel undervoltage and I2C messages, CPU).
- **Untouched, 10 min polling:** all twelve `free`, 0 taps, 0 refused, errors 0, losses 0, restarts 0; differences 0 to -4 against threshold 8.
- **Electrode map:** correct as shipped (no `electrodes=`): 36 of 36 taps on the right key, held by the corners. **Wires lying behind the pads couple into them:** with the board flat on its own wires key 2 (E7) read as touched (strength 10-14) with no hand near, and reacted to taps on 10-12; it cleared at once when lifted. Route the wires away from the back (the guide's "Before it goes behind the lid" already says so).
- **`test --wired`, bare board** (operator): noise 1-4, from neighbours at most 8, weakest tap 299-416; "All twelve keys are good", 60 for every key. **Bare-board figures only - not entered**; real thresholds come from the run through the lid (checklist step 6).
- **Maximum Flair + polling, 33 min** (22:12-22:46): key 5 60 of 60 taps counted (taps 95-380 ms), no missed taps; then 28 min untouched with no event at all. Errors 0, losses 0, restarts 0. UPS read every 33 s at most, 3.84-3.90 V, no errors; RTC agreed to the second; OLED and LCD active; Flair 9.1 pictures/s, OLED bus share 15.2 % (control without polling 9.2 and 16.1 %); 0 kernel I2C messages; no warnings in the journal.
- **Polling cost:** touch program 1.8-2.9 % of one core (OLED daemon 5.4-6.7 %). Keypad bus time estimated from its transfers (2-byte status read per poll, about 35-40 a second, plus one 40-byte reading a second): about 2-3 % of bus 1, longest single transfer about 4-5 ms, shorter than the OLED's 12 ms pieces.
- **Undervoltage is the existing supply condition, not the keypad:** kernel messages from 21:36, before anything touched the keypad; 2.0/min in the 4-min control without polling, 1.4, 2.7 and 1.8/min with polling; `0x50000`/`0x50005` in all phases; no I2C errors in any.
- **One restart, explained:** at 22:10:11 the operator's `test` started while a `watch` still held the chip; `test` sets the chip up anew, which `watch` reports as "restarted by itself". Software overlap, not supply; none in the 33 min run that followed. Only one keypad program at a time.
- **Later the same evening:** operator approved bus 1 for continued testing (final acceptance pending); OLED in Normal with polling, 10 min: 0 errors, all 40 touches seen (38 taps, 2 correctly refused). Measurements kept in `docs/data/keypad-bus1-2026-12-21.md`; wire routing is now an installation requirement in `TOUCH-PANEL.md`. Operator: from here brief checks for interface features, thorough validation for shutdown and battery protection.
- **Not yet done:** through the closed lid (steps 6-7), pull-up note (step 3: what the board adds), the 3.3 V measurement at the board (checklist step 3, operator), the larger OLED due 2026-12-22 on the same bus. Hard limits unchanged: no `approved=yes`, no `activate`, no menu actions.

## 2026-12-21 - Keypad panel activated on bus 1 (final hardware acceptance pending)
- **Through the lid** (board held against the inside of the lid, not mounted): first `test` "NOT GOOD YET" (weakest taps 10-25, key 9 not felt, keys 8, 10, 11 too close to their neighbours; bare board had 299-416); after the operator re-seated the board flat against the lid, taps 17-29 and the operator saved per-electrode thresholds on `/admin/panel.php` (23:13; by key 1-12: 18 15 16 14 10 10 11 12 10 9 10 10). `watch` with them: keys 2-12 one tap each, right key, nothing refused; **key 1 (BACK) did not register** - its threshold (18) is probably above its taps through the lid; to be refined from "Live keys".
- **Activated by the operator 23:17:57:** `approved=yes`, `install_touch.sh activate` (bus 1 drop-in `DeviceAllow=/dev/i2c-1`), "Use the panel" on. Service: "MPR121 keypad on bus 1, address 0x5a. Keypad ready."
- **Safety check (read-only, 5 min with the service running):** UPS read every 33 s at most, `AVAILABLE`, no errors; low-battery protection `enabled`, `armed`, not triggered; RTC in step; keypad errors 0, losses 0, restarts 0; 0 kernel I2C messages; no failed units. Undervoltage 3.3/min, `0x50000`/`0x50005` (existing supply condition, battery charging).
- **Panel shutdown cancel, both stages** (operator): Power, "Shut down safely", NO at the first question; YES then NO at the second ("REALLY SHUT DOWN?"). Both closed the question; no shutdown request file, no `stop` in the power journal.
- **Still open:** one real shutdown from the panel (the only full test of that path; operator's timing), key 1 threshold, permanent mounting with the wire routing requirement, the 3.3 V measurement at the board, labels (checklist 10), the larger OLED (repeat coexistence before final acceptance). Undo: `sudo bash tools/install_touch.sh deactivate`.

## 2026-12-21 - Hardware day closed: keypad panel live on bus 1; larger OLED deferred
- **Done today:** keypad found and accepted for continued use on bus 1 (0 transfer errors in about 70 minutes of polling, no missed taps with the OLED in Maximum Flair or Normal); calibrated through the lid; panel activated 23:17 by the operator; both shutdown cancels worked; battery monitor and low-battery protection unaffected with the panel service running (`AVAILABLE`, armed). Details: the entries above and `docs/data/keypad-bus1-2026-12-21.md`.
- **Larger 2.42" OLED: deferred indefinitely** (operator). Removed as a prerequisite for accepting the current hardware; a coexistence run is only needed if one is ever fitted to bus 1.
- **Pending (operator, no deadline):** permanent mounting with the wire routing requirement, final sensitivity (key 1), the 3.3 V measurement at the board, printed labels, one deliberate panel-initiated shutdown. No further extended keypad tests; interface issues are refined through normal use.
- **Live hardware services, settings and controls left as they are.** Roadmap: two approved future concepts recorded (offline barometer and atmospheric tendency; Captain's Orders flexibility); Phase 4 prototypes started on an isolated branch, Phase 5 exploration only.
