<?php
declare(strict_types=1);
session_start();

// Map Library viewer (2026-12-04, docs/MAP-LIBRARY-DESIGN.md): one map,
// full size, with zoom/pan (assets/scripts.js "Map Library viewer"),
// downloads, and the map's own source/author/licence. Without
// JavaScript the image simply shows at page width and links to the
// full-resolution file.

require_once __DIR__ . '/../../../../includes/map_library.php';

$cat = piratebox_maplib_catalog();
$id = piratebox_maplib_param('id');
$m = $cat['by_id'][$id] ?? null;
if ($m === null) {
    http_response_code(404);
}
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);

$siblings = [];
$prev = $next = null;
if ($m !== null) {
    foreach ($cat['maps'] as $o) {
        if (($o['group'] ?? '') === ($m['group'] ?? '') && ($o['place'] ?? '') === ($m['place'] ?? '')) {
            $siblings[] = $o;
        }
    }
    foreach ($siblings as $i => $o) {
        if ($o['id'] === $m['id']) {
            $prev = $siblings[$i - 1] ?? null;
            $next = $siblings[$i + 1] ?? null;
            break;
        }
    }
    $img = piratebox_maplib_has((string) $m['file']) ? piratebox_maplib_url((string) $m['file']) : '';
    $orig = !empty($m['original']) && piratebox_maplib_has((string) $m['original'])
        ? piratebox_maplib_url((string) $m['original']) : '';
    $origBytes = 0;
    if ($orig !== '') {
        $origBytes = (int) @filesize(__DIR__ . '/' . $m['original']);
    }
    $placeLink = PIRATEBOX_MAPLIB_WEB . '/?' . http_build_query(['group' => $m['group'], 'place' => $m['place']]);
}
$viewUrl = static fn(array $o) => PIRATEBOX_MAPLIB_WEB . '/view.php?id=' . rawurlencode((string) $o['id']);
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - <?= $m ? $h($m['title']) . ' - ' . $h($m['place']) : 'Map not found' ?></title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../../../includes/navbar.php'; ?>

    <div class="radio-page maplib-page maplib-view-page">
        <?php if ($m === null): ?>
            <h1>Map not found</h1>
            <p>That map isn't in this PirateBox's library. <a href="<?= $h(PIRATEBOX_MAPLIB_WEB . '/') ?>">Browse the Map Library</a>.</p>
        <?php else: ?>
            <p class="utility-breadcrumb">
                <a href="/utility/maps/">Maps</a> &rsaquo;
                <a href="<?= $h(PIRATEBOX_MAPLIB_WEB . '/') ?>">Map Library</a> &rsaquo;
                <a href="<?= $h(PIRATEBOX_MAPLIB_WEB . '/?' . http_build_query(['group' => $m['group']])) ?>"><?= $h($m['group']) ?></a>
                <?php if (($m['place'] ?? '') !== ($m['group'] ?? '')): ?> &rsaquo; <a href="<?= $h($placeLink) ?>"><?= $h($m['place']) ?></a><?php endif; ?>
            </p>
            <h1 class="maplib-title"><?= $h($m['title']) ?></h1>

            <?php if ($img === ''): ?>
            <div class="maplib-missing help-note" role="status">
                <strong>This map's image isn't on this PirateBox.</strong>
                It is listed in the catalog, but its file is missing or incomplete
                (for example an interrupted library copy). The details below still
                describe it, and the source link shows where it came from.
            </div>
            <?php else: ?>
            <div class="maplib-viewer" id="maplib-viewer" tabindex="0" aria-label="Map image. Use plus and minus to zoom, arrow keys to pan, 0 to fit."
                 data-width="<?= (int) $m['width'] ?>" data-height="<?= (int) $m['height'] ?>">
                <img src="<?= $h($img) ?>" width="<?= (int) $m['width'] ?>" height="<?= (int) $m['height'] ?>" alt="<?= $h($m['title'] . ' - ' . $m['place']) ?>" draggable="false">
                <div class="maplib-controls" hidden>
                    <button type="button" data-zoom="in" aria-label="Zoom in" title="Zoom in (+)">+</button>
                    <button type="button" data-zoom="out" aria-label="Zoom out" title="Zoom out (-)">&minus;</button>
                    <button type="button" data-zoom="fit" aria-label="Fit to view" title="Fit (0)">Fit</button>
                    <button type="button" data-zoom="actual" aria-label="Actual size" title="Actual pixels (1)">1:1</button>
                    <button type="button" data-zoom="full" aria-label="Full screen" title="Full screen (F)">&#x26F6;</button>
                </div>
                <p class="maplib-zoom-hint" hidden>Scroll or pinch to zoom &middot; drag to pan</p>
            </div>

            <div class="maplib-actions">
                <a class="maplib-btn" href="<?= $h($img) ?>" download="<?= $h(piratebox_maplib_download_name($m, (string) $m['file'])) ?>">Download image (<?= strtoupper(pathinfo((string) $m['file'], PATHINFO_EXTENSION)) ?>, <?= $h(piratebox_maplib_bytes((int) $m['bytes'])) ?>)</a>
                <?php if ($orig !== ''): ?>
                    <a class="maplib-btn maplib-btn-secondary" href="<?= $h($orig) ?>" download="<?= $h(piratebox_maplib_download_name($m, (string) $m['original'])) ?>">Download original (<?= $h($m['format_original'] ?? strtoupper(pathinfo($orig, PATHINFO_EXTENSION))) ?><?= $origBytes ? ', ' . $h(piratebox_maplib_bytes($origBytes)) : '' ?>)</a>
                <?php endif; ?>
                <a class="maplib-btn maplib-btn-secondary" href="<?= $h($img) ?>" target="_blank" rel="noopener">Open full image</a>
            </div>
            <?php endif; ?>
            <?php if ($prev || $next): ?>
                <nav class="maplib-prevnext" aria-label="Other maps of <?= $h($m['place']) ?>">
                    <?php if ($prev): ?><a href="<?= $h($viewUrl($prev)) ?>" rel="prev">&larr; <?= $h($prev['title']) ?></a><?php else: ?><span></span><?php endif; ?>
                    <?php if ($next): ?><a href="<?= $h($viewUrl($next)) ?>" rel="next"><?= $h($next['title']) ?> &rarr;</a><?php endif; ?>
                </nav>
            <?php endif; ?>

            <dl class="maplib-meta">
                <dt>Place</dt><dd><a href="<?= $h($placeLink) ?>"><?= $h($m['place']) ?></a> <span class="muted">(<?= $h($m['group']) ?>)</span></dd>
                <dt>Type</dt><dd><?= $h(piratebox_maplib_kind_label((string) $m['kind'])) ?></dd>
                <?php if (!empty($m['year'])): ?><dt>Date</dt><dd><?= (int) $m['year'] ?></dd><?php endif; ?>
                <dt>Image</dt><dd><?= number_format((int) $m['width']) ?> &times; <?= number_format((int) $m['height']) ?> px<?= !empty($m['rendered_from_svg']) ? ' <span class="muted">(rendered from the original SVG)</span>' : '' ?></dd>
                <?php if (!empty($m['description']) && $m['description'] !== $m['title']): ?><dt>About</dt><dd><?= $h($m['description']) ?></dd><?php endif; ?>
                <?php if (!empty($m['author'])): ?><dt>Author</dt><dd><?= $h($m['author']) ?></dd><?php endif; ?>
                <dt>Source</dt><dd><?= $h($m['collection'] ?? '') ?><?php if (!empty($m['source_page'])): ?> &mdash; <span class="maplib-src"><?= $h($m['source_page']) ?></span> <span class="muted">(online; not needed to use this map)</span><?php endif; ?></dd>
                <dt>Licence</dt><dd><?php if (!empty($m['license_url'])): ?><?= $h($m['license']) ?> <span class="maplib-src"><?= $h($m['license_url']) ?></span><?php else: ?><?= $h($m['license'] ?? '') ?><?php endif; ?>
                    <?php if (!empty($m['license_note'])): ?><br><span class="muted"><?= $h($m['license_note']) ?></span><?php endif; ?></dd>
                <?php if (!empty($m['credit'])): ?><dt>Credit</dt><dd><?= $h($m['credit']) ?></dd><?php endif; ?>
            </dl>
            <p class="muted maplib-footnote">Reference only - not for navigation. Older maps show borders and names as they were when published. If you reuse this map, keep the credit and licence above with it.</p>

            <?php if (count($siblings) > 1): ?>
                <h2 class="maplib-heading">More maps of <?= $h($m['place']) ?></h2>
                <ul class="maplib-grid maplib-grid-small">
                    <?php foreach (array_slice(array_values(array_filter($siblings, static fn($o) => $o['id'] !== $m['id'])), 0, 24) as $o) echo piratebox_maplib_card($o); ?>
                </ul>
            <?php endif; ?>
        <?php endif; ?>
    </div>
</body>

</html>
