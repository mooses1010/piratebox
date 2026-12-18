<?php
declare(strict_types=1);
session_start();

require_once __DIR__ . '/../../../../includes/helpers.php';
require_once __DIR__ . '/../../../../includes/fieldtools_time.php';

// Field Tools: Time & Date (Post-Stage-32). See includes/fieldtools_time.php
// for the snapshot/time-source functions this page is a thin view over -
// deliberately not reimplemented here, same "one tested copy" pattern as
// includes/metrics.php's own header explains.

require_once __DIR__ . '/../../../../includes/metrics.php'; // piratebox_get_uptime_seconds()
require_once __DIR__ . '/../../../../includes/library_links.php';
require_once __DIR__ . '/../../../../includes/clock.php';

// What the page ticks from. Asked for again every 20 s by assets/clock.js, so
// that an open page keeps following the PirateBox's clock, not the visitor's.
$timeSource = piratebox_get_time_source_status();
$view = piratebox_clock_view(false, $timeSource);
$tz = piratebox_get_device_timezone();
$base = ['now_ms' => (int) round(microtime(true) * 1000), 'tz' => $tz['name'], 'offsets' => piratebox_clock_offsets($tz['name'], time()),
         'sat_offset_ms' => $view['sat_offset_ms'], 'uptime_s' => ($u = piratebox_get_uptime_seconds()) === null ? null : (int) $u,
         'cards' => $view['cards'], 'label' => $view['label'], 'detail' => $view['detail'], 'level' => $view['level']];
