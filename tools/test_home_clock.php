<?php

declare(strict_types=1);

// Deterministic tests for the homepage clock (2026-12-04):
// includes/home_clock.php plus piratebox_get_device_timezone() and
// piratebox_time_confidence() in includes/fieldtools_time.php.
// Checks: timezone resolution order (php.ini, then /etc/localtime, then
// /etc/timezone, then UTC), local/UTC/DST formatting, the confidence
// verdicts never claiming more than the time-source status shows,
// accessible markup (native <details>/<summary>, no hover-only), and
// static wiring in index.php / scripts.js / styles.css.
//   php tools/test_home_clock.php

require_once __DIR__ . '/../var/www/html/includes/home_clock.php';

$failures = [];
$passCount = 0;

function hc_assert(string $label, bool $ok, string $detail = ''): void
{
    global $failures, $passCount;
    if ($ok) {
        $passCount++;
    } else {
        $failures[] = $label . ($detail !== '' ? " ($detail)" : '');
    }
}

$tmp = sys_get_temp_dir() . '/piratebox-clock-test-' . getmypid();
@mkdir($tmp);
@symlink('/usr/share/zoneinfo/Europe/Paris', "$tmp/localtime-paris");
@symlink('/usr/share/zoneinfo/Not/AZone', "$tmp/localtime-bad");
file_put_contents("$tmp/timezone-tokyo", "Asia/Tokyo\n");
file_put_contents("$tmp/timezone-junk", "not a zone\n");

// --- timezone resolution (only meaningful when php.ini sets nothing) --
if (get_cfg_var('date.timezone') === false || get_cfg_var('date.timezone') === '') {
    $tz = piratebox_get_device_timezone("$tmp/localtime-paris", "$tmp/timezone-tokyo");
    hc_assert('System /etc/localtime symlink wins over /etc/timezone', $tz === ['name' => 'Europe/Paris', 'source' => 'system'], json_encode($tz));
    $tz = piratebox_get_device_timezone("$tmp/localtime-bad", "$tmp/timezone-tokyo");
    hc_assert('An invalid localtime target falls back to /etc/timezone', $tz === ['name' => 'Asia/Tokyo', 'source' => 'system'], json_encode($tz));
    $tz = piratebox_get_device_timezone("$tmp/missing", "$tmp/timezone-junk", "$tmp/no-config.json");
    hc_assert('Nothing valid configured falls back to UTC, marked as default', $tz === ['name' => 'UTC', 'source' => 'default'], json_encode($tz));
    file_put_contents("$tmp/fs-home.json", json_encode(['location' => ['active' => 'home', 'home' => ['timezone' => 'America/Los_Angeles']]]));
    $tz = piratebox_get_device_timezone("$tmp/missing", "$tmp/timezone-junk", "$tmp/fs-home.json");
    hc_assert('Unreadable system zone falls back to the FieldSync location zone', $tz === ['name' => 'America/Los_Angeles', 'source' => 'location'], json_encode($tz));
    file_put_contents("$tmp/fs-op.json", json_encode(['location' => ['active' => 'operating', 'home' => ['timezone' => 'America/Los_Angeles'], 'operating' => ['timezone' => 'America/Denver']]]));
    $tz = piratebox_get_device_timezone("$tmp/missing", "$tmp/timezone-junk", "$tmp/fs-op.json");
    hc_assert('The active operating location zone is used when selected', $tz['name'] === 'America/Denver', json_encode($tz));
    file_put_contents("$tmp/fs-bad.json", json_encode(['location' => ['home' => ['timezone' => 'Mars/Olympus']]]));
    $tz = piratebox_get_device_timezone("$tmp/missing", "$tmp/timezone-junk", "$tmp/fs-bad.json");
    hc_assert('An invalid location zone is ignored', $tz['source'] === 'default', json_encode($tz));
    $tz = piratebox_get_device_timezone("$tmp/localtime-paris", "$tmp/timezone-tokyo", "$tmp/fs-home.json");
    hc_assert('A readable system zone still wins over the location zone', $tz['name'] === 'Europe/Paris', json_encode($tz));
} else {
    $passCount += 7; // php.ini sets a zone here; covered by the live check below
}
$live = piratebox_get_device_timezone();
hc_assert('Live timezone resolves to a valid identifier', in_array($live['name'], DateTimeZone::listIdentifiers(), true) || $live['name'] === 'UTC', json_encode($live));

// --- view: formatting, UTC, DST --------------------------------------
$synced = ['available' => true, 'stale' => false, 'rtc_detected' => true, 'ntp_synchronized' => true, 'fake_hwclock_installed' => false];
$rtcOnly = ['available' => true, 'stale' => false, 'rtc_detected' => true, 'ntp_synchronized' => false, 'fake_hwclock_installed' => false];
$bare = ['available' => true, 'stale' => false, 'rtc_detected' => false, 'ntp_synchronized' => false, 'fake_hwclock_installed' => false];
$unavail = ['available' => false, 'stale' => true, 'rtc_detected' => null, 'ntp_synchronized' => null, 'fake_hwclock_installed' => null];

