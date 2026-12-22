<?php
declare(strict_types=1);

// Situation Room (2026-12-04, docs/FIELDSYNC-DESIGN.md §7).
//
// Everything here comes from FieldSync's offline cache: the page reads
// local files only, renders server-side (works with JavaScript off) and is
// just as useful with no uplink at all. Honesty rules live in
// includes/fieldsync.php: no data never means "no emergencies", expired
// alerts are never shown as active, and news is labelled apart from
// official information.

require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/mode.php';
require_once __DIR__ . '/../../includes/i18n.php';
require_once __DIR__ . '/../../includes/temp_unit.php';
require_once __DIR__ . '/../../includes/fieldsync.php';

$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$fs = piratebox_fs_load();
$now = $fs['now'];
$mode = piratebox_get_mode();
$emergency = $mode === PIRATEBOX_MODE_EMERGENCY;
$loc = $fs['location'];
$tz = $loc['timezone'] ?? null;
$unit = piratebox_get_temp_unit();
$summary = piratebox_fs_summary($fs);
$alerts = piratebox_fs_alerts($fs);

$travel = !empty($fs['travel']);   // Travel Mode: nothing about home is shown (includes/fieldsync.php)
$SCOPES = $travel
    ? ['all' => 'Everything', 'national' => 'National', 'global' => 'Global']
    : ['all' => 'Everything', 'local' => 'Local', 'state' => 'State & region', 'national' => 'National', 'global' => 'Global'];
$scope = is_string($_GET['scope'] ?? null) && isset($SCOPES[$_GET['scope']]) ? $_GET['scope'] : 'all';
$inScope = static function (?string $itemScope) use ($scope): bool {
    if ($scope === 'all') return true;
    $map = ['local' => ['local'], 'state' => ['local', 'regional', 'state'], 'national' => ['national'], 'global' => ['global']];
    return in_array($itemScope ?? 'global', $map[$scope], true);
};

$P = $fs['providers'];
$fresh = static fn(string $pid) => piratebox_fs_freshness($P[$pid] ?? [], $now);
$badge = static function (string $pid) use ($P, $now, $h): string {
    $p = $P[$pid] ?? null;
    if ($p === null) {
        return '<span class="sit-fresh sit-fresh-never">Not set up</span>';
    }
    if (!empty($p['unavailable'])) {
        return '<span class="sit-fresh sit-fresh-never" title="' . $h($p['unavailable']) . '">Unavailable</span>';
    }
    if (isset($p['enabled']) && !$p['enabled']) {
        return '<span class="sit-fresh sit-fresh-never">Turned off</span>';
    }
    $f = piratebox_fs_freshness($p, $now);
    $t = piratebox_fs_freshness_label($f['class']) . ($f['age_s'] !== null ? ' &middot; ' . $h(piratebox_fs_ago((int) $p['last_success'], $now)) : '');
    if ($f['failing']) {
        $t .= ' &middot; last update failed';
    }
    return '<span class="sit-fresh sit-fresh-' . $h($f['class']) . ($f['failing'] ? ' sit-fresh-failing' : '') . '">' . $t . '</span>';
};
$temp = static function ($v, string $from = 'F') use ($unit): string {
    if ($v === null || $v === '') return '–';
    $c = $from === 'F' ? ((float) $v - 32) * 5 / 9 : (float) $v;
    return $unit === 'F' ? round($c * 9 / 5 + 32) . '°F' : round($c) . '°C';
};
$src = static fn(?string $url) => $url ? '<span class="sit-src" title="Source link (needs internet)">' . htmlspecialchars($url, ENT_QUOTES) . '</span>' : '';

$forecast = piratebox_fs_data('nws_forecast');
$quakes = piratebox_fs_data('usgs_quakes');
$fires = piratebox_fs_data('nifc_fires');
$storms = piratebox_fs_data('nhc_storms');
$space = piratebox_fs_data('swpc');
$gdacs = piratebox_fs_data('gdacs');
$newsIds = array_values(array_filter(array_keys($P), static fn($id) => str_starts_with((string) $id, 'news_')));

$placeName = $travel ? 'Travel Mode' : (implode(', ', array_filter([$loc['city'] ?? null, $loc['subdivision_name'] ?? ($loc['subdivision'] ?? null)])) ?: 'Location not set');
$sevClass = static fn(?string $s) => 'sit-sev-' . strtolower(preg_replace('/[^A-Za-z]/', '', $s ?? 'unknown') ?: 'unknown');

