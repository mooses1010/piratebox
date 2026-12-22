<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Operator's view of timekeeping (2026-12-18, docs/TIMEKEEPING.md). Behind the
// /admin/ login and read-only on purpose: the web server has no right to touch
// the clock, and chronyd needs no help. Nothing here contains a position.

require_once __DIR__ . '/../../includes/clock.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
$src = piratebox_get_time_source_status();
$view = piratebox_clock_view(true, $src);
$c = $view['clock'];
$r = $c['rtc'] ?? null;
$h = static fn($s): string => htmlspecialchars((string) $s, ENT_QUOTES);
$ms = static fn($v, string $f = '%+.1f ms'): string => $v === null ? '—' : (abs($v) >= 10000 ? ($v < 0 ? '−' : '+') . piratebox_clock_span((float) $v) : sprintf($f, $v));
$tz = new DateTimeZone(piratebox_get_device_timezone()['name']);
$at = static fn(?int $t): string => $t === null ? 'never recorded' : (new DateTimeImmutable('@' . $t))->setTimezone($tz)->format('Y-m-d H:i T');
$use = ['selected' => ['In use', 'status-ok'], 'combined' => ['In use, combined', 'status-ok'], 'standby' => ['Agrees, standing by', ''],
        'rejected' => ['Rejected: disagrees with the others', 'status-bad'], 'unstable' => ['Rejected: too unsteady', 'status-bad'], 'unusable' => ['Not usable now', '']];
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Clock - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="radio-page">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; Clock</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/clock.php'); ?>
        <h1>Clock <span class="section-tag">read-only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <p class="time-verdict"><strong class="<?= in_array($view['level'], ['synced', 'holdover'], true) ? 'status-ok' : ($view['level'] === 'rtc' ? '' : 'status-bad') ?>"><?= $h($view['label']) ?></strong> <?= $h($view['detail']) ?></p>
        <?php if ($view['conflict']): ?><p class="status-bad">At least one time source disagrees with the others and is being ignored. See the table.</p><?php endif; ?>

        <div class="stat-grid time-grid">
            <?php foreach ($view['cards'] as [$label, $value, $sub, $tone]): ?>
            <div class="stat-card<?= $tone !== '' ? ' time-' . $tone : '' ?>"><span class="stat-label"><?= $h($label) ?></span><span class="stat-value"><?= $h($value) ?></span><span class="stat-sub"><?= $h($sub) ?></span></div>
            <?php endforeach; ?>
        </div>

        <?php if ($c === null): ?>
        <div class="help-note"><p>The detailed report is missing. Either the status service is not running (<code>systemctl status piratebox-status.timer</code>) or the timekeeping update is not installed yet (<code>docs/TIMEKEEPING.md</code>).</p></div>
        <?php else: ?>
        <h2>Sources</h2>
        <?php if ($c['service'] !== 'chrony'): ?>
        <p class="status-bad">The clock is kept by <?= $h($c['service'] === 'timesyncd' ? 'systemd-timesyncd, which knows network time only' : 'no time service at all') ?>. Satellite time is measured but cannot steer the clock until the timekeeping update is installed (docs/TIMEKEEPING.md).</p>
        <?php else: ?>
        <div class="table-wrapper">
            <table>
                <thead><tr><th>Source</th><th>State</th><th>Last heard</th><th>Against the clock</th><th>Possible error</th></tr></thead>
                <tbody>
                    <?php foreach ($c['sources'] as $s): ?>
                    <tr><th scope="row"><?= $h($s['kind'] === 'satellite' ? 'Satellites (through the ESP32)' : $s['name']) ?></th>
                        <td><span class="<?= $use[$s['use']][1] ?? '' ?>"><?= $h($use[$s['use']][0] ?? 'Unknown') ?></span><?= $s['reachable'] ? '' : ' (silent)' ?></td>
                        <td><?= $h($s['last_s'] === null ? 'never' : piratebox_gnss_ago($s['last_s'])) ?></td>
                        <td><?= $h($ms($s['offset_ms'])) ?></td><td><?= $h($ms($s['error_ms'], '±%.1f ms')) ?></td></tr>
                    <?php endforeach; ?>
                    <?php if (!$c['sources']): ?><tr><td colspan="5">chronyd reports no sources.</td></tr><?php endif; ?>
                </tbody>
            </table>
        </div>
        <p class="muted">"Against the clock" is the source's time minus PirateBox's. chronyd (the only program that sets this clock) prefers the network while it answers and rejects a source the majority contradicts. After start-up it corrects by speeding up or slowing down by at most 0.1 %, never by a jump. If two sources disagree and there is no third, it follows neither.</p>
        <?php endif; ?>
        <ul>
            <li>Last network synchronization: <?= $h($at($c['last_sync']['network'])) ?></li>
            <li>Last satellite synchronization: <?= $h($at($c['last_sync']['satellite'])) ?></li>
            <li>Remaining correction: <?= $h($ms($c['offset_ms'], '%+.3f ms')) ?>; total possible error: <?= $h($ms($c['error_ms'], '±%.1f ms')) ?></li>
            <li>This Pi's own crystal runs <?= $c['freq_ppm'] === null ? 'at an unknown rate' : $h(sprintf('%.2f ppm %s', abs($c['freq_ppm']), $c['freq_ppm'] > 0 ? 'fast' : 'slow')) . ' (corrected)' ?></li>
            <li>Leap second: <?= $h($c['leap'] === null ? 'not reported' : ($c['leap'] === 'Normal' ? 'none announced' : $c['leap'])) ?></li>
        </ul>

        <h2>Hardware clock (DS3231)</h2>
        <ul>
            <li>At the last check it read <?= $h($r['time'] === null ? 'nothing' : gmdate('Y-m-d H:i:s', (int) $r['time']) . ' UTC') ?>; difference from the clock <?= $h($ms($r['minus_system_ms'], '%+d ms')) ?> (method good to ±10 ms<?= $r['measured_s_ago'] === null ? '' : ', measured ' . $h(piratebox_gnss_ago((int) $r['measured_s_ago'])) ?>).</li>
            <li>Error at this power-on: <?= $r['boot_error_s'] === null ? 'not measured' : $h(sprintf('%+.1f s', $r['boot_error_s'])) ?>. Worst of <?= (int) $r['boot_errors'] ?> recorded: <?= $r['worst_boot_error_s'] === null ? '—' : $h(sprintf('%+.1f s', $r['worst_boot_error_s'])) ?>. (Resolution about 0.5 s.)</li>
            <li>Oscillator-stop flag at this power-on: <?= $r['flag_this_boot'] === null ? 'unknown' : ($r['flag_this_boot'] ? 'set' : 'not set') ?>; set at <?= (int) $r['flagged_boots'] ?> of <?= (int) $r['boots'] ?> recorded power-ons.</li>
        </ul>
        <p class="muted">The small difference above only proves that the chip runs: the kernel rewrites it from the synchronized clock every 11 minutes. What shows the battery's health is the error at power-on. <strong>A set flag with a small error</strong> means it kept time although it briefly lost its supply: measure the coin cell (a CR2032 under about 2.8 V is due) and check that it sits firmly. <strong>A set flag with an error as long as the time PirateBox was off</strong> means the battery does not hold it at all. The driver clears the flag at every start, so it cannot be read later.</p>

        <h2>If something looks wrong</h2>
        <ul>
            <li><strong>Satellites "not yet"</strong>: they need a fix. Give the antenna a view of the sky; see <a href="/admin/gnss.php">GNSS</a>.</li>
            <li><strong>"No steady time pulse"</strong>: there is a fix, but the pulse wire (ESP32 GPIO42) is loose or noisy.</li>
            <li><strong>Satellites "not trusted"</strong>: they differ from a clock that was known good by more than it could have drifted. Network time settles who is right. Without network, restarting PirateBox starts over: then the first steady source sets the clock.</li>
            <li><strong>Everything offline</strong>: nothing to do. The clock coasts, and recovers by itself.</li>
        </ul>
        <h2>Why there are no buttons here</h2>
        <p>Setting the clock by hand would make it worse, and a web page that could do it would be a risk. On the PirateBox itself, <code>chronyc sources</code> and <code>chronyc tracking</code> show the details, and <code>sudo systemctl restart chrony</code> lets the next measurement set the clock at once if it is more than half a second off. That may jump the time shown everywhere. Trips and XP count elapsed time and are not affected.</p>
        <?php endif; ?>
    </div>
</body>

</html>
