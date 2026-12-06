<?php
declare(strict_types=1);
session_start();

// Local Information (rebuilt 2026-12-06, docs/LOCAL-INFO-DESIGN.md).
//
// Renders the ACTIVE regional pack (includes/local_info.php): shipped packs
// live in data/utility/local/packs/, operator edits/imports in
// data/utility/local/state/ (admin: /admin/local-info.php). Everything is
// rendered server-side so the page works with JavaScript off; the small
// script only adds search, filters, copy buttons and the locator map.
//
// Identical in Normal and Emergency Mode. Travel Mode shows only entries
// marked "universal" (911, 988, Poison Control...) - see TRAVEL-MODE-DESIGN.md.

require_once __DIR__ . '/../../../includes/local_info.php';
require_once __DIR__ . '/../../../includes/fieldsync.php';

$travelMode = piratebox_get_travel_mode();
$pack = piratebox_local_load(null, null, $travelMode);
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);

$groups = $pack ? piratebox_local_grouped($pack) : [];
$essential = $pack ? piratebox_local_select($pack, 'essential') : [];
// Quick-dial strip: one button per distinct number among essential entries' emergency/24h/first numbers.
$dial = [];
foreach ($essential as $e) {
    foreach ($e['phones'] ?? [] as $i => $p) {
        if ($i > 0 && !in_array($p['type'], ['emergency', '24h'], true)) continue;
        $k = preg_replace('/\D/', '', $p['number']);
        if (isset($dial[$k]) || count($dial) >= 14) continue;
        $dial[$k] = ['n' => $p['number'], 'what' => $e['title'], 'label' => $p['label'], 'type' => $p['type'], 'id' => $e['id']];
    }
}
$mapPoints = [];
foreach ($pack['entries'] ?? [] as $e) {
    if (!isset($e['lat'], $e['lon'])) continue;
    $mapPoints[] = ['id' => $e['id'], 't' => $e['title'], 'c' => $e['category'], 'lat' => $e['lat'], 'lon' => $e['lon'], 'a' => $e['address'] ?? ($e['radio']['transmitter'] ?? '')];
}
$verifiedDates = array_filter(array_column($pack['entries'] ?? [], 'verified'));
$conf = array_count_values(array_column($pack['entries'] ?? [], 'confidence'));
$fs = piratebox_fs_load();
$fsSummary = piratebox_fs_summary($fs);
$fsAlerts = piratebox_fs_alerts($fs);
$catIcons = ['emergency' => '&#128680;', 'medical' => '&#127973;', 'shelter' => '&#127968;', 'utilities' => '&#128161;', 'weather' => '&#9928;',
    'radio' => '&#128251;', 'transport' => '&#128652;', 'community' => '&#127963;', 'preparedness' => '&#127890;'];
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Local Information</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
    <script src="/assets/local-info.js" defer></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../../includes/navbar.php'; ?>

    <div class="radio-page li-page">
        <p class="utility-breadcrumb"><a href="/utility/">&larr; Offline Utility Library</a></p>
        <h1>Local Information</h1>

        <?php if (!$pack): ?>
            <p class="empty-state">No regional information pack is installed or the active pack could not be read. An administrator can select or import one at <a href="/admin/local-info.php">Admin &rsaquo; Local Information</a>.</p>
        <?php else: ?>
        <p class="li-region"><strong><?= $h($pack['region_label']) ?></strong></p>
        <p class="li-intro">An offline directory of emergency contacts, hospitals, utilities, radio frequencies and preparedness guidance for this region. It is <strong>static reference information</strong> (researched <?= $h($pack['verified']) ?>, each entry shows its own source and date): it cannot tell you whether a place is open or operating right now. <strong>In an emergency, call 911.</strong></p>
        <?php if ($travelMode): ?>
            <p class="sit-warning">Travel Mode is on: regional information is hidden on this PirateBox. Only nationwide numbers are shown.</p>
        <?php endif; ?>

        <section class="li-dial" aria-labelledby="li-dial-h">
            <h2 id="li-dial-h">Call quickly</h2>
            <ul class="li-dial-grid">
                <?php foreach ($dial as $d): ?>
                    <li><a class="li-dial-btn li-phone-<?= $h($d['type']) ?>" href="<?= $h(piratebox_local_tel($d['n'])) ?>">
                        <span class="li-dial-num"><?= $h($d['n']) ?></span>
                        <span class="li-dial-what"><?= $h($d['what']) ?></span>
                    </a></li>
                <?php endforeach; ?>
            </ul>
            <p class="muted sit-small">Red = emergency lines. Numbers shown here are also listed with full details below.</p>
        </section>

        <section class="li-live" aria-label="Live information">
            <p><strong>Live / last-synchronised information:</strong>
                <?= $h($fsSummary['text'] ?? 'Situation Room') ?><?= !empty($fsSummary['detail']) ? ' - ' . $h($fsSummary['detail']) : '' ?>.
                <?php if (!empty($fsAlerts['any_data'])): ?><?= count($fsAlerts['active']) ?> official alert<?= count($fsAlerts['active']) === 1 ? '' : 's' ?> in effect at last sync.<?php endif; ?>
                <a href="/situation/">Open the Situation Room</a> for weather, alerts and news downloaded by FieldSync. This page itself never changes on its own.</p>
        </section>

        <nav class="li-cats" aria-label="Categories">
            <?php foreach ($pack['categories'] as $c): if (empty($groups[$c['id']])) continue; ?>
                <a class="li-cat-tile" href="#cat-<?= $h($c['id']) ?>"><span class="li-cat-icon" aria-hidden="true"><?= $catIcons[$c['id']] ?? '&#128205;' ?></span>
                    <span class="li-cat-name"><?= $h($c['title']) ?></span><span class="li-cat-count"><?= count($groups[$c['id']]) ?></span></a>
            <?php endforeach; ?>
            <?php if ($mapPoints): ?><a class="li-cat-tile" href="#map"><span class="li-cat-icon" aria-hidden="true">&#128506;</span><span class="li-cat-name">Map</span><span class="li-cat-count"><?= count($mapPoints) ?></span></a><?php endif; ?>
            <a class="li-cat-tile" href="#take"><span class="li-cat-icon" aria-hidden="true">&#128229;</span><span class="li-cat-name">Take it with you</span><span class="li-cat-count">&darr;</span></a>
        </nav>

        <div class="radio-search-bar li-toolbar" hidden>
            <input type="search" id="liSearch" placeholder="Search local information (name, number, frequency, town...)" aria-label="Search local information">
            <div class="radio-chip-row" id="liChips" role="group" aria-label="Filter by category">
                <button type="button" class="radio-chip active" data-cat="all">All</button>
                <button type="button" class="radio-chip" data-cat="essential">Essential</button>
                <?php foreach ($pack['categories'] as $c): if (empty($groups[$c['id']])) continue; ?>
                    <button type="button" class="radio-chip" data-cat="<?= $h($c['id']) ?>"><?= $h($c['title']) ?></button>
                <?php endforeach; ?>
            </div>
            <p class="muted sit-small" id="liCount" aria-live="polite"></p>
        </div>
        <p class="radio-no-results" id="liNoResults" hidden>Nothing matches. Try a town, an agency, a number or a frequency.</p>

        <?php foreach ($pack['categories'] as $c):
            $list = $groups[$c['id']] ?? [];
            if (!$list) continue;
            $cards = array_values(array_filter($list, static fn($e) => ($e['kind'] ?? '') !== 'repeater'));
            $reps = array_values(array_filter($list, static fn($e) => ($e['kind'] ?? '') === 'repeater'));
            usort($reps, static fn($a, $b) => ($a['radio']['listen_mhz'] ?? 0) <=> ($b['radio']['listen_mhz'] ?? 0));
        ?>
            <section class="li-section" id="cat-<?= $h($c['id']) ?>" data-cat="<?= $h($c['id']) ?>">
                <h2><span aria-hidden="true"><?= $catIcons[$c['id']] ?? '' ?></span> <?= $h($c['title']) ?></h2>
                <?php if ($c['summary'] !== ''): ?><p class="muted"><?= $h($c['summary']) ?></p><?php endif; ?>
                <?php if ($c['id'] === 'radio'): ?>
                    <p class="li-note">Anyone may <strong>listen</strong> to every frequency here. <strong>Transmitting</strong> on amateur and GMRS frequencies needs an FCC licence; weather radio is receive-only. Band plans and FRS/GMRS/MURS/CB/marine channel tables are in the <a href="/utility/radio/">Radio reference</a>.</p>
                <?php elseif ($c['id'] === 'medical'): ?>
                    <p class="li-note">Hospital listings are a directory, not current status. For a life-threatening emergency call 911 rather than driving to a hospital yourself.</p>
                <?php elseif ($c['id'] === 'preparedness'): ?>
                    <p class="li-note">See also the offline <a href="/utility/firstaid/">First Aid</a> and <a href="/utility/emergency/">Emergency / Outage</a> references.</p>
                <?php endif; ?>
                <div class="li-grid">
                    <?php foreach ($cards as $e) echo piratebox_local_entry_html($e, ['map' => true]); ?>
                </div>
                <?php if ($reps): ?>
                    <h3 class="li-subhead">Coordinated amateur repeaters (<?= count($reps) ?>)</h3>
                    <p class="muted sit-small">From the Oregon Region Relay Council's published coordinations. A coordination assigns a frequency pair; it does not prove the repeater is on the air, its coverage or its current tone. Listen before transmitting. Licence required to transmit.</p>
                    <div class="li-table-wrap">
                        <table class="li-table">
                            <thead><tr><th scope="col">Listen (MHz)</th><th scope="col">Offset</th><th scope="col">Tone</th><th scope="col">Callsign</th><th scope="col">Near</th><th scope="col">Code</th></tr></thead>
                            <tbody>
                            <?php foreach ($reps as $e): $r = $e['radio']; ?>
                                <tr class="li-row" id="e-<?= $h($e['id']) ?>" data-cat="radio" data-search="<?= $h(piratebox_local_search_blob($e)) ?>">
                                    <td><span class="li-freq" data-copy="<?= $h(piratebox_local_freq((float) $r['listen_mhz'])) ?>"><?= $h(number_format((float) $r['listen_mhz'], 4)) ?></span></td>
                                    <td><?= $h($r['offset'] ?? '') ?></td>
                                    <td><?= $h($r['tone'] ?? '-') ?></td>
                                    <td><?= $h($r['callsign'] ?? '') ?><?= !empty($e['local_edit']) ? ' <span class="li-badge li-badge-edit">edited</span>' : '' ?></td>
                                    <td><?= $h($r['nearest_city'] ?? '') ?></td>
                                    <td class="muted"><?= $h($r['arrl_code'] ?? '') ?></td>
                                </tr>
                            <?php endforeach; ?>
                            </tbody>
                        </table>
                    </div>
                    <p class="muted sit-small">Source: <a href="https://www.orrc.org/Coordinations/Published" rel="noopener noreferrer">ORRC Published Coordinations</a>, retrieved <?= $h($reps[0]['verified'] ?? '') ?>. Mode is assumed FM unless marked (D-STAR etc.).</p>
                <?php endif; ?>
            </section>
        <?php endforeach; ?>

        <?php if ($mapPoints): ?>
        <section class="li-section li-map-section" id="map">
            <h2><span aria-hidden="true">&#128506;</span> Map</h2>
            <p class="li-note">A locator map of places in this directory that have a verified position. It shows coastlines, rivers, state lines and towns from PirateBox's own offline map data - <strong>not streets</strong>, and it cannot show road closures or safe routes. For turn-by-turn directions use a phone map app with offline maps downloaded in advance ("open in a map app" links pass the position to it).</p>
            <div class="li-map" id="liMap" data-points="<?= $h(json_encode($mapPoints, JSON_UNESCAPED_UNICODE)) ?>"
                 data-center="<?= $h(json_encode($pack['map']['center'] ?? null)) ?>" data-span="<?= $h((string) ($pack['map']['span_deg'] ?? 1.5)) ?>">
                <noscript><p>The interactive map needs JavaScript. Each entry's details list its address and an "open in a map app" link.</p></noscript>
            </div>
            <p class="muted sit-small">Positions: OpenStreetMap Nominatim address matches (approximate; &copy; OpenStreetMap contributors, ODbL) and NOAA weather-radio transmitter coordinates. Basemap: Natural Earth (public domain).</p>
            <p>Printed-style maps in the offline Atlas: <a href="/utility/maps/library/view.php?id=pcl-oregon-ref-2001">Oregon reference map</a> &middot; <a href="/utility/maps/library/view.php?id=pcl-washington-ref-2001">Washington reference map</a> &middot; <a href="/utility/maps/library/view.php?id=pcl-oregon-2003">Oregon federal lands</a> &middot; <a href="/utility/maps/">all maps</a></p>
        </section>
        <?php endif; ?>

        <section class="li-section" id="take">
            <h2><span aria-hidden="true">&#128229;</span> Take this with you</h2>
            <p>Save these to your phone or print them before you leave PirateBox's Wi-Fi. The HTML files are single, self-contained pages: they open in any browser with no internet, no PirateBox and no extra files.</p>
            <ul class="li-downloads">
                <li><a href="/utility/local/export.php?sheet=essential&amp;format=html">Essential contacts sheet</a> <span class="muted">(HTML, printable)</span></li>
                <li><a href="/utility/local/export.php?sheet=radio&amp;format=html">Regional radio reference sheet</a> <span class="muted">(HTML, printable)</span> &middot; <a href="/utility/local/export.php?sheet=radio&amp;format=csv">CSV for radio programming</a></li>
                <li><a href="/utility/local/export.php?sheet=all&amp;format=html">Complete Local Information</a> <span class="muted">(single HTML page with search)</span></li>
                <li>One category:
                    <?php $links = []; foreach ($pack['categories'] as $c) { if (!empty($groups[$c['id']])) $links[] = '<a href="/utility/local/export.php?sheet=category&amp;cat=' . $h($c['id']) . '&amp;format=html">' . $h($c['title']) . '</a>'; } echo implode(' &middot; ', $links); ?></li>
                <li>Data: <a href="/utility/local/export.php?sheet=all&amp;format=json">JSON (regional pack)</a> &middot; <a href="/utility/local/export.php?sheet=all&amp;format=csv">CSV (all entries)</a></li>
                <li>Every entry has its own "Save this entry" link under <em>Details</em>.</li>
            </ul>
            <p class="muted sit-small">The <a href="/utility/download/">Offline Utility downloads</a> also include Local Information in the complete library bundle.</p>
        </section>

        <section class="li-section li-about" id="sources">
            <h2>About this information</h2>
            <p><?= $h($pack['notes']) ?></p>
            <p><strong>Pack:</strong> <?= $h($pack['name']) ?> (<?= $h($pack['id']) ?>, <?= $h($pack['origin'] ?? '') ?>).
                <strong>Entries:</strong> <?= count($pack['entries']) ?>.
                <?php if ($verifiedDates): ?><strong>Verified:</strong> <?= $h(min($verifiedDates)) ?><?= min($verifiedDates) !== max($verifiedDates) ? ' to ' . $h(max($verifiedDates)) : '' ?>.<?php endif; ?>
                <strong>Confidence:</strong> <?= (int) ($conf['high'] ?? 0) ?> high, <?= (int) ($conf['medium'] ?? 0) ?> medium, <?= (int) ($conf['low'] ?? 0) ?> low (low = unconfirmed, verify before relying on it).</p>
            <?php if (!empty($pack['coverage'])): ?><p><strong>Covers:</strong> <?= $h(implode(' · ', $pack['coverage'])) ?></p><?php endif; ?>
            <p class="muted sit-small"><?= $h($pack['licence']) ?> Phone numbers and services change: if you find an error, tell the PirateBox operator.</p>
        </section>
        <?php endif; ?>
    </div>

    <?php require_once __DIR__ . '/../../../includes/footer.php'; ?>
</body>

</html>
