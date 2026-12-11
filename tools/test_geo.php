<?php
declare(strict_types=1);

// Shared offline map layers (docs/OFFLINE-MAPS-DESIGN.md) and the refinement
// phase's page contracts (2026-12-06 c). Structural only: there is no browser
// or JavaScript engine on PirateBox. Run: php tools/test_geo.php

$WEB = __DIR__ . '/../var/www/html';
$pass = 0; $fail = [];
function g_ok(string $name, bool $cond): void { global $pass, $fail; if ($cond) $pass++; else $fail[] = $name; }
function g_render(string $file, array $get = []): string {
    $code = '$_SERVER["REQUEST_METHOD"]="GET";$_SERVER["REMOTE_ADDR"]="127.0.0.1";$_GET=' . var_export($get, true) . ';chdir(' . var_export(dirname($file), true) . ');include ' . var_export(basename($file), true) . ';';
    return (string) shell_exec('php -d display_errors=1 -r ' . escapeshellarg($code) . ' 2>&1');
}

/**
 * Real PHP diagnostics in rendered output, as PHP prints them: a line starting
 * "Warning:", "Notice:", "Deprecated:", "Parse error:" or "Fatal error:"
 * (optionally "PHP " from the error log on stderr) and ending with its source
 * location (" on line N", or ":N" for an uncaught error). Page text that merely
 * contains such a word - a synced news headline "Warning: This story ..." -
 * is content, not a diagnostic (2026-12-10).
 */
function g_php_diagnostics(string $out): array {
    preg_match_all('/^(?:PHP )?(?:Warning|Notice|Deprecated|Parse error|Fatal error):\s.*(?: on line \d+|:\d+)$/m', $out, $m);
    return $m[0];
}
// The detector itself, against PHP's real output and the headline that tripped the old regex.
$realDiag = static fn(string $code) => (string) shell_exec('php -d display_errors=1 -r ' . escapeshellarg($code) . ' 2>&1');
g_ok('detector: catches a real warning', count(g_php_diagnostics($realDiag('echo "<p>x</p>"; echo $undef;'))) >= 1);
g_ok('detector: catches real notice and deprecation', count(g_php_diagnostics($realDiag('trigger_error("n", E_USER_NOTICE); trigger_error("d", E_USER_DEPRECATED);'))) >= 2);
g_ok('detector: catches an uncaught error', count(g_php_diagnostics($realDiag('nonexistent_fn();'))) >= 1);
g_ok('detector: news text is not a diagnostic', g_php_diagnostics("<li>\nWarning: This story could make you laugh out loud.\n</li>\nNotice: road closed on line 9 of the bus map tonight</p>") === []);

// ---------------------------------------------------------------- map packs
$geoDir = "$WEB/public/assets/geo";
$man = json_decode((string) @file_get_contents("$geoDir/packs.json"), true);
g_ok('packs.json parses and lists packs', is_array($man) && !empty($man['packs']));
foreach ($man['packs'] ?? [] as $m) {
    $id = (string) ($m['id'] ?? '');
    g_ok("pack $id has a safe file name", (bool) preg_match('/^[a-z0-9-]+\.json$/', (string) ($m['file'] ?? '')));
    g_ok("pack $id states source and licence", !empty($m['source']) && !empty($m['license']) && !empty($m['built']));
    g_ok("pack $id bboxes are sane (detail inside overall)", count($m['bbox']) === 4 && count($m['detail_bbox']) === 4
        && $m['detail_bbox'][0] >= $m['bbox'][0] && $m['detail_bbox'][2] <= $m['bbox'][2] && $m['bbox'][0] < $m['bbox'][2] && $m['bbox'][1] < $m['bbox'][3]);
    $core = json_decode((string) @file_get_contents("$geoDir/" . $m['file']), true);
    $det = json_decode((string) @file_get_contents("$geoDir/" . ($core['detail_file'] ?? 'missing')), true);
    g_ok("pack $id core and detail files parse", is_array($core) && is_array($det));
    // budgets: nginx here does not gzip JSON, so raw size is what a phone downloads
    g_ok("pack $id core stays under 300 KB", filesize("$geoDir/" . $m['file']) < 300_000);
    g_ok("pack $id detail stays under 900 KB", filesize("$geoDir/" . $core['detail_file']) < 900_000);
    g_ok("pack $id manifest sizes are current", ($m['bytes'] ?? 0) === filesize("$geoDir/" . $m['file']) && ($m['detail_bytes'] ?? 0) === filesize("$geoDir/" . $core['detail_file']));
    foreach (array_merge($core['layers'] ?? [], $det['layers'] ?? []) as $L) {
        // path data must be plain numbers and M/z - it becomes an SVG attribute
        g_ok("layer {$L['id']} path data is numeric only", $L['d'] === '' || preg_match('/^[Mz0-9, \-]+$/', $L['d']) === 1);
        g_ok("layer {$L['id']} has a known class", in_array($L['cls'], ['water', 'river', 'limits', 'road', 'hwy'], true));
    }
    g_ok("pack $id detail layers are zoom-limited", array_reduce($det['layers'] ?? [], static fn($c, $L) => $c && ($L['max_w'] ?? 99) <= 2.6, true));
    $bad = array_filter($core['labels'] ?? [], static fn($l) => !is_string($l[0]) || !is_int($l[1]) || !is_int($l[2]) || !in_array($l[3], ['city', 'cdp', 'route'], true));
    g_ok("pack $id labels are [name, x, y, kind]", !$bad && count($core['labels'] ?? []) > 50);
    $names = array_column($core['labels'] ?? [], 0);
    foreach (['Gresham', 'Portland', 'Vancouver', 'Troutdale'] as $n) g_ok("pack $id names $n", in_array($n, $names, true));
}
g_ok('existing world basemap kept', is_file("$WEB/public/assets/basemap.json") && str_contains((string) file_get_contents("$WEB/public/assets/basemap.json"), 'Natural Earth'));
g_ok('map source cache is not in the web root', !is_dir("$WEB/public/assets/geo/src") && !glob("$WEB/public/assets/geo/*.zip"));
g_ok('pack builder is in the repo', is_file(__DIR__ . '/build_region_geo.py'));

