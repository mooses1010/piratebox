<?php

declare(strict_types=1);

// Deterministic tests for Local Information (includes/local_info.php,
// public/utility/local/*, public/admin/local-info.php) - 2026-12-06.
// Run with: php tools/test_local_info.php

$ROOT = __DIR__ . '/../var/www/html';
require_once $ROOT . '/includes/local_info.php';

$failures = [];
$pass = 0;
function li_ok(string $label, bool $cond): void
{
    global $failures, $pass;
    if ($cond) { $pass++; } else { $failures[] = $label; }
}

// ---------------------------------------------------------------- shipped pack
$shipped = json_decode((string) file_get_contents($ROOT . '/data/utility/local/packs/us-or-portland-metro.json'), true);
$v = piratebox_local_validate($shipped);
li_ok('shipped pack validates', $v['ok']);
li_ok('shipped pack has no validation warnings', $v['warnings'] === []);
$entries = $v['pack']['entries'];
$byCat = array_count_values(array_column($entries, 'category'));
li_ok('shipped pack has >= 150 entries', count($entries) >= 150);
foreach (['emergency' => 15, 'medical' => 12, 'shelter' => 4, 'utilities' => 8, 'radio' => 50, 'preparedness' => 10, 'community' => 5, 'transport' => 4, 'weather' => 2] as $c => $min) {
    li_ok("category $c has >= $min entries", ($byCat[$c] ?? 0) >= $min);
}
$ids = array_column($entries, 'id');
li_ok('entry ids are unique', count($ids) === count(array_unique($ids)));
$noSource = array_filter($entries, static fn($e) => empty($e['source']) || empty($e['verified']));
li_ok('every entry has a source and verified date', $noSource === []);
li_ok('911 entry exists, is essential and universal', (static function () use ($entries) {
    foreach ($entries as $e) foreach ($e['phones'] ?? [] as $p) if ($p['number'] === '911' && !empty($e['universal']) && !empty($e['essential'])) return true;
    return false;
})());
$hosp = array_filter($entries, static fn($e) => in_array('hospital', $e['tags'] ?? [], true));
li_ok('hospitals present', count($hosp) >= 8);
li_ok('every hospital carries the not-current-status disclaimer', array_filter($hosp, static fn($e) => stripos(json_encode($e), 'does not mean') === false) === []);
li_ok('no medical entry asserts it is open', !preg_match('/(?<!not mean the hospital is )\b(is open now|currently open|currently accepting)/i', json_encode(array_filter($entries, static fn($e) => $e['category'] === 'medical'))));
li_ok('map centre is not a precise point (2 decimals or fewer)', (static function () use ($v) {
    $c = $v['pack']['map']['center'] ?? null;
    return $c === null || (round($c['lat'], 2) == $c['lat'] && round($c['lon'], 2) == $c['lon']);
})());
$repText = str_ireplace('does not prove the repeater is on the air', '', json_encode(array_filter($entries, static fn($e) => ($e['kind'] ?? '') === 'repeater')));
li_ok('repeaters carry the coordination disclaimer', substr_count(json_encode($entries), 'does not prove the repeater is on the air') >= 50);
li_ok('repeaters never claim to be operational', !preg_match('/is operational|is on the air|currently active/i', $repText));
li_ok('weather radio entries are receive-only', array_filter($entries, static fn($e) => ($e['kind'] ?? '') === 'nwr' && empty($e['radio']['receive_only'])) === []);

