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
// 2026-12-21: nothing in Travel Mode may name the home area (docs/TRAVEL-MODE-DESIGN.md).
$full = piratebox_local_load('us-or-portland-metro', $tmp, false);
$tj = json_encode($t);
li_ok('travel mode hides the pack name, region and coverage', $t['name'] === 'Nationwide numbers' && $t['coverage'] === []
    && !str_contains($tj, $full['name']) && !str_contains($tj, $full['region_label']));
li_ok('travel mode drops addresses, areas, coordinates and local sources', array_filter($t['entries'], static fn($e) =>
    isset($e['address']) || isset($e['area']) || isset($e['lat']) || isset($e['source']) || isset($e['source_url']) || isset($e['details'])) === []);
$places = [];
foreach (array_merge([$full['region_label']], $full['coverage']) as $line) {
    foreach (preg_split('/\s*[·,;\/&()]\s*|\s+-\s+/u', $line) as $part) if (mb_strlen(trim($part)) >= 4) $places[] = trim($part);
}
$named = array_filter($t['entries'], static function ($e) use ($places) {
    foreach ($places as $pl) if (stripos(($e['title'] ?? '') . ' ' . ($e['summary'] ?? '') . ' ' . implode(' ', $e['tags'] ?? []), $pl) !== false) return true;
    return false;
});
li_ok('travel mode: no nationwide entry names a place from the pack', $named === [], implode(', ', array_column($named, 'id')));
li_ok('travel mode keeps the nationwide numbers themselves', str_contains($tj, '"911"') && str_contains($tj, '988'));
li_ok('normal mode unchanged by the Travel Mode filter', $full['name'] !== 'Nationwide numbers' && !empty($full['coverage']));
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
li_ok('quick contacts are tiered (emergency first, routine last)', ($i1 = strpos($page, 'li-tier-1')) !== false && ($i3 = strpos($page, 'li-tier-3')) !== false && $i1 < $i3);
li_ok('an organisation with several numbers is one card', (bool) preg_match('/<li class="li-dial-card">(?:(?!<\/li>).)*?li-dial-btn(?:(?!<\/li>).)*?li-dial-btn/s', $page));
li_ok('repeater table says "not listed" instead of guessing', strpos($page, 'not listed') !== false && strpos($page, 'data-sort="mhz"') !== false);
li_ok('map points mark approximate positions', strpos($page, '&quot;q&quot;:&quot;approx&quot;') !== false && strpos($page, '&quot;q&quot;:&quot;exact&quot;') !== false);
li_ok('back-to-top link present', strpos($page, 'class="pb-to-top" href="#top"') !== false && strpos($page, 'id="top"') !== false);
$tpage = li_render($ROOT . '/public/utility/local/index.php', [], true);
li_ok('travel-mode page hides regional entries', strpos($tpage, 'Gresham Police') === false && strpos($tpage, 'id="liMap"') === false && strpos($tpage, 'tel:911') !== false);
$ex = li_render($ROOT . '/public/utility/local/export.php', ['sheet' => 'essential', 'format' => 'html']);
li_ok('essential HTML export self-contained', strpos($ex, '<style>') !== false && !preg_match('/<(link|img|script)[^>]+(src|href)=/i', $ex));
li_ok('HTML export has no PirateBox-relative links', !preg_match('/href="\//', $ex));
$exc = li_render($ROOT . '/public/utility/local/export.php', ['sheet' => 'radio', 'format' => 'csv']);
li_ok('radio CSV export has header and rows', substr_count($exc, "\n") > 50 && stripos($exc, 'listen_mhz') !== false);
$rows = array_map('str_getcsv', array_filter(explode("\r\n", ltrim($exc, "\xEF\xBB\xBF"))));
$hdr = $rows[0];
$col = static fn(string $n) => array_search($n, $hdr, true);
li_ok('radio-programming CSV has band, tone and mode columns', $col('band') !== false && $col('tone') !== false && $col('mode') !== false && $col('code_as_published') !== false);
$toneVals = array_map(static fn($r) => $r[$col('tone')] ?? null, array_slice($rows, 1));
li_ok('radio CSV writes unknown tones out (never blank)', !in_array('', $toneVals, true) && in_array('not listed', $toneVals, true));
li_ok('radio CSV frequencies are numeric', count(array_filter(array_slice($rows, 1), static fn($r) => !is_numeric($r[$col('listen_mhz')] ?? ''))) === 0);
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
// The admin home lists its areas from includes/admin_nav.php (Phase 3).
li_ok('admin linked from admin index', strpos((string) file_get_contents($ROOT . '/public/admin/index.php'), 'piratebox_admin_areas_html') !== false
    && strpos((string) file_get_contents($ROOT . '/includes/admin_nav.php'), "'/admin/local-info.php'") !== false);
