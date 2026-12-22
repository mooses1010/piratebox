# Readability, phones and accessibility (Phase 3, 2026-12-21)

How the website stays readable in every theme, works on a phone, and can be
used with a keyboard or screen reader, and how this is checked. This covers
the visitor pages, the admin pages and the Live Display. The Bridge and
Quarterdeck redesigns are separate, later work.

## 1. Rules for new work

- **Colours come from the theme tokens** (`--text-primary`, `--text-muted`,
  `--accent`, `--color-warning|danger|success`, `--danger-strong` /
  `--text-on-danger`). A new rule that sets its own colour gets measured by
  `tools/check_contrast.py`; keep it at 0 failures.
- **White text on a red alarm surface uses `--danger-strong`**, never
  `--color-danger`. The danger colours are tuned as *text* on dark panels and
  are too light to carry white text.
- **Don't fade things with `opacity` to show a state** (hidden, restricted,
  disabled). Faded text fails contrast. Use a dashed border, a different
  background or a word instead.
- **Every animation stops** under `prefers-reduced-motion: reduce`, and in
  the main stylesheet also under the visitor's own "animations off" choice
  (`html[data-motion="off"]`). `tools/test_readability.py` checks this.
- **A table goes inside a sideways-scrolling wrapper** (`.table-wrapper`,
  `.li-table-wrap`, `.gnss-table-wrap`, `.panel-table`, `.pb-scroll-x`), so a
  wide table scrolls by itself instead of the whole page.
- **Every form control has a label**: a visible `<label>`, a
  `visually-hidden` one, or `aria-label`. Status that appears later goes in
  `role="status"` or `role="alert"`.
- **No external resources.** Everything is served by the box (checked on
  every page).

## 2. Contrast

Target: WCAG 2.2 AA. 4.5:1 for ordinary text, 3:1 for large text and for
the edges of controls. `tools/check_contrast.py` reads the real stylesheets,
works out each of the 19 themes (the seasonal Christmas theme included), and
measures:

- text roles (primary, muted, link, warning, danger, success) on the page,
  panel and hover backgrounds, and text and placeholder on input fields;
- button text on the accent and accent-hover backgrounds;
- the accent as a control edge on every background (3:1);
- every rule that sets both a colour and a background (badges, 911 bar,
  alert tags, disabled buttons, tab states...), with transparency and
  `color-mix()` resolved;
- every rule that sets its own colour without a background, against all three
  backgrounds it can appear on.

A few rules sit on fixed surfaces of their own (map paper, the OLED preview's
black screen, the timer inside a button). The script measures those against
that surface. Decorative `::before`/`::after` ornaments are skipped.

Run: `python3 tools/check_contrast.py` (exit 1 on any failure),
`--table` for the summary below, `--all` for every pair.

**Before** (main at 404b89c; 2564 pairs, 268 below threshold; bold = fails):

