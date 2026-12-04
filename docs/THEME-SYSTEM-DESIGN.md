# Theme System Design

**Status (2026-12-04):** implemented. 13 themes in three groups, structural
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
| Retro & Specialty | `fieldstation` | Field Station | see §3c |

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

`php tools/test_theme_system.php` (264 assertions): PHP/JS/CSS id lists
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
