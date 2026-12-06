# Shared offline maps (2026-12-06)

PirateBox has one offline map system shared by every interactive map:
- the Mesh map (visitor and operator);
- the Local Information map;
- the operator's coordinate picker.

Live Display keeps its own fixed-scale world and regional illustrations. It reads the same `basemap.json`.

Status:
- Implemented and deployed.
- **Structurally tested only.** No browser runs on PirateBox; the operator reviews screenshots.

## 1. Pieces

| Piece | Path | Role |
|---|---|---|
| World and region basemap | `/assets/basemap.json` (125 KB) | Natural Earth 1:10m land, state lines, lakes, rivers and big cities. Unchanged; kept as the fallback everywhere. |
| Pack manifest | `/assets/geo/packs.json` | Lists the regional packs: file, bounding boxes, source, licence, build date, sizes. |
| Regional pack, core | `/assets/geo/pnw-portland.json` (147 KB) | Interstates and US highways, large water bodies, about 600 place names, and route labels across OR/WA. |
| Regional pack, detail | `/assets/geo/pnw-portland-detail.json` (507 KB) | Secondary roads, small water bodies, named rivers and sloughs, and city limits. It covers Salem–Longview and the coast range edge to Hood River. |
| Renderer | `/assets/pb-geo.js` | Loads the above and draws the layers in a fixed order, with level of detail and collision-aware labels. |
| Picker | `/assets/geo-picker.js` | The operator coordinate picker (§5). |
| Builder | `tools/build_region_geo.py` | Rebuilds a pack from source shapefiles using the Python standard library only. |

Everything sits under `/assets/`, so the HTTPS admin site can load it too (`/admin/` and `/assets/` only).

Nothing is fetched from outside PirateBox: no tiles, CDN or API key.

## 2. Projection and drawing

There is one projection for all maps:
- `x = lon · cos(φ₀)`, `y = −lat`, in degrees.
- φ₀ is PirateBox's latitude when known, so the view never jumps.

Layers are pre-built SVG path strings in fixed-point units (1e-4°, about 11 m). They are drawn with one `scale()` transform and non-scaling strokes, so the browser does no parsing.

**Drawing order is fixed:** land, water, rivers, city limits, borders, roads, highways. Detail that loads later slots into the same order.

**Level of detail:**
- Each layer has a `max_w`: the widest view, in degrees of longitude, at which it is shown.
- The detail file is requested only when the view is narrower than 2.6° and overlaps the pack's `detail_bbox`.
- Coarse Natural Earth rivers and the simplified highways step aside when the whole view is inside the detail area.

**Labels:**
- Drawn largest place first.
- A label is skipped if its box would overlap an earlier label or a marker (the map passes its marker positions).
- At most 90 labels.
- CDP names appear only below 0.9° wide, and route shields only below 5°.
- Names are set with `textContent`.

## 3. Datasets

| Data | Source | Licence | Used for |
|---|---|---|---|
| Natural Earth 1:10m | naturalearthdata.com | Public domain | World and region basemap |
| TIGER/Line 2024 Primary & Secondary Roads (OR 41, WA 53) | US Census Bureau | Public domain (US Government work) | S1100 → highways (the whole region, simplified 0.004°; detail area 0.0004°). S1200 → roads (detail area, 0.0005°). Route labels from I-/US routes. |
| TIGER/Line 2024 Area Hydrography | same | same | Water ≥ 2 km² in the core; ≥ 0.06 km² in detail. |
| TIGER/Line 2024 Linear Hydrography | same | same | Named rivers and sloughs only (detail). |
| 2024 Cartographic Boundary Places 1:500k (OR, WA) | same | same | City limits (incorporated, detail area). Names and centroids for cities region-wide and CDPs near home. |

Counties with hydrography: Multnomah, Clackamas, Washington, Columbia, Hood River, Yamhill and Marion (OR); Clark, Skamania and Cowlitz (WA).

