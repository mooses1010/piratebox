<?php

declare(strict_types=1);

// Timekeeping on the web side (docs/TIMEKEEPING.md): what the pages say in
// every state, the GNSS visibility switch, no position anywhere, time zones.
// Run: php tools/test_clock_web.php

$tmp = sys_get_temp_dir() . '/pb-clock-' . getmypid();
mkdir($tmp);
define('PIRATEBOX_GNSS_POLICY_FILE', "$tmp/policy.json");
$W = __DIR__ . '/../var/www/html';
require_once "$W/includes/home_clock.php";
require_once "$W/includes/live_display.php";

$n = 0;
$failed = [];
function t(string $what, bool $ok, string $info = ''): void
{
    global $n, $failed;
    $n++;
    if (!$ok) $failed[] = $what . ($info !== '' ? " [$info]" : '');
}

$now = 1797593000;                       // 2026-12-18 11:23:20 UTC
$zone = ['name' => 'America/Los_Angeles', 'source' => 'location'];
$src = static function (string $source, array $over = [], array $rtc = []) use ($now): array {
    return ['available' => true, 'stale' => false, 'rtc_detected' => true, 'ntp_synchronized' => $source === 'network', 'fake_hwclock_installed' => false,
        'clock' => piratebox_clean_clock_block($over + ['source' => $source, 'service' => 'chrony', 'since_verified_s' => 7300, 'error_ms' => 31.5, 'offset_ms' => 0.2, 'freq_ppm' => -6.8, 'leap' => 'Normal', 'conflict' => false,
            'sources' => [['kind' => 'network', 'name' => '162.159.200.1', 'use' => $source === 'network' ? 'selected' : 'unusable', 'reachable' => $source === 'network', 'last_s' => 40, 'offset_ms' => 0.1, 'error_ms' => 9],
                          ['kind' => 'satellite', 'name' => 'GNSS', 'use' => $source === 'satellite' ? 'selected' : 'standby', 'reachable' => true, 'last_s' => 9, 'offset_ms' => 4.1, 'error_ms' => 26]],
            'last_sync' => ['network' => $now - 600, 'satellite' => $now - 90000],
            'rtc' => $rtc + ['present' => true, 'time' => $now, 'minus_system_ms' => 4, 'measured_s_ago' => 30, 'health' => 'good', 'flag_this_boot' => false, 'flagged_boots' => 0, 'boots' => 3, 'boot_error_s' => 0.4, 'worst_boot_error_s' => -0.6, 'boot_errors' => 3]])];
};
$esp = static fn(array $clock, array $g = []): array => ['stale' => false, 'data' => ['generated_at' => $now, 'connected' => true, 'stale' => false, 'fw_version' => '0.4.1', 'capabilities' => ['gnss'],
    'sensors' => ['gnss' => $g + ['ok' => true, 'state' => 'fix', 'dim' => 3, 'used' => 9, 'tracked' => 11, 'in_view' => 14, 'systems' => [], 'utc' => '2026-12-18T11:23:19Z', 'utc_confirmed' => true,
        'pps' => ['state' => 'ok', 'count' => 9, 'interval_us' => 1000000], 'clock' => $clock, 'fix' => ['lat' => 12.34567, 'lon' => 98.76543]]]]];
$good = ['state' => 'good', 'offset_ms' => 4.1, 'uncertainty_ms' => 25, 'feeding' => true];
$view = static fn($s, $e, bool $op = false) => piratebox_clock_view($op, $s, $e, $now);
$flat = static fn(array $v): string => json_encode($v, JSON_UNESCAPED_UNICODE);

$v = $view($src('network'), $esp($good));
t('network keeps the clock', $v['cards']['source'][1] === 'Network time' && $v['cards']['source'][3] === 'ok' && $v['level'] === 'synced' && !$v['offline']);
t('satellites valid, ready', $v['cards']['satellite'][1] === 'Valid' && str_contains($v['cards']['satellite'][2], 'ready to take over') && str_contains($v['cards']['satellite'][2], '25 hours ago'), $v['cards']['satellite'][2]);
t('difference within the uncertainty is called none', $v['cards']['difference'][1] === 'No measurable difference' && str_contains($v['cards']['difference'][2], '±25 ms'), $flat($v['cards']['difference']));
t('pulse role is stated', str_contains($v['cards']['pulse'][2], 'not the Pi'));
t('rtc healthy and agreeing', $v['cards']['rtc'] === ['Hardware clock (RTC)', 'Healthy', 'agrees with the clock', 'ok'], $flat($v['cards']['rtc']));