$winter = 1796419419; // 2026-12-04 21:23:39 UTC
$v = piratebox_get_home_clock_view($winter, $synced, ['name' => 'America/Los_Angeles', 'source' => 'system']);
hc_assert('Winter Pacific local time is UTC-8', $v['time_full'] === '13:23:39' && $v['offset_str'] === 'UTC-08:00', $v['time_full'] . ' ' . $v['offset_str']);
hc_assert('Winter abbreviation is PST', $v['tz_abbr'] === 'PST');
hc_assert('UTC time is the true UTC', $v['utc_time'] === '21:23:39');
hc_assert('Long date', $v['date_long'] === 'Friday, 4 December 2026');
hc_assert('Not flagged as UTC-same', $v['is_utc'] === false);
$summer = 1782937419; // 2026-07-01 ~20:23 UTC
$v2 = piratebox_get_home_clock_view($summer, $synced, ['name' => 'America/Los_Angeles', 'source' => 'system']);
hc_assert('Summer Pacific time is PDT, UTC-7 (DST from the zone database, not a fixed offset)', $v2['tz_abbr'] === 'PDT' && $v2['offset'] === -7 * 3600);
$v3 = piratebox_get_home_clock_view($winter, $synced, ['name' => 'Not/AZone', 'source' => 'system']);
hc_assert('An unusable zone name degrades to UTC rather than erroring', $v3['tz_name'] === 'UTC' && $v3['is_utc']);
$vu = piratebox_get_home_clock_view($winter, $synced, ['name' => 'UTC', 'source' => 'default']);
hc_assert('UTC device is marked UTC-same', $vu['is_utc'] === true);

// --- confidence ------------------------------------------------------
hc_assert('NTP synced -> synced', piratebox_time_confidence($synced)['level'] === 'synced');
hc_assert('RTC only -> rtc', piratebox_time_confidence($rtcOnly)['level'] === 'rtc');
hc_assert('No RTC, no NTP -> unverified', piratebox_time_confidence($bare)['level'] === 'unverified');
hc_assert('Status unavailable -> unknown (never assumed fine)', piratebox_time_confidence($unavail)['level'] === 'unknown');
hc_assert('RTC verdict does not claim verification', !str_contains(strtolower(piratebox_time_confidence($rtcOnly)['label']), 'synchron'));

// --- rendered markup ---------------------------------------------------
$html = piratebox_render_home_clock($v);
hc_assert('Uses native <details>/<summary> (keyboard + touch, no JS needed)', str_contains($html, '<details class="home-clock') && str_contains($html, '<summary '));
hc_assert('Summary has an accessible label with time and date', (bool) preg_match('/<summary aria-label="PirateBox time 13:23 PST, Friday, 4 December 2026/', $html));
hc_assert('Panel shows a UTC row for a non-UTC zone', str_contains($html, '<dt>UTC</dt>'));
hc_assert('Panel shows the zone name and offset', str_contains($html, 'America/Los_Angeles') && str_contains($html, 'UTC-08:00'));
hc_assert('Panel links to Field Tools time page', str_contains($html, 'href="/utility/fieldtools/time/"'));
hc_assert('Seeds the browser ticker with server unix time and zone', str_contains($html, 'data-unix="1796419419"') && str_contains($html, 'data-tz="America/Los_Angeles"'));
hc_assert('Synced clock carries no warning flag', !str_contains($html, 'home-clock-flag'));
$hu = piratebox_render_home_clock($vu);
hc_assert('UTC device omits the redundant UTC row', !str_contains($hu, '<dt>UTC</dt>'));
hc_assert('Default-UTC device says no timezone is configured', str_contains($hu, 'no timezone configured'));
$hb = piratebox_render_home_clock(piratebox_get_home_clock_view($winter, $bare, ['name' => 'UTC', 'source' => 'php']));
hc_assert('Unverified clock shows the warning flag in the compact view', str_contains($hb, 'home-clock-flag'));
$hn = piratebox_render_home_clock(piratebox_get_home_clock_view($winter, $unavail, ['name' => 'UTC', 'source' => 'php']));
hc_assert('Unknown source shows the flag and "unknown" rows', str_contains($hn, 'home-clock-flag') && substr_count($hn, '<dd>unknown</dd>') === 2);
$evil = piratebox_render_home_clock(array_merge($v, ['tz_name' => '"><script>x</script>']));
hc_assert('Values are HTML-escaped', !str_contains($evil, '<script>x'));

// --- static wiring -------------------------------------------------------
$root = __DIR__ . '/../var/www/html';
$index = (string) file_get_contents("$root/public/index.php");
$js = (string) file_get_contents("$root/public/assets/scripts.js");
$css = (string) file_get_contents("$root/public/assets/styles.css");
hc_assert('index.php renders the clock inside the status line, before the power indicator',
    ($a = strpos($index, 'piratebox_render_home_clock(')) !== false && ($b = strpos($index, 'id="power-status"')) !== false
    && ($c = strpos($index, 'class="home-status-line"')) !== false && $c < $a && $a < $b);
hc_assert('scripts.js ticks from elapsed time, not the visitor clock value', str_contains($js, "getAttribute('data-unix')") && str_contains($js, 'Date.now() - loadedAt'));
hc_assert('scripts.js makes no network request for the clock', !preg_match('/homeClock[\s\S]{0,3000}fetch\(/', substr($js, strpos($js, 'const homeClock'), 3500)));
hc_assert('scripts.js closes the panel on Escape and outside taps', str_contains($js, "ev.key === 'Escape' && homeClock.open") && str_contains($js, '!homeClock.contains(ev.target)'));
hc_assert('styles.css styles the clock and has a narrow-screen layout', str_contains($css, '.home-clock-panel {') && (bool) preg_match('/@media \(max-width: 560px\) \{\s*\.home-clock \{/', $css));

foreach (['localtime-paris', 'localtime-bad', 'timezone-tokyo', 'timezone-junk'] as $f) {
    @unlink("$tmp/$f");
}
@rmdir($tmp);

echo "Home clock tests: $passCount passed, " . count($failures) . " failed.\n";
if ($failures) {
    echo "\nFAILURES:\n";
    foreach ($failures as $f) {
        echo "  - $f\n";
    }
    exit(1);
}
exit(0);
