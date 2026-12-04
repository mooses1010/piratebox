<?php

declare(strict_types=1);

// Tests for the Map Library (2026-12-04, docs/MAP-LIBRARY-DESIGN.md).
// 1. Helpers against a fixture catalog: loading/validation, grouping and
//    group order, search (all words, accent folding, ranking, kind
//    filter), URL path safety, escaping in cards, download names.
// 2. The real catalog (data/utility/maps/library.json), when present:
//    every entry has the required fields, a relative file path the URL
//    helper accepts, an accepted licence, a source; ids are unique.
//    With --files DIR (the library image tree, e.g. the live
//    /var/www/html/public/utility/maps/library) every referenced file
//    must also exist there.
//   php tools/test_map_library.php [--files DIR]

require_once __DIR__ . '/../var/www/html/includes/map_library.php';

$failures = [];
$passCount = 0;

function ml_assert(string $label, bool $ok, string $detail = ''): void
{
    global $failures, $passCount;
    if ($ok) {
        $passCount++;
    } else {
        $failures[] = $label . ($detail !== '' ? " ($detail)" : '');
    }
}

$filesDir = null;
foreach ($argv as $i => $arg) {
    if ($arg === '--files' && isset($argv[$i + 1])) {
        $filesDir = rtrim($argv[$i + 1], '/');
    }
}

// --- 1. Fixture -----------------------------------------------------------
$tmp = sys_get_temp_dir() . '/piratebox-maplib-test-' . getmypid() . '.json';
$fixture = ['maps' => [
    ['id' => 'a', 'title' => 'Japan (Political) 1996', 'file' => 'files/a.jpg', 'thumb' => 'thumbs/a.jpg', 'kind' => 'political', 'group' => 'Asia', 'place' => 'Japan', 'year' => 1996, 'description' => ''],
    ['id' => 'b', 'title' => 'Tokyo, Japan 1985', 'file' => 'files/b.jpg', 'thumb' => 'thumbs/b.jpg', 'kind' => 'city', 'group' => 'Asia', 'place' => 'Japan', 'year' => 1985, 'description' => ''],
    ['id' => 'c', 'title' => 'Sao Paulo region', 'file' => 'files/c.jpg', 'thumb' => 'thumbs/c.jpg', 'kind' => 'regional', 'group' => 'South America', 'place' => 'Brazil', 'description' => 'Mentions Japan in passing'],
    ['id' => 'd', 'title' => 'World Map (Political) 2015', 'file' => 'files/d.jpg', 'thumb' => 'thumbs/d.jpg', 'kind' => 'political', 'group' => 'World', 'place' => 'World', 'place_type' => 'world'],
    ['id' => 'e', 'title' => '<script>x</script> "quoted"', 'file' => 'files/e.png', 'thumb' => 'thumbs/e.jpg', 'kind' => 'thematic', 'group' => 'Zeta Custom', 'place' => 'Somewhere'],
    ['id' => 'f', 'title' => 'São Tomé (Political)', 'file' => 'files/f.jpg', 'kind' => 'political', 'group' => 'Africa', 'place' => 'São Tomé and Príncipe'],
    ['title' => 'no id - must be dropped', 'file' => 'files/x.jpg'],
    'not even an array',
]];
file_put_contents($tmp, json_encode($fixture));
$cat = piratebox_maplib_catalog($tmp);
ml_assert('fixture: invalid entries dropped', count($cat['maps']) === 6, (string) count($cat['maps']));
ml_assert('fixture: by_id index', isset($cat['by_id']['a']) && !isset($cat['by_id']['']));
ml_assert('missing catalog gives empty library', piratebox_maplib_catalog($tmp . '.missing')['maps'] === []);
file_put_contents($tmp . '.bad', '{not json');
ml_assert('corrupt catalog gives empty library', piratebox_maplib_catalog($tmp . '.bad')['maps'] === []);
@unlink($tmp . '.bad');

$groups = piratebox_maplib_groups($cat['maps']);
ml_assert('groups: World first', array_key_first($groups) === 'World');
ml_assert('groups: unknown group sorts last', array_key_last($groups) === 'Zeta Custom');
ml_assert('groups: Asia count', ($groups['Asia']['count'] ?? 0) === 2);
ml_assert('groups: Asia places', ($groups['Asia']['places'] ?? []) === ['Japan' => 2]);
ml_assert('groups: cover prefers political', ($groups['Asia']['thumb'] ?? '') === 'thumbs/a.jpg');