$v = $view($src('satellite'), $esp($good));
t('offline but synchronized says so', $v['cards']['source'][1] === 'Satellite time' && $v['offline'] && $v['level'] === 'synced' && str_contains($v['detail'], 'No Internet is needed'));
t('network line offline', $v['cards']['network'][1] === 'Not available' && str_contains($v['cards']['network'][2], 'last synchronized 10 minutes ago'), $v['cards']['network'][2]);

$v = $view($src('holdover'), $esp(['state' => 'searching', 'offset_ms' => null, 'uncertainty_ms' => null], ['state' => 'stale', 'lost_fix_s' => 50]));
t('holdover', $v['level'] === 'holdover' && str_contains($v['label'], '2h 1m ago') && str_contains($v['detail'], '32 ms') && $v['cards']['satellite'][1] === 'Lost for now' && !isset($v['cards']['difference']), $v['label'] . $v['detail']);
$v = $view($src('holdover', ['error_ms' => 5200.0]), $esp($good));
t('long holdover stops claiming to be right', $v['level'] === 'unverified' && $v['cards']['source'][3] === 'warn');
$v = $view($src('rtc'), $esp($good));
t('rtc only', $v['level'] === 'rtc' && $v['cards']['source'][1] === 'Hardware clock (RTC)' && !str_contains(strtolower($v['label']), 'synchron'));
$v = $view($src('unsynchronized', [], ['health' => 'wrong', 'minus_system_ms' => -86400000.0 * 900]), $esp($good));
t('nothing confirmed', $v['level'] === 'unverified' && $v['cards']['rtc'][1] === 'Wrong time' && str_contains($v['cards']['rtc'][2], '900 days behind'), $flat($v['cards']['rtc']));
$v = $view($src('network'), $esp(['state' => 'disagrees', 'offset_ms' => -3000, 'uncertainty_ms' => 25]));
t('wrong satellites', $v['cards']['satellite'][1] === 'Not trusted' && $v['cards']['difference'][1] === '3 s ahead' && $v['cards']['difference'][3] === 'bad');
$v = $view($src('network', [], ['health' => 'watch']), $esp($good));
t('power-loss flag is mentioned without alarm', $v['cards']['rtc'][1] === 'Keeps time' && str_contains($v['cards']['rtc'][2], 'power-loss flag'));

$older = $esp([]);
unset($older['data']['sensors']['gnss']['clock']);
$v = $view($src('network'), $older);
t('older supervisor: time shown, no comparison claimed', $v['cards']['satellite'][1] === 'Valid' && !isset($v['cards']['difference']));
$v = $view($src('network'), ['stale' => true, 'data' => []]);
t('no receiver ever: no satellite cards', !isset($v['cards']['satellite']) && !isset($v['cards']['pulse']));
$v = $view($src('network'), ['stale' => true] + $esp($good));
t('silent supervisor: no old satellite figures', $v['cards']['satellite'][1] === 'Not available' && $v['sat_offset_ms'] === null);
$plain = ['available' => true, 'stale' => false, 'rtc_detected' => true, 'ntp_synchronized' => true, 'fake_hwclock_installed' => false, 'clock' => null];
$v = $view($plain, $esp($good));
t('older status helper still works', $v['cards']['source'][1] === 'Network time' && $v['cards']['network'][1] === 'Synchronized' && $v['cards']['rtc'][1] === 'Detected' && $v['level'] === 'synced');
$v = $view(['available' => false, 'stale' => true, 'rtc_detected' => null, 'ntp_synchronized' => null, 'fake_hwclock_installed' => null, 'clock' => null], $esp($good));
t('no report: unknown, not guessed', $v['cards']['network'][1] === 'Unknown' && $v['cards']['source'][1] === 'Unknown' && $v['level'] === 'unknown');

