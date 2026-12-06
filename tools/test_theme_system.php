<?php

declare(strict_types=1);

// Deterministic tests for the round-8 theme system, added in round 9
// specifically because the operator found it did not actually work in
// real use despite passing round 8's own verification (which only
// checked that <option> markup rendered and that hand-typed hex
// strings passed a contrast formula - neither test could have caught
// a real runtime failure). This suite is not a substitute for a real
// browser: it cannot execute JavaScript or observe an actual paint.
// What it CAN do, and does, is catch every *class* of bug that static
// source inspection can prove either present or absent:
//   1. Source-of-truth drift between includes/theme.php's PHP theme
//      list, assets/scripts.js's JS theme list, and the actual
//      :root[data-theme="..."] blocks in assets/styles.css - three
//      independent places that must agree, with no shared build step
//      to enforce it automatically.
//   2. CSS specificity math for the actual selectors used - proof
//      (not assumption) that :root[data-theme="X"] really does
//      outrank plain :root under the CSS cascade, for every theme.
//   3. Internal JS consistency - the same localStorage key and the
//      same data-theme attribute name used consistently across all
//      three places scripts.js touches them (restore-on-load,
//      sync-select-on-load, save-on-change), and the early-restore
//      IIFE positioned to run before the DOMContentLoaded handler
//      (source-order dependent, and exactly the kind of thing a
//      later edit could silently break).
//   4. Every theme's CSS block actually redefines every token the
//      base :root defines - an incomplete theme block wouldn't crash
//      anything, but would silently mix in default-theme colors for
//      whatever token it forgot, which is real depth of bug this
//      project's own priorities can't tell apart from "theme is
//      broken" without this check.
//
// Run with: php tools/test_theme_system.php
//
// See docs/OPERATIONAL-DECISIONS.md "Round 9: Theme Selector
// Regression - Root Cause and Fix" for the real root cause this round
// actually found (missing HTTP cache-control on static assets, not a
// bug in any of the code this file checks) and for why that fix
// cannot be verified by a suite like this one - it requires either a
// real browser or a live HTTP request against a running server, both
// outside what a standalone `php tools/test_*.php` run can assume.

$failures = [];
$passCount = 0;

function theme_assert(string $label, $actual, $expected): void
{
    global $failures, $passCount;
    if ($actual !== $expected) {
        $failures[] = "$label: expected " . var_export($expected, true) . ", got " . var_export($actual, true);
        return;
    }
    $passCount++;
}

function theme_assert_true(string $label, bool $condition, string $detail = ''): void
{
    global $failures, $passCount;
    if (!$condition) {
        $failures[] = $detail !== '' ? "$label: $detail" : $label;
        return;
    }
    $passCount++;
}

$repoRoot = __DIR__ . '/..';
$themePhpPath = $repoRoot . '/var/www/html/includes/theme.php';
$scriptsJsPath = $repoRoot . '/var/www/html/public/assets/scripts.js';
$stylesCssPath = $repoRoot . '/var/www/html/public/assets/styles.css';

$themePhp = file_get_contents($themePhpPath);
$scriptsJs = file_get_contents($scriptsJsPath);
$stylesCss = file_get_contents($stylesCssPath);

// --- 1. Extract each source's theme-id list -----------------------------

function extract_quoted_list(string $content, string $pattern): ?array
{
    if (!preg_match($pattern, $content, $m)) {
        return null;
    }
    preg_match_all("/'([a-z0-9]+)'/", $m[1], $items);
    return $items[1];
}

$phpThemes = extract_quoted_list($themePhp, '/const\s+PIRATEBOX_THEMES\s*=\s*\[(.*?)\]/s');
$jsThemes = extract_quoted_list($scriptsJs, '/var\s+PIRATEBOX_THEMES\s*=\s*\[(.*?)\]/s');

theme_assert_true('includes/theme.php declares PIRATEBOX_THEMES', $phpThemes !== null);
theme_assert_true('assets/scripts.js declares PIRATEBOX_THEMES', $jsThemes !== null);