li_ok('state dir is gitignored', strpos((string) file_get_contents(__DIR__ . '/../.gitignore'), 'var/www/html/data/utility/local/state/') !== false);

// ---------------------------------------------------------------- admin page (2026-12-06)
// Runs the real admin page against a throwaway copy of the code tree, so
// edits never touch the repository's data directory.
$tmpRoot = sys_get_temp_dir() . '/pb-li-admin-' . bin2hex(random_bytes(4));
$web = __DIR__ . '/../var/www/html';
mkdir("$tmpRoot/public/admin", 0700, true);
mkdir("$tmpRoot/data/utility", 0700, true);
exec('cp -r ' . escapeshellarg("$web/includes") . ' ' . escapeshellarg("$tmpRoot/includes"));
exec('cp -r ' . escapeshellarg("$web/data/utility/local") . ' ' . escapeshellarg("$tmpRoot/data/utility/local"));
copy("$web/public/admin/local-info.php", "$tmpRoot/public/admin/local-info.php");
$adminRun = static function (array $get = [], ?array $post = null) use ($tmpRoot): string {
    $code = '$_SERVER["REMOTE_ADDR"]="192.168.1.14";$_SERVER["REQUEST_METHOD"]=' . var_export($post === null ? 'GET' : 'POST', true) . ';'
        . '$_GET=' . var_export($get, true) . ';$_POST=' . var_export($post ?? [], true) . ';'
        . 'session_id("litest");session_start();$_SESSION["csrf_token"]="tok";session_write_close();'
        . 'chdir(' . var_export("$tmpRoot/public/admin", true) . ');include "local-info.php";';
    return (string) shell_exec('php -d display_errors=1 -d session.save_path=' . escapeshellarg($tmpRoot) . ' -r ' . escapeshellarg($code) . ' 2>&1');
};
$page = $adminRun();
li_ok('admin page renders without warnings', $page !== '' && !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $page));
li_ok('admin page has search, filters and state column', str_contains($page, 'name="q"') && str_contains($page, 'name="conf"') && str_contains($page, 'name="age"') && str_contains($page, 'li-state-shipped'));
li_ok('admin list is paginated', str_contains($page, 'class="li-pages"') && substr_count($page, 'li-edit-link') <= 40);
li_ok('destructive actions ask for confirmation', !str_contains($page, 'value="delete_entry"') || str_contains($page, 'data-confirm='));
li_ok('no pipe-separated phone textarea remains', !str_contains($page, 'name="phones"') && str_contains($page, 'name="phone_number[]"'));
$f911 = $adminRun(['q' => 'poison']);
li_ok('admin search narrows the list', substr_count($f911, 'li-edit-link') >= 1 && substr_count($f911, 'li-edit-link') < 5);
$pk = json_decode((string) file_get_contents("$tmpRoot/data/utility/local/packs/us-or-portland-metro.json"), true);
$target = null;
foreach ($pk['entries'] as $e) if (!empty($e['phones']) && empty($e['radio'])) { $target = $e; break; }
$post = ['csrf_token' => 'tok', 'action' => 'save_entry', 'entry' => $target['id'], 'title' => $target['title'], 'summary' => $target['summary'] ?? '',
    'verified' => $target['verified'] ?? '2026-12-01', 'status' => $target['status'] ?? 'static', 'confidence' => $target['confidence'] ?? 'medium',
    'phone_label' => ['Main line', '', 'After hours'], 'phone_number' => ['503-555-0100', '', '503-555-0199'], 'phone_type' => ['info', 'info', '24h']];
