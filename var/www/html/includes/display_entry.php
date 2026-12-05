<?php

declare(strict_types=1);

// Homepage entry point for Live Display (2026-12-04, docs/LIVE-DISPLAY-DESIGN.md §12).
// A compact, fully clickable card - not a third landing "side". The screen
// count is read from display.js's SCREENS table so the card can't go stale
// when a screen is added or removed.

require_once __DIR__ . '/i18n.php';

if (!function_exists('piratebox_display_screen_count')) {
    function piratebox_display_screen_count(?string $jsPath = null): int
    {
        static $cache = [];
        $jsPath = $jsPath ?? __DIR__ . '/../public/display/display.js';
        if (isset($cache[$jsPath])) {
            return $cache[$jsPath];
        }
        $js = @file_get_contents($jsPath);
        $n = 0;
        if (is_string($js) && preg_match('/var SCREENS = \{(.*?)\n\s*\};/s', $js, $m)) {
            $n = preg_match_all('/^\s*[a-z]+: \{ title:/m', $m[1]);
        }
        return $cache[$jsPath] = (int) $n;
    }

    function piratebox_render_display_card(int $screens): string
    {
        $meta = $screens > 0
            ? sprintf(piratebox_t('home.display.meta'), $screens)
            : piratebox_t('home.display.meta_nocount');
        $icon = '<svg class="home-display-icon" viewBox="0 0 48 40" aria-hidden="true" focusable="false">'
            . '<rect x="2" y="2" width="44" height="28" rx="3" fill="none" stroke="currentColor" stroke-width="2.5"/>'
            . '<path d="M8 22l7-7 5 4 8-9 6 5 6-3" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" opacity=".75"/>'
            . '<path d="M18 36h12M24 30v6" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>';
        return '<a class="home-display-card" href="/display/">' . $icon
            . '<span class="home-display-text">'
            . '<span class="home-display-title">' . htmlspecialchars(piratebox_t('home.display.title')) . '</span>'
            . '<span class="home-display-desc">' . htmlspecialchars(piratebox_t('home.display.desc')) . '</span>'
            . '<span class="home-display-meta">' . htmlspecialchars($meta) . '</span>'
            . '</span>'
            . '<span class="home-display-go">' . htmlspecialchars(piratebox_t('home.display.open')) . '</span>'
            . '</a>';
    }
}