// ---------------------------------------------------------------- shared renderer
$pg = (string) file_get_contents("$WEB/public/assets/pb-geo.js");
preg_match_all("/getJSON\\('([^']+)'/", $pg, $urls);
preg_match_all("/(?:fetch|getJSON)\\(([^)]*)\\)/", $pg, $calls);
g_ok('pb-geo.js loads only from /assets/', $urls[1] && !array_filter($urls[1], static fn($u) => !str_starts_with($u, '/assets/')) && !preg_match('#https?://(?!www\.w3\.org/2000/svg)#', $pg));
g_ok('pb-geo.js never uses innerHTML', !preg_match('/\.innerHTML\s*=/', $pg));
g_ok('pb-geo.js puts names in via textContent', substr_count($pg, '.textContent = c.t') === 2);
g_ok('pb-geo.js draws layers in a fixed order', str_contains($pg, "var ORDER = ['land', 'water', 'river', 'limits', 'border', 'road', 'hwy']"));
g_ok('detail layers load lazily', str_contains($pg, 'function ensureDetail') && str_contains($pg, 'p.core.detail_file'));
foreach (['public/assets/geo-picker.js', 'public/assets/pb-geo.js'] as $f) {
    $js = (string) file_get_contents("$WEB/$f");
    g_ok("$f has no network call outside PirateBox", !preg_match('#https?://(?!www\.w3\.org/2000/svg)#', $js));
}

// every page that runs a map loads pb-geo.js BEFORE the map script
$pages = [
    'includes/mesh_app.php' => 'mesh-map.js',
    'public/admin/mesh-map.php' => 'mesh-map.js',
    'public/utility/local/index.php' => 'local-info.js',
    'public/admin/local-info.php' => 'geo-picker.js',
];
foreach ($pages as $f => $script) {
    $src = (string) file_get_contents("$WEB/$f");
    $a = strpos($src, 'src="/assets/pb-geo.js"'); $b = strpos($src, 'src="/assets/' . $script . '"');
    g_ok("$f loads pb-geo.js before $script", $a !== false && $b !== false && $a < $b);
}

// ---------------------------------------------------------------- Mesh map
$mm = (string) file_get_contents("$WEB/public/assets/mesh-map.js");
g_ok('mesh map opens around PirateBox when its location is known', str_contains($mm, 'if (opts.home) { homeView(); draw(); }'));
g_ok('mesh map keeps "fit all nodes"', str_contains($mm, "button('⤢', 'Fit all nodes', function () { fit(); });"));
g_ok('mesh map projection is anchored on PirateBox', str_contains($mm, 'var lat0 = opts.home ? opts.home.lat'));
g_ok('mesh map still never draws lines between different nodes', !preg_match('/svg\(\x27line\x27/', $mm));
g_ok('mesh map distinguishes recent, older and stored positions', str_contains($mm, "'is-fresh'") && str_contains($mm, "'is-old'") && str_contains($mm, "'is-stored'"));
g_ok('mesh map attribution comes from the loaded data', str_contains($mm, 'window.PBGeo.attribution(geoData)'));