| Theme | Text | Muted/page | Muted/panel | Muted/hover | Link/panel | Warn/panel | Danger/panel | OK/panel | Button | Button hover | Control edge | Lowest of all pairs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| default | 10.3 | **2.9** | **2.4** | **2.0** | 5.0 | 8.0 | **4.2** | 8.2 | **2.8** | **2.3** | 7.4 | 2.0 (text-muted on bg-panel-hover) |
| terminal | 10.0 | **3.0** | **2.8** | **2.4** | 13.7 | 12.5 | 6.5 | 13.7 | 14.2 | 15.2 | 16.0 | 1.2 (.utility-card:hover) |
| amber | 9.8 | **2.8** | **2.6** | **2.3** | 12.3 | 12.3 | 6.4 | 11.1 | 12.9 | 14.8 | 14.4 | 1.2 (.utility-card:hover) |
| lowlight | 9.3 | **3.1** | **2.9** | **2.6** | 7.4 | 7.9 | **4.4** | 7.2 | 7.6 | 9.8 | 8.7 | 1.1 (.utility-card:hover) |
| pirate | 12.8 | **3.8** | **4.1** | **3.5** | 8.7 | 5.4 | 7.7 | 5.6 | 8.7 | 6.3 | 9.2 | 1.2 (.ld-ach-medal on bg-panel-hover) |
| amethyst | 13.4 | 6.7 | 6.0 | 5.2 | 7.9 | 10.5 | 6.3 | 10.9 | 8.8 | 11.9 | 9.4 | 1.3 (.utility-card:hover) |
| rose | 13.7 | 7.1 | 6.4 | 5.5 | 8.0 | 10.2 | 6.1 | 10.3 | 8.6 | 11.0 | 9.6 | 1.2 (.utility-card:hover) |
| ocean | 13.3 | 7.2 | 6.3 | 5.2 | 8.3 | 10.0 | 6.4 | 9.6 | 9.7 | 12.0 | 10.2 | 1.4 (.utility-card:hover) |
| daylight | 16.2 | 5.5 | 6.2 | 5.2 | 6.5 | 5.9 | 6.5 | 5.4 | 6.5 | 9.0 | 6.5 | 1.2 (.utility-card:hover) |
| contrast | 19.8 | 14.4 | 13.6 | 10.4 | 13.8 | 13.8 | 7.1 | 15.3 | 14.7 | 17.0 | 14.7 | 1.4 (.utility-card:hover) |
| wired | 11.8 | 5.9 | 5.6 | 5.0 | 8.2 | 11.0 | 6.0 | 10.8 | 8.8 | 13.1 | 9.1 | 1.2 (.utility-card:hover) |
| sakura | 13.4 | 5.0 | 5.2 | 4.6 | 4.8 | 5.6 | 6.3 | 5.1 | 4.9 | 7.1 | 4.9 | 1.2 (.utility-card:hover) |
| fieldstation | 11.2 | 6.9 | 6.0 | 5.0 | 7.1 | 8.8 | 5.3 | 8.7 | 8.2 | 10.6 | 9.0 | 1.4 (.utility-card:hover) |
| nightsakura | 14.8 | 8.3 | 7.6 | 6.8 | 8.5 | 11.1 | 7.4 | 11.3 | 8.8 | 11.4 | 9.7 | 1.2 (.utility-card:hover) |
| mariner | 13.1 | 8.8 | 7.8 | 6.4 | 8.1 | 9.2 | 7.0 | 9.7 | 9.1 | 11.5 | 9.6 | 1.4 (.utility-card:hover) |
| neotokyo | 17.7 | 8.5 | 8.2 | 7.4 | 12.9 | 13.6 | 6.7 | 14.9 | 13.7 | 16.3 | 13.7 | 1.2 (.utility-card:hover) |
| cascadia | 14.0 | 8.4 | 7.6 | 6.5 | 10.4 | 10.3 | 7.5 | 10.7 | 11.6 | 13.9 | 12.1 | 1.3 (.utility-card:hover) |
| magi | 16.2 | 8.1 | 7.7 | 7.2 | 8.3 | 13.7 | 6.3 | 12.7 | 8.7 | 11.2 | 8.8 | 1.1 (.utility-card:hover) |
| christmas | 13.6 | 9.3 | 8.0 | 6.8 | 9.1 | 8.1 | 6.3 | 9.5 | 9.9 | 11.9 | 11.1 | 1.3 (.utility-card:hover) |

**After** (19 themes, 2488 pairs, 0 below threshold):