$ids = static fn(array $r) => array_map(static fn($m) => $m['id'], $r);
$r = piratebox_maplib_search($cat['maps'], 'japan');
ml_assert('search: title/place hits before description hits', $ids($r) === ['a', 'b', 'c'], implode(',', $ids($r)));
ml_assert('search: all words required', $ids(piratebox_maplib_search($cat['maps'], 'japan tokyo')) === ['b']);
ml_assert('search: case-insensitive', $ids(piratebox_maplib_search($cat['maps'], 'TOKYO')) === ['b']);
ml_assert('search: accent folding (sao tome)', $ids(piratebox_maplib_search($cat['maps'], 'sao tome')) === ['f']);
ml_assert('search: accent folding (São)', in_array('c', $ids(piratebox_maplib_search($cat['maps'], 'São')), true));
ml_assert('search: kind label matches', $ids(piratebox_maplib_search($cat['maps'], 'city')) === ['b']);
ml_assert('search: year matches', $ids(piratebox_maplib_search($cat['maps'], '1996')) === ['a']);
ml_assert('search: kind filter', $ids(piratebox_maplib_search($cat['maps'], 'japan', 'city')) === ['b']);
ml_assert('search: empty query + kind lists that kind', count(piratebox_maplib_search($cat['maps'], '', 'political')) === 3);
ml_assert('search: no match', piratebox_maplib_search($cat['maps'], 'atlantis') === []);

ml_assert('url: normal file', piratebox_maplib_url('files/a.jpg') === '/utility/maps/library/files/a.jpg');
ml_assert('url: thumbs ok', piratebox_maplib_url('thumbs/a.jpg') !== '');
ml_assert('url: orig ok', piratebox_maplib_url('orig/a.pdf') !== '');
// Missing/partial files are detected, never linked (2026-12-04 PM).
$hasDir = sys_get_temp_dir() . '/maplib-has-' . getmypid();
@mkdir($hasDir . '/files', 0700, true);
file_put_contents($hasDir . '/files/ok.jpg', 'x');
touch($hasDir . '/files/empty.jpg');
ml_assert('has: present file', piratebox_maplib_has('files/ok.jpg', $hasDir));
ml_assert('has: zero-byte (incomplete) file is missing', !piratebox_maplib_has('files/empty.jpg', $hasDir));
ml_assert('has: absent file', !piratebox_maplib_has('files/nope.jpg', $hasDir));
ml_assert('has: unsafe path refused even if it exists', !piratebox_maplib_has('../' . basename($hasDir) . '/files/ok.jpg', $hasDir . '/files'));
unlink($hasDir . '/files/ok.jpg'); unlink($hasDir . '/files/empty.jpg'); rmdir($hasDir . '/files'); rmdir($hasDir);
foreach (['../includes/VERSION', 'files/../../x', '/etc/passwd', 'files/a b.jpg', 'other/a.jpg', 'files/', 'files/a.jpg?x', "files/a.jpg\n", 'files/..', 'thumbs/.hidden'] as $bad) {
    ml_assert('url: rejects ' . json_encode($bad), piratebox_maplib_url($bad) === '');
}

$card = piratebox_maplib_card($cat['by_id']['e']);
ml_assert('card: title escaped', !str_contains($card, '<script>') && str_contains($card, '&lt;script&gt;'));
ml_assert('card: links to viewer', str_contains($card, '/utility/maps/library/view.php?id=e'));
ml_assert('card: thumbnail missing on disk shows a placeholder, not a broken image', !str_contains($card, '<img') && str_contains($card, 'No preview'));
$thumbDir = sys_get_temp_dir() . '/maplib-card-' . getmypid();
$thumbRel = (string) $cat['by_id']['e']['thumb'];
@mkdir(dirname($thumbDir . '/' . $thumbRel), 0700, true);
file_put_contents($thumbDir . '/' . $thumbRel, 'x');
ml_assert('card: lazy thumbnail when present', str_contains(piratebox_maplib_card($cat['by_id']['e'], $thumbDir), 'loading="lazy"'));
unlink($thumbDir . '/' . $thumbRel); rmdir(dirname($thumbDir . '/' . $thumbRel)); rmdir($thumbDir);
$cardA = piratebox_maplib_card($cat['by_id']['a']);
ml_assert('card: middot not double-escaped', str_contains($cardA, '&middot; 1996') && !str_contains($cardA, '&amp;middot;'));
$cardF = piratebox_maplib_card($cat['by_id']['f']);
ml_assert('card: missing thumb tolerated', str_contains($cardF, 'maplib-thumb') && !str_contains($cardF, '<img'));