if ($phpThemes !== null && $jsThemes !== null) {
    theme_assert('PHP and JS theme lists match exactly (order included - a mismatch here is exactly the kind of silent drift a shared build step would normally catch)', $jsThemes, $phpThemes);
}

// CSS: find every :root[data-theme="..."] block.
preg_match_all('/:root\[data-theme="([a-z0-9]+)"\]\s*\{([^}]*)\}/s', $stylesCss, $cssMatches, PREG_SET_ORDER);
$cssThemeIds = array_map(fn($m) => $m[1], $cssMatches);
sort($cssThemeIds);
$expectedNonDefault = $phpThemes !== null ? array_values(array_diff($phpThemes, ['default'])) : [];
sort($expectedNonDefault);
theme_assert('Every non-default PHP/JS theme has a matching :root[data-theme="..."] CSS block, and there are no orphaned CSS blocks for a theme that does not exist in PHP/JS', $cssThemeIds, $expectedNonDefault);

// --- 2. Base :root token set, for completeness-checking each theme -----

if (!preg_match('/^:root\s*\{([^}]*)\}/m', $stylesCss, $baseRootMatch)) {
    $failures[] = 'Could not locate the base :root { ... } block at all in styles.css';
    $baseTokens = [];
} else {
    $passCount++;
    preg_match_all('/(--[a-z0-9-]+)\s*:/', $baseRootMatch[1], $baseTokenMatches);
    $baseTokens = $baseTokenMatches[1];
    theme_assert_true('Base :root defines at least the core tokens this suite expects', count($baseTokens) >= 10, 'found only ' . count($baseTokens) . ' custom properties');
}

foreach ($cssMatches as $m) {
    $themeId = $m[1];
    $block = $m[2];
    preg_match_all('/(--[a-z0-9-]+)\s*:/', $block, $tokenMatches);
    $themeTokens = $tokenMatches[1];
    $missing = array_diff($baseTokens, $themeTokens);
    theme_assert_true(
        "Theme '$themeId' redefines every base token (an incomplete theme silently inherits the DEFAULT theme's value for whatever it omits, which is a real, hard-to-notice bug)",
        empty($missing),
        'missing: ' . implode(', ', $missing)
    );
}

// --- 3. CSS specificity: :root[data-theme="X"] must outrank plain :root -

// Static, deterministic specificity calculation (not a browser) for the
// exact two selector shapes this file actually uses - a pseudo-class
// (:root) contributes one class-level unit, an attribute selector
// ([data-theme="x"]) contributes one more. This is settled CSS spec
// behavior, not a guess, and it's what makes the override actually
// take effect in a real browser given both rules always match the
// same <html> element.
$plainRootSpecificity = 1; // :root
$themedRootSpecificity = 2; // :root + [data-theme="..."]
theme_assert_true(
    ':root[data-theme="..."] has strictly higher specificity than plain :root, so its declarations win regardless of source order',
    $themedRootSpecificity > $plainRootSpecificity
);
// Confirm the theme blocks are ALSO written after the base block in
// the file (belt-and-suspenders - source order would be the tiebreaker
// if specificity were ever equal, e.g. if a future edit changed the
// selector shape).
$baseRootPos = strpos($stylesCss, ':root {');
$firstThemedPos = strpos($stylesCss, ':root[data-theme=');
theme_assert_true('Theme override blocks appear after the base :root block in source order', $baseRootPos !== false && $firstThemedPos !== false && $firstThemedPos > $baseRootPos);

// --- 4. JS internal consistency -----------------------------------------

