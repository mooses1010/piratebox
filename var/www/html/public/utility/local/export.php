<?php
declare(strict_types=1);

// Local Information exports - "Take this with you" (2026-12-06).
//
//   ?sheet=all|essential|radio|category|entry  [&cat=<id>] [&id=<entry id>]
//   &format=html|csv|json    [&print=1 shows HTML in the browser instead of downloading]
//
// HTML exports are single self-contained files: inline CSS, a few lines of
// inline script for search (the page is fully readable without it), no
// external fonts, images, CDNs or links back into PirateBox. Travel Mode
// is honoured exactly as on the page (universal entries only).

require_once __DIR__ . '/../../../includes/local_info.php';

$pack = piratebox_local_load();
if (!$pack) {
    http_response_code(404);
    header('Content-Type: text/plain; charset=utf-8');
    echo "No Local Information pack is available.\n";
    exit;
}
$sheet = (string) ($_GET['sheet'] ?? 'all');
if (!in_array($sheet, ['all', 'essential', 'radio', 'category', 'entry'], true)) $sheet = 'all';
$format = (string) ($_GET['format'] ?? 'html');
if (!in_array($format, ['html', 'csv', 'json'], true)) $format = 'html';
$arg = '';
if ($sheet === 'category') {
    $arg = (string) ($_GET['cat'] ?? '');
    if (!in_array($arg, array_column($pack['categories'], 'id'), true)) { http_response_code(404); exit('Unknown category'); }
} elseif ($sheet === 'entry') {
    $arg = (string) ($_GET['id'] ?? '');
}
$entries = piratebox_local_select($pack, $sheet, $arg);
if ($sheet === 'entry' && !$entries) { http_response_code(404); exit('Unknown entry'); }

$catTitles = array_column($pack['categories'], 'title', 'id');
$titles = ['all' => 'Local Information', 'essential' => 'Essential contacts', 'radio' => 'Regional radio reference',
    'category' => $catTitles[$arg] ?? 'Category', 'entry' => $entries[0]['title'] ?? 'Entry'];
$title = $titles[$sheet];
$slug = trim(preg_replace('/[^a-z0-9]+/', '-', strtolower($pack['id'] . '-' . ($sheet === 'entry' ? $arg : ($sheet === 'category' ? $arg : $sheet)))), '-');

header('X-Content-Type-Options: nosniff');
header('Cache-Control: no-store');
$disp = static function (string $ext) use ($slug) {
    if (!empty($_GET['print'])) return;
    header('Content-Disposition: attachment; filename="piratebox-local-' . $slug . '.' . $ext . '"');
};