ml_assert('download name', piratebox_maplib_download_name($cat['by_id']['a'], 'files/a.jpg') === 'Japan-Japan-Political-1996.jpg');
ml_assert('download name keeps original ext', str_ends_with(piratebox_maplib_download_name($cat['by_id']['a'], 'orig/a.pdf'), '.pdf'));
ml_assert('bytes: KB', piratebox_maplib_bytes(2048) === '2 KB');
ml_assert('bytes: MB', piratebox_maplib_bytes(5 * 1048576) === '5.0 MB');
ml_assert('bytes: GB', piratebox_maplib_bytes(3 * 1073741824) === '3.0 GB');
ml_assert('kind label fallback', piratebox_maplib_kind_label('sea-ice') === 'Sea ice');
@unlink($tmp);

// --- 2. The real catalog --------------------------------------------------
$realPath = __DIR__ . '/../var/www/html/data/utility/maps/library.json';
if (is_file($realPath)) {
    $raw = json_decode((string) file_get_contents($realPath), true);
    ml_assert('catalog: valid JSON with maps[]', is_array($raw) && is_array($raw['maps'] ?? null));
    $maps = $raw['maps'] ?? [];
    ml_assert('catalog: count field matches', ($raw['count'] ?? -1) === count($maps));
    $seen = [];
    $licenceRe = '/^(public domain|pd\b|pd-|cc0|cc by(-sa)? ?\d|cc-by(-sa)?-\d|attribution|ogl|open government licen[cs]e|copyrighted free use|no restrictions)/i';
    $bad = [];
    $missing = [];
    foreach ($maps as $m) {
        $id = (string) ($m['id'] ?? '');
        $problems = [];
        if ($id === '' || isset($seen[$id])) $problems[] = 'id';
        $seen[$id] = true;
        foreach (['title', 'file', 'thumb', 'kind', 'group', 'place', 'collection', 'license', 'source_page', 'width', 'height', 'bytes'] as $k) {
            if (empty($m[$k])) $problems[] = "no $k";
        }
        foreach (['file', 'thumb', 'original'] as $k) {
            if (!empty($m[$k]) && piratebox_maplib_url((string) $m[$k]) === '') $problems[] = "unsafe $k";
        }
        if (!preg_match($licenceRe, (string) ($m['license'] ?? '')) || preg_match('/\bnc\b|non-?commercial|\bnd\b|no-?deriv/i', (string) ($m['license'] ?? ''))) {
            $problems[] = 'licence ' . ($m['license'] ?? '');
        }
        if ($problems) $bad[] = $id . ': ' . implode(', ', $problems);
        if ($filesDir !== null) {
            foreach (['file', 'thumb', 'original'] as $k) {
                if (!empty($m[$k]) && !is_file($filesDir . '/' . $m[$k])) $missing[] = $m[$k];
            }
        }
    }
    ml_assert('catalog: every entry complete, safe and licensed', !$bad, implode('; ', array_slice($bad, 0, 5)) . (count($bad) > 5 ? ' ...' : ''));
    if ($filesDir !== null) {
        ml_assert('catalog: every file present in ' . $filesDir, !$missing, count($missing) . ' missing, e.g. ' . implode(', ', array_slice($missing, 0, 3)));
    }
    echo 'Real catalog: ' . count($maps) . " maps checked.\n";
}

// --- 3. Static wiring -------------------------------------------------------
$root = __DIR__ . '/../var/www/html';
$mapsPage = (string) file_get_contents($root . '/public/utility/maps/index.php');
ml_assert('maps page links the library', str_contains($mapsPage, '/utility/maps/library/'));
$view = (string) file_get_contents($root . '/public/utility/maps/library/view.php');
ml_assert('viewer shows licence and source', str_contains($view, "\$m['license']") && str_contains($view, "\$m['source_page']"));
ml_assert('viewer offers download', str_contains($view, ' download="'));
$js = (string) file_get_contents($root . '/public/assets/scripts.js');
ml_assert('viewer JS present', str_contains($js, "getElementById('maplib-viewer')"));
$gi = (string) file_get_contents(__DIR__ . '/../.gitignore');
ml_assert('image tree gitignored', str_contains($gi, 'var/www/html/public/utility/maps/library/files'));
$css = (string) file_get_contents($root . '/public/assets/styles.css');
ml_assert('library CSS present', str_contains($css, '.maplib-grid'));
ml_assert('no remote URLs in library CSS', !preg_match('#\.maplib[^{]*\{[^}]*https?://#', $css));

echo "Map library tests: $passCount passed, " . count($failures) . " failed.\n";
if ($failures) {
    echo "\nFAILURES:\n";
    foreach ($failures as $f) {
        echo "  - $f\n";
    }
    exit(1);
}
exit(0);
