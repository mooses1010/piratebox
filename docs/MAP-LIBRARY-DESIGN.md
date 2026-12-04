# Map Library Design

**Status (2026-12-04):** implemented. An offline library of *existing* map
images - browse, search, view with zoom/pan, download - at
`/utility/maps/library/`, linked from the top of `/utility/maps/`.
Counts, sizes and coverage of the live collection: see
`docs/OPERATIONAL-DECISIONS.md` → "Map Library: collection finalised"
(678 maps, 851 MB at 2026-12-04 PM; the catalog itself is the exact record).
**Acquisition is paused by operator direction**; grow it in small, bounded
increments only (see §6).

## 1. Direction (operator, 2026-12-04)

Content, not engineering. The goal is a large digital atlas of real,
informative map images - world, continents, regions, every country,
territories, US states, Canadian provinces, the Pacific Northwest and
Oregon, mountains, rivers, lakes, oceans, time zones, historical maps -
not a GIS, tile server or map renderer. Different cartographic styles are
welcome; original labels, legends and scales are preserved. Existing
interactive/SVG maps on `/utility/maps/` stay as they are.

The previous session's Natural Earth map *generator* (`tools/atlas/`) is
kept but **paused**: it produced ~190 consistent but generated sheets
(`~/piratebox-atlas-build/`, not deployed) and was OOM-killed mid-run. Use
it only to fill a genuine gap no existing map covers.

## 2. Sources and rights - verified per item, never assumed per source

| Source | How it is used | Rights rule applied |
|---|---|---|
| **Perry-Castañeda Library Map Collection** (University of Texas Libraries) | `tools/maplib/pcl_crawl.py` reads PCL's region pages and every country/state page they link to | PCL's own FAQ (read 2026-12-04): most scans are public domain (largely U.S. Government works: CIA, Army Map Service, DMA, USGS, National Atlas, Census); "a few maps are copyrighted, and are clearly marked". Kept only: images/PDFs on PCL's own host whose text has no copyright/courtesy/permission marking. **Excluded** aeronautical and nautical charts (TPC, ONC, JOG...), because PCL notes the U.S. Government may claim copyright in those outside the U.S. Credit "University of Texas Libraries" is recorded on every item, as PCL asks. |
| **Wikimedia Commons** | `tools/maplib/commons_resolve.py` lists curated categories / titles (`commons_sources.json`) | Each file's own licence metadata (`extmetadata.LicenseShortName`) must be public domain, CC0, CC BY, CC BY-SA or an open government licence; NC, ND, fair-use, GFDL-only and missing licences are skipped. Author, licence, licence URL and credit are stored per map and shown on its page (CC BY/BY-SA attribution). |

Other archives named by the operator (Library of Congress, USGS, NASA,
NOAA, Natural Earth, national mapping agencies) are reachable through the
same two paths today (PCL hosts USGS/National Atlas/CIA maps; Commons hosts
NASA/NOAA/agency maps) and can be added as their own small resolvers.

## 3. Pipeline

```
pcl_crawl.py      -> pcl-candidates.json      (HTML only, cached, 1 req/s)
commons_resolve.py-> commons-candidates.json  (API, 1 req/3 s, honours Retry-After)
fetch.py          -> site/{files,orig,thumbs}/ + state.json + library.json
```

- **Selection** (`fetch.py` `CAPS`): every country/continent/world-level
  map is kept (newest edition of each, older editions dropped); per place,
  city, thematic and historical maps are capped at 4 each (x4 for Oregon,
  Washington, Idaho, British Columbia). Raise the caps to grow the library
  - the architecture is sized for thousands.
- **Order:** essential kinds first (political/physical/administrative,
  then reference, then city/thematic, then historical), so a partial run
  still covers every country.
- **Files:** a browser-viewable original under 25 MP / 25 MB is served as
  is. Bigger rasters get a 6000 px JPEG viewing copy and the original goes
  to `orig/` (up to 80 MB). PDFs (many recent CIA maps exist only as PDF)
  are rasterised at 5000 px long side with `pdftoppm`, original PDF kept
  for download. Thumbnails: 400 px JPEG.
- **Pi limits:** 3 download workers; at most one PDF rasterisation and one
  large decode at a time; the process sets itself up as the preferred OOM
  victim (it is resumable) rather than any service.
- **Resumable:** `state.json` records every success/failure; rerunning
  does only what is missing. `--catalog-only` rebuilds the catalog from the
  state using the *current* candidate metadata, so title/kind fixes never
  need a re-download.

## 4. Storage and deployment

- Images are **not in git** (several GB, all re-downloadable): the
  gitignored `var/www/html/public/utility/maps/library/{files,orig,thumbs}/`.
  The durable working copy is `~/piratebox-map-library/site/`; it is
  hard-linked (`cp -al`, no extra space) into the main checkout's
  gitignored tree, and `piratebox_deploy.sh` copies it live like any other
  file (additive only).
- The **catalog is in git**: `var/www/html/data/utility/maps/library.json`
  (id, title, kind, group, place, year, description, source page,
  collection, author, licence, credit, file paths, dimensions, bytes).
- Rebuild on a fresh box: run the three tools above, then copy `site/`
  into the web tree and deploy.

## 5. Browsing (no JavaScript required)

- `/utility/maps/library/` - region groups with cover thumbnails and
  counts, map-type chips, search box (all words must match; accents folded;
  place/title hits rank first).
- `?group=Asia` - A-Z place list with counts, plus maps of the region as a
  whole. `?group=Asia&place=Japan` - every map of Japan, filterable by type.
- `view.php?id=...` - full image with zoom (wheel, pinch, +/-, double tap),
  pan (drag, arrows), fit/1:1/full screen; download image and original;
  dimensions, description, author, source, licence, credit; previous/next
  and more maps of the same place.
- Universal reference: shown regardless of Travel Mode.

Tests: `php tools/test_map_library.php [--files DIR]` (helpers, search,
path safety, escaping, and the real catalog's completeness/licences; with
`--files` every referenced file must exist).

## 6. Growing it later (bounded increments)

- Always pass **every** candidate file (`--pcl` and each `--commons`) on any
  run, including `--catalog-only`: the catalog is built from the candidates
  given. `--only REGEX` limits what is *fetched*, never what is catalogued.
- Use `--workers 1` and `--limit N` on the Pi 3 B+, and run it while
  nothing else heavy is running. Even single large Commons images can
  exhaust RAM (2026-12-04: ~370 MB for one decode); the fetcher marks itself
  the OOM victim so services survive, but the run dies.
- Before the next Commons increment: read width/height from the image
  header first and refuse (or externally downscale) anything over ~25 MP.
- The resolved, licence-checked PNW/Canada list (80 maps) is at
  `~/piratebox-map-library/pnw/commons-candidates.json`.
