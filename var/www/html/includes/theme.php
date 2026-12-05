<?php
declare(strict_types=1);

// Lightweight theme system (round 8).
//
// WHAT THIS IS: a small, curated set of presentation-only appearance
// variants for PirateBox's own public UI - NOT a user-accounts feature,
// NOT a way to change content or behavior, and NOT modeled on
// includes/i18n.php's server-side/cookie approach even though the two
// selectors sit next to each other in the navbar.
//
// WHY THIS IS DIFFERENT FROM i18n: a locale changes what TEXT the
// server sends (so it has to be resolved server-side, before the page
// is rendered, via piratebox_get_locale()/a cookie). A theme changes
// only which CSS custom-property values apply to that same, unchanged
// HTML - a purely client-side concern. So there is no
// piratebox_get_theme(), no theme cookie, and no server-side branch
// anywhere: the actual selection, persistence (one localStorage key),
// and application (a data-theme attribute set on <html>) all live in
// assets/scripts.js. See docs/OPERATIONAL-DECISIONS.md "Lightweight
// Theme System" for the full design and reasoning.
//
// WHAT THIS FILE IS FOR: a single source of truth for the theme id ->
// display-label mapping, so includes/navbar.php's <select> and
// assets/scripts.js's validation list can't silently drift apart from
// each other. PIRATEBOX_THEMES here must be kept in sync with the
// PIRATEBOX_THEMES array at the top of assets/scripts.js by hand (a
// plain PHP array has no clean way to hand a value to a separately-
// loaded static JS file without a build step, which this project
// deliberately doesn't have) - both lists are short and reviewed
// together in the same commit whenever a theme is added or removed.
//
// Display labels are translated via includes/i18n.php like every other
// short UI string; the underlying theme ids themselves are plain
// ASCII keys, not language-dependent.
const PIRATEBOX_THEMES = [
    'default', 'pirate', 'lowlight',
    'amethyst', 'rose', 'ocean', 'daylight', 'contrast',
    'terminal', 'amber', 'wired', 'sakura', 'nightsakura', 'fieldstation', 'mariner', 'neotokyo', 'cascadia', 'magi',
    'christmas',
];

// Grouping for the selector's <optgroup>s and the themes page
// (2026-12-04, docs/THEME-SYSTEM-DESIGN.md). Every id appears exactly
// once, in the same order as PIRATEBOX_THEMES (tools/test_theme_system.php
// checks both).
const PIRATEBOX_THEME_GROUPS = [
    'classic'   => ['default', 'pirate', 'lowlight'],
    'colors'    => ['amethyst', 'rose', 'ocean', 'daylight', 'contrast'],
    'specialty' => ['terminal', 'amber', 'wired', 'sakura', 'nightsakura', 'fieldstation', 'mariner', 'neotokyo', 'cascadia', 'magi'],
    'seasonal'  => ['christmas'],
];

if (!function_exists('piratebox_render_theme_switcher')) {
    /**
     * A small <select> of theme choices. Deliberately has no "selected"
     * attribute baked in server-side - assets/scripts.js sets its
     * displayed value from localStorage on load, so this always starts
     * as a plain, theme-neutral control regardless of what the visitor
     * last chose. If JavaScript is unavailable, the select simply shows
     * its first ("PirateBox / Default") option and does nothing when
     * changed - a safe, inert fallback rather than a broken control.
     */
    function piratebox_render_theme_switcher(): string
    {
        $options = '';
        foreach (PIRATEBOX_THEME_GROUPS as $group => $ids) {
            $options .= '<optgroup label="' . htmlspecialchars(piratebox_t('theme.group.' . $group)) . '">';
            foreach ($ids as $id) {
                $label = htmlspecialchars(piratebox_t('theme.' . $id));
                $options .= '<option value="' . htmlspecialchars($id) . '">' . $label . '</option>';
            }
            $options .= '</optgroup>';
        }
        // Not a theme: scripts.js navigates to the previews page instead
        // of applying it (its value can never match a theme id).
        $options .= '<option value="__gallery">' . htmlspecialchars(piratebox_t('theme.gallery_option')) . '</option>';
        $ariaLabel = htmlspecialchars(piratebox_t('theme.switcher_label'));
        return '<select id="themeSelect" class="theme-switcher" aria-label="' . $ariaLabel . '">' . $options . '</select>';
    }
}

if (!function_exists('piratebox_theme_tokens')) {
    /**
     * Every theme's CSS custom properties, read from assets/styles.css
     * itself (2026-12-04) - used only by the themes page to inline each
     * preview card's tokens, so a preview can never drift from what the
     * theme really looks like. Returns id => [token => value]; the
     * 'default' entry merges both base :root blocks (colour + structure),
     * and every other theme starts from 'default' and overlays its own
     * :root[data-theme] colour block and html[data-theme] structure block.
     */
    function piratebox_theme_tokens(?string $cssPath = null): array
    {
        static $cache = [];
        $cssPath = $cssPath ?? __DIR__ . '/../public/assets/styles.css';
        if (isset($cache[$cssPath])) {
            return $cache[$cssPath];
        }
        $css = @file_get_contents($cssPath);
        if ($css === false) {
            return $cache[$cssPath] = [];
        }
        $css = preg_replace('#/\*.*?\*/#s', '', $css);
        $parse = static function (string $block): array {
            $out = [];
            // values may contain ; inside url("...") - split on ; that end a declaration line
            if (preg_match_all('/(--[a-z0-9-]+)\s*:\s*(.*?);\s*(?=--|$)/s', $block . "\n", $m, PREG_SET_ORDER)) {
                foreach ($m as $d) {
                    $out[$d[1]] = trim(preg_replace('/\s+/', ' ', $d[2]));
                }
            }
            return $out;
        };
        $base = [];
        if (preg_match_all('/(?:^|\n):root\s*\{([^}]*)\}/', $css, $roots)) {
            foreach ($roots[1] as $block) {
                $base = array_merge($base, $parse($block));
            }
        }
        $themes = ['default' => $base];
        foreach (PIRATEBOX_THEMES as $id) {
            if ($id === 'default') {
                continue;
            }
            $t = $base;
            $q = preg_quote($id, '/');
            if (preg_match('/:root\[data-theme="' . $q . '"\]\s*\{([^}]*)\}/', $css, $m)) {
                $t = array_merge($t, $parse($m[1]));
            }
            if (preg_match('/\nhtml\[data-theme="' . $q . '"\]\s*\{([^}]*)\}/', $css, $m)) {
                $t = array_merge($t, $parse($m[1]));
            }
            $themes[$id] = $t;
        }
        return $cache[$cssPath] = $themes;
    }
}

if (!function_exists('piratebox_theme_preview_style')) {
    /** The inline style attribute value for one theme's preview card. */
    function piratebox_theme_preview_style(string $id): string
    {
        $tokens = piratebox_theme_tokens()[$id] ?? [];
        $parts = [];
        foreach ($tokens as $k => $v) {
            if (preg_match('/^--[a-z0-9-]+$/', $k) && !str_contains($v, '</')) {
                $parts[] = $k . ':' . $v;
            }
        }
        return implode(';', $parts);
    }
}