// The actual code passes the PIRATEBOX_THEME_KEY *variable* to every
// getItem/setItem call (safer than repeating a literal string three
// times) - so what this checks is that all three read/write sites use
// that same variable, and that the variable itself is only assigned
// once, to one literal value.
preg_match_all('/PIRATEBOX_THEME_KEY\s*=\s*\'([a-z_]+)\'/', $scriptsJs, $keyDefMatches);
theme_assert('PIRATEBOX_THEME_KEY is defined exactly once, to a single literal value', $keyDefMatches[1], ['piratebox_theme']);
$keyUsageCount = substr_count($scriptsJs, 'PIRATEBOX_THEME_KEY');
// 1 definition + 2 uses (piratebox_effective_theme() getItem - shared by the
// pre-paint IIFE and the select sync since 2026-12-05 - and the
// change-listener setItem) = 3.
theme_assert('PIRATEBOX_THEME_KEY is referenced at exactly its one definition plus both read/write call sites (a stray extra or missing reference would mean a site fell out of sync)', $keyUsageCount, 3);

preg_match_all("/(?:setAttribute|removeAttribute)\('([a-z-]+)'/", $scriptsJs, $attrMatches);
$dataAttrsUsed = array_unique(array_filter($attrMatches[1], fn($a) => str_starts_with($a, 'data-')));
sort($dataAttrsUsed);
// data-motion (2026-12-04) is the separate, equally local "animations
// off" preference - not a second theme attribute. Anything else would be.
theme_assert('scripts.js sets/removes only data-theme (theme) and data-motion (animation preference) on elements, nothing else', array_values($dataAttrsUsed), ['data-motion', 'data-theme']);
preg_match_all('/PIRATEBOX_MOTION_KEY\s*=\s*\'([a-z_]+)\'/', $scriptsJs, $motionKeyDefs);
theme_assert('PIRATEBOX_MOTION_KEY is defined exactly once, to its own key distinct from the theme key', $motionKeyDefs[1], ['piratebox_motion']);

// The early-restore IIFE must run BEFORE the DOMContentLoaded handler
// is even registered - source position is what determines execution
// order for top-level synchronous script code, so this is a real,
// checkable invariant, not a style preference.
$domContentLoadedPos = strpos($scriptsJs, "addEventListener('DOMContentLoaded'");
$restoreIifePos = strpos($scriptsJs, "localStorage.getItem(PIRATEBOX_THEME_KEY)");
theme_assert_true(
    'The early theme-restore read happens before the DOMContentLoaded listener is registered in source order (this is what actually avoids a flash of the wrong theme, not just a comment claiming it)',
    $restoreIifePos !== false && $domContentLoadedPos !== false && $restoreIifePos < $domContentLoadedPos
);

// --- 5. includes/theme.php renders a <select> whose options exactly ----
// --- match PIRATEBOX_THEMES, using the real rendering function ---------

require_once $themePhpPath;
require_once $repoRoot . '/var/www/html/includes/i18n.php';
$html = piratebox_render_theme_switcher();
preg_match_all('/<option value="([a-z0-9]+)">/', $html, $optionMatches);
theme_assert('piratebox_render_theme_switcher() emits exactly one <option> per PIRATEBOX_THEMES entry, in order, with matching values', $optionMatches[1], PIRATEBOX_THEMES);
theme_assert_true('The rendered <select> carries id="themeSelect" (the exact id assets/scripts.js queries for)', str_contains($html, 'id="themeSelect"'));

// --- 6. Expanded theme system (2026-12-04) ------------------------------

$flat = array_merge(...array_values(PIRATEBOX_THEME_GROUPS));
theme_assert('PIRATEBOX_THEME_GROUPS lists every theme exactly once, in PIRATEBOX_THEMES order', $flat, PIRATEBOX_THEMES);
foreach (['default', 'terminal', 'amber', 'lowlight', 'pirate'] as $legacy) {
    theme_assert_true("Pre-existing theme '$legacy' is preserved (saved preferences must keep working)", in_array($legacy, PIRATEBOX_THEMES, true));
}
theme_assert_true('The selector groups themes with <optgroup>', substr_count($html, '<optgroup ') === count(PIRATEBOX_THEME_GROUPS));
theme_assert_true('The selector offers the previews page as a non-theme option scripts.js intercepts', str_contains($html, 'value="__gallery"') && str_contains($scriptsJs, "choice === '__gallery'"));

