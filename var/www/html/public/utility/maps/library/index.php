<?php
declare(strict_types=1);
session_start();

// Map Library browse/search page (2026-12-04, docs/MAP-LIBRARY-DESIGN.md).
// Server-rendered: every view (groups, a group's places, one place, a
// search) is a plain GET link or form, so it works with JavaScript off.

require_once __DIR__ . '/../../../../includes/map_library.php';

$cat = piratebox_maplib_catalog();
$maps = $cat['maps'];
$groups = piratebox_maplib_groups($maps);
$kinds = piratebox_maplib_kind_labels();

$q = trim(piratebox_maplib_param('q'));
$q = mb_substr($q, 0, 100);
$group = piratebox_maplib_param('group');
$place = piratebox_maplib_param('place');
$kind = piratebox_maplib_param('kind');
if (!isset($kinds[$kind])) $kind = '';
if ($group !== '' && !isset($groups[$group])) $group = '';
if ($place !== '' && ($group === '' || !isset($groups[$group]['places'][$place]))) {
    // A place link without a valid group: find the group that has it.
    $found = '';
    foreach ($groups as $gName => $g) {
        if (isset($g['places'][$place])) { $found = $gName; break; }
    }
    $group = $found;
    if ($found === '') $place = '';
}

$PER_PAGE = 120;
$pageNo = max(1, (int) piratebox_maplib_param('page'));

$results = null;
$heading = '';
if ($q !== '' || ($kind !== '' && $group === '')) {
    $results = piratebox_maplib_search($maps, $q, $kind);
    $heading = $q !== '' ? 'Maps matching "' . $q . '"' : piratebox_maplib_kind_label($kind) . ' maps';
} elseif ($place !== '') {
    $results = array_values(array_filter($maps, static fn($m) => ($m['group'] ?? '') === $group && ($m['place'] ?? '') === $place
        && ($kind === '' || ($m['kind'] ?? '') === $kind)));
    $heading = $place;
}
if ($results !== null) {
    $total = count($results);
    $pages = max(1, (int) ceil($total / $PER_PAGE));
    $pageNo = min($pageNo, $pages);
    $shown = array_slice($results, ($pageNo - 1) * $PER_PAGE, $PER_PAGE);
}