| Theme | Text | Muted/page | Muted/panel | Muted/hover | Link/panel | Warn/panel | Danger/panel | OK/panel | Button | Button hover | Control edge | Lowest of all pairs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| default | 10.3 | 6.9 | 5.6 | 4.7 | 5.6 | 8.0 | 5.6 | 8.2 | 7.0 | 7.8 | 8.2 | 4.6 (color-danger on bg-panel-hover) |
| terminal | 10.0 | 5.8 | 5.5 | 4.7 | 13.7 | 12.5 | 6.5 | 13.7 | 14.2 | 15.2 | 16.0 | 4.7 (text-muted on bg-panel-hover) |
| amber | 9.8 | 5.7 | 5.3 | 4.7 | 12.3 | 12.3 | 6.4 | 11.1 | 12.9 | 14.8 | 14.4 | 4.7 (text-muted on bg-panel-hover) |
| lowlight | 9.3 | 5.6 | 5.1 | 4.7 | 7.4 | 7.9 | 5.1 | 7.2 | 7.6 | 9.8 | 8.7 | 4.7 (color-danger on bg-panel-hover) |
| pirate | 12.8 | 5.0 | 5.5 | 4.6 | 8.7 | 5.4 | 7.7 | 5.6 | 8.7 | 6.3 | 9.2 | 4.6 (color-warning on bg-panel-hover) |
| amethyst | 13.4 | 6.7 | 6.0 | 5.2 | 7.9 | 10.5 | 6.3 | 10.9 | 8.8 | 11.9 | 9.4 | 5.2 (text-muted on bg-panel-hover) |
| rose | 13.7 | 7.1 | 6.4 | 5.5 | 8.0 | 10.2 | 6.1 | 10.3 | 8.6 | 11.0 | 9.6 | 5.3 (color-danger on bg-panel-hover) |
| ocean | 13.3 | 7.2 | 6.3 | 5.2 | 8.3 | 10.0 | 6.4 | 9.6 | 9.7 | 12.0 | 10.2 | 5.2 (text-muted on bg-panel-hover) |
| daylight | 16.2 | 5.5 | 6.2 | 5.2 | 6.5 | 5.9 | 6.5 | 5.6 | 6.5 | 9.0 | 6.5 | 4.6 (color-success on bg-panel-hover) |
| contrast | 19.8 | 14.4 | 13.6 | 10.4 | 13.8 | 13.8 | 7.1 | 15.3 | 14.7 | 17.0 | 14.7 | 5.5 (color-danger on bg-panel-hover) |
| wired | 11.8 | 5.9 | 5.6 | 5.0 | 8.2 | 11.0 | 6.0 | 10.8 | 8.8 | 13.1 | 9.1 | 5.0 (text-muted on bg-panel-hover) |
| sakura | 13.4 | 5.0 | 5.2 | 4.6 | 5.3 | 5.6 | 6.3 | 5.5 | 5.4 | 7.1 | 5.4 | 4.6 (text-muted on bg-panel-hover) |
| fieldstation | 11.2 | 6.9 | 6.0 | 5.0 | 7.1 | 8.8 | 5.6 | 8.7 | 8.2 | 10.6 | 9.0 | 4.7 (color-danger on bg-panel-hover) |
| nightsakura | 14.8 | 8.3 | 7.6 | 6.8 | 8.5 | 11.1 | 7.4 | 11.3 | 8.8 | 11.4 | 9.7 | 6.5 (.badge) |
| mariner | 13.1 | 8.8 | 7.8 | 6.4 | 8.1 | 9.2 | 7.0 | 9.7 | 9.1 | 11.5 | 9.6 | 5.8 (color-danger on bg-panel-hover) |
| neotokyo | 17.7 | 8.5 | 8.2 | 7.4 | 12.9 | 13.6 | 6.7 | 14.9 | 13.7 | 16.3 | 13.7 | 5.4 (html[data-theme="neotokyo"] .hero .hero-) |
| cascadia | 14.0 | 8.4 | 7.6 | 6.5 | 10.4 | 10.3 | 7.5 | 10.7 | 11.6 | 13.9 | 12.1 | 6.4 (color-danger on bg-panel-hover) |
| magi | 16.2 | 8.1 | 7.7 | 7.2 | 8.3 | 13.7 | 6.3 | 12.7 | 8.7 | 11.2 | 8.8 | 5.8 (color-danger on bg-panel-hover) |
| christmas | 13.6 | 9.3 | 8.0 | 6.8 | 9.1 | 8.1 | 6.3 | 9.5 | 9.9 | 11.9 | 11.1 | 5.4 (color-danger on bg-panel-hover) |

What changed, all in shared tokens and shared rules (no per-page overrides):

- **Default theme:** muted text `#606085` → `#a0a0ba`; button text white →
  `#14142a` on the lavender accent (2.8 → 7.0); accent `#8c8dff` → `#9697ff`;
  danger `#ff4444` → `#ff7777`.
- **Lowlight:** muted `#6b5f52` → `#968776`, danger `#c2634a` → `#c8725b`.
  The page and main text are unchanged, so it stays as dim as before. Only the
  faintest text came up to the floor.
- **Terminal / Terminal Amber:** muted green `#2f6b45` → `#469e66`, muted
  amber `#7a5220` → `#bd7f31`. Same hues, phosphor look unchanged.
- **Pirate:** muted `#8a7454` → `#746146` (darker on its light parchment).
  **Sakura:** accent `#c2416e` → `#b83b67`, success `#2f7a4a` → `#2d7446`.
  **Daylight:** success `#1e7a3c` → `#1d773a`. **Field Station:** danger
  `#ff6f52` → `#ff765a`. All changes alter lightness only, never hue.
