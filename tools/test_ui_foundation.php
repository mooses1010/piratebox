<?php

declare(strict_types=1);

// Interface-quality phase (2026-12-06, docs/UI-FOUNDATION.md) regression
// tests. Structural only: they check the markup and CSS that fix each
// root cause, not rendered pixels (there is no browser on PirateBox).
// Run with: php tools/test_ui_foundation.php

$WEB = __DIR__ . '/../var/www/html';
$pass = 0;
$fail = [];
function ui_ok(string $label, bool $cond): void
{
    global $pass, $fail;
    if ($cond) $pass++; else $fail[] = $label;
}
function ui_render(string $file, array $get = []): string
{
    $code = '$_SERVER["REMOTE_ADDR"]="10.0.0.50";$_SERVER["REQUEST_METHOD"]="GET";$_GET=' . var_export($get, true) . ';chdir(' . var_export(dirname($file), true) . ');include ' . var_export(basename($file), true) . ';';
    return (string) shell_exec('php -d display_errors=1 -d error_reporting=-1 -r ' . escapeshellarg($code) . ' 2>&1');
}

$css = (string) file_get_contents("$WEB/public/assets/styles.css");
$cssNoComments = (string) preg_replace('~/\*.*?\*/~s', '', $css);

// ---------------------------------------------------------------- CSS foundation
ui_ok('stylesheet braces balance', substr_count($cssNoComments, '{') === substr_count($cssNoComments, '}'));
ui_ok('[hidden] always hides (legacy form rule used to override it)', str_contains($css, '[hidden] { display: none !important; }'));
ui_ok('component forms opt out of the legacy 600px panel', (bool) preg_match('/form:is\([^)]*\.inline-form[^)]*\.admin-inline-form[^)]*\.li-edit-form[^)]*\)\s*\{[^}]*background: none;[^}]*max-width: none;/s', $css));
foreach (['email', 'tel', 'url', 'password', 'search'] as $t) {
    ui_ok("input[type=$t] gets theme input colours", (bool) preg_match('/input:is\([^)]*\[type="' . $t . '"\][^{]*\{[^}]*background: var\(--bg-input\)/s', $css));
}
ui_ok('file selector button themed', str_contains($css, '::file-selector-button'));
ui_ok('component headings drop block ornaments (not Wired/Cascadia)', (bool) preg_match('/html:not\(\[data-theme="wired"\]\):not\(\[data-theme="cascadia"\]\) :is\([^)]*\.mesh-card[^{]*::after \{\s*content: none;/s', $css));
ui_ok('falling snow/petals painted behind content', (bool) preg_match('/html:is\(\[data-theme="christmas"\], \[data-theme="sakura"\], \[data-theme="nightsakura"\]\) body::after \{ z-index: -1; \}/', $css));
ui_ok('every bottom-scenery theme reserves its height', count(array_filter(['wired', 'nightsakura', 'mariner', 'neotokyo', 'cascadia', 'christmas'], static fn($t) => str_contains($css, "html[data-theme=\"$t\"] { --scenery-h:"))) === 6);
ui_ok('body pads by the scenery height', str_contains($css, 'body { padding-bottom: calc(1rem + var(--scenery-h, 0px)); }'));
ui_ok('Live Display keeps zero body padding', str_contains((string) file_get_contents("$WEB/public/display/display.css"), 'padding: 0 !important;'));
ui_ok('no page-specific Christmas padding hacks remain', !str_contains($css, 'html[data-theme="christmas"] .mesh-app { padding-bottom') && !str_contains($css, 'html[data-theme="christmas"] .li-page { padding-bottom'));
ui_ok('app lists never show bullets', str_contains($css, '.mesh-chat, .mesh-chat > li, .mesh-msgs, .mesh-msgs > li, .mesh-outbox, .mesh-outbox > li { list-style: none; }'));
ui_ok('mesh cards have a border in every theme', str_contains($css, '.mesh-app .mesh-card { border: 1px solid var(--border-subtle);'));
ui_ok('mesh metrics use an auto-fit grid', (bool) preg_match('/\.mesh-metrics \{ display: grid; grid-template-columns: repeat\(auto-fit/', $css));