foreach ([null, 'x', [], ['source' => 'sundial'], ['source' => 'network', 'sources' => 'x', 'rtc' => 5, 'last_sync' => null, 'error_ms' => '<b>']] as $bad) {
    $clean = piratebox_clean_clock_block($bad);
    t('damaged block ' . json_encode($bad), $clean === null || ($clean['sources'] === [] && $clean['error_ms'] === null && $clean['rtc']['health'] === 'unknown'));
}

// --- visibility and privacy
$all = $view($src('satellite'), $esp($good), true);
t('no position anywhere', !preg_match('/12\.34|98\.76|"lat"|"lon"/', $flat($all)));
file_put_contents("$tmp/policy.json", '{"status":false}');
$v = $view($src('satellite'), $esp($good));
$home = piratebox_render_home_clock(piratebox_get_home_clock_view($now, $src('satellite'), $zone, $esp($good)));
t('receiver hidden: visitors learn nothing about it', !preg_match('/satellit|gnss|pulse/i', $flat(array_diff_key($v, ['source' => 1, 'sat' => 1, 'sat_offset_ms' => 1]))) && !preg_match('/satellit|gnss|pulse/i', $home) && $v['sat'] === null && $v['sat_offset_ms'] === null, $flat($v));
t('receiver hidden: still honest', $v['level'] === 'synced' && $v['cards']['source'][1] === 'Its own reference');
t('receiver hidden: operator still sees it', isset($view($src('satellite'), $esp($good), true)['cards']['satellite']));
unlink("$tmp/policy.json");

// --- homepage
$home = piratebox_render_home_clock(piratebox_get_home_clock_view($now, $src('satellite'), $zone, $esp(['offset_ms' => 61000] + $good)));
foreach (['Synchronized with satellite time', '<dt>Satellite</dt>', '>11:24:21</span> UTC', 'data-offset-ms="61000"', '<dt>Network</dt>', '<dt>Time pulse</dt>', '<dt>RTC</dt>', 'home-clock-synced'] as $want) {
    t("dropdown has $want", str_contains($home, $want));
}
t('no warning flag when synchronized offline', !str_contains($home, 'home-clock-flag'));
t('no warning flag in holdover', !str_contains(piratebox_render_home_clock(piratebox_get_home_clock_view($now, $src('holdover'), $zone, $esp($good))), 'home-clock-flag'));
t('Live Display gets words only', array_keys(piratebox_clock_display($src('network'), $esp($good), $now)) === ['source', 'network', 'satellite', 'difference', 'rtc']);

// --- zone: the five formats come from one zone, across DST and midnight
$snap = piratebox_fieldtools_now_snapshot($now, 'America/Los_Angeles');
t('ISO local has the zone offset', $snap['iso8601_local'] === '2026-12-18T03:23:20-08:00' && $snap['local_24h'] === '2026-12-18 03:23:20' && $snap['tz_name'] === 'America/Los_Angeles');
date_default_timezone_set('Asia/Tokyo');
t('PHP default zone does not leak in', piratebox_fieldtools_now_snapshot($now, 'America/Los_Angeles') === $snap);
date_default_timezone_set('UTC');
$spring = gmmktime(10, 0, 0, 3, 14, 2027);
t('spring forward', piratebox_fieldtools_now_snapshot($spring - 1, 'America/Los_Angeles')['iso8601_local'] === '2027-03-14T01:59:59-08:00'
    && piratebox_fieldtools_now_snapshot($spring, 'America/Los_Angeles')['iso8601_local'] === '2027-03-14T03:00:00-07:00');
$off = piratebox_clock_offsets('America/Los_Angeles', $now);
t('next changes are announced to the browser', $off[0] === [$now, -28800, 'PST'] && $off[1] === [$spring, -25200, 'PDT'], json_encode($off));
t('a zone without changes', piratebox_clock_offsets('UTC', $now) === [[$now, 0, 'UTC']]);

rmdir($tmp);
echo $n - count($failed), " passed, ", count($failed), " failed\n";
foreach ($failed as $f) echo "  - $f\n";
exit($failed ? 1 : 0);