// ---------------------------------------------------------------- malformed input
li_ok('non-array pack rejected', !piratebox_local_validate('nope')['ok']);
li_ok('wrong schema rejected', !piratebox_local_validate(['schema' => 'x'] + $shipped)['ok']);
li_ok('bad id rejected', !piratebox_local_validate(['id' => '../etc'] + $shipped)['ok']);
$evil = $shipped;
$evil['entries'] = [[
    'id' => 'x1', 'category' => 'emergency', 'title' => '<script>alert(1)</script>', 'summary' => 'ok',
    'phones' => [['label' => 'a', 'number' => 'javascript:alert(1)', 'type' => 'emergency'], ['label' => 'b', 'number' => '503-555-0100', 'type' => 'bogus']],
    'links' => [['label' => 'bad', 'url' => 'javascript:alert(1)'], ['label' => 'good', 'url' => 'https://example.org/']],
    'source_url' => 'data:text/html,hi', 'lat' => 999, 'lon' => -122.5, 'surprise' => 'dropped', 'verified' => '2026-12-06', 'source' => 't',
], ['id' => 'x2', 'category' => 'nonexistent', 'title' => 'orphan', 'source' => 't', 'verified' => '2026-12-06']];
$ve = piratebox_local_validate($evil);
li_ok('pack with some bad entries still validates', $ve['ok']);
$x1 = $ve['pack']['entries'][0] ?? [];
li_ok('entry with unknown category dropped', count($ve['pack']['entries']) === 1);
li_ok('javascript: phone dropped', count($x1['phones'] ?? []) === 1);
li_ok('unknown phone type normalised', ($x1['phones'][0]['type'] ?? '') === 'info');
li_ok('javascript: link dropped', count($x1['links'] ?? []) === 1);
li_ok('data: source_url dropped', !isset($x1['source_url']));
li_ok('out-of-range latitude drops coordinates', !isset($x1['lat']) && !isset($x1['lon']));
li_ok('unknown field dropped', !isset($x1['surprise']));
$html = piratebox_local_entry_html($x1, ['map' => true]);
li_ok('entry HTML escapes script title', strpos($html, '<script>') === false && strpos($html, '&lt;script&gt;') !== false);
$big = $shipped;
$big['entries'] = array_fill(0, PIRATEBOX_LOCAL_MAX_ENTRIES + 1, $shipped['entries'][0]);
li_ok('too many entries rejected', !piratebox_local_validate($big)['ok']);

// ---------------------------------------------------------------- CSV
$csv = piratebox_local_csv([['id' => 'c', 'category' => 'emergency', 'title' => '=HYPERLINK("http://x")', 'summary' => '+1', 'source' => '@x', 'verified' => '2026-12-06']]);
li_ok('CSV neutralises formula injection', strpos($csv, "'=HYPERLINK") !== false && strpos($csv, "\n=") === false && strpos($csv, ",=") === false);

// ---------------------------------------------------------------- sandbox: selection, edits, travel mode
$tmp = sys_get_temp_dir() . '/piratebox_li_test_' . getmypid();
@mkdir($tmp . '/packs', 0777, true);
copy($ROOT . '/data/utility/local/packs/us-or-portland-metro.json', $tmp . '/packs/us-or-portland-metro.json');
$alt = $shipped;
$alt['id'] = 'test-alt';
$alt['name'] = 'Alt';
file_put_contents($tmp . '/packs/test-alt.json', json_encode($alt));
file_put_contents($tmp . '/packs/mismatch.json', json_encode($alt)); // id != filename -> ignored
li_ok('pack list ignores filename/id mismatch', array_keys(piratebox_local_packs($tmp)) === ['test-alt', 'us-or-portland-metro'] || array_keys(piratebox_local_packs($tmp)) === ['us-or-portland-metro', 'test-alt']);
li_ok('default pack active without selection', piratebox_local_active_id($tmp) === 'us-or-portland-metro');
piratebox_local_write_json($tmp . '/state/selection.json', ['active' => 'test-alt']);
li_ok('selection honoured', piratebox_local_active_id($tmp) === 'test-alt');
piratebox_local_write_json($tmp . '/state/selection.json', ['active' => 'does-not-exist']);
li_ok('unknown selection falls back to default', piratebox_local_active_id($tmp) === 'us-or-portland-metro');
$firstId = $shipped['entries'][0]['id'];
$secondId = $shipped['entries'][1]['id'];
piratebox_local_write_json(piratebox_local_edits_path('us-or-portland-metro', $tmp), [
    'entries' => [$firstId => ['title' => 'Edited title'], $secondId => ['_deleted' => true]],
    'added' => [['id' => 'local-added', 'category' => 'community', 'title' => 'Added', 'source' => 'operator', 'verified' => '2026-12-06']],
]);
$p = piratebox_local_load('us-or-portland-metro', $tmp, false);
$pm = array_column($p['entries'], null, 'id');
li_ok('edit overlay applied', ($pm[$firstId]['title'] ?? '') === 'Edited title' && !empty($pm[$firstId]['local_edit']));
li_ok('deleted entry hidden', !isset($pm[$secondId]));
li_ok('added entry present', isset($pm['local-added']));
li_ok('shipped file untouched by edits', json_decode((string) file_get_contents($tmp . '/packs/us-or-portland-metro.json'), true)['entries'][0]['title'] === $shipped['entries'][0]['title']);
$t = piratebox_local_load('us-or-portland-metro', $tmp, true);
li_ok('travel mode keeps only universal entries', $t['entries'] && array_filter($t['entries'], static fn($e) => empty($e['universal'])) === []);
li_ok('travel mode drops map centre', !isset($t['map']) && !empty($t['travel_mode']));
li_ok('select essential', count(piratebox_local_select($p, 'essential')) > 5);
li_ok('select radio', count(piratebox_local_select($p, 'radio')) === count(array_filter($p['entries'], static fn($e) => $e['category'] === 'radio')));
li_ok('select unknown entry empty', piratebox_local_select($p, 'entry', 'nope') === []);
exec('rm -r ' . escapeshellarg($tmp));

