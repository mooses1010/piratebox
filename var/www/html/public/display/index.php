<?php

declare(strict_types=1);

// PirateBox Live Display (2026-12-04, docs/LIVE-DISPLAY-DESIGN.md).
//
// A fullscreen, automatically rotating information display for any
// browser on the PirateBox Wi-Fi: an old tablet, a spare monitor, a TV.
// This file serves three things:
//   ?fetch=data  - the one consolidated, read-only public JSON payload
//                  (includes/live_display.php), shared between viewers
//                  through a 10 s cache;
//   ?fetch=maps  - the atlas caption list (fetched once per page load);
//   otherwise    - a small HTML shell. Everything visual happens on the
//                  viewing device (display.js / display.css).
// No login, no writes, no controls of any hardware or radio.

require_once __DIR__ . '/../../includes/live_display.php';
require_once __DIR__ . '/../../includes/i18n.php';
require_once __DIR__ . '/../../includes/theme.php';

$fetch = is_string($_GET['fetch'] ?? null) ? $_GET['fetch'] : '';
if ($fetch === 'basemap') {
    // Static Natural Earth geometry (tools/build_display_basemap.py). Sent
    // compressed and cached by the browser for a day, so a display fetches
    // it about once per day rather than on every page load.
    $f = __DIR__ . '/../assets/basemap.json';
    $etag = '"bm-' . (@filemtime($f) ?: 0) . '"';
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: public, max-age=86400');
    header('ETag: ' . $etag);
    header('X-Content-Type-Options: nosniff');
    if (($_SERVER['HTTP_IF_NONE_MATCH'] ?? '') === $etag) {
        http_response_code(304);
        exit;
    }
    if (!is_file($f)) {
        http_response_code(404);
        echo '{}';
        exit;
    }
    if (str_contains((string) ($_SERVER['HTTP_ACCEPT_ENCODING'] ?? ''), 'gzip')) {
        ob_start('ob_gzhandler');
    }
    readfile($f);
    exit;
}
if ($fetch === 'data' || $fetch === 'maps') {
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    if (str_contains((string) ($_SERVER['HTTP_ACCEPT_ENCODING'] ?? ''), 'gzip')) {
        ob_start('ob_gzhandler');
    }
    echo $fetch === 'data'
        // A separate cache per Travel Mode state: a toggle can never serve the other state's data.
        ? piratebox_display_cached(piratebox_fs_location_hidden() ? 'data-travel' : 'data', PIRATEBOX_DISPLAY_CACHE_TTL, static fn() => piratebox_display_build())
        : piratebox_display_cached('maps', PIRATEBOX_DISPLAY_MAPS_TTL, static fn() => piratebox_display_maps());
    exit;
}

$v = static function (string $file): string {
    $m = @filemtime(__DIR__ . '/' . $file);
    return $file . '?v=' . ($m ?: 1);
};
$css = @filemtime(__DIR__ . '/../assets/styles.css') ?: 1;
header('X-Content-Type-Options: nosniff');
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
    <meta name="color-scheme" content="dark light">
    <meta name="mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <title>PirateBox Live Display</title>
    <script>
        // Theme + motion bootstrap before first paint (same keys as the rest of
        // the site; the display can also carry its own per-device theme).
        (function () {
            var THEMES = <?= json_encode(PIRATEBOX_THEMES) ?>;
            var d = document.documentElement, t = null;
            try {
                var q = new URLSearchParams(location.search).get('theme');
                var s = JSON.parse(localStorage.getItem('piratebox_display_v1') || '{}');
                t = (q && THEMES.indexOf(q) !== -1) ? q : (s.theme && THEMES.indexOf(s.theme) !== -1 ? s.theme : localStorage.getItem('piratebox_theme'));
                // Seasonal default (includes/season.php) only when nothing is chosen.
                if (!t || THEMES.indexOf(t) === -1) t = d.getAttribute('data-season-theme');
                if (localStorage.getItem('piratebox_motion') === 'off') d.setAttribute('data-motion', 'off');
            } catch (e) { }
            if (t && t !== 'default' && THEMES.indexOf(t) !== -1) d.setAttribute('data-theme', t);
            window.PIRATEBOX_THEMES = THEMES;
            window.PIRATEBOX_LD_LANG = <?= json_encode(piratebox_get_locale()) ?>;
            window.PIRATEBOX_LD_NODES = <?= json_encode(piratebox_i18n_group('mesh.nodes.'), JSON_HEX_TAG | JSON_HEX_AMP | JSON_UNESCAPED_UNICODE) ?>;
            window.PIRATEBOX_THEME_LABELS = <?= json_encode(array_combine(PIRATEBOX_THEMES, array_map(static fn($id) => piratebox_t('theme.' . $id), PIRATEBOX_THEMES)), JSON_HEX_TAG | JSON_HEX_AMP | JSON_UNESCAPED_UNICODE) ?>;
        })();
    </script>
    <link rel="stylesheet" href="/assets/styles.css?v=<?= (int) $css ?>">
    <link rel="stylesheet" href="<?= htmlspecialchars($v('display.css')) ?>">