if (($_GET['fetch'] ?? '') === '1') {
    header('Content-Type: application/json');
    header('Cache-Control: no-store');
    echo json_encode($base, JSON_UNESCAPED_UNICODE);
    exit;
}
$snap = piratebox_fieldtools_now_snapshot(intdiv($base['now_ms'], 1000), $tz['name']);
$h = static fn($s): string => htmlspecialchars((string) $s, ENT_QUOTES);
$sat = $view['sat'];
$r = $timeSource['clock']['rtc'] ?? null;
// Cross-link to the Document Library - metadata-driven, see includes/library_links.php.
$libraryLinksHtml = piratebox_render_library_links_html(piratebox_get_library_entries_for_page('/utility/fieldtools/time/'));
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Time &amp; Date</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../../../includes/navbar.php'; ?>

    <div class="radio-page">
        <h1>Time &amp; Date</h1>
        <p class="utility-breadcrumb"><a href="/utility/fieldtools/">&larr; Field Tools</a></p>

        <p class="time-verdict"><strong id="time-label" class="<?= in_array($view['level'], ['synced', 'holdover'], true) ? 'status-ok' : ($view['level'] === 'rtc' ? '' : 'status-bad') ?>"><?= $h($view['label']) ?></strong>
            <span id="time-detail"><?= $h($view['detail']) ?></span></p>

        <h2>Right now</h2>
        <div class="stat-grid time-grid" id="time-now">
            <?php
            $now = static function (string $label, string $key, $value, string $sub = '') use ($h): void {
                echo '<div class="stat-card"><span class="stat-label">', $h($label), '</span><span class="stat-value" data-time="', $key, '">', $h($value), '</span>',
                    $sub !== '' ? '<span class="stat-sub">' . $sub . '</span>' : '', "</div>\n            ";
            };
            $zone = '<span data-time="zone">' . $h($snap['tz_abbr'] . ', ' . $snap['offset_str']) . '</span>';
            $now('Local (24h)', 'local24', $snap['local_24h'], $zone);
            $now('Local (12h)', 'local12', $snap['local_12h'], $zone);
            $now('UTC', 'utc', $snap['utc_24h']);
            if ($sat !== null) {
                if ($sat['offset_ms'] !== null) {
                    $now('Satellite UTC', 'sat', gmdate('Y-m-d H:i:s', (int) floor(($base['now_ms'] + $sat['offset_ms']) / 1000)) . ' UTC', 'from the receiver, not from this clock');
                } else {
                    $now('Satellite UTC', 'sat-last', $sat['utc'] === null ? '—' : str_replace('T', ' ', rtrim($sat['utc'], 'Z')) . ' UTC',
                        $h($sat['utc'] === null ? 'none received yet' : ($sat['utc_confirmed'] ? 'last received, ' : 'not confirmed by a fix yet, ') . piratebox_gnss_ago($sat['age_s'])));
                }
            }
            $now('ISO 8601 (local)', 'isoLocal', $snap['iso8601_local']);
            $now('ISO 8601 (UTC)', 'isoUtc', $snap['iso8601_utc']);
            $now('Date', 'date', $snap['date_long']);
            $now('Weekday', 'weekday', $snap['weekday']);
            $now('Day of year', 'doy', $snap['day_of_year'] . ' of ' . $snap['days_in_year']);
            $now('Unix timestamp', 'unix', $snap['unix']);
            $now('Time zone', 'tz', $tz['name'], $h(['location' => 'from the FieldSync location', 'default' => 'none configured, showing UTC'][$tz['source']] ?? 'PirateBox setting'));
            $now('System uptime', 'uptime', piratebox_fmt_duration((float) ($base['uptime_s'] ?? 0)));
            ?>
        </div>
        <p class="muted" id="ft-live-note">This is PirateBox's clock, not your device's. With JavaScript everything above ticks, and it is compared with PirateBox again every 20 seconds.</p>

        <h2>Where the time comes from</h2>
        <div class="stat-grid time-grid" id="time-sources">
            <?php foreach ($view['cards'] as $key => [$label, $value, $sub, $tone]): ?>
            <div class="stat-card<?= $tone !== '' ? ' time-' . $tone : '' ?>" data-source="<?= $h($key) ?>"><span class="stat-label"><?= $h($label) ?></span><span class="stat-value"><?= $h($value) ?></span><span class="stat-sub"><?= $h($sub) ?></span></div>
            <?php endforeach; ?>
        </div>
        <details class="time-explain">
            <summary><strong>How the three sources work together</strong></summary>
            <p><strong>Network time</strong> keeps the clock whenever there is an Internet connection. It is usually right to a few milliseconds.</p>
            <?php if ($sat !== null): ?>
            <p><strong>Satellite time</strong> is compared with the clock all the while and takes over when the network is gone, so PirateBox stays right anywhere with a view of the sky. Every satellite carries atomic clocks. The receiver's pulse marks each second to well under a microsecond, but it ends at the ESP32. The Pi hears of it through a serial line, with delays that vary by some milliseconds. That is why the comparison here is good to tens of milliseconds and no better: this is ordinary satellite time, not precision pulse timing.</p>
            <?php endif; ?>
            <p><strong>The hardware clock</strong> (a battery-backed DS3231) sets the time at power-on, before anything else can be reached. While PirateBox is synchronized, the RTC is corrected from it every 11 minutes.</p>
            <p>If every source is gone, the clock runs on with the correction it has learned (<strong>holdover</strong>) and drifts by a fraction of a second a day. One program, chronyd, decides between the sources and is the only one that sets the clock. A source that disagrees with the others is ignored, and after start-up the clock is only sped up or slowed down slightly, never jumped.</p>
        </details>
        <?php if ($r !== null && $r['present']): ?>
        <details class="time-explain">
            <summary><strong>About the hardware clock</strong></summary>
            <p>It read <?= $h($r['time'] === null ? 'nothing' : gmdate('Y-m-d H:i:s', (int) $r['time']) . ' UTC') ?> at the last check.
                <?= $r['minus_system_ms'] === null ? 'Its difference from the clock could not be measured.' : 'Measured difference from the clock: ' . $h(sprintf('%+d ms', $r['minus_system_ms'])) . ', good to about ±10 ms.' ?>
                Because it is corrected regularly, this shows that it runs, not how well it keeps time alone.</p>
            <p><?= $r['boot_errors'] ? 'After ' . (int) $r['boot_errors'] . ' recorded power-on(s) it could be checked against a trusted source: at worst it was ' . $h(piratebox_clock_span($r['worst_boot_error_s'] * 1000)) . ' off (the method resolves about half a second).' : 'How well it keeps time while switched off is measured at each power-on; there is no such measurement yet.' ?></p>
            <?php if ($r['flagged_boots']): ?><p>At <?= (int) $r['flagged_boots'] ?> of <?= (int) $r['boots'] ?> recorded power-ons the chip reported that its oscillator may have stopped while the power was off. If it had really stopped, the time would be wrong by as long as PirateBox was off. A weak coin cell or a poor contact in its holder can cause the report.</p><?php endif; ?>
        </details>
        <?php endif; ?>

        <?= $libraryLinksHtml ?>

        <noscript>
            <p class="help-note">JavaScript is off, so the tools below (elapsed-time calculator, timestamp converter, arbitrary-date lookup) aren't interactive - the "Right now" reading above is still accurate; it's rendered by the server, not JavaScript.</p>
        </noscript>

        <h2>Elapsed-time / duration calculator</h2>
        <p>Enter a start and end date/time (your connected device's own clock and timezone are used to interpret what you type here, not the PirateBox's) to get the duration between them.</p>
        <div class="fieldtools-tool" id="ft-elapsed-tool">
            <div class="fieldtools-row">
                <label for="ft-elapsed-start">Start</label>
                <input type="datetime-local" id="ft-elapsed-start">
            </div>
            <div class="fieldtools-row">
                <label for="ft-elapsed-end">End</label>
                <input type="datetime-local" id="ft-elapsed-end">
            </div>
            <p class="fieldtools-result" id="ft-elapsed-result" aria-live="polite">Enter both a start and end time.</p>
            <p class="muted">A daylight-saving-time change between the two moments can shift the result by about an hour - this is a plain clock-time subtraction, not a timezone-aware one.</p>
        </div>

        <h2>Unix timestamp converter</h2>
        <div class="fieldtools-tool" id="ft-unix-tool">
            <div class="fieldtools-row">
                <label for="ft-unix-input">Unix timestamp (seconds)</label>
                <input type="number" id="ft-unix-input" inputmode="numeric" step="1" placeholder="e.g. 1735689600">
            </div>
            <p class="fieldtools-result" id="ft-unix-result" aria-live="polite">Enter a timestamp above.</p>
            <div class="fieldtools-row">
                <label for="ft-unix-datetime">...or pick a date/time (this device's local time)</label>
                <input type="datetime-local" id="ft-unix-datetime">
            </div>
            <p class="fieldtools-result" id="ft-unix-datetime-result" aria-live="polite"></p>
        </div>

        <h2>Date lookup - weekday &amp; day of year</h2>
        <p>Pure calendar arithmetic - the weekday and day-of-year for any date are the same everywhere on Earth, so no timezone is involved here.</p>
        <div class="fieldtools-tool" id="ft-dateinfo-tool">
            <div class="fieldtools-row">
                <label for="ft-dateinfo-input">Date</label>
                <input type="date" id="ft-dateinfo-input">
            </div>
            <p class="fieldtools-result" id="ft-dateinfo-result" aria-live="polite">Pick a date above.</p>
        </div>

        <h2>12-hour &harr; 24-hour</h2>
        <div class="fieldtools-tool" id="ft-12-24-tool">
            <div class="fieldtools-row">
                <label for="ft-time-input">Time</label>
                <input type="time" id="ft-time-input">
            </div>
            <p class="fieldtools-result" id="ft-time-result" aria-live="polite">Enter a time above.</p>
        </div>
    </div>

    <script type="application/json" id="time-boot"><?= json_encode($base, JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP) ?></script>
    <script src="/assets/clock.js"></script>
    <script src="/assets/fieldtools.js"></script>
    <?php require_once __DIR__ . '/../../../../includes/footer.php'; ?>
</body>

</html>