- **New tokens `--danger-strong` (`#b3261e`) and `--text-on-danger` (white)**,
  6.5:1, shared by all themes, for the 911 bar, unread badges and the Live
  Display's alert tags, which were 2.2 to 3.1 in every theme.
- **Utility card hover** kept the button text colour on a panel background
  (1.1 to 1.4 in every theme); it now uses the main text colour.
- **Disabled buttons** were faded to 2.75. They now have muted text, a dashed
  edge and the hover background, so they are readable and still clearly off.
  The same applies to the mesh segment buttons, restricted channel cards and
  hidden-entry cards in moderation.
- **Radio licence badges, figure captions, the Live Display's rain figures,
  medals and radio dots** use tokens or token mixes instead of fixed colours
  that failed on some themes.
- **Placeholders** use the muted colour at full strength (browsers fade them
  by default).

## 3. Phones: layout

- **Nothing pushes the page sideways.** Long words, URLs and file names in
  visitor text, chat, file lists and table cells break where needed; images
  and video fit the screen; every table on every page sits in a scrolling
  wrapper (checked on all 60 pages); no fixed width over 320 px outside one.
- **Touch targets of at least 44 px** where the pointer is a finger
  (`@media (pointer: coarse)`): buttons, fields, menus, the menu button,
  expandable sections, admin area links. Checkboxes and radio buttons are
  larger too.
- **Fields at 16 px or more on touch screens,** so iOS doesn't zoom into a
  field and stay zoomed.
- **The phone menu** has whole rows to tap, with separators.
- **Line length on wide screens:** the uncapped pages (Logbook, Bulletin,
  chat, admin home) are now capped at a readable width and centred. The
  others were already capped (`.help-section` 700 px, `.radio-page` 900 px,
  `.sit-page` 1100 px).
- Form fields fill their column exactly (`box-sizing`) instead of stopping
  at 96%, so they line up with the buttons.

## 4. Admin navigation on phones

The admin home's links lived in the navigation bar, whose menu is hidden
under 768 px. On a phone there was no menu button, so they were unreachable.

- `includes/admin_nav.php` holds the one list of admin areas, each with a
  sentence on what it is for.
- **The admin home** shows that list in the page itself, as cards that
  wrap to one column on a phone, plus a link back to PirateBox. It needs no
  script and no hidden menu.
- **Every admin page** has an "All admin areas" section under its breadcrumb
  (a `<details>` element, closed by default), marking the current page.
  Sub-pages (mesh map, mesh preview, panel labels) are reached from their
  parent page, as before.
- `tools/test_readability.py` checks that every admin page file is linked
  from the home and carries the section.

## 5. Chat on phones (iPhone keyboard)

- The chat page used `height: 100vh`. On iOS that counts the area behind
  the browser's own bars, so the input sat under them. It now uses `100dvh`
  (the visible height), with `100vh` kept for older browsers.
- iOS doesn't shrink even `dvh` for the on-screen keyboard. While the chat
  is open, `community.js` follows `visualViewport` and sets
  `--pb-visible-height`, so the message list shrinks and the input stays
  above the keyboard. The newest message stays in view if you were at the
  end. It leaves the layout alone while pinch-zoomed. Browsers without
  `visualViewport` keep the CSS height.
- Bottom padding respects the home indicator (`env(safe-area-inset-bottom)`).
- On narrow screens the name field gets its own row and the message field
  and Send button share the next. In landscape on a phone the page heading
  is hidden to leave room for messages.
- The fields have labels (visually hidden), the message field shows "send"
  on the keyboard's return key, and the name field offers saved nicknames.

## 6. Keyboard, screen readers and status

- **Visible focus everywhere:** a 3 px accent outline on any focused link,
  button, field or summary (`:focus-visible`, zero specificity, so components
  with their own focus style keep it). The accent is at least 3:1 on every
  background.
- **Skip link** ("Skip to content") as the first thing on every page with the
  main navigation, and "Skip to admin areas" on the admin home.
- **One heading level 1 per page and no skipped heading levels** on all 60
  pages. The Live Display has a hidden heading.
- **Labels:** chat fields, the Local Information pack upload and the mesh
  message box gained labels. The Help page's status table has row headers.
  The touch panel's keypad layout table is marked as layout.