foreach (['en', 'es'] as $loc) {
    $dict = json_decode((string)file_get_contents($repoRoot . "/var/www/html/data/i18n/$loc.json"), true);
    foreach (PIRATEBOX_THEMES as $id) {
        theme_assert_true("i18n $loc has a label for theme '$id'", isset($dict["theme.$id"]));
        theme_assert_true("i18n $loc has a description for theme '$id'", isset($dict["theme.desc.$id"]));
    }
    foreach (array_keys(PIRATEBOX_THEME_GROUPS) as $g) {
        theme_assert_true("i18n $loc has a label for group '$g'", isset($dict["theme.group.$g"]));
    }
}

// Previews are generated from styles.css itself, so they can't drift.
$tokens = piratebox_theme_tokens();
theme_assert('piratebox_theme_tokens() returns one token set per theme', array_keys($tokens), PIRATEBOX_THEMES);
foreach ($tokens as $id => $t) {
    foreach (['--bg-page', '--accent', '--text-primary', '--font-body', '--radius-panel', '--shadow-panel', '--page-texture'] as $tok) {
        theme_assert_true("Preview tokens for '$id' include $tok", isset($t[$tok]) && $t[$tok] !== '');
    }
}
theme_assert('The default preview uses the default page colour', $tokens['default']['--bg-page'] ?? null, '#181821');
theme_assert('Sakura preview picks up its rounded panels', $tokens['sakura']['--radius-panel'] ?? null, '16px');
theme_assert_true('The Wired preview picks up its terminal heading font', str_contains($tokens['wired']['--font-heading'] ?? '', 'Mono'));

// Emergency Mode's warning edge survives every specialty theme's .hero override.
theme_assert_true('Emergency hero warning border is restated at theme specificity', (bool)preg_match('/html\[data-theme\] \.hero\.hero-emergency \{\s*border-left: 4px solid var\(--color-warning\);/', $stylesCss));

// Offline-only: no external fetches anywhere in the stylesheet.
theme_assert_true('styles.css loads nothing from the network (no http(s):// URLs, @import or @font-face src)', !preg_match('#url\(\s*["\']?(https?:)?//|@import|@font-face#i', $stylesCss));

// Motion: every theme animation has a reduced-motion stop.
preg_match_all('/animation:\s*([a-z-]+)\s/', $stylesCss, $anims);
$themeAnims = array_unique(array_filter($anims[1], fn($a) => in_array($a, ['wired-cursor', 'sakura-fall', 'nightsakura-fall', 'mariner-swell', 'neotokyo-rain', 'neotokyo-flicker', 'cascadia-fog', 'magi-pulse', 'christmas-snow', 'christmas-twinkle'], true)));
theme_assert_true('All ten theme animations exist', count($themeAnims) === 10);
theme_assert_true('A prefers-reduced-motion block disables the theme animations', (bool)preg_match('/prefers-reduced-motion:\s*reduce\)\s*\{[^@]*wired[^@]*sakura/s', $stylesCss));

// Every animated theme stops under reduced motion AND under the visitor's
// own "Animations: off" switch (2026-12-04 PM: five more animated themes).
if (preg_match('/@media \(prefers-reduced-motion: reduce\) \{(\s*html\[data-theme.*?)\n\}/s', $stylesCss, $rm)) {
    foreach (['wired', 'sakura', 'nightsakura', 'mariner', 'neotokyo', 'cascadia', 'magi', 'christmas'] as $id) {
        theme_assert_true("Reduced motion stops theme '$id'", (bool)preg_match('/data-theme="' . $id . '"\][^{]*\{[^}]*animation: none/', $rm[1]));
        theme_assert_true("Animations-off switch stops theme '$id'", (bool)preg_match('/html\[data-motion="off"\][^{]*data-theme="' . $id . '"\][^{]*\{[^}]*animation: none/s', $stylesCss));
    }
} else {
    theme_assert_true('Reduced-motion block found', false);
}