// ---------------------------------------------------------------- pages render (CLI, travel mode stubbed)
function li_render(string $file, array $get = [], bool $travel = false): string
{
    $code = 'function piratebox_get_travel_mode(): bool { return ' . ($travel ? 'true' : 'false') . '; } $_GET = ' . var_export($get, true) . '; chdir(' . var_export(dirname($file), true) . '); include ' . var_export($file, true) . ';';
    return (string) shell_exec('php -d display_errors=1 -d error_reporting=-1 -r ' . escapeshellarg($code) . ' 2>&1');
}
$page = li_render($ROOT . '/public/utility/local/index.php');
li_ok('page renders without PHP warnings', !preg_match('/(Warning|Notice|Deprecated|Fatal error):/', $page));
li_ok('page has quick-dial 911', strpos($page, 'href="tel:911"') !== false);
li_ok('page has map data', strpos($page, 'id="liMap"') !== false);
li_ok('page links Situation Room', strpos($page, 'href="/situation/"') !== false);
li_ok('page renders every entry', substr_count($page, 'id="e-') >= 150);
$tpage = li_render($ROOT . '/public/utility/local/index.php', [], true);
li_ok('travel-mode page hides regional entries', strpos($tpage, 'Gresham Police') === false && strpos($tpage, 'id="liMap"') === false && strpos($tpage, 'tel:911') !== false);
$ex = li_render($ROOT . '/public/utility/local/export.php', ['sheet' => 'essential', 'format' => 'html']);
li_ok('essential HTML export self-contained', strpos($ex, '<style>') !== false && !preg_match('/<(link|img|script)[^>]+(src|href)=/i', $ex));
li_ok('HTML export has no PirateBox-relative links', !preg_match('/href="\//', $ex));
$exc = li_render($ROOT . '/public/utility/local/export.php', ['sheet' => 'radio', 'format' => 'csv']);
li_ok('radio CSV export has header and rows', substr_count($exc, "\n") > 50 && stripos($exc, 'listen_mhz') !== false);
$exj = json_decode(li_render($ROOT . '/public/utility/local/export.php', ['sheet' => 'all', 'format' => 'json']), true);
li_ok('JSON export re-validates (round trip)', is_array($exj) && piratebox_local_validate($exj)['ok']);
$extr = li_render($ROOT . '/public/utility/local/export.php', ['sheet' => 'all', 'format' => 'json'], true);
li_ok('travel-mode JSON export has universal entries only', strpos($extr, 'Gresham Police') === false && strpos($extr, '"911"') !== false);
li_ok('bad category 404s', trim(li_render($ROOT . '/public/utility/local/export.php', ['sheet' => 'category', 'cat' => '../x'])) === 'Unknown category');

// ---------------------------------------------------------------- admin page source checks
$admin = (string) file_get_contents($ROOT . '/public/admin/local-info.php');
li_ok('admin page checks CSRF with hash_equals', strpos($admin, "hash_equals(\$_SESSION['csrf_token']") !== false);
li_ok('admin page refuses writes on plain visitor Wi-Fi', strpos($admin, "\$canWrite = \$channel !== 'visitor_wifi'") !== false && strpos($admin, '!$canWrite') !== false);
li_ok('admin page validates imports', strpos($admin, 'piratebox_local_validate(json_decode') !== false);
li_ok('admin linked from admin index', strpos((string) file_get_contents($ROOT . '/public/admin/index.php'), '/admin/local-info.php') !== false);
li_ok('state dir is gitignored', strpos((string) file_get_contents(__DIR__ . '/../.gitignore'), 'var/www/html/data/utility/local/state/') !== false);

if ($failures) {
    foreach ($failures as $f) echo "FAIL: $f\n";
    echo count($failures) . " failed, $pass passed\n";
    exit(1);
}
echo "All $pass local information tests passed\n";
