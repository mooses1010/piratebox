# Theme System Design

**Status (2026-12-04, updated PM):** implemented. 18 themes in three groups
(five specialty themes added in the afternoon: §3d-3h), structural
tokens, a theme previews page and an animation preference. Supersedes the
"how it works" part of `docs/OPERATIONAL-DECISIONS.md` → "Lightweight Theme
System" (round 8) and "Round 9: Theme Selector Regression"; those entries
remain the history.

## 1. Principles (unchanged from round 8)

- **Client-side only.** One `localStorage` key (`piratebox_theme`) in the
  visitor's own browser. No cookie, no server state, never affects another
  visitor. Invalid, missing or unreadable values fall back to the default
  look.
- **Applied before first paint.** `assets/scripts.js` loads synchronously in
  `<head>` and sets `data-theme` on `<html>` before `<body>` is parsed.
- **Offline.** No web fonts, CDNs or image files. Fonts are local system
  font stacks; decorations are CSS gradients and inline `data:` SVG written
  for this project. `tools/test_theme_system.php` fails if `styles.css`
  contains any `http(s)://` URL, `@import` or `@font-face`.

## 2. Token layers

| Layer | Where | Who must set it |
|---|---|---|
| **Colour tokens** (`--bg-page`, `--bg-panel`, `--bg-panel-hover`, `--bg-input`, `--text-primary`, `--text-on-accent`, `--text-muted`, `--accent`, `--accent-hover`, `--border-subtle`, `--color-warning`, `--color-danger`, `--color-success`) | first `:root {}` block; per theme `:root[data-theme="x"] {}` | **Every** theme, all 13 tokens (test-enforced) |
| **Structure tokens** (`--font-body`, `--font-heading`, `--font-mono`, `--heading-transform`, `--heading-spacing`, `--heading-weight`, `--radius-panel`, `--radius-control`, `--shadow-panel`, `--page-texture`) | second `:root {}` block; per theme `html[data-theme="x"] {}` | Optional; defaults reproduce the original look exactly |

The structure tokens replaced every previously hard-coded body/monospace
font, the repeated panel `box-shadow`, and heading case. One shared rule
applies `--radius-panel` / `--radius-control` to the panel and control
selectors, so no component rule is duplicated per theme.

Specialty decoration (scanlines, petals, rivets, brackets) lives in a short
`html[data-theme="x"] …` section per theme at the end of `styles.css`.

## 3. Themes

| Group | id | Name | Character |
|---|---|---|---|
| Classic | `default` | PirateBox (Default) | original dark slate / periwinkle |
| Classic | `pirate` | Pirate | parchment light theme |
| Classic | `lowlight` | Low Light | dim warm night theme |
| Colors | `amethyst` | Amethyst | deep violet, lilac accent |
| Colors | `rose` | Rose | dark rose, blush accent |
| Colors | `ocean` | Ocean | night-sea blue, cyan accent |
| Colors | `daylight` | Daylight | bright neutral light theme for sunlight |
| Colors | `contrast` | High Contrast | white on black, yellow accent, 2 px borders, underlined links, 3 px focus ring |
| Retro & Specialty | `terminal` | Terminal | green phosphor (unchanged) |
| Retro & Specialty | `amber` | Amber CRT | amber phosphor (unchanged) |
| Retro & Specialty | `wired` | The Wired | see §3a |
| Retro & Specialty | `sakura` | Sakura | see §3b |
| Retro & Specialty | `nightsakura` | Midnight Sakura | see §3d |
| Retro & Specialty | `fieldstation` | Field Station | see §3c |
| Retro & Specialty | `mariner` | Mariner | see §3e |
| Retro & Specialty | `neotokyo` | Neo Tokyo | see §3f |
| Retro & Specialty | `cascadia` | Cascadia | see §3g |
| Retro & Specialty | `magi` | MAGI | see §3h |

All five pre-existing ids are kept, so saved preferences keep working. The
gap analysis that chose the new solid themes: the set had no purple, pink,
blue, plain-light or accessibility theme; teal/cyan was folded into Ocean
rather than adding a near-duplicate.

### 3a. The Wired

An original late-90s network-terminal identity inspired by the mood of
*Serial Experiments Lain* and early-internet Japan. **No artwork, logos,
characters, text or audio from the series is used.**

- Palette: near-black violet page, muted lilac accent, slate-blue secondary.
- Type: system sans for body text; monospace, lowercase, widely tracked
  headings wrapped in `[ … ]`; navbar brand gets a `// local node` tag.
- Static CRT scanlines (one fixed overlay, no animation) and a faint grid.
- Panels: hairline borders with accent corner brackets.
- Horizon: an original SVG silhouette of telephone poles and sagging wires
  fixed along the bottom of the screen (smaller on phones).
- Motion: a blinking `_` cursor after hero taglines (the only animation).

### 3b. Sakura

- Palette: blush page gradient, cream panels, deep rose accent (#c2416e, 4.75:1
  on panels), dark plum text.