// ---------------------------------------------------------------- assets reachable over the HTTPS admin vhost
// nginx's admin TLS server only serves /admin/ and /assets/; anything else is a
// 302 to plain HTTP, which browsers block as mixed content (the blank-map bug).
foreach (['mesh-map.js', 'mesh.js', 'basemap.json', 'local-info.js'] as $f) {
    ui_ok("$f lives under /assets/", is_file("$WEB/public/assets/$f"));
}
foreach (glob("$WEB/public/admin/*.php") ?: [] as $f) {
    $src = (string) file_get_contents($f);
    preg_match_all('/(?:src|href)="(\/[^"#?]+\.(?:js|css|json))/', $src, $m);
    $bad = array_filter($m[1], static fn($u) => !str_starts_with($u, '/assets/') && !str_starts_with($u, '/admin/'));
    ui_ok('admin page ' . basename($f) . ' loads scripts/styles only from /assets/ or /admin/', !$bad);
}
$appInc = (string) file_get_contents("$WEB/includes/mesh_app.php");
ui_ok('mesh app (also used by the HTTPS preview) loads its scripts from /assets/', str_contains($appInc, 'src="/assets/mesh.js"') && str_contains($appInc, 'src="/assets/mesh-map.js"') && !str_contains($appInc, 'src="/mesh/'));
foreach (['mesh-map.js', 'local-info.js'] as $f) {
    $js = (string) file_get_contents("$WEB/public/assets/$f");
    ui_ok("$f fetches the basemap from /assets/", str_contains($js, "fetch('/assets/basemap.json')") && !str_contains($js, '/display/basemap'));
    ui_ok("$f never uses innerHTML", !preg_match("/\\.innerHTML\\s*=/", $js));
}
$mapAdmin = (string) file_get_contents("$WEB/public/admin/mesh-map.php");
ui_ok('admin map explains a missing map component instead of a blank box', str_contains($mapAdmin, 'if (!window.PBMeshMap)'));
$mm = (string) file_get_contents("$WEB/public/assets/mesh-map.js");
ui_ok('admin map distinguishes stored-list positions', str_contains($mm, "'is-stored'") && str_contains($mm, "stored node list"));
ui_ok('admin map has search and freshness filter', str_contains($mm, "Find a node (name or ID)") && str_contains($mm, "Recent positions only"));

// ---------------------------------------------------------------- Emergency / Outage Reference
$em = ui_render("$WEB/public/utility/emergency/index.php");
ui_ok('emergency page renders without warnings', $em !== '' && !preg_match('/(Warning|Notice|Deprecated|Fatal error):/', $em));
$pNow = strpos($em, 'class="em-now"');
$pQuick = strpos($em, 'class="em-quick"');
$pSearch = strpos($em, 'id="radioSearch"');
$pGuide = strpos($em, 'id="radioResults"');
$pSrc = strpos($em, 'class="em-sources"');
ui_ok('emergency order: act now, situations, search, guidance, sources', $pNow !== false && $pQuick !== false && $pSearch !== false && $pGuide !== false && $pSrc !== false
    && $pNow < $pQuick && $pQuick < $pSearch && $pSearch < $pGuide && $pGuide < $pSrc);
ui_ok('source documents are collapsed (details, not open)', (bool) preg_match('/<details class="em-sources" id="sources">/', $em));
ui_ok('emergency page links Local Information and Situation Room near the top', ($l = strpos($em, '/utility/local/#li-dial-h')) !== false && $l < $pQuick && ($s = strpos($em, 'href="/situation/"')) !== false && $s < $pQuick);
foreach (['#power-outage', '#earthquake', '#wildfire-smoke', '#extreme-cold', '#flood', '#extreme-heat', '#water-storage-safety', '/utility/firstaid/', '#communications-outage'] as $href) {
    ui_ok("quick tile $href", str_contains($em, 'class="em-quick-tile" href="' . $href . '"'));
}
$topics = json_decode((string) file_get_contents("$WEB/data/utility/emergency/topics.json"), true);
foreach ($topics as $t) {
    if (!str_contains($em, 'id="' . $t['id'] . '"')) $fail[] = 'topic still rendered: ' . $t['id'];
}
ui_ok('every quick tile anchor exists as a topic', !array_filter(['power-outage', 'earthquake', 'wildfire-smoke', 'extreme-cold', 'flood', 'extreme-heat', 'water-storage-safety', 'communications-outage', 'evacuation'], static fn($id) => !str_contains($em, 'id="' . $id . '"')));
ui_ok('safety summaries are sentences, not uppercase badges', str_contains($em, 'class="em-entry-summary"') && !str_contains($em, 'radio-entry-mode-badge'));
ui_ok('emergency page says static vs last-synchronized', str_contains($em, 'static reference information') && str_contains($em, 'last synchronized'));
ui_ok('call-now numbers are tel: links', str_contains($em, 'href="tel:'));
$sj = (string) file_get_contents("$WEB/public/assets/scripts.js");
ui_ok('in-page tile links open their topic (hashchange)', str_contains($sj, "window.addEventListener('hashchange', openHashedEntry)"));
ui_ok('destructive actions confirm via data-confirm', str_contains($sj, 'dataset.confirm') && str_contains($sj, 'window.confirm(msg)'));

if ($fail) {
    foreach ($fail as $f) echo "FAIL: $f\n";
    echo count($fail) . " failed, $pass passed\n";
    exit(1);
}
echo "All $pass UI foundation tests passed\n";