**Download:**
- About 19 MB of zipped shapefiles, kept outside the web root in `~/piratebox-geo-cache/tiger2024/`. They are not in Git and not served.
- URLs follow `https://www2.census.gov/geo/tiger/TIGER2024/{PRISECROADS,AREAWATER,LINEARWATER}/` and `.../GENZ2024/shp/cb_2024_<state>_place_500k.zip`.
- The build takes about 14 s on the Pi 3 B+.

**Not used:**
- **OpenStreetMap extracts.** Richer, but the Oregon PBF alone is over 100 MB and needs tooling not installed here. The licence (ODbL) is also share-alike.
- **Raster tiles.** Hundreds of MB per region for comparable zoom, and they cannot be restyled per theme.
- **The offline Atlas.** It is a collection of scanned and rendered images (JPEG/PNG/PDF) in assorted projections, with no georeferencing. It is a reference library, not a basemap, and none of it was reused.

## 4. Resource notes

- **nginx gzip:** only HTML was compressed (`gzip_types` is commented out in `/etc/nginx/nginx.conf`). That is why the pack is split: a phone loads 147 KB with any regional map, and the 507 KB detail file only when zoomed in.
  - The closeout added the drop-in `etc/nginx/conf.d/piratebox-gzip.conf` (operator install).
  - Measured at level 5: core 146,721 to about 45 KB, detail 507,397 to 138,064 B, basemap 125,954 to about 46 KB. That is 29% of the original transfer.
- **On the Pi:** static files only. No service, no extra RAM, about 0.8 MB of web-root disk (including the unchanged basemap).
- **In the browser:** one SVG with roughly 30k path vertices at full detail. That is fine on phones from the last several years; older devices will feel it only when zoomed into the metro.

## 5. Coordinate picker (Local Information admin)

On the entry form, the fieldset **Map position** holds:
- latitude and longitude (typed by hand as before);
- **Position source** (`coord_source`, shown to visitors as provenance);
- **Choose on the map…**

The picker:
- Opens at the current position (if valid) or the pack's map centre.
- Click or tap places or moves the marker; drag pans; the wheel or + / − zooms. With the map focused, arrow keys nudge the marker and Esc cancels.
- The readout shows the selection to 5 decimals.
- **Apply** writes latitude and longitude, and sets the source to `Approximate: placed by the operator on PirateBox's offline map (date)`, but only if the point changed. Visitors therefore see a hollow "approximate" marker.
- **Clear position** then **Apply** empties both fields. Saving clears the stored source too.
- **Cancel** changes nothing.

The picker never changes **Verified**. There is no geocoding.

Saving goes through the existing form: CSRF, the visitor-Wi-Fi refusal and validation (`round(…, 5)`), and is stored as an operator edit.

## 6. Mesh map behaviour

- **Opens around PirateBox**, about 110 km across, when its location is configured. ⌂ returns there; ⤢ fits all nodes.
- Zoom, pan, pinch, clustering, search, the freshness filter, the list, selection details and the per-node position history are unchanged.
- The three marker kinds are unchanged:
  - recent position heard by PirateBox;
  - older position heard by PirateBox;
  - radio's stored list (time unknown).
- Positions are only ever drawn where a node reported them. Nothing is inferred from RSSI, SNR or hops, and no lines join different nodes.
- Visitor positions remain rounded on the server; the shared layers carry no node data.

## 7. Another region

1. Download the same four TIGER/Line products for the new states and counties into a cache directory. Outside the US, use any public-domain or compatible source and add a reader for it.
2. In `tools/build_region_geo.py`, set `PACK_ID`, `PACK_NAME`, `DETAIL`, `REGIONAL` and `STATES`, then run `tools/build_region_geo.py <cache>`. It writes the pack files and adds or replaces the entry in `packs.json`. Other packs stay.
3. The renderer draws every pack in `packs.json`. Each pack's labels apply within its own `bbox`; Natural Earth names fill in elsewhere.
4. Commit and deploy. Remove a pack by deleting its files and its manifest entry.

Keep each pack's core under 300 KB and its detail under 900 KB (`tools/test_geo.php` enforces this) until JSON gzip is enabled.
