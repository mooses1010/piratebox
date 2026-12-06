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
foreach (['mesh-map.js', 'local-info.js', 'geo-picker.js'] as $f) {
    $js = (string) file_get_contents("$WEB/public/assets/$f");
    ui_ok("$f draws its basemap through the shared PBGeo renderer", str_contains($js, 'window.PBGeo.load()') && !str_contains($js, 'basemap.json'));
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

// ================================================================ correction pass (2026-12-06 b)
// The first pass passed every check above while Live Display was blank and
// Mesh was broken. These test the contracts that actually failed.

// ---- 1. No global [hidden] override (it blanked Live Display).
$topLevel = [];
{
    $depth = 0; $buf = '';
    foreach (str_split($cssNoComments) as $ch) {
        if ($ch === '{') { if ($depth === 0) $topLevel[] = trim($buf); $depth++; $buf = ''; }
        elseif ($ch === '}') { $depth--; $buf = ''; }
        elseif ($depth === 0) $buf .= $ch;
    }
}
ui_ok('no unscoped top-level [hidden] rule in styles.css', !array_filter($topLevel, static fn($sel) => preg_match('/(^|,)\s*\[hidden\]\s*(,|$)/', $sel)));

// ---- 2. Live Display layout contract: the stage must own the 1fr row whatever
//         its siblings do. Children are matched from index.php; rows/areas from display.css.
$ldCss = (string) preg_replace('~/\*.*?\*/~s', '', (string) file_get_contents("$WEB/public/display/display.css"));
$ldHtml = (string) file_get_contents("$WEB/public/display/index.php");
preg_match('/\.ld-app\s*\{([^}]*)\}/', $ldCss, $m);
$appRule = $m[1] ?? '';
preg_match('/grid-template-rows:\s*([^;]+);/', $appRule, $rm);
preg_match('/grid-template-areas:\s*([^;]+);/', $appRule, $am);
$rows = preg_split('/\s+/', trim($rm[1] ?? ''));
preg_match_all('/"([^"]+)"/', $am[1] ?? '', $areas);
$areas = $areas[1];
ui_ok('Live Display grid declares named areas, one per row', $areas && count($areas) === count($rows));
$stageRow = array_search('stage', $areas, true);
ui_ok('Live Display stage area is the 1fr row', $stageRow !== false && ($rows[$stageRow] ?? '') === '1fr');
// direct children of .ld-app (lines indented exactly 8 spaces inside the app container)
preg_match('/<div[^>]*class="ld-app"[^>]*>(.*)<\/div>\s*<script/s', $ldHtml, $appM);
preg_match_all('/^ {8}<(header|div|main|nav|section|footer)\b[^>]*class="([^"]+)"([^>]*)>/m', $appM[1] ?? '', $kids, PREG_SET_ORDER);
ui_ok('found the Live Display app children', count($kids) >= 4);
foreach ($kids as $k) {
    $cls = explode(' ', $k[2])[0];
    $fixed = (bool) preg_match('/\.' . preg_quote($cls, '/') . '\s*\{[^}]*position:\s*(fixed|absolute)/', $ldCss);
    if ($fixed) continue;   // out of flow: does not take a grid row
    $hasArea = (bool) preg_match('/\.' . preg_quote($cls, '/') . '\s*\{[^}]*grid-area:\s*([a-z]+)/', $ldCss, $ga);
    ui_ok("Live Display child .$cls has a named grid-area", $hasArea && in_array($ga[1] ?? '', $areas, true));
    if (str_contains($k[3], 'hidden')) ui_ok("hidden-by-default child .$cls cannot shift other rows", $hasArea);
}
ui_ok('stage children are absolutely positioned (so the stage row must have height)', (bool) preg_match('/\.ld-screen\s*\{[^}]*position:\s*absolute;\s*inset:\s*0/s', $ldCss));
ui_ok('stage is the positioning context', (bool) preg_match('/\.ld-stage\s*\{[^}]*position:\s*relative/', $ldCss));
$ldJs = (string) file_get_contents("$WEB/public/display/display.js");
ui_ok('screens are mounted into #ld-stage', str_contains($ldJs, "var stage = \$('ld-stage');") && str_contains($ldHtml, 'id="ld-stage"'));
foreach (['ld-enter', 'ld-leave'] as $c) ui_ok("transition class .$c is used by JS and styled by CSS", str_contains($ldJs, "'$c'") && str_contains($ldCss, ".ld-screen.$c"));
ui_ok('a leaving screen is hidden only while leaving', (bool) preg_match('/\.ld-screen\.ld-leave\s*\{[^}]*opacity:\s*0/', $ldCss) && !preg_match('/\.ld-screen\s*\{[^}]*(visibility:\s*hidden|display:\s*none|opacity:\s*0)/', $ldCss));
preg_match_all('/\bR\.([a-z]+)\s*=\s*function/', $ldJs, $scr);
$screens = array_unique($scr[1]);
ui_ok('Live Display defines all 13 screens', count($screens) >= 13);
foreach ($screens as $sn) {
    preg_match('/\bR\.' . $sn . '\s*=\s*function\s*\([^)]*\)\s*\{(.*?)\n    \};/s', $ldJs, $body);
    ui_ok("Live Display screen '$sn' builds on screenShell and returns it", isset($body[1]) && str_contains($body[1], 'screenShell(') && preg_match('/return\s+[a-z]+;\s*$/', trim($body[1])) === 1);
}
ui_ok('Live Display controls are not restyled by the site input rules', str_contains($css, ':where(body:not(.ld)) select'));

// ---- 3. DOM-builder contract (the Mesh layout bug). add(parent, ...) returns
//         the PARENT; put(parent, child) returns the CHILD. Assigning add() with
//         an existing container as first argument keeps a handle to the wrong node,
//         and everything "inside the card" lands beside it.
foreach (['public/assets/mesh.js', 'public/assets/mesh-map.js', 'public/display/display.js'] as $f) {
    $src = (string) file_get_contents("$WEB/$f");
    preg_match_all('/=\s*add\(\s*([A-Za-z_$][\w$]*)\s*([(,])/', $src, $mm, PREG_SET_ORDER);
    $bad = [];
    foreach ($mm as $x) {
        // a call that creates a NEW node is fine (el(, link(, add(, svgEl(, screenShell(, card(); a bare variable or clear() is not
        if ($x[2] === ',' || $x[1] === 'clear') $bad[] = $x[0];
    }
    ui_ok("$f never keeps add()'s parent as if it were the new child", !$bad);
    if ($bad) echo "  offending in $f: " . implode(' | ', array_slice($bad, 0, 5)) . "\n";
}
$mjs = (string) file_get_contents("$WEB/public/assets/mesh.js");
ui_ok('mesh.js defines put() returning the child', str_contains($mjs, 'function put(p, c) { p.appendChild(c); return c; }'));
ui_ok('overview content goes INTO its cards and rows', str_contains($mjs, "var hero = put(top, card(") && str_contains($mjs, "var mx = put(s, el('div', 'mesh-metrics'))") && str_contains($mjs, "var conv = put(low, card("));
ui_ok('mesh tabs never show a vertical scrollbar', str_contains($css, '.mesh-tabs { overflow-y: hidden; }'));
ui_ok('visitor map init failure is reported, not blank', str_contains($mjs, 'The map could not be drawn on this device'));
ui_ok('admin map init failure is reported, not blank', str_contains($mapAdmin, "} catch (e) {") && str_contains($mapAdmin, 'The map could not be drawn'));
// Every class the overview creates has a CSS rule (catches renamed/missing styles).
preg_match('/RENDER\.overview = function \(\) \{(.*?)\n    \};/s', $mjs, $ov);
preg_match_all("/el\\('[a-z]+', '([a-z0-9 -]+)'/", $ov[1] ?? '', $ovc);
foreach (array_unique(array_merge(...array_map(static fn($c) => explode(' ', $c), $ovc[1] ?: [[]]))) as $c) {
    if ($c === '') continue;
    ui_ok("overview class .$c is styled", str_contains($css, ".$c"));
}
$appPhp = (string) file_get_contents("$WEB/includes/mesh_app.php");
ui_ok('visitor page and admin preview share one renderer', str_contains((string) file_get_contents("$WEB/public/mesh/index.php"), 'piratebox_mesh_app_render(') && str_contains((string) file_get_contents("$WEB/public/admin/mesh-preview.php"), 'piratebox_mesh_app_render(') && substr_count($appPhp, 'src="/assets/mesh.js"') === 1);

// ---- 4. Page corrections.
ui_ok('local quick contacts: urgency per number, not per card', !str_contains($css, '.li-tier-1 .li-dial-num') && str_contains($css, '.li-dial-btn.li-phone-emergency .li-dial-num'));
$li = ui_render("$WEB/public/utility/local/index.php");
if (preg_match('/NW Natural.*?<\/li>/s', $li, $nw)) {
    ui_ok('NW Natural customer service is not styled as an emergency number', substr_count($nw[0], 'li-phone-emergency') === 1 && str_contains($nw[0], 'li-phone-info'));
}
ui_ok('quick-contact cards do not stretch to the tallest neighbour', (bool) preg_match('/\.li-dial-grid \{[^}]*align-items: start;/', $css));
ui_ok('category chips wrap (no desktop scrollbar)', str_contains($css, '.li-toolbar #liChips { flex-wrap: wrap;') && !preg_match('/#liChips \{[^}]*overflow-x: auto/', $css));
ui_ok('category tile names can shrink and wrap so counts stay inside', str_contains($css, 'grid-template-columns: auto minmax(0, 1fr) auto;') && str_contains($css, '.li-cat-name { font-weight: 600; line-height: 1.2; overflow-wrap: anywhere;'));
ui_ok('static directory is not described as current by the FieldSync status', str_contains($li, 'nothing here can tell you whether a place or service is open'));
ui_ok('emergency local lines are separate chips with number and purpose', str_contains($em = ui_render("$WEB/public/utility/emergency/index.php"), '<ul class="em-now-local"') && substr_count($em, 'class="em-num"') >= 1 && substr_count($em, 'class="em-num"') === substr_count($em, 'class="em-what"'));
ui_ok('Situation Room cards size to content', (bool) preg_match('/\.sit-grid \{ align-items: start; \}/', $css));

if ($fail) {
    foreach ($fail as $f) echo "FAIL: $f\n";
    echo count($fail) . " failed, $pass passed\n";
    exit(1);
}
echo "All $pass UI foundation tests passed\n";
