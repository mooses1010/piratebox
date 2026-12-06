# Shared interface foundation (2026-12-06)

This is the interface-quality phase: polish, usability and reliability across
the pages that already exist, with no new subsystems. This file records:
- the root causes found;
- the shared CSS foundation that now fixes them;
- how pages should use it;
- how the work was validated.

**Validation was structural only:** markup and CSS assertions in tests, plus
PHP rendering. There is no browser on PirateBox, and the operator chose not
to install one or connect a desktop browser. No page here has been visually
verified; the operator reviews screenshots after deployment.

## 1. Root causes

| Symptom | Cause | Fix |
|---|---|---|
| Admin Mesh map is a thin empty box (207 nodes, 91 positions known) | The HTTPS admin vhost serves only `/admin/` and `/assets/`. Everything else is a 302 to plain HTTP. `mesh-map.js` (served from `/mesh/`) and `basemap.json` (served from `/display/`) were therefore blocked as **mixed content**, and `PBMeshMap` was never defined. The same applied to the HTTPS sample preview's `mesh.js`. | `mesh.js`, `mesh-map.js` and `basemap.json` moved to `/assets/`. All callers updated. If the component is missing, the map now says so instead of showing a blank box. A test checks that every admin page loads only from `/assets/` or `/admin/`. |
| Empty bordered boxes; inline button forms drawn as large panels | The legacy global `form {}` rule makes every form a centred 600 px panel, and theme border rules include `form`. | Component forms opt out: `.inline-form`, `.admin-inline-form`, `.mesh-compose`, `.mesh-pass`, `.li-edit-form`, `.li-filter-form`, `.pb-form-plain`, inline-styled forms. |
| Hidden elements showing | The `form { display:flex }` rule beat the browser's `[hidden]`. | `[hidden] { display:none !important }`. |
| White fields in dark themes | Only text, file, number, date, time and select were themed. | Every text-like input type is themed, plus `::file-selector-button`, `accent-color` and placeholders. |
| "Rectangular borders around headings" | Every specialty theme adds a block ornament (`h1/h2::after` dividers) to every heading, including card titles. | Ornaments are suppressed inside components (cards, forms, details). They stay on page and section titles. Wired brackets and the Cascadia tree are inline, so they stay everywhere. |
| Snow and petals over text, charts and maps | Christmas, Sakura and Night Sakura painted `body::after` at `z-index: 50`. | Moved to `z-index: -1`, so they fall behind content surfaces. Content surfaces are opaque. The Wired CRT scanlines remain a deliberate faint overlay. |
| Scenery covering the end of pages | Fixed bottom scenery with only per-page padding hacks. | Each theme declares `--scenery-h`; `body` pads by it. The per-page hacks are removed. Live Display (`body.ld`) and the fixed-height chat page opt out. |
| Default-theme mesh cards look like loose text | `.mesh-card` had no border outside the specialty themes. | Border and radius in every theme. |
| Mesh overview metrics "stacked" | Not reproducible from the CSS alone. The grid rules were correct. The likely explanation is the HTTPS preview running without `mesh.js` (see the map row above). | The overview is now three self-contained rows: a status + channels row, an auto-fit metric strip, and a conversation + activity row. A missing metric no longer leaves holes or stretches a card. |
| Chat bullets | The admin's `.mesh-msgs` / `.mesh-outbox` lists relied on scattered rules. | `list-style:none` for every app list. |
| Local Information sticky bar covering results | The sticky toolbar held search plus two rows of wrapping chips. | Chips sit on one scrolling line. `scroll-margin-top` is set on entries. The bar is not sticky on phones. A back-to-top link was added. |
| Local Information cramped on desktop | It shared the 900 px reading width. | 1200 px app width for `.li-page`. |

## 2. Building blocks (end of `styles.css`)

- **`.pb-grid`:** an auto-fill card grid. `--pb-grid-min` (default 15rem) sets the minimum card width.
- **`.pb-card`:** a bordered, opaque content card.
- **`.pb-empty`:** an empty state.
- **`.pb-toolbar`:** search and filter row; a search field grows to fill it.
- **`.pb-scroll-x`:** a horizontal scroll container. Tables inside drop the legacy 500 px minimum.
- **`.pb-to-top`:** the back-to-top link.
- **`.pb-related`:** the one-line "related pages" footer.
- **`.pb-field`:** a stacked label + control.
- **`.button-link`:** a link styled as the primary button.
- **`.visually-hidden`.**
- **`data-confirm="..."`** on a submit button or form asks before submitting (`scripts.js`). Without JavaScript the action runs as before.

Rules for new pages:
1. Use these blocks instead of page-specific copies.
2. Put new scripts, data and styles under `/assets/` if an HTTPS admin page might load them.
3. Never rely on a global element selector for layout.

## 3. Page changes in this phase

- **Emergency / Outage Reference**, in this order:
  - "If someone is in danger right now" (911 and local crisis lines from the active Local Information pack);
  - links to Local Information, the Situation Room and First Aid;
  - a "What's happening?" grid of 10 situations;
  - search;
  - guidance;
  - the source documents, collapsed at the end.

  Summaries are readable sentences, not uppercase badges. Every topic and document is kept. A tile linking to the same page opens its topic (`hashchange`).
- **Local Information (visitor):**
  - tiered Quick contacts: emergency, then 24/7 crisis, then report/info. One card per organisation, with labelled numbers.
  - repeater table with filter, band, tone-listed toggle and sortable columns. Unknown tone, offset and mode are written as "not listed", and the published code is shown as published.
  - map with one colour per category, a legend that filters, hollow markers for approximate address-derived positions, fan-out for overlapping markers, and Local/All fit.
  - downloads as cards.
  - radio-programming CSV with band, mode and explicit unknowns.
- **Local Information (admin):**
  - GET-based search, category/confidence/verification-age/state filters, sort, 40 per page;
  - shipped/edited/added badges and a hidden-entries list;
  - confirmations for hide, revert, remove and activate;
  - structured repeatable phone rows instead of `Label | number | type` text;
  - radio fields for radio entries (published code, sponsor and power are kept);
  - collapsible add and import sections;
  - an import summary by category with warnings.

  A map-based coordinate picker was **not** built: manual entry stays, see §5.
- **Mesh:**
  - overview rows (above);
  - admin map search and freshness filter;
  - a third position kind: "stored node list only" (dashed, muted, time unknown);
  - preview scenarios: active, disconnected with history, quiet, visitor privacy on (`?scenario=`). They are built in memory and stay operator-only.
- **FieldSync accounting:** see FIELDSYNC-DESIGN §15.
- **Cross-links:**
  - Situation Room → Emergency reference, Local numbers, First Aid;
  - Mesh → regional radio reference, "phones & internet down";
  - Emergency → Local, Situation, First Aid.

## 4. Validation

`tools/test_ui_foundation.php` (56 checks) covers:
- the CSS foundation rules;
- asset locations;
- that admin pages load nothing outside `/assets/` and `/admin/`;
- the Emergency page order and that every topic still renders;
- tile anchors;
- confirm and hash wiring.

Two other suites were extended:
- `test_local_info.php`: tiers, repeater unknowns, approximate markers, radio CSV, and admin search, filters, pagination and structured phone/radio saving. It runs in a throwaway copy of the tree.
- `test_mesh_web.php`: preview scenarios.

All of these are structural. The operator's screenshot checklist is in CHECKPOINTS.

## 5. Not done in this phase

- A map-based coordinate picker in the Local Information editor.
- A higher-detail shared offline basemap. LOCAL-INFO-DESIGN §10 assesses the options; no download was made.