$out = $adminRun([], $post);
li_ok('structured phone rows save', str_contains($out, 'Entry saved') || str_contains($out, 'Saved with notes'));
$ed = json_decode((string) @file_get_contents("$tmpRoot/data/utility/local/state/edits/us-or-portland-metro.json"), true);
$ph = $ed['entries'][$target['id']]['phones'] ?? null;
li_ok('blank phone rows are ignored and types kept', is_array($ph) && count($ph) === 2 && $ph[1]['type'] === '24h' && $ph[0]['label'] === 'Main line');
li_ok('edited entry shows as edited', str_contains($adminRun(['state' => 'edited']), 'li-state-edited'));
$rep = null;
foreach ($pk['entries'] as $e) if (($e['kind'] ?? '') === 'repeater' && !empty($e['radio']['arrl_code'])) { $rep = $e; break; }
$rpost = ['csrf_token' => 'tok', 'action' => 'save_entry', 'entry' => $rep['id'], 'title' => $rep['title'], 'verified' => $rep['verified'], 'status' => $rep['status'] ?? 'static',
    'confidence' => $rep['confidence'] ?? 'medium', 'phone_number' => [''], 'has_radio' => '1', 'radio_listen_mhz' => '146.9600', 'radio_offset' => '-0.6', 'radio_tone' => '',
    'radio_callsign' => $rep['radio']['callsign'] ?? ''];
$adminRun([], $rpost);
$ed = json_decode((string) @file_get_contents("$tmpRoot/data/utility/local/state/edits/us-or-portland-metro.json"), true);
$rr = $ed['entries'][$rep['id']]['radio'] ?? null;
li_ok('radio fields save and keep the published code', is_array($rr) && abs($rr['listen_mhz'] - 146.96) < 1e-6 && ($rr['arrl_code'] ?? '') === $rep['radio']['arrl_code'] && !isset($rr['tone']));
// coordinate picker provenance (2026-12-06 c): a placed position is recorded as
// approximate, "verified" is untouched, and clearing the position clears its source.
$gpost = $post;
$gpost['lat'] = '45.49830'; $gpost['lon'] = '-122.43100';
$gpost['coord_source'] = "Approximate: placed by the operator on PirateBox's offline map (2026-12-06)";
$adminRun([], $gpost);
$ed = json_decode((string) @file_get_contents("$tmpRoot/data/utility/local/state/edits/us-or-portland-metro.json"), true);
$ge = $ed['entries'][$target['id']] ?? [];
li_ok('picked position saves with 5-decimal precision', abs(($ge['lat'] ?? 0) - 45.4983) < 1e-9 && abs(($ge['lon'] ?? 0) + 122.431) < 1e-9);
li_ok('picked position records its approximate source', str_starts_with((string) ($ge['coord_source'] ?? ''), 'Approximate: placed by the operator'));
li_ok('placing a position does not change Verified', ($ge['verified'] ?? ($target['verified'] ?? null)) === ($post['verified']));
$cpost = $gpost; $cpost['lat'] = ''; $cpost['lon'] = ''; $cpost['coord_source'] = 'stale text';
$adminRun([], $cpost);
$ed = json_decode((string) @file_get_contents("$tmpRoot/data/utility/local/state/edits/us-or-portland-metro.json"), true);
$ce = $ed['entries'][$target['id']] ?? [];
li_ok('clearing the position clears lat, lon and source', !isset($ce['lat']) && empty($ce['coord_source']) && (!isset($target['lat']) || array_key_exists('lat', $ce)));
$editPage = $adminRun(['edit' => $target['id']]);
li_ok('edit form offers the map picker and the source field', str_contains($editPage, 'data-geo-picker') && str_contains($editPage, 'name="coord_source"') && str_contains($editPage, '/assets/geo-picker.js'));

li_ok('visitor-WiFi refusal still applies', str_contains((string) shell_exec('php -d display_errors=1 -d session.save_path=' . escapeshellarg($tmpRoot) . ' -r ' . escapeshellarg('$_SERVER["REMOTE_ADDR"]="10.0.0.77";$_SERVER["REQUEST_METHOD"]="POST";$_POST=' . var_export($post, true) . ';session_id("litest");session_start();$_SESSION["csrf_token"]="tok";session_write_close();chdir(' . var_export("$tmpRoot/public/admin", true) . ');include "local-info.php";') . ' 2>&1'), 'Refused'));
exec('rm -r -- ' . escapeshellarg($tmpRoot));

if ($failures) {
    foreach ($failures as $f) echo "FAIL: $f\n";
    echo count($failures) . " failed, $pass passed\n";
    exit(1);
}
echo "All $pass local information tests passed\n";