$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$link = static function (array $params): string {
    $params = array_filter($params, static fn($v) => $v !== '' && $v !== null && $v !== 1);
    return PIRATEBOX_MAPLIB_WEB . '/' . ($params ? '?' . http_build_query($params) : '');
};
$placeCount = 0;
foreach ($groups as $g) $placeCount += count($g['places']);
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Map Library<?= $heading !== '' ? ' - ' . $h($heading) : ($group !== '' ? ' - ' . $h($group) : '') ?></title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../../../includes/navbar.php'; ?>

    <div class="radio-page maplib-page">
        <h1>Map Library</h1>
        <p class="utility-breadcrumb">
            <a href="/utility/">Utility Library</a> &rsaquo; <a href="/utility/maps/">Maps</a> &rsaquo;
            <?php if ($group !== '' || $results !== null): ?>
                <a href="<?= $h($link([])) ?>">Map Library</a>
                <?php if ($group !== ''): ?> &rsaquo; <?php if ($place !== ''): ?><a href="<?= $h($link(['group' => $group])) ?>"><?= $h($group) ?></a> &rsaquo; <?= $h($place) ?><?php else: ?><?= $h($group) ?><?php endif; ?><?php endif; ?>
            <?php else: ?>
                Map Library
            <?php endif; ?>
        </p>

        <?php if (!$maps): ?>
            <p class="maplib-empty">The map collection has not been installed on this PirateBox yet. The rest of <a href="/utility/maps/">Maps &amp; Location Reference</a> still works.</p>
        <?php else: ?>

        <form class="maplib-search" method="get" action="<?= $h(PIRATEBOX_MAPLIB_WEB . '/') ?>" role="search">
            <input type="search" name="q" value="<?= $h($q) ?>" placeholder="Search a country, region, city or map type - e.g. Japan, Andes, Oregon relief" aria-label="Search the map library">
            <select name="kind" aria-label="Map type">
                <option value="">All map types</option>
                <?php foreach ($kinds as $k => $label): ?>
                    <option value="<?= $h($k) ?>"<?= $k === $kind ? ' selected' : '' ?>><?= $h($label) ?></option>
                <?php endforeach; ?>
            </select>
            <button type="submit" class="maplib-btn">Search</button>
        </form>

        <?php if ($results !== null): ?>
            <h2 class="maplib-heading"><?= $h($heading) ?> <span class="muted">(<?= $total ?> map<?= $total === 1 ? '' : 's' ?>)</span></h2>
            <?php if ($place !== '' && $q === '' && $group !== 'Pacific Northwest' && isset($groups['Pacific Northwest'])
                && in_array($place, ['Oregon', 'Washington', 'Idaho', 'British Columbia'], true)): ?>
                <p class="maplib-related">See also: <a href="<?= $h($link(['group' => 'Pacific Northwest'])) ?>">Pacific Northwest</a> <span class="muted">(<?= (int) $groups['Pacific Northwest']['count'] ?> regional maps)</span></p>
            <?php endif; ?>
            <?php if ($place !== '' && $q === ''): ?>
                <?php
                $kindsHere = [];
                foreach ($maps as $m) {
                    if (($m['group'] ?? '') === $group && ($m['place'] ?? '') === $place) $kindsHere[$m['kind']] = ($kindsHere[$m['kind']] ?? 0) + 1;
                }
                ?>
                <?php if (count($kindsHere) > 1): ?>
                    <nav class="radio-chip-row maplib-chips" aria-label="Filter by map type">
                        <a class="radio-chip<?= $kind === '' ? ' active' : '' ?>" href="<?= $h($link(['group' => $group, 'place' => $place])) ?>">All</a>
                        <?php foreach ($kindsHere as $k => $n): ?>
                            <a class="radio-chip<?= $kind === $k ? ' active' : '' ?>" href="<?= $h($link(['group' => $group, 'place' => $place, 'kind' => $k])) ?>"><?= $h(piratebox_maplib_kind_label((string) $k)) ?> (<?= $n ?>)</a>
                        <?php endforeach; ?>
                    </nav>
                <?php endif; ?>
            <?php endif; ?>
            <?php if (!$total): ?>
                <p class="maplib-empty">No maps match. Try a country or region name, or browse by region below.</p>
            <?php else: ?>
                <ul class="maplib-grid">
                    <?php foreach ($shown as $m) echo piratebox_maplib_card($m); ?>
                </ul>
                <?php if ($pages > 1): ?>
                    <nav class="maplib-pager" aria-label="Pages">
                        <?php for ($i = 1; $i <= $pages; $i++): ?>
                            <?php if ($i === $pageNo): ?><span aria-current="page"><?= $i ?></span>
                            <?php else: ?><a href="<?= $h($link(['q' => $q, 'kind' => $kind, 'group' => $place !== '' ? $group : '', 'place' => $place, 'page' => $i])) ?>"><?= $i ?></a><?php endif; ?>
                        <?php endfor; ?>
                    </nav>
                <?php endif; ?>
            <?php endif; ?>

        <?php elseif ($group !== ''): ?>
            <?php $g = $groups[$group]; ?>
            <h2 class="maplib-heading"><?= $h($group) ?> <span class="muted">(<?= $g['count'] ?> maps, <?= count($g['places']) ?> place<?= count($g['places']) === 1 ? '' : 's' ?>)</span></h2>
            <?php if (count($g['places']) > 1): ?>
                <ul class="maplib-places">
                    <?php foreach ($g['places'] as $p => $n): ?>
                        <li><a href="<?= $h($link(['group' => $group, 'place' => $p])) ?>"><?= $h($p) ?> <span class="maplib-count"><?= $n ?></span></a></li>
                    <?php endforeach; ?>
                </ul>
            <?php endif; ?>
            <?php
            $related = array_values(array_filter(piratebox_maplib_related_places($group),
                static fn($r) => isset($groups[$r[0]]['places'][$r[1]])));
            ?>
            <?php if ($related): ?>
                <p class="maplib-related">See also:
                    <?php foreach ($related as $i => $r): ?><?= $i ? ' &middot; ' : '' ?><a href="<?= $h($link(['group' => $r[0], 'place' => $r[1]])) ?>"><?= $h($r[1]) ?></a> <span class="muted">(<?= (int) $groups[$r[0]]['places'][$r[1]] ?>)</span><?php endforeach; ?>
                </p>
            <?php endif; ?>
            <?php
            // Maps of the group as a whole (e.g. "Africa" on the Africa page).
            $own = array_values(array_filter($maps, static fn($m) => ($m['group'] ?? '') === $group
                && (count($g['places']) === 1 || ($m['place'] ?? '') === $group)));
            ?>
            <?php if ($own): ?>
                <h3 class="maplib-subheading">Maps of <?= $h($group) ?> as a whole</h3>
                <ul class="maplib-grid">
                    <?php foreach (array_slice($own, 0, $PER_PAGE) as $m) echo piratebox_maplib_card($m); ?>
                </ul>
            <?php endif; ?>

        <?php else: ?>
            <p class="maplib-intro"><?= number_format(count($maps)) ?> map images of <?= number_format($placeCount) ?> places &mdash; political, physical, city, historical and thematic maps from public-domain and openly licensed collections. All stored on this PirateBox: view, zoom and download them with no Internet connection.</p>
            <ul class="maplib-groups">
                <?php foreach ($groups as $gName => $g): ?>
                    <li>
                        <a href="<?= $h($link(['group' => $gName])) ?>">
                            <span class="maplib-thumb"><?php if ($g['thumb']): ?><img src="<?= $h(piratebox_maplib_url($g['thumb'])) ?>" alt="" loading="lazy" decoding="async"><?php endif; ?></span>
                            <span class="maplib-card-title"><?= $h($gName) ?></span>
                            <span class="maplib-card-meta"><?= $g['count'] ?> maps<?= count($g['places']) > 1 ? ' &middot; ' . count($g['places']) . ' places' : '' ?></span>
                        </a>
                    </li>
                <?php endforeach; ?>
            </ul>
            <h2 class="maplib-heading">Browse by map type</h2>
            <nav class="radio-chip-row maplib-chips" aria-label="Map types">
                <?php
                $kindCounts = [];
                foreach ($maps as $m) $kindCounts[$m['kind']] = ($kindCounts[$m['kind']] ?? 0) + 1;
                foreach ($kinds as $k => $label):
                    if (empty($kindCounts[$k])) continue; ?>
                    <a class="radio-chip" href="<?= $h($link(['kind' => $k])) ?>"><?= $h($label) ?> (<?= $kindCounts[$k] ?>)</a>
                <?php endforeach; ?>
            </nav>
        <?php endif; ?>

        <p class="muted maplib-footnote">Maps come from the Perry-Casta&ntilde;eda Library Map Collection (University of Texas Libraries; mostly U.S. Government works), Wikimedia Commons and other open collections. Each map's page shows its source, author and licence. Older maps show borders and names as they were when published. Not for navigation.</p>
        <?php endif; ?>
    </div>
</body>

</html>