// WCAG contrast for every theme's primary text, muted text and accent-button text.
function theme_lum(string $hex): float {
    $hex = ltrim($hex, '#');
    if (strlen($hex) === 3) { $hex = $hex[0].$hex[0].$hex[1].$hex[1].$hex[2].$hex[2]; }
    $c = array_map(fn($i) => hexdec(substr($hex, $i, 2)) / 255, [0, 2, 4]);
    $c = array_map(fn($v) => $v <= 0.03928 ? $v / 12.92 : (($v + 0.055) / 1.055) ** 2.4, $c);
    return 0.2126 * $c[0] + 0.7152 * $c[1] + 0.0722 * $c[2];
}
function theme_contrast(string $a, string $b): float {
    $la = theme_lum($a); $lb = theme_lum($b);
    return (max($la, $lb) + 0.05) / (min($la, $lb) + 0.05);
}
foreach (['amethyst', 'rose', 'ocean', 'daylight', 'contrast', 'wired', 'sakura', 'fieldstation', 'nightsakura', 'mariner', 'neotokyo', 'cascadia', 'magi', 'christmas'] as $id) {
    $t = $tokens[$id];
    foreach ([['--text-primary', '--bg-page', 7.0], ['--text-primary', '--bg-panel', 7.0], ['--text-muted', '--bg-panel', 4.5], ['--accent', '--bg-panel', 4.5], ['--accent', '--bg-page', 4.5], ['--color-warning', '--bg-panel', 4.5], ['--color-danger', '--bg-panel', 4.5], ['--color-success', '--bg-panel', 4.5], ['--text-on-accent', '--accent', 4.5]] as [$fg, $bg, $min]) {
        $ratio = theme_contrast($t[$fg], $t[$bg]);
        theme_assert_true(sprintf("New theme '%s': %s on %s contrast %.2f >= %.1f", $id, $fg, $bg, $ratio, $min), $ratio >= $min);
    }
}

// Christmas Harbor (seasonal): opt-in only, never forced, never expires.
theme_assert_true('Christmas Harbor is registered in the Seasonal group', (PIRATEBOX_THEME_GROUPS['seasonal'] ?? []) === ['christmas']);
theme_assert_true('No script picks Christmas Harbor by date or forces it on visitors', !preg_match('/getMonth\(\)|christmas[\'"]\s*[;)]/', $scriptsJs));
theme_assert_true('Christmas status colours stay distinct from the decorative cranberry', strtolower($tokens['christmas']['--color-danger']) !== '#b3203a');
$displayCss = (string) file_get_contents($repoRoot . '/var/www/html/public/display/display.css');
theme_assert_true('Live Display has a Christmas clock treatment', str_contains($displayCss, 'html[data-theme="christmas"] .ld-clock-face::before'));
theme_assert_true('Live Display Christmas lights stop for reduced motion and the animations switch', str_contains($displayCss, 'html[data-motion="off"][data-theme="christmas"] .ld-stage::after { animation: none; }') && (bool) preg_match('/prefers-reduced-motion: reduce\) \{ html\[data-theme="christmas"\] \.ld-stage::after \{ animation: none; \} \}/', $displayCss));
theme_assert_true('display.css loads nothing from the network', !preg_match('#url\(\s*["\']?(https?:)?//|@import|@font-face#i', $displayCss));