- Type: serif headings, no uppercase, a soft gradient rule under headings.
- Shapes: 16 px rounded panels, pill buttons and inputs, rose-tinted shadows.
- Decoration: faint tiled blossom pattern; an original flowering-branch SVG
  in the corner of hero cards.
- Motion: one fixed, composited layer of petals drifting slowly
  (`transform` only, 38 s loop, 55% opacity). Off under reduced motion or
  the visitor's "Animations: off" choice.

### 3c. Field Station

Rugged expedition kit: olive drab, khaki text, signal-amber accent;
condensed uppercase stencil-style headings; riveted plate panels (radial
gradients, no images); a hazard-stripe band on hero cards; amber tagline
badge; faint topographic contour texture; tabular numerals on readouts.

### 3d-3h. Second specialty set (2026-12-04 PM)

The operator named Sakura and The Wired as the quality bar: a distinct
palette *and* type, shape, a signature decoration and at most one restrained
motion. Each theme below follows that recipe. Concepts offered and not built:
**Amber Terminal** (the existing Amber CRT already covers it; a second amber
phosphor theme would be a near-duplicate). Artwork is original; readable SVG
sources and the encoder are in `tools/theme_art.py` (`--check` verifies
styles.css carries the current art).

| Theme | Palette | Type and shape | Signature decoration | Motion |
|---|---|---|---|---|
| **Midnight Sakura** (`nightsakura`) | plum-black page, aubergine panels, luminous pink accent | Sakura's serif headings, 16 px panels, pill controls, glowing heading rule | pale moon with halo (fixed, upper right), faint star field + plum blossom tile, moonlit branch whose blossoms glow on hero cards | petals drift 46 s, the other way from Sakura's, 42% opacity |
| **Mariner** (`mariner`) | deep ocean blue, brass/antique gold accent, warm chart-paper text | serif uppercase headings with a brass diamond rule, italic gold tagline, chart **neatline** panels (hairline + inner brass rule), "· chart room" brand tag | chart grid with italic soundings and a depth contour; large brass compass rose (fixed, lower right); small rose on hero cards | a slow swell along the bottom (32 s, translate only) |
| **Neo Tokyo** (`neotokyo`) | deep indigo-black, neon cyan accent, magenta secondary | wide-tracked uppercase sans with glow, square panels with a magenta top-left notch and cyan bottom-right notch, skewed two-tone heading bar, "// 電脳 net" brand tag | night skyline with lit windows, a broadcast tower and neon signs (fixed, bottom); dot-matrix page texture | faint digital rain behind panels (16 s, 9% opacity); the magenta tagline "sign" stutters twice every 11 s |
| **Cascadia** (`cascadia`) | forest-night green, fog-white text, lichen accent, cedar trim | serif uppercase headings each led by a small fir, cedar top edge on panels, routed-cedar trail-sign tagline, "· ranger station" brand tag | three ridgelines of firs below a snow-capped volcanic peak (fixed, bottom); topographic contours | fog banks drift across the trees (100 s, alternate) |
| **MAGI** (`magi`) | black, industrial orange accent, signal red | heavy serif uppercase "command" headings with a tick-scale rule, mono tagline/buttons/readouts; panels with an orange tab, red corner lamp and a tick-rail along the bottom edge; "// command terminal" brand tag | hex lattice texture, instrument arcs (fixed, lower left), vignette, hex cluster on hero cards | the red status lamp before the tagline pulses (2.6 s) |

MAGI is Evangelion-*inspired* in mood only: no logos, names, text or artwork
from the series. Its lamp is decorative and says nothing about system state
(the theme deliberately shows no "nominal"/"online" text that could be
mistaken for a real status readout).

All five: every animation is `transform`/`opacity` on one layer, stops under
`prefers-reduced-motion` and under the themes page's "Animations: off"
(test-enforced per theme); decorations hide in print; the Emergency hero
override (§5) suppresses hero decorations; mobile breakpoints shrink or hide
corner art and brand tags. New pages' cards (`.sit-card`, `.mesh-card`) are
included in each theme's panel selectors.

## 4. Selector, previews page and motion preference

- The navbar `<select>` groups themes with `<optgroup>` and ends with
  **"Preview all themes…"** (`value="__gallery"`), which scripts.js turns
  into navigation to `/themes.php` instead of applying it.
- **`/themes.php`** shows every theme as a card with a live mini-preview.
  Each preview's custom properties are inlined from `styles.css` itself by
  `piratebox_theme_tokens()` (includes/theme.php), so previews cannot drift
  from the real theme. "Use this theme" buttons drive the navbar select, so
  there is still exactly one apply-and-save code path.
- **Animations on/off** (themes page): a second local key,
  `piratebox_motion`, sets `data-motion="off"` on `<html>`. Independently,
  `prefers-reduced-motion: reduce` always stops theme animations. Only the
  theme system's own two animations are targeted; nothing else changes.

## 5. Emergency Mode

