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
// Quick contacts (refined 2026-12-06): one card per organisation, its
// numbers labelled inside, in three tiers so "call now" lines never look
// like routine information. Built from the pack's "essential" entries.
$tierOf = static function (array $e): int {
    $types = array_column($e['phones'] ?? [], 'type');
    if (in_array('emergency', $types, true) && in_array($e['category'], ['emergency', 'utilities'], true)) return 1;
    if ($e['category'] === 'medical' && array_intersect($types, ['emergency', '24h'])) return 2;
    return 3;
};
$rank = ['emergency' => 0, '24h' => 1, 'non-emergency' => 2, 'info' => 3];
$tiers = [1 => [], 2 => [], 3 => []];
foreach ($essential as $e) {
    if (empty($e['phones'])) continue;
    $ph = $e['phones'];
    usort($ph, static fn($x, $y) => ($rank[$x['type']] ?? 9) <=> ($rank[$y['type']] ?? 9));
    $tiers[$tierOf($e)][] = ['e' => $e, 'phones' => array_slice($ph, 0, 3)];
}
$tierInfo = [1 => ['Emergency - call now', 'Life, fire, crime in progress, gas leak.'],
    2 => ['Crisis, mental health and poison - 24/7', 'Answered around the clock.'],
    3 => ['Report a problem or get information', 'Not for emergencies. Outages, non-emergency police, help lines, roads.']];