ob_start();
?>
<?php if ($travel): ?>
<section class="sit-card sit-alerts" id="alerts" aria-labelledby="alerts-h">
    <div class="sit-card-head"><h2 id="alerts-h">Local information is hidden</h2></div>
    <p class="sit-warning"><strong>Travel Mode is on.</strong> Local and state alerts, the forecast, nearby wildfires and regional news are not shown, so that this page does not reveal where this PirateBox is normally kept. This does <em>not</em> mean there are no warnings where you are: listen to local radio (NOAA Weather Radio, local stations) or check official sources.</p>
</section>
<?php else: ?>
<section class="sit-card sit-alerts<?= $alerts['active'] ? ' sit-alerts-active' : '' ?>" id="alerts" aria-labelledby="alerts-h">
    <div class="sit-card-head">
        <h2 id="alerts-h">Official alerts</h2>
        <span class="sit-official">Official &middot; National Weather Service</span>
    </div>
    <?php
    $cov = $alerts['coverage'];
    $checked = array_filter(array_map(static fn($c) => $c['checked'], $cov));
    $lastChecked = $checked ? max($checked) : null;
    $anyStale = array_filter($cov, static fn($c) => in_array($c['freshness']['class'], ['stale', 'never'], true) || $c['freshness']['failing']);
    ?>
    <?php if (!$alerts['any_data']): ?>
        <p class="sit-warning"><strong>No alert information has been downloaded yet.</strong> This does <em>not</em> mean there are no warnings in effect. Check local radio (NOAA Weather Radio, local stations) or official sources.</p>
    <?php else: ?>
        <?php if ($fs['clock']['note']): ?>
            <p class="sit-warning"><?= $h($fs['clock']['note']) ?> Whether alerts below are still in effect cannot be confirmed from this device.</p>
        <?php endif; ?>
        <?php foreach (['active' => 'In effect', 'unknown' => 'Status cannot be confirmed'] as $k => $label): ?>
            <?php $list = array_values(array_filter($alerts[$k], static fn($a) => $inScope($a['scope'] ?? 'state'))); ?>
            <?php foreach ($list as $a): ?>
                <details class="sit-alert <?= $sevClass($a['severity'] ?? null) ?>"<?= $emergency && ($a['scope'] ?? '') === 'local' ? ' open' : '' ?>>
                    <summary>
                        <span class="sit-alert-event"><?= $h($a['event'] ?? 'Alert') ?></span>
                        <span class="sit-alert-meta"><?= $h($label) ?> &middot; <?= $h($a['severity'] ?? 'Unknown severity') ?><?= ($a['scope'] ?? '') === 'local' ? ' &middot; <strong>includes this location</strong>' : '' ?></span>
                        <span class="sit-alert-times">
                            <?php if (!empty($a['onset']) && $a['onset'] > $now): ?>Begins <?= $h(piratebox_fs_time((int) $a['onset'], $tz)) ?> &middot; <?php endif; ?>
                            <?php if (!empty($a['ends']) || !empty($a['expires'])): ?>Until <?= $h(piratebox_fs_time((int) (($a['ends'] ?? 0) ?: ($a['expires'] ?? 0)), $tz)) ?><?php endif; ?>
                        </span>
                    </summary>
                    <?php if (!empty($a['title'])): ?><p class="sit-alert-headline"><?= $h($a['title']) ?></p><?php endif; ?>
                    <p class="muted sit-alert-area"><?= $h($a['area'] ?? '') ?></p>
                    <?php if (!empty($a['description'])): ?><div class="sit-alert-text"><?= nl2br($h(piratebox_fs_unwrap((string) $a['description']))) ?></div><?php endif; ?>
                    <?php if (!empty($a['instruction'])): ?><div class="sit-alert-text sit-alert-instruction"><strong>What to do:</strong><br><?= nl2br($h(piratebox_fs_unwrap((string) $a['instruction']))) ?></div><?php endif; ?>
                    <p class="muted sit-small">Issued <?= $h(piratebox_fs_time((int) ($a['published'] ?? 0), $tz)) ?> by <?= $h($a['sender'] ?? 'NWS') ?> &middot; Downloaded <?= $h(piratebox_fs_ago((int) ($P[$a['provider']]['last_changed'] ?? $P[$a['provider']]['last_success'] ?? 0), $now)) ?></p>
                </details>
            <?php endforeach; ?>
        <?php endforeach; ?>
        <?php if (!$alerts['active'] && !$alerts['unknown']): ?>
            <p class="sit-none">No active NWS alerts were listed for <?= $h($placeName) ?> or statewide when last checked<?= $lastChecked ? ' (' . $h(piratebox_fs_ago((int) $lastChecked, $now)) . ')' : '' ?>.
                <span class="muted">Conditions can change after that time; this reflects the last download only.</span></p>
        <?php endif; ?>
        <?php if ($anyStale): ?>
            <p class="sit-warning">Alert information is not current (<?= $h(implode('; ', array_map(static fn($c) => $c['name'] . ': ' . strtolower(piratebox_fs_freshness_label($c['freshness']['class'])) . ($c['freshness']['failing'] ? ', last update failed' : ''), $anyStale))) ?>). Newer warnings may exist.</p>
        <?php endif; ?>
        <?php if ($alerts['expired']): ?>
            <details class="sit-expired"><summary><?= count($alerts['expired']) ?> expired or cancelled alert<?= count($alerts['expired']) === 1 ? '' : 's' ?> (no longer in effect)</summary>
                <ul><?php foreach ($alerts['expired'] as $a): ?><li><s><?= $h($a['event'] ?? '') ?></s> <span class="muted">&middot; ended <?= $h(piratebox_fs_time((int) (($a['ends'] ?? 0) ?: ($a['expires'] ?? 0)), $tz)) ?> &middot; <?= $h(mb_substr((string) ($a['area'] ?? ''), 0, 120)) ?></span></li><?php endforeach; ?></ul>
            </details>
        <?php endif; ?>
    <?php endif; ?>
    <p class="sit-foot"><?= $badge('nws_alerts_local') ?> <?= $badge('nws_alerts_state') ?></p>
