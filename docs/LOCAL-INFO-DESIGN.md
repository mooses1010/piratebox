# Local Information - design (2026-12-06)

Status: implemented and deployed 2026-12-06 (branch `local-info`).

## Purpose

A real, offline, verified regional directory for whoever connects to
PirateBox: who to call, where the hospitals are, how to report an
outage, which frequencies to listen to, and what to do before, during and
after the hazards this region actually faces. It is **static directory
information**: it never claims a facility is open, that a shelter is active
or that a repeater is on the air. Live conditions are FieldSync's job
(Situation Room), and the page links there.

## Regional packs

- `data/utility/local/packs/<id>.json` holds the shipped packs (schema
  `piratebox-local-pack` v2). The first is `us-or-portland-metro`: Gresham,
  East Multnomah County, Multnomah County, the Portland metro area,
  NW Oregon and SW Washington.
- A pack is **generated**, not hand-edited:
  `tools/local_packs/build_us_or_portland_metro.py` plus its inputs in
  `tools/local_packs/us-or-portland-metro/` (the ORRC repeater table,
  NOAA NWR transmitters, geocodes). The build is byte-for-byte
  reproducible.
- Entry fields: `id`, `category`, `title`, `summary`, `details`,
  `phones[] {label, number, type: emergency|non-emergency|24h|info}`,
  `address`, `lat`/`lon` + `coord_source`, `area`,
  `status: static|event-activated|seasonal`, `essential`, `universal`,
  `links[]`, `guide {before, during, after}`, `radio {...}`, `kind`,
  `tags`, `source`, `source_url`, `verified`, `confidence`.
- `includes/local_info.php` validates every pack on load:
  - Fields are whitelisted and length-capped.
  - Links must be http(s) or site-relative.
  - Phone numbers must look like phone numbers.
  - Coordinates must be range-checked.
  - Entries with unknown categories are dropped.
  - Limits are 2 MB and 3000 entries.
- **Operator state** lives in `data/utility/local/state/`, which is
  gitignored and never deployed over:
  - `selection.json` records the active pack;
  - `edits/<pack>.json` is an overlay of changed, hidden and added
    entries, so shipped updates never overwrite local corrections;
  - `imported/` holds imported packs.
- The region is chosen **only** by the operator. It is never chosen from
  an IP address, never auto-selected from a trusted network, and is kept
  separate from FieldSync's location settings.

## Pages

- **`/utility/local/`** — server-rendered, so it works without JavaScript.
  It has:
  - a "Call quickly" tap-to-call strip (emergency lines in red);
  - the live FieldSync summary with a Situation Room link;
  - category tiles;
  - search plus category and Essential filters (`/assets/local-info.js`);
  - cards with expandable details: copyable frequencies and addresses,
    `geo:` links, "show on map", before/during/after guides, and
    provenance on every entry;
  - repeaters in a compact sortable table;
  - an offline SVG locator map using the Natural Earth regional basemap
    already served by Live Display (`/display/?fetch=basemap`). It shows
    no streets, and the page says so. It links the Atlas maps of Oregon
    and Washington.
- **`/utility/local/export.php`** — "Take this with you". Sheets: essential,
  radio, category, entry and all. Formats:
  - self-contained HTML (inline CSS and a tiny inline search; prints
    cleanly; no links back into PirateBox);
  - CSV (formula injection neutralised);
  - JSON (round-trips through import).
- **`/admin/local-info.php`** — pack list and selection, validated import,
  export, an entry table with an "oldest verification first" review mode,
  edit / add / hide / revert through the overlay, and CSRF protection.
  Writes are **refused over the plain visitor Wi-Fi** unless the admin
  connection is HTTPS, so a sniffed HTTP login cannot rewrite the
  emergency numbers that visitors read.
- **Search**:
  - The live `/utility/search/` replaces the static index's `local` rows
    with the active pack plus edits.
  - `tools/build_search_index.py` indexes the shipped pack for the
    exported static search.
  - `tools/build_export_bundles.py` renders the shipped pack into the
    Maps/Local and Complete bundles.

## Travel Mode

Only entries marked `universal` are shown: 911, 988, Poison Control and
the FEMA helpline. The map, region and centre are dropped. This applies
equally to the page, exports and search. The static bundles were
already quarantined by `PIRATEBOX_TRAVEL_MODE_QUARANTINE_PATHS`.

## Privacy

- The pack's map centre is a 2-decimal city-level point, not the
  operator's home.
- The admin form warns against entering private addresses.
- No visitor data is collected.

## Known gaps (2026-12-06)

These are recorded as gaps rather than filled with guesses:

- BEECN site list.
- Individual urgent-care clinics.
- GMRS repeaters.
- A MeshCore local group.
- Gresham parks and visitor information.
- Sewer contacts outside Gresham.
- Telecom outage numbers per carrier.
- Mt Hood Community College.

Some entries are marked `confidence: low` and are flagged on the page:
- the Multnomah ARES net;
- CCARC EYEWARN.

## Future

- A pack for another region is a new builder plus inputs under
  `tools/local_packs/`, or a JSON import through admin.
- Per-entry radio and guide editing currently goes through the
  export → edit → import workflow.