$typeWord = ['emergency' => 'emergency', '24h' => '24/7', 'non-emergency' => 'non-emergency', 'info' => 'information'];
$mapPoints = [];
foreach ($pack['entries'] ?? [] as $e) {
    if (!isset($e['lat'], $e['lon'])) continue;
    // q: 'exact' for published coordinates (e.g. NOAA transmitter data), 'approx' for address matches.
    $mapPoints[] = ['id' => $e['id'], 't' => $e['title'], 'c' => $e['category'], 'lat' => $e['lat'], 'lon' => $e['lon'], 'a' => $e['address'] ?? ($e['radio']['transmitter'] ?? ''),
        'q' => stripos((string) ($e['coord_source'] ?? ''), 'approximate') !== false || stripos((string) ($e['coord_source'] ?? ''), 'nominatim') !== false ? 'approx' : 'exact'];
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
    <script src="/assets/pb-geo.js" defer></script>
    <script src="/assets/local-info.js" defer></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../../includes/navbar.php'; ?>

    <div class="radio-page li-page" id="top">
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
            <h2 id="li-dial-h">Quick contacts</h2>
            <?php foreach ($tiers as $t => $cards): if (!$cards) continue; ?>
                <div class="li-tier li-tier-<?= $t ?>">
                    <h3 class="li-tier-h"><?= $h($tierInfo[$t][0]) ?> <span class="muted"><?= $h($tierInfo[$t][1]) ?></span></h3>
                    <ul class="li-dial-grid">
                        <?php foreach ($cards as $c): $e = $c['e']; ?>
                            <li class="li-dial-card">
                                <a class="li-dial-org" href="#e-<?= $h($e['id']) ?>"><?= $h($e['title']) ?></a>
                                <?php foreach ($c['phones'] as $p): ?>
                                    <a class="li-dial-btn li-phone-<?= $h($p['type']) ?>" href="<?= $h(piratebox_local_tel($p['number'])) ?>"
                                       aria-label="Call <?= $h($e['title'] . ', ' . $p['label'] . ': ' . $p['number']) ?>">
                                        <span class="li-dial-num"><?= $h($p['number']) ?></span>
                                        <span class="li-dial-what"><?= $h($p['label']) ?><?= $t === 3 || $p['type'] !== 'emergency' ? ' · ' . $h($typeWord[$p['type']] ?? '') : '' ?></span>
                                    </a>
                                <?php endforeach; ?>
                            </li>
                        <?php endforeach; ?>
                    </ul>
                </div>
            <?php endforeach; ?>
            <p class="muted sit-small">Every number is also listed with full details below. Listing a service does not mean it is open or operating right now.</p>
        </section>

        <section class="li-live" aria-label="Live information">
            <p><strong>Weather, alerts and news (downloaded by FieldSync):</strong>
                <?= $h($fsSummary['text'] ?? 'Situation Room') ?><?= !empty($fsSummary['detail']) ? ' - ' . $h($fsSummary['detail']) : '' ?>.
                <?php if (!empty($fsAlerts['any_data'])): ?><?= count($fsAlerts['active']) ?> official alert<?= count($fsAlerts['active']) === 1 ? '' : 's' ?> in effect at last sync.<?php endif; ?>
                <a href="/situation/">Open the Situation Room</a>.</p>
            <p class="muted sit-small">That status is about the downloaded weather, alerts and news only. The directory on this page is static: each entry shows its own source and the date it was checked, and nothing here can tell you whether a place or service is open or operating right now.</p>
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
                    <h3 class="li-subhead" id="repeaters">Coordinated amateur repeaters (<?= count($reps) ?>)</h3>
                    <p class="muted sit-small">From the Oregon Region Relay Council's published coordinations. A coordination assigns a frequency pair; it does not prove the repeater is on the air, its coverage or its current tone. Listen before transmitting. Licence required to transmit.</p>
                    <div class="li-rep-tools pb-toolbar" hidden>
                        <input type="search" id="liRepQ" placeholder="Filter repeaters: frequency, callsign, town, tone" aria-label="Filter repeaters">
                        <label>Band <select id="liRepBand"><option value="">All</option><?php foreach (array_unique(array_map(static fn($e) => piratebox_local_band((float) $e['radio']['listen_mhz']), $reps)) as $bnd): ?><option><?= $h($bnd) ?></option><?php endforeach; ?></select></label>
                        <label><input type="checkbox" id="liRepTone"> Tone listed</label>
                        <span class="muted sit-small" id="liRepCount" aria-live="polite"></span>
                    </div>
                    <div class="li-table-wrap">
                        <table class="li-table li-rep-table">
                            <thead><tr>
                                <th scope="col" aria-sort="ascending"><button type="button" data-sort="mhz">Listen MHz</button></th>
                                <th scope="col"><button type="button" data-sort="band">Band</button></th>
                                <th scope="col">Offset</th>
                                <th scope="col"><button type="button" data-sort="tone">Tone</button></th>
                                <th scope="col"><button type="button" data-sort="call">Callsign</button></th>
                                <th scope="col"><button type="button" data-sort="city">Near</button></th>
                                <th scope="col">Mode</th>
                                <th scope="col">Code <span class="muted">(as published)</span></th>
                            </tr></thead>
                            <tbody>
                            <?php foreach ($reps as $e): $r = $e['radio']; $bnd = piratebox_local_band((float) $r['listen_mhz']); ?>
                                <tr class="li-row" id="e-<?= $h($e['id']) ?>" data-cat="radio" data-search="<?= $h(piratebox_local_search_blob($e) . ' ' . strtolower($bnd)) ?>"
                                    data-mhz="<?= $h((string) $r['listen_mhz']) ?>" data-band="<?= $h($bnd) ?>" data-tone="<?= $h((string) ($r['tone'] ?? '')) ?>" data-call="<?= $h($r['callsign'] ?? '') ?>" data-city="<?= $h($r['nearest_city'] ?? '') ?>">
                                    <td><span class="li-freq" data-copy="<?= $h(piratebox_local_freq((float) $r['listen_mhz'])) ?>"><?= $h(number_format((float) $r['listen_mhz'], 4)) ?></span></td>
                                    <td><?= $h($bnd) ?></td>
                                    <td><?= $h(($r['offset'] ?? '') !== '' ? $r['offset'] : 'not listed') ?></td>
                                    <td><?= ($r['tone'] ?? '') !== '' ? $h($r['tone']) : '<span class="muted">not listed</span>' ?></td>
                                    <td><?= $h($r['callsign'] ?? '') ?><?= !empty($e['local_edit']) ? ' <span class="li-badge li-badge-edit">edited</span>' : '' ?></td>
                                    <td><?= $h($r['nearest_city'] ?? '') ?></td>
                                    <td><?= $h($r['mode'] ?? 'not listed') ?></td>
                                    <td class="muted"><?= $h($r['arrl_code'] ?? '') ?></td>
                                </tr>
                            <?php endforeach; ?>
                            </tbody>
                        </table>
                    </div>
                    <p class="muted sit-small">Source: <a href="https://www.orrc.org/Coordinations/Published" rel="noopener noreferrer">ORRC Published Coordinations</a>, retrieved <?= $h($reps[0]['verified'] ?? '') ?>. "Tone: not listed" means the coordination record gives none - not that no tone is needed. "FM (assumed)" means the record does not state a mode. In the published code, o = open, e = emergency power, l = linked and t(...) = tone; other letters are shown exactly as published and are not decoded here. <a href="/utility/local/export.php?sheet=radio&amp;format=csv">Radio-programming CSV</a> (unknown values written out as "not listed").</p>
                <?php endif; ?>
            </section>
        <?php endforeach; ?>

        <?php if ($mapPoints): ?>
        <section class="li-section li-map-section" id="map">
            <h2><span aria-hidden="true">&#128506;</span> Map</h2>
            <p class="li-note">A locator map of places in this directory that have a verified position. It shows coastlines, rivers, state lines and towns from PirateBox's own offline map data - <strong>not streets</strong>, and it cannot show road closures or safe routes. For turn-by-turn directions use a phone map app with offline maps downloaded in advance ("open in a map app" links pass the position to it).</p>
            <div class="li-map" id="liMap" data-points="<?= $h(json_encode($mapPoints, JSON_UNESCAPED_UNICODE)) ?>"
                 data-center="<?= $h(json_encode($pack['map']['center'] ?? null)) ?>" data-span="<?= $h((string) ($pack['map']['span_deg'] ?? 1.5)) ?>"
                 data-cats="<?= $h(json_encode(array_column($pack['categories'], 'title', 'id'), JSON_UNESCAPED_UNICODE)) ?>">
                <noscript><p>The interactive map needs JavaScript. Each entry's details list its address and an "open in a map app" link.</p></noscript>
            </div>
            <p class="muted sit-small">Solid markers: published coordinates (NOAA weather-radio transmitters). Hollow markers: approximate positions - matched from a street address (OpenStreetMap Nominatim, &copy; OpenStreetMap contributors, ODbL) or placed by hand on this map - close, but check the address. Map layers: Natural Earth and US Census Bureau TIGER/Line (both public domain), stored on PirateBox.</p>
            <p>Printed-style maps in the offline Atlas: <a href="/utility/maps/library/view.php?id=pcl-oregon-ref-2001">Oregon reference map</a> &middot; <a href="/utility/maps/library/view.php?id=pcl-washington-ref-2001">Washington reference map</a> &middot; <a href="/utility/maps/library/view.php?id=pcl-oregon-2003">Oregon federal lands</a> &middot; <a href="/utility/maps/">all maps</a></p>
        </section>
        <?php endif; ?>

        <section class="li-section" id="take">
            <h2><span aria-hidden="true">&#128229;</span> Take this with you</h2>
            <p>Save these to your phone or print them before you leave PirateBox's Wi-Fi. The HTML files are single, self-contained pages: they open in any browser with no internet, no PirateBox and no extra files.</p>
            <div class="pb-grid li-take-grid">
                <div class="pb-card li-take-primary">
                    <h3>Essential contacts</h3>
                    <p>Emergency, crisis, outage and help-line numbers on one printable page. Start here.</p>
                    <p><a class="button-link" href="/utility/local/export.php?sheet=essential&amp;format=html">Download (HTML)</a> &middot; <a href="/utility/local/export.php?sheet=essential&amp;format=html&amp;print=1">View &amp; print</a></p>
                </div>
                <div class="pb-card">
                    <h3>Regional radio reference</h3>
                    <p>Weather radio, emergency nets, simplex and coordinated repeaters.</p>
                    <p><a href="/utility/local/export.php?sheet=radio&amp;format=html">HTML</a> &middot; <a href="/utility/local/export.php?sheet=radio&amp;format=csv">CSV for radio programming</a></p>
                </div>
                <div class="pb-card">
                    <h3>Everything</h3>
                    <p>All <?= count($pack['entries']) ?> entries on a single searchable page.</p>
                    <p><a href="/utility/local/export.php?sheet=all&amp;format=html">HTML</a></p>
                </div>
                <div class="pb-card">
                    <h3>One category</h3>
                    <p><?php $links = []; foreach ($pack['categories'] as $c) { if (!empty($groups[$c['id']])) $links[] = '<a href="/utility/local/export.php?sheet=category&amp;cat=' . $h($c['id']) . '&amp;format=html">' . $h($c['title']) . '</a>'; } echo implode(' &middot; ', $links); ?></p>
                </div>
                <div class="pb-card">
                    <h3>Data files</h3>
                    <p><a href="/utility/local/export.php?sheet=all&amp;format=json">JSON (regional pack)</a> &middot; <a href="/utility/local/export.php?sheet=all&amp;format=csv">CSV (all entries)</a></p>
                    <p class="muted sit-small">Single entries: "Save this entry" under each entry's Details.</p>
                </div>
            </div>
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

    <?php if ($pack): ?><a class="pb-to-top" href="#top">&uarr; Top</a><?php endif; ?>
    <?php require_once __DIR__ . '/../../../includes/footer.php'; ?>
</body>

</html>