// ---------------------------------------------------------------- generic JS lints
// (1) a `var NAME` inside a nested function that shadows a top-level helper
//     function silently breaks every later call to it in that function.
foreach (['public/assets/mesh.js', 'public/assets/mesh-map.js', 'public/assets/pb-geo.js', 'public/assets/geo-picker.js', 'public/assets/local-info.js', 'public/display/display.js'] as $f) {
    $js = (string) file_get_contents("$WEB/$f");
    preg_match_all('/^ {4}function ([A-Za-z_$][\w$]*)\s*\(/m', $js, $top);
    $shadow = [];
    foreach (array_unique($top[1]) as $fn) {
        if (preg_match('/\bvar\s+(?:[^;]*?,\s*)?' . preg_quote($fn, '/') . '\s*=/', $js)) $shadow[] = $fn;
    }
    g_ok("$f: no local var shadows a top-level helper", !$shadow);
    if ($shadow) echo "  shadowed in $f: " . implode(', ', $shadow) . "\n";
}

// ---------------------------------------------------------------- Mesh overview
$mj = (string) file_get_contents("$WEB/public/assets/mesh.js");
$css = (string) file_get_contents("$WEB/public/assets/styles.css");
g_ok('metric grid is told how many metrics it holds', str_contains($mj, "mx.setAttribute('data-count', String(mx.children.length));"));
g_ok('six metrics lay out 3 x 2 and four 2 x 2', str_contains($css, '.mesh-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));') && str_contains($css, '.mesh-metrics:is([data-count="2"], [data-count="4"]) { grid-template-columns: repeat(2, minmax(0, 1fr)); }'));
g_ok('an odd last metric spans the row on phones', str_contains($css, '.mesh-metrics > :last-child:nth-child(odd) { grid-column: 1 / -1; }'));
g_ok('without a radio the overview shows history, not "0 heard now"', str_contains($mj, "metric('Listening now', 'No'") && str_contains($mj, "'while a radio was connected'"));
g_ok('charts are drawn near 1:1 with readable ticks', str_contains($mj, 'var W = 480,') && str_contains($css, '.mesh-tick { font-size: 13px;'));
g_ok('charts explain gaps versus zero', str_contains($mj, 'Shaded hours: PirateBox was not listening (no data, not zero).'));

// ---------------------------------------------------------------- Emergency
$em = g_render("$WEB/public/utility/emergency/index.php");
g_ok('emergency page renders cleanly', $em !== '' && !preg_match('/(Warning|Notice|Fatal error|Deprecated):/', $em));
g_ok('911 is one large tel: action', (bool) preg_match('#<a class="em-911" href="tel:911">#', $em));
g_ok('supplemental lines are introduced as "not a replacement for 911"', str_contains($em, 'not a replacement for 911'));
g_ok('supplemental lines know their count (2 x 2 layout)', (bool) preg_match('/class="em-now-local"[^>]*data-count="\d"/', $em));
g_ok('supplemental line labels may wrap', !preg_match('/\.em-now-local a \{ white-space: nowrap; \}/', $css) && str_contains($css, '.em-now-local a { white-space: normal;'));
g_ok('all reference documents still listed', substr_count($em, 'class="em-source') >= 1 || str_contains($em, 'em-sources'));

// ---------------------------------------------------------------- Local Information
g_ok('category names wrap at word boundaries only', str_contains($css, '.li-cat-name { font-weight: 600; line-height: 1.2; overflow-wrap: break-word;') && !str_contains($css, 'overflow-wrap: anywhere; hyphens: auto;'));
g_ok('quick contacts flow in balanced columns', str_contains($css, '.li-dial-grid { display: block; columns: 17rem;') && str_contains($css, '.li-dial-grid > li { break-inside: avoid;'));

// ---------------------------------------------------------------- Situation Room
$sit = g_render("$WEB/public/situation/index.php");
$sitDiag = g_php_diagnostics($sit);
g_ok('situation room renders cleanly', $sit !== '' && $sitDiag === []);
foreach ($sitDiag as $d) echo "  PHP diagnostic: $d\n";
if (str_contains($sit, 'sit-fc-days')) {
    preg_match_all('#<li class="sit-fc-row">(.*?)</details>#s', $sit, $rows);
    g_ok('forecast has one row per date', count($rows[1]) >= 1 && count($rows[1]) <= 8);
    $ok = true;
    foreach ($rows[1] as $r) $ok = $ok && substr_count($r, 'class="sit-fc-half') === 2 && str_contains($r, 'sit-fc-date');
    g_ok('every forecast row has a day and a night slot (possibly "missing")', $ok);
    g_ok('forecast wording is quoted, not rewritten', str_contains($sit, 'NWS forecast wording'));
}
g_ok('contained fires are listed apart, not dropped', str_contains((string) file_get_contents("$WEB/public/situation/index.php"), '100% contained, not yet declared out'));
g_ok('wildfire heading no longer says "active"', !str_contains((string) file_get_contents("$WEB/public/situation/index.php"), 'active incidents)</span></h3>'));

if ($fail) {
    foreach ($fail as $f) echo "FAIL: $f\n";
    echo count($fail) . " failed, $pass passed\n";
    exit(1);
}
echo "All $pass geo and refinement tests passed\n";