</section>
<?php endif; ?>
<?php
$alertsHtml = ob_get_clean();
?>
<!DOCTYPE html>
<html lang="<?= $h(piratebox_get_locale()) ?>"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Situation Room - PirateBox</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>

    <div class="sit-page">
        <header class="hero sit-hero<?= $emergency ? ' hero-emergency' : '' ?>">
            <div class="hero-tagline">Situation Room</div>
            <h1><?= $h($placeName) ?></h1>
            <p class="sit-loc-line">
                <?php if ($travel): ?>
                Local information hidden<?php if ($tz): ?> &middot; <?= $h($tz) ?><?php endif; ?>
                <?php else: ?>
                <?= $h(($loc['profile'] ?? 'home') === 'operating' ? 'Temporary operating location' : 'Home location') ?>
                <?php if (!empty($loc['county'])): ?> &middot; <?= $h($loc['county']) ?><?php endif; ?>
                <?php if (!empty($loc['region'])): ?> &middot; <?= $h($loc['region']) ?><?php endif; ?>
                <?php if ($tz): ?> &middot; <?= $h($tz) ?><?php endif; ?>
                <?php endif; ?>
            </p>
            <p class="sit-status sit-status-<?= $h($summary['tone']) ?>"><span class="sit-dot" aria-hidden="true"></span> <strong><?= $h($summary['text']) ?></strong> <span class="muted">&mdash; <?= $h($summary['detail']) ?></span></p>
            <p class="muted sit-small">Everything on this page is stored on this PirateBox and works with no internet connection. It is refreshed automatically when the box is plugged into a network with internet access. PirateBox is not an official emergency service.</p>
            <p class="sit-small"><a href="/display/?profile=situation">Open as a Live Display &rarr;</a> <span class="muted">fullscreen, rotating, for a spare screen or tablet</span></p>
        </header>

        <nav class="sit-scopes" aria-label="Geographic filter">
            <?php foreach ($SCOPES as $k => $label): ?>
                <a href="?scope=<?= $h($k) ?>"<?= $k === $scope ? ' aria-current="true" class="active"' : '' ?>><?= $h($label) ?></a>
            <?php endforeach; ?>
        </nav>

        <?= $alertsHtml ?>

        <?php if (!$travel && ($scope === 'all' || $scope === 'local')): ?>
        <div class="sit-grid sit-weather">
            <section class="sit-card sit-now-card" aria-labelledby="now-h">
                <div class="sit-card-head"><h2 id="now-h">Weather now</h2><span class="sit-official">Official &middot; NWS</span></div>
                <?php $ob = $forecast['observation'] ?? null; ?>
                <?php $obHas = is_array($ob) && array_filter([$ob['temp_c'] ?? null, $ob['text'] ?? null, $ob['humidity'] ?? null, $ob['wind_kmh'] ?? null, $ob['visibility_m'] ?? null], static fn($v) => $v !== null && $v !== ''); ?>
                <?php if ($obHas): ?>
                    <div class="sit-now">
                        <span class="sit-now-temp"><?= ($ob['temp_c'] ?? null) !== null ? $h($temp($ob['temp_c'], 'C')) : '&ndash;' ?></span>
                        <span class="sit-now-text"><?= $h($ob['text'] ?: '') ?></span>
                    </div>
                    <dl class="sit-facts">
                        <?php if ($ob['humidity'] !== null): ?><div class="sit-fact"><dt>Humidity</dt><dd><?= (int) round((float) $ob['humidity']) ?>%</dd></div><?php endif; ?>
                        <?php if ($ob['wind_kmh'] !== null): ?><div class="sit-fact"><dt>Wind</dt><dd><?= (int) round((float) $ob['wind_kmh'] / 1.609) ?> mph<?= $ob['wind_dir'] !== null ? ' from ' . (int) $ob['wind_dir'] . '°' : '' ?><?= $ob['gust_kmh'] ? ', gusts ' . (int) round((float) $ob['gust_kmh'] / 1.609) . ' mph' : '' ?></dd></div><?php endif; ?>
                        <?php if ($ob['pressure_pa'] !== null): ?><div class="sit-fact"><dt>Pressure</dt><dd><?= number_format((float) $ob['pressure_pa'] / 100, 1) ?> hPa</dd></div><?php endif; ?>
                        <?php if ($ob['visibility_m'] !== null): ?><div class="sit-fact"><dt>Visibility</dt><dd><?= number_format((float) $ob['visibility_m'] / 1609, 1) ?> mi</dd></div><?php endif; ?>
                    </dl>
                    <p class="muted sit-small">Observed <?= $h(piratebox_fs_time((int) $ob['at'], $tz)) ?> at <?= $h(($ob['station_name'] ?? '') ?: ($ob['station'] ?? '')) ?><?= ($ob['temp_c'] ?? null) === null ? ' &middot; the station did not report a temperature' : '' ?><?= ($now - (int) $ob['at']) > 10800 ? ' &middot; <strong>' . $h(piratebox_fs_ago((int) $ob['at'], $now)) . '</strong>' : '' ?></p>
                    <?php $sk = is_array($ob['skipped'] ?? null) ? $ob['skipped'] : null; $basis = $ob['basis'] ?? 'latest'; ?>
                    <?php if ($sk && in_array($basis, ['earlier', 'nearby'], true)): ?>
                        <?php $skWhen = is_numeric($sk['at'] ?? null) ? ' at ' . piratebox_fs_time((int) $sk['at'], $tz) : ''; ?>
                        <p class="muted sit-small sit-standin"><?= $basis === 'earlier'
                            ? 'The latest report' . $h($skWhen) . ' came without measurements; this is the one before it.'
                            : $h((($sk['station_name'] ?? '') ?: ($sk['station'] ?? '')) ?: 'The usual station') . '&rsquo;s latest report' . $h($skWhen) . ' came without measurements; this is the nearest station with a complete one.' ?></p>
                    <?php endif; ?>
                <?php elseif ($forecast): ?>
                    <p class="muted">No recent observation was available at the last sync.</p>
                <?php else: ?>
                    <p class="muted">No weather has been downloaded yet.</p>
                <?php endif; ?>
                <p class="sit-foot"><?= $badge('nws_forecast') ?></p>
            </section>

            <section class="sit-card sit-forecast" aria-labelledby="fc-h">
                <div class="sit-card-head"><h2 id="fc-h">Forecast</h2><span class="sit-official">Official &middot; NWS</span></div>
                <?php if (!empty($forecast['periods'])): ?>
                    <?php
                    // One row per calendar date (PirateBox's timezone): the daytime
                    // period and the night that STARTS that evening. A row may hold only
                    // one of them (e.g. "Tonight" late in the day, or the last day).
                    $past = 0; $days = [];
                    $tzObj = null;
                    try { $tzObj = new DateTimeZone($tz ?: 'UTC'); } catch (Exception $e) { $tzObj = new DateTimeZone('UTC'); }
                    foreach ($forecast['periods'] as $per) {
                        if (!empty($per['end']) && $per['end'] < $now && $fs['clock']['trusted']) { $past++; continue; }
                        $key = (new DateTime('@' . (int) ($per['start'] ?? $now)))->setTimezone($tzObj)->format('Y-m-d');
                        $days[$key][$per['day'] ? 'day' : 'night'] = $per;
                    }
                    $srcUnit = strtoupper((string) ($forecast['periods'][0]['unit'] ?? 'F')) === 'C' ? 'C' : 'F';
                    $period = static function (?array $per, string $role) use ($h, $temp) {
                        if (!$per) return '<div class="sit-fc-half sit-fc-' . $role . ' is-missing"><span class="muted sit-small">' . ($role === 'day' ? 'Daytime already past or not in this forecast' : 'Night not in this forecast') . '</span></div>';
                        $o = '<div class="sit-fc-half sit-fc-' . $role . '">';
                        $o .= '<span class="sit-p-name">' . $h($per['name']) . '</span>';
                        $o .= '<span class="sit-p-temp"><span class="sit-p-hl">' . ($role === 'day' ? 'High' : 'Low') . '</span> ' . $h($temp($per['temp'], ($per['unit'] ?? 'F') === 'C' ? 'C' : 'F')) . '</span>';
                        $o .= '<span class="sit-p-short">' . $h($per['short']) . '</span>';
                        $bits = [];
                        if (isset($per['pop']) && $per['pop'] !== null) $bits[] = (int) $per['pop'] . '% chance of precipitation';
                        if (!empty($per['wind'])) $bits[] = 'wind ' . $h($per['wind']);
                        if ($bits) $o .= '<span class="sit-p-meta muted">' . implode(' &middot; ', $bits) . '</span>';
                        return $o . '</div>';
                    };
                    ?>
                    <ol class="sit-fc-days">
                        <?php $first = true; foreach ($days as $key => $d): $dt = new DateTime($key, $tzObj); ?>
                            <li class="sit-fc-row">
                                <div class="sit-fc-date"><b><?= $h($dt->format('D')) ?></b> <span class="muted"><?= $h($dt->format('M j')) ?></span></div>
                                <?= $period($d['day'] ?? null, 'day') ?>
                                <?= $period($d['night'] ?? null, 'night') ?>
                                <details class="sit-fc-words"<?= $first ? ' open' : '' ?>>
                                    <summary>NWS forecast wording<?= $unit !== $srcUnit ? ' (temperatures in °' . $srcUnit . ')' : '' ?></summary>
                                    <?php foreach (['day', 'night'] as $r): if (empty($d[$r]['detail'])) continue; ?>
                                        <p><b><?= $h($d[$r]['name']) ?>:</b> <?= $h($d[$r]['detail']) ?></p>
                                    <?php endforeach; ?>
                                </details>
                            </li>
                        <?php $first = false; endforeach; ?>
                    </ol>
                    <?php if ($past === count($forecast['periods'])): ?><p class="sit-warning">This forecast has run out - every period is in the past. Connect to the internet to refresh it.</p><?php endif; ?>
                    <?php if ($unit !== $srcUnit): ?><p class="muted sit-small">Temperatures above are shown in °<?= $h($unit) ?> (your PirateBox setting). The official NWS wording is quoted unchanged, so the numbers in it stay in °<?= $h($srcUnit) ?>.</p><?php endif; ?>
                    <p class="muted sit-small">Forecast for <?= $h($forecast['meta']['near'] ?? ($loc['city'] ?? '')) ?> (NWS office <?= $h($forecast['meta']['office'] ?? '?') ?>), issued <?= $h(piratebox_fs_time((int) ($forecast['updated'] ?? 0), $tz)) ?>.</p>
                <?php else: ?>
                    <p class="muted"><?= !empty($P['nws_forecast']['unavailable']) ? $h($P['nws_forecast']['unavailable']) : 'No forecast has been downloaded yet.' ?></p>
                <?php endif; ?>
                <p class="sit-foot"><?= $badge('nws_forecast') ?></p>
            </section>
        </div>
        <?php endif; ?>

        <?php if ($scope !== 'national'): ?>
        <section class="sit-card" aria-labelledby="haz-h">
            <div class="sit-card-head"><h2 id="haz-h">Hazards</h2><span class="sit-official">Official sources</span></div>
            <div class="sit-columns">
                <div>
                    <h3>Earthquakes <span class="muted sit-small">(past day, M2.5+)</span></h3>
                    <?php $qs = array_values(array_filter($quakes['items'] ?? [], static fn($q) => $inScope($q['scope'] ?? 'global'))); ?>
                    <?php if (!$quakes): ?><p class="muted">Not downloaded yet.</p>
                    <?php elseif (!$qs): ?><p class="muted">None listed for this area at the last sync.</p>
                    <?php else: ?>
                        <ul class="sit-list">
                            <?php foreach (array_slice($qs, 0, 10) as $q): ?>
                                <li><span class="sit-mag">M<?= $h(number_format((float) $q['mag'], 1)) ?></span> <?= $h($q['place']) ?>
                                    <span class="muted sit-small">&middot; <?= $h(piratebox_fs_ago((int) $q['published'], $now)) ?><?= $q['dist_km'] !== null ? ' &middot; ' . number_format((float) $q['dist_km'] * 0.6214) . ' mi away' : '' ?><?= !empty($q['tsunami']) ? ' &middot; <strong>tsunami flag</strong>' : '' ?></span></li>
                            <?php endforeach; ?>
                        </ul>
                    <?php endif; ?>
                    <p class="sit-foot"><?= $badge('usgs_quakes') ?></p>
                </div>
                <?php if (!$travel): ?>
                <div>
                    <h3>Wildfires <span class="muted sit-small">(<?= $h($loc['subdivision_name'] ?? 'state') ?>, incidents not yet declared out)</span></h3>
                    <?php $fl = array_values(array_filter($fires['items'] ?? [], static fn($f) => $inScope($f['scope'] ?? 'state'))); ?>
                    <?php if (!$fires): ?><p class="muted"><?= !empty($P['nifc_fires']['unavailable']) ? $h($P['nifc_fires']['unavailable']) : 'Not downloaded yet.' ?></p>
                    <?php elseif (!$fl): ?><p class="muted">No wildfire incidents listed for this area at the last sync.</p>
                    <?php else: ?>
                        <?php
                        // WFIGS "Current" lists every incident not yet declared out. 100% contained
                        // means a control line surrounds it - it can still burn inside, and the
                        // source still lists it - so it stays listed, but apart from fires that
                        // are not (or not reported) fully contained. (Checked 2026-12-06: none of
                        // the listed Oregon incidents had a containment, control or out time.)
                        usort($fl, static fn($a, $b) => ($a['dist_km'] ?? 1e9) <=> ($b['dist_km'] ?? 1e9));
                        $fireLine = static function (array $f) use ($h): string {
                            return '<li>' . $h($f['title']) . ' <span class="muted sit-small">&middot; ' . ($f['acres'] !== null ? number_format((float) $f['acres']) . ' acres' : 'size unknown')
                                . ($f['contained'] === null ? ' &middot; containment not reported' : ((int) $f['contained'] < 100 ? ' &middot; ' . (int) $f['contained'] . '% contained' : ''))
                                . ($f['county'] ? ' &middot; ' . $h($f['county']) . ' Co.' : '')
                                . ($f['dist_km'] !== null ? ' &middot; ' . number_format((float) $f['dist_km'] * 0.6214) . ' mi' : '') . '</span></li>';
                        };
                        $open = array_values(array_filter($fl, static fn($f) => $f['contained'] === null || (int) $f['contained'] < 100));
                        $held = array_values(array_filter($fl, static fn($f) => $f['contained'] !== null && (int) $f['contained'] >= 100));
                        ?>
                        <h4 class="sit-subh">Not fully contained (<?= count($open) ?>)</h4>
                        <?php if ($open): ?>
                            <ul class="sit-list"><?php foreach (array_slice($open, 0, 10) as $f) echo $fireLine($f); ?></ul>
                            <?php if (count($open) > 10): ?><p class="muted sit-small">+<?= count($open) - 10 ?> more, farther away.</p><?php endif; ?>
                        <?php else: ?><p class="muted sit-small">None listed at the last sync.</p><?php endif; ?>
                        <?php if ($held): ?>
                            <details class="sit-held">
                                <summary>100% contained, not yet declared out (<?= count($held) ?>)</summary>
                                <ul class="sit-list"><?php foreach (array_slice($held, 0, 15) as $f) echo $fireLine($f); ?></ul>
                                <p class="muted sit-small">"Contained" means a control line surrounds the fire; it may still burn or smoke inside it. NIFC keeps listing an incident until it is declared out.</p>
                            </details>
                        <?php endif; ?>
                    <?php endif; ?>
                    <p class="sit-foot"><?= $badge('nifc_fires') ?></p>
                </div>
                <?php endif; ?>
                <?php if ($scope === 'all' || $scope === 'global'): ?>
                <div>
                    <h3>Tropical storms</h3>
                    <?php if (!$storms): ?><p class="muted">Not downloaded yet.</p>
                    <?php elseif (!$storms['items']): ?><p class="muted">No active tropical storms tracked by the National Hurricane Center at the last sync.</p>
                    <?php else: ?><ul class="sit-list"><?php foreach ($storms['items'] as $s): ?><li><?= $h($s['title']) ?> <span class="muted sit-small">&middot; <?= (int) $s['intensity_kt'] ?> kt &middot; <?= $h($s['movement']) ?></span></li><?php endforeach; ?></ul><?php endif; ?>
                    <p class="sit-foot"><?= $badge('nhc_storms') ?></p>
                </div>
                <div>
                    <h3>Space weather</h3>
                    <?php $cur = $space['current'] ?? null; ?>
                    <?php if (!$cur): ?><p class="muted">Not downloaded yet.</p>
                    <?php else: ?>
                        <p class="sit-scales">
                            <?php foreach (['R' => 'Radio blackout', 'S' => 'Solar radiation', 'G' => 'Geomagnetic storm'] as $k => $label): ?>
                                <span class="sit-scale<?= (int) ($cur[$k]['scale'] ?? 0) > 0 ? ' sit-scale-up' : '' ?>" title="<?= $h($label) ?>"><?= $k ?><?= (int) ($cur[$k]['scale'] ?? 0) ?> <span class="muted"><?= $h($label) ?></span></span>
                            <?php endforeach; ?>
                        </p>
                        <p class="muted sit-small">NOAA scales, 0 = none, 5 = extreme. HF radio users: R and G levels affect propagation.</p>
                    <?php endif; ?>
                    <p class="sit-foot"><?= $badge('swpc') ?></p>
                </div>
                <?php endif; ?>
            </div>
        </section>
        <?php endif; ?>

        <?php if ($scope === 'all' || $scope === 'global'): ?>
        <section class="sit-card" aria-labelledby="gl-h">
            <div class="sit-card-head"><h2 id="gl-h">Global disasters</h2><span class="sit-official">GDACS alert levels</span></div>
            <?php $ev = $gdacs['items'] ?? []; $major = array_values(array_filter($ev, static fn($e) => in_array($e['level'] ?? '', ['Red', 'Orange'], true))); ?>
            <?php if (!$gdacs): ?><p class="muted">Not downloaded yet.</p>
            <?php else: ?>
                <?php if (!$major): ?><p class="muted">No orange or red global disaster alerts at the last sync.</p><?php endif; ?>
                <ul class="sit-list">
                    <?php foreach (array_slice($major ?: $ev, 0, $major ? 20 : 8) as $e): ?>
                        <li><span class="sit-level sit-level-<?= $h(strtolower((string) ($e['level'] ?? 'green'))) ?>"><?= $h($e['level'] ?? '') ?></span> <?= $h($e['title']) ?> <span class="muted sit-small">&middot; <?= $h($e['kind'] ?? '') ?><?= !empty($e['country']) ? ' &middot; ' . $h($e['country']) : '' ?> &middot; <?= $h(piratebox_fs_ago((int) ($e['published'] ?? 0), $now)) ?></span></li>
                    <?php endforeach; ?>
                </ul>
                <?php if (!$major && $ev): ?><p class="muted sit-small">Showing recent green-level (minor) events.</p><?php endif; ?>
            <?php endif; ?>
            <p class="sit-foot"><?= $badge('gdacs') ?></p>
        </section>
        <?php endif; ?>

        <section class="sit-card sit-news" aria-labelledby="news-h">
            <div class="sit-card-head"><h2 id="news-h">General news</h2><span class="sit-unofficial">Not official emergency information</span></div>
            <p class="muted sit-small">Headlines and short summaries from news organisations, with links to the full stories (links need internet).</p>
            <?php $shown = 0; ?>
            <div class="sit-columns">
                <?php foreach ($newsIds as $nid): ?>
                    <?php $n = piratebox_fs_data($nid); $pScope = $P[$nid]['scope'] ?? 'global'; if (!$inScope($pScope) && !($scope === 'state' && $pScope === 'state')) continue; $shown++; ?>
                    <div>
                        <h3><?= $h($P[$nid]['name'] ?? $nid) ?></h3>
                        <?php if (!$n || !$n['items']): ?><p class="muted">Not downloaded yet.</p>
                        <?php else: ?>
                            <ul class="sit-list sit-headlines">
                                <?php foreach (array_slice($n['items'], 0, 8) as $it): ?>
                                    <li><?= $h($it['title']) ?><?php if (!empty($it['published'])): ?> <span class="muted sit-small">&middot; <?= $h(piratebox_fs_ago((int) $it['published'], $now)) ?></span><?php endif; ?>
                                        <?php if (!empty($it['summary'])): ?><br><span class="muted sit-small"><?= $h($it['summary']) ?></span><?php endif; ?></li>
                                <?php endforeach; ?>
                            </ul>
                        <?php endif; ?>
                        <p class="sit-foot"><?= $badge($nid) ?></p>
                    </div>
                <?php endforeach; ?>
            </div>
            <?php if (!$shown): ?><p class="muted">No news sources for this filter.</p><?php endif; ?>
        </section>

        <section class="sit-card sit-sources" id="sources" aria-labelledby="src-h">
            <div class="sit-card-head"><h2 id="src-h">Sources &amp; synchronization</h2></div>
            <p><strong><?= $h($summary['text']) ?></strong> &mdash; <?= $h($summary['detail']) ?>.</p>
            <?php if (!$fs['installed']): ?>
                <p class="muted">FieldSync has not been installed on this PirateBox yet, so no information has been downloaded.</p>
            <?php elseif (!$fs['running']): ?>
                <p class="sit-warning">The FieldSync service is not running right now. Cached information below is still shown, but nothing will refresh until it is running.</p>
            <?php endif; ?>
            <div class="table-wrapper">
                <table class="sit-table">
                    <thead><tr><th>Source</th><th>Type</th><th>Status</th><th>Last update</th><th>Last attempt</th></tr></thead>
                    <tbody>
                        <?php
                        $rows = $P;
                        uasort($rows, static fn($a, $b) => [(int) ($a['tier'] ?? 9), (string) ($a['id'] ?? '')] <=> [(int) ($b['tier'] ?? 9), (string) ($b['id'] ?? '')]);
                        foreach ($rows as $pid => $p): if (!empty($p['bulk'])) continue; ?>
                            <tr>
                                <td><?= $h($p['name'] ?? $pid) ?><br><span class="muted sit-small"><?= $h($p['source'] ?? '') ?></span></td>
                                <td><?= !empty($p['official']) ? 'Official' : 'News' ?></td>
                                <td><?= $badge((string) $pid) ?><?php if (!empty($p['last_error'])): ?><br><span class="muted sit-small"><?= $h($p['last_error']) ?></span><?php endif; ?></td>
                                <td><?= $h(piratebox_fs_ago(isset($p['last_success']) ? (int) $p['last_success'] : null, $now)) ?></td>
                                <td><?= $h(piratebox_fs_ago(isset($p['last_attempt']) ? (int) $p['last_attempt'] : null, $now)) ?></td>
                            </tr>
                        <?php endforeach; ?>
                    </tbody>
                </table>
            </div>
            <?php $stt = $fs['stats']; ?>
            <?php if (!empty($stt['sessions'])): ?>
                <p class="muted sit-small"><?php $runs = (int) ($stt['supply_runs'] ?? 0); ?><?= $runs ?> full synchronization<?= $runs === 1 ? '' : 's' ?> so far, plus routine checks of individual sources while online &middot; <?= number_format(((int) ($stt['bytes_total'] ?? 0)) / 1048576, 1) ?> MB downloaded in total &middot; first <?= $h(piratebox_fs_ago((int) ($stt['first_sync_at'] ?? 0), $now)) ?>.</p>
            <?php endif; ?>
            <p class="muted sit-small">Sources: U.S. National Weather Service, U.S. Geological Survey, National Interagency Fire Center, NOAA (National Hurricane Center, Space Weather Prediction Center) and GDACS (UN / European Commission); news headlines from the named publishers. Times are shown in <?= $h($tz ?: date_default_timezone_get()) ?>.</p>
        </section>
        <p class="pb-related muted sit-small">What to do, offline: <a href="/utility/emergency/">Emergency / Outage Reference</a> &middot; <a href="/utility/local/">Local emergency &amp; help numbers</a> &middot; <a href="/utility/firstaid/">First Aid</a></p>
    </div>
    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