Specialty `.hero` rules outrank the plain `.hero-emergency` rule, so the
warning edge (`4px var(--color-warning)`) and warning tagline colour are
restated at theme specificity, and decorations (branch, hazard stripe,
cursor) are suppressed on the emergency hero.

## 6. Performance

All additions are CSS in the one existing stylesheet (about +20 KB, cached
like before): no new requests, no web fonts, no images. Static decorations
are fixed backgrounds painted once. The only continuous animation (Sakura
petals) animates `transform` on one composited layer; the Wired cursor is a
`steps()` opacity blink on one pseudo-element.

## 7. Tests

`php tools/test_theme_system.php` (383 assertions as of 2026-12-04 PM): PHP/JS/CSS id lists
agree; every theme defines all 13 colour tokens; groups cover each id once;
legacy ids preserved; `<optgroup>` and gallery option rendered; en/es labels
and descriptions; preview token extraction; offline-only stylesheet;
reduced-motion coverage; Emergency hero override; and WCAG contrast for
every new theme: text ≥ 7:1, muted text, links (accent on page and panel),
warning/danger/success and accent-button text ≥ 4.5:1.

**Not verifiable on the Pi:** no browser or JavaScript engine is installed,
so real rendering and script execution are not tested here. scripts.js was
checked only for structure (balanced brackets, strings and regexes) by a
throwaway checker. A look at each theme on a phone and a desktop browser is
still owed.

## 8. Christmas Harbor (seasonal, 2026-12-04)

A harbour on a winter night, in its own **Seasonal** group: opt-in only,
never selected by date, never removed after the holidays.

- **Palette:** evergreen-midnight page `#0b1a1d`, panels `#12282b`, ivory
  text `#f7f0e1`, warm gold accent `#e8c26a`; decorative cranberry `#b3203a`
  is deliberately *not* the danger colour (`#ff7f86`), so alerts stay alerts.
  All pairs pass the same WCAG AA checks as the other themes.
- **Motifs (original art, `tools/theme_art.py` `christmas-*`):** a harbour
  silhouette fixed along the bottom (snowy hills, lit cottages, a lighthouse
  with a soft beam, a schooner "dressed" with a tree of masthead lights);
  an evergreen garland swag with ornaments and a bow on hero cards; a string
  of lights under the navigation bar; faint snowflake/star page texture;
  star-centred heading rules; Palatino-family headings (local fonts only).
- **Motion:** falling snow (one transform-only layer, 38 s loop) and a slow
  opacity twinkle on the light string. Both stop under
  `prefers-reduced-motion` and the site's animations-off switch.
- **Live Display:** wreath-and-bow clock, light string across the stage,
  gold-edged panels with a cranberry crown (see LIVE-DISPLAY-DESIGN.md §12).

**Final polish (2026-12-04, late):** the harbour strip was redrawn as a
layered scene (≈13 KB SVG, same 1200×200 box): far snow-capped ridges,
mid hills with a snow line and snowy firs, six cottages with snow-laden
roofs, chimneys, warm glowing windows and red doors reflected in the
water, a striped lighthouse with lantern glow and a soft beam, and a
two-masted schooner (bowsprit, rigging, cabin light, light string with a
star topper) with reflections. The garland gained snow dabs and pine cones.
Static art only - no new animation. Height `min(200px, 24vh)` at 0.75
opacity so it stays behind content; in Emergency Mode (homepage
`.hero-emergency` or Live Display `.ld-emergency`) the snowfall and light
twinkle stop.

## Seasonal default: Christmas Harbor every December (2026-12-05)

- **When:** December 1 00:00 to January 1 00:00, local time, every year,
  with no operator step. Outside December the normal default returns.
- **Whose clock:** PirateBox's own (RTC/NTP), in the configured zone
  (`piratebox_get_device_timezone()`, DST through IANA rules), never the
  visitor's device. A clock before 2026 (e.g. an RTC reset to 1970) gives
  no seasonal default at all.
- **How:** `includes/season.php` stamps `data-season-theme="christmas"`
  on every page's `<html>` (all 49 pages; a test fails if one is missed).
  The pre-paint script applies it only when this browser has **no saved
  theme**; any explicit choice, including "PirateBox / Default", wins and
  is never overwritten (nothing is written to storage by the season).
  Live Display: URL theme, then its own per-device theme, then the site
  theme, then the seasonal default.
- **Emergency Mode:** unchanged - its warning styling overrides every
  theme (`html[data-theme] .hero-emergency ...`), so it applies to the
  seasonal theme the same way.
- Adding another season is one line in `PIRATEBOX_SEASONAL_THEMES`.

### Seasonal table format (2026-12-05, second pass)
`PIRATEBOX_SEASONAL_THEMES` is a list of `[theme, "MM-DD" start, "MM-DD" end)`
in PirateBox's local zone:
- the end date is exclusive;
- end <= start means the season wraps over New Year;
- the first matching row wins.

Today it holds one row, `['christmas', '12-01', '01-01']`, which behaves
exactly as before. `piratebox_season_pick()` is unit-tested with
partial-month, wrapping and overlapping demo seasons.