if ($format === 'json') {
    header('Content-Type: application/json; charset=utf-8');
    $disp('json');
    $out = $pack;
    unset($out['origin']);
    if ($sheet !== 'all') {
        $used = array_unique(array_column($entries, 'category'));
        $out['categories'] = array_values(array_filter($pack['categories'], static fn($c) => in_array($c['id'], $used, true)));
        $out['entries'] = $entries;
    }
    $out['exported'] = gmdate('Y-m-d\TH:i:s\Z');
    echo json_encode($out, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    exit;
}
if ($format === 'csv') {
    header('Content-Type: text/csv; charset=utf-8');
    $disp('csv');
    echo "\xEF\xBB\xBF" . piratebox_local_csv($entries, $sheet === 'radio');
    exit;
}

// ---------------------------------------------------------------- self-contained HTML
header('Content-Type: text/html; charset=utf-8');
$disp('html');
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$byCat = [];
foreach ($entries as $e) $byCat[$e['category']][] = $e;
$css = <<<'CSS'
:root{--fg:#1d1d1f;--muted:#5a5a63;--line:#d9d9e0;--accent:#0b5cad;--danger:#b3261e;--bg:#fff;--card:#f6f7f9}
@media (prefers-color-scheme:dark){:root{--fg:#ececf1;--muted:#a9a9b3;--line:#3a3a44;--accent:#7cb8ff;--danger:#ff8a80;--bg:#15161a;--card:#1e2026}}
*{box-sizing:border-box}body{font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--fg);background:var(--bg);margin:0;padding:1rem;max-width:72rem;margin:auto}
h1{font-size:1.5rem;margin:.2rem 0}h2{font-size:1.2rem;border-bottom:2px solid var(--line);padding-bottom:.2rem;margin-top:1.6rem}h3{font-size:1.02rem;margin:0 0 .3rem}h4{margin:.6rem 0 .2rem;font-size:.95rem}
a{color:var(--accent)}.muted{color:var(--muted)}.warn{border-left:4px solid var(--danger);padding:.4rem .7rem;background:var(--card)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(19rem,1fr));gap:.7rem}
.li-entry{border:1px solid var(--line);border-radius:8px;padding:.7rem .8rem;background:var(--card);break-inside:avoid}
.li-summary{margin:.2rem 0}.li-phones{list-style:none;padding:0;margin:.4rem 0;display:flex;flex-direction:column;gap:.25rem}
.li-phone{display:flex;flex-wrap:wrap;gap:.1rem .6rem;text-decoration:none;color:var(--fg)}.li-phone-num{font-weight:700;font-size:1.08rem;color:var(--accent);white-space:nowrap}
.li-phone-emergency .li-phone-num{color:var(--danger)}.li-phone-label{color:var(--muted)}.li-phone-tag{font-size:.75rem;border:1px solid var(--line);border-radius:4px;padding:0 .3rem}
.li-badge{display:inline-block;font-size:.75rem;border:1px solid var(--line);border-radius:4px;padding:0 .35rem;margin-right:.3rem}
.li-freq{font-weight:700;font-family:ui-monospace,monospace}.li-radio-fact{color:var(--muted);font-size:.9rem}
.li-prov{font-size:.8rem;color:var(--muted)}details summary{cursor:pointer;color:var(--accent);font-size:.9rem}
table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{border-bottom:1px solid var(--line);padding:.3rem .4rem;text-align:left}th{background:var(--card)}
.search{width:100%;padding:.5rem;font-size:1rem;border:1px solid var(--line);border-radius:6px;margin:.5rem 0;background:var(--bg);color:var(--fg)}
@media print{body{font-size:11pt;padding:0}.search,.noprint{display:none}.li-entry{background:none}a{color:inherit;text-decoration:none}details>summary{display:none}.grid{display:block}.li-entry{margin-bottom:.4rem}}
CSS;
?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title><?= $h($title . ' - ' . $pack['region_label']) ?></title>
<style><?= $css ?></style>
</head>
<body>
<header>
<h1><?= $h($title) ?></h1>
<p><strong><?= $h($pack['region_label']) ?></strong></p>
<p class="warn">Saved from a PirateBox on <?= $h(gmdate('Y-m-d')) ?>. Static directory information (researched <?= $h($pack['verified']) ?>; each entry shows its own source and verification date). It cannot tell you whether a place is open or operating. <strong>In an emergency call 911.</strong><?= !empty($pack['travel_mode']) ? ' Travel Mode was on: only nationwide numbers are included.' : '' ?></p>
<?php if (count($entries) > 12): ?><input class="search noprint" type="search" id="q" placeholder="Search this page (name, number, frequency, town)" aria-label="Search this page"><?php endif; ?>
</header>
<main>
<?php foreach ($pack['categories'] as $c): if (empty($byCat[$c['id']])) continue;
    $cards = array_values(array_filter($byCat[$c['id']], static fn($e) => ($e['kind'] ?? '') !== 'repeater'));
    $reps = array_values(array_filter($byCat[$c['id']], static fn($e) => ($e['kind'] ?? '') === 'repeater'));
    usort($reps, static fn($a, $b) => ($a['radio']['listen_mhz'] ?? 0) <=> ($b['radio']['listen_mhz'] ?? 0)); ?>
<section>
<h2><?= $h($c['title']) ?></h2>
<?php if ($c['id'] === 'radio'): ?><p class="muted">Anyone may listen. Transmitting on amateur and GMRS frequencies requires an FCC licence; weather radio is receive-only.</p><?php endif; ?>
<?php if ($cards): ?><div class="grid"><?php foreach ($cards as $e) echo str_replace('<details class="li-more">', '<details class="li-more" open>', piratebox_local_entry_html($e, ['offline' => true])); ?></div><?php endif; ?>
<?php if ($reps): ?>
<h3 style="margin-top:1rem">Coordinated amateur repeaters (<?= count($reps) ?>)</h3>
<p class="muted">Published ORRC coordinations (retrieved <?= $h($reps[0]['verified'] ?? '') ?>): a coordination does not prove the repeater is on the air today. Listen first.</p>
<p class="muted">"Not listed" means the coordination record gives no value - not that none is needed.</p>
<table><thead><tr><th>Listen MHz</th><th>Band</th><th>Offset</th><th>Tone</th><th>Callsign</th><th>Near</th><th>Code (as published)</th></tr></thead><tbody>
<?php foreach ($reps as $e): $r = $e['radio']; ?><tr class="li-entry-row" data-search="<?= $h(piratebox_local_search_blob($e)) ?>"><td class="li-freq"><?= $h(number_format((float) $r['listen_mhz'], 4)) ?></td><td><?= $h(piratebox_local_band((float) $r['listen_mhz'])) ?></td><td><?= $h(($r['offset'] ?? '') !== '' ? $r['offset'] : 'not listed') ?></td><td><?= $h(($r['tone'] ?? '') !== '' ? $r['tone'] : 'not listed') ?></td><td><?= $h($r['callsign'] ?? '') ?></td><td><?= $h($r['nearest_city'] ?? '') ?></td><td class="muted"><?= $h($r['arrl_code'] ?? '') ?></td></tr>
<?php endforeach; ?>
</tbody></table>
<?php endif; ?>
</section>
<?php endforeach; ?>
</main>
<footer>
<h2>About</h2>
<p><?= $h($pack['notes']) ?></p>
<p class="muted"><?= $h($pack['name']) ?> (<?= $h($pack['id']) ?>). <?= $h($pack['licence']) ?> Web links need internet; everything else on this page works offline.</p>
</footer>
<?php if (count($entries) > 12): ?>
<script>
(function(){var q=document.getElementById('q');if(!q)return;var items=[].slice.call(document.querySelectorAll('.li-entry,.li-entry-row'));
q.addEventListener('input',function(){var w=q.value.toLowerCase().trim().split(/\s+/).filter(Boolean);items.forEach(function(it){var b=(it.getAttribute('data-search')||'');it.style.display=w.every(function(x){return b.indexOf(x)!==-1;})?'':'none';});});})();
</script>
<?php endif; ?>
</body>
</html>