</head>

<body class="ld">
    <a class="ld-skip" href="/">Exit Live Display</a>
    <h1 class="ld-visually-hidden">PirateBox Live Display</h1>
    <div id="ld-app" class="ld-app">
        <header class="ld-top" id="ld-top">
            <div class="ld-brand">
                <span class="ld-brand-mark" aria-hidden="true"></span>
                <span class="ld-brand-name">PirateBox</span>
                <span class="ld-brand-sub" id="ld-place"></span>
            </div>
            <div class="ld-heading">
                <span class="ld-heading-title" id="ld-title">Live Display</span>
                <span class="ld-heading-pos" id="ld-pos"></span>
            </div>
            <div class="ld-chips" id="ld-chips"></div>
        </header>
        <div class="ld-ribbon" id="ld-ribbon" role="alert" aria-live="assertive" hidden></div>
        <main class="ld-stage" id="ld-stage" aria-live="polite">
            <section class="ld-screen ld-boot">
                <div class="ld-boot-mark" aria-hidden="true"></div>
                <p class="ld-boot-text">Raising the colours&hellip;</p>
                <noscript><p>Live Display needs JavaScript. Everything shown here is also on the <a href="/situation/">Situation Room</a> and <a href="/utility/status/">Status</a> pages.</p></noscript>
            </section>
        </main>
        <div class="ld-progress" id="ld-progress" aria-hidden="true"><span></span></div>
        <nav class="ld-controls" id="ld-controls" aria-label="Display controls">
            <button type="button" data-act="prev" aria-label="Previous screen" title="Previous (←)">&#x2039;</button>
            <button type="button" data-act="pause" aria-label="Pause rotation" title="Pause / resume (Space)" id="ld-pause">&#x275A;&#x275A;</button>
            <button type="button" data-act="next" aria-label="Next screen" title="Next (→)">&#x203A;</button>
            <span class="ld-sep" aria-hidden="true"></span>
            <button type="button" data-act="screens" aria-label="Choose a screen" title="Screens (M)">&#x25A6;</button>
            <label class="ld-profile-pick"><span class="ld-visually-hidden">Profile</span><select id="ld-profile" aria-label="Display profile"></select></label>
            <button type="button" data-act="settings" aria-label="Display settings" title="Settings (S)">&#x2699;</button>
            <button type="button" data-act="fullscreen" aria-label="Fullscreen" title="Fullscreen (F)">&#x26F6;</button>
            <a class="ld-exit" href="/" aria-label="Exit Live Display" title="Exit (H)">&#x2715;</a>
        </nav>
        <div class="ld-sheet" id="ld-sheet" hidden></div>
    </div>
    <script src="<?= htmlspecialchars($v('display.js')) ?>"></script>
</body>

</html>