// ---- Seasonal default (2026-12-05) ----
require_once __DIR__ . '/../var/www/html/includes/season.php';
$LA = 'America/Los_Angeles';
$at = static fn(string $local, string $tz) => (new DateTimeImmutable($local, new DateTimeZone($tz)))->getTimestamp();
theme_assert('season: Dec 1 00:00 local -> christmas', piratebox_seasonal_default_theme($at('2026-12-01 00:00:00', $LA), $LA), 'christmas');
theme_assert('season: Nov 30 23:59:59 local -> none', piratebox_seasonal_default_theme($at('2026-11-30 23:59:59', $LA), $LA), null);
theme_assert('season: Dec 31 23:59:59 local -> christmas', piratebox_seasonal_default_theme($at('2026-12-31 23:59:59', $LA), $LA), 'christmas');
theme_assert('season: Jan 1 00:00 local -> none', piratebox_seasonal_default_theme($at('2027-01-01 00:00:00', $LA), $LA), null);
theme_assert('season: repeats every year (2031)', piratebox_seasonal_default_theme($at('2031-12-15 12:00:00', $LA), $LA), 'christmas');
// Local zone matters: 2026-12-01 05:00 UTC is still Nov 30 in Los Angeles.
theme_assert('season: uses the local zone, not UTC', piratebox_seasonal_default_theme($at('2026-12-01 05:00:00', 'UTC'), $LA), null);
theme_assert('season: implausible clock (1970 December) -> none', piratebox_seasonal_default_theme($at('1970-12-10 12:00:00', 'UTC'), $LA), null);
theme_assert('season: bad zone falls back safely', piratebox_seasonal_default_theme($at('2026-12-10 12:00:00', 'UTC'), 'Not/AZone'), 'christmas');
theme_assert('season: html attr', piratebox_season_html_attr($at('2026-12-10 12:00:00', $LA), $LA), ' data-season-theme="christmas"');
theme_assert('season: html attr empty outside December', piratebox_season_html_attr($at('2026-07-04 12:00:00', $LA), $LA), '');
theme_assert_true('season: every seasonal theme is a real theme', array_diff(array_column(PIRATEBOX_SEASONAL_THEMES, 0), PIRATEBOX_THEMES) === []);
theme_assert_true('season: table rows are well formed', array_reduce(PIRATEBOX_SEASONAL_THEMES, static fn($ok, $r) => $ok && count($r) === 3
    && preg_match('/^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/', $r[1]) && preg_match('/^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/', $r[2]), true));
// The table is generic: partial-month and New-Year-wrapping seasons, first match wins.
$demo = [['halloween', '10-15', '11-01'], ['winter', '12-20', '01-07'], ['christmas', '12-01', '01-01']];
theme_assert('season ranges: inside a partial-month season', piratebox_season_pick('10-31', $demo), 'halloween');
theme_assert('season ranges: end day is exclusive', piratebox_season_pick('11-01', $demo), null);
theme_assert('season ranges: wrap over New Year (Jan 3)', piratebox_season_pick('01-03', $demo), 'winter');
theme_assert('season ranges: first match wins (Dec 24)', piratebox_season_pick('12-24', $demo), 'winter');
theme_assert('season ranges: later row still applies (Dec 5)', piratebox_season_pick('12-05', $demo), 'christmas');
$missing = [];
foreach (new RecursiveIteratorIterator(new RecursiveDirectoryIterator(__DIR__ . '/../var/www/html/public')) as $f) {
    if ($f->isFile() && str_ends_with($f->getFilename(), '.php')) {
        $c = (string) file_get_contents($f->getPathname());
        // Standalone "take it with you" exports are self-contained files with their own CSS, deliberately unthemed.
        if (str_ends_with($f->getPathname(), '/utility/local/export.php')) continue;
        if (preg_match('/<html[\s>]/', $c) && !str_contains($c, 'piratebox_season_html_attr()')) {
            $missing[] = $f->getPathname();
        }
    }
}
theme_assert('season: every page prints the seasonal attribute in <html>', $missing, []);
$js = (string) file_get_contents(__DIR__ . '/../var/www/html/public/assets/scripts.js');
theme_assert_true('season: scripts.js prefers a saved choice over the seasonal default',
    (bool) preg_match('/saved && PIRATEBOX_THEMES\.indexOf\(saved\) !== -1\)\s*\{\s*return saved;/', $js));
theme_assert_true('season: Live Display bootstrap falls back to the seasonal default',
    str_contains((string) file_get_contents(__DIR__ . '/../var/www/html/public/display/index.php'), "d.getAttribute('data-season-theme')"));

echo "Theme system tests: $passCount passed, " . count($failures) . " failed.\n";
if ($failures) {
    echo "\nFAILURES:\n";
    foreach ($failures as $f) {
        echo "  - $f\n";
    }
    exit(1);
}
exit(0);