- **Upload progress** is a real `progressbar` with its value, plus a written
  "42% sent (21 of 50 MiB)" under the bar.
- **Unread badges** read "3 new" to a screen reader. The eye still sees "3".
- **Status messages** already used `role="status"`/`role="alert"`
  (Phase 2); `check_pages.py` checks that every control has a name.
- The GNSS admin page no longer prints PHP warnings when the private trip
  file is missing (it shows no trips instead).

## 7. Motion

The animated stripe on the Upload button while uploading was the one
animation that neither the system's reduced-motion setting nor PirateBox's
own "animations off" stopped. It stops under both now; the progress bar still
fills. The OLED/LCD previews' pixel rendering and the Live Display's
animations are unchanged. They already respected both settings, and the test
now holds every animation to that.

## 8. How it is checked, and what still needs eyes

Automated (run on every change; the box has no browser engine, and none was
installed):

| Check | What |
|---|---|
| `tools/check_contrast.py` | every theme, every measured pair (section 2) |
| `tools/check_pages.py` | all 60 pages, Normal and Emergency Mode (in isolation, `PIRATEBOX_MODE_TEST_ROOT`), with empty boards and with boards full of long messages, markup, long names, words, URLs and file names: status, language, viewport, one top heading, heading order, labels, alt text, names of buttons and links, duplicate ids, table headers, tables in scroll wrappers, fixed widths, escaped markup, PHP warnings, nothing loaded from outside the box |
| `tools/test_readability.py` | the two above as tests, plus: admin areas reachable, skip link, every animation stoppable, no fixed widths over a phone, no newer JavaScript syntax, the rules phones depend on |
| `tools/test_community_js.py` | chat keyboard handling, upload progress text and value, badges |

**Not verifiable without a real screen** (the operator checks these by eye):

- the overall look of each theme after the token changes, especially
  Default, Lowlight in the dark, Terminal and Terminal Amber;
- text over gradients, pictures and textures (the hero areas, theme
  ornaments). The script measures against the theme background, not the
  picture;
- the iPhone keyboard in chat (portrait and landscape);
- phone (360-390 px), tablet (768 px), desktop (1440 px) and ultrawide
  (3440 px) layouts;
- the map viewer (its map files exist only on the box, so the test copy
  renders it with the map missing).

## 9. Deployment and acceptance record

**Deployed 2026-12-21 20:38 PST** (`0dd6148`, live `VERSION` clean). 25 web
files, the same list as the git diff from the previous live version
`f7c129e`; additive, no data, uploads or settings touched; no service
restarted; Normal Mode kept (saved choice unchanged). Rollback snapshot:
`~/piratebox-backups/pre-phase3-web-20261221-203747.tar.gz` (+ `.files`,
`.new-files`: remove `includes/admin_nav.php` on rollback), or redeploy
`404b89c`.

**Automated results (before deployment, in the worktree):**

| Check | Result |
|---|---|
| `tools/check_contrast.py` | 19 themes, 2488 pairs, 0 below AA (268 before) |
| `tools/check_pages.py` | 60 pages x Normal/Emergency (isolated) x empty/full boards, 0 problems |
| `tools/test_readability.py` | 11/11 |
| Full regression, 105 suites | all pass (OLED Flair's slow Daemon class run test by test; the Travel Mode test fixed to read fixtures only, 47/47) |

**Live checks after deployment (read-only, from the box):** all public
pages 200 (home, chat, Logbook, Bulletin, Help, themes, Utility, Captain's
Log with Lost & Found, situation, mesh, Live Display and its data, board
counts); new markup live (skip link, chat labels, upload progressbar,
season attribute); Live Display data valid; admin pages refuse without the
password (401, HTTP and HTTPS), so Phase 1 protection holds; all 25 live
files identical to the repo; no new nginx errors; no failed services.

**Operator acceptance (2026-12-21):** desktop browser checks **passed**
(visual check by the operator). **Phone, tablet and physical-keyboard checks
are deferred, not manually verified**; the operator accepted the automated
results for those and will report anything found in normal use. They do not
block Phase 3.

**Originally listed as needing operator browser acceptance:** the visual checks in
section 8 (themes by eye, phone/tablet/desktop/ultrawide, iPhone chat
keyboard, admin areas on a phone, OLED/LCD previews, posting, uploading
and moderation on the live box). Nothing above is a substitute for it.
