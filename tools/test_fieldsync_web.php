<?php
declare(strict_types=1);

// FieldSync web-side tests (includes/fieldsync.php + /situation/ + homepage
// chip), docs/FIELDSYNC-DESIGN.md §9. Fixtures live in a temp dir selected
// with PIRATEBOX_FS_TEST_ROOT; nothing real is read or written.
// Run: php tools/test_fieldsync_web.php

$root = sys_get_temp_dir() . '/fsweb-' . getmypid();
putenv("PIRATEBOX_FS_TEST_ROOT=$root");
putenv("PIRATEBOX_FS_TEST_TRAVEL=0");   // Travel Mode off here; tools/test_travel_mode_web.php covers it
require __DIR__ . '/../var/www/html/includes/fieldsync.php';

$pass = 0;
$fail = [];
function t(string $label, bool $ok): void
{
    global $pass, $fail;
    $ok ? $pass++ : $fail[] = $label;
}
function put(string $path, $data): void
{
    @mkdir(dirname($path), 0700, true);
    file_put_contents($path, json_encode($data));
}
function rmrf(string $d): void
{
    if (!is_dir($d)) return;
    foreach (scandir($d) as $f) {
        if ($f === '.' || $f === '..') continue;
        is_dir("$d/$f") ? rmrf("$d/$f") : unlink("$d/$f");
    }
    rmdir($d);
}

$now = 1796425000;
$goodClock = ['time_source' => ['ntp_synchronized' => true, 'rtc_detected' => true]];

// ------------------------------------------------------------ not installed
rmrf($root);
@mkdir($root, 0700, true);
put("$root/sys-status.json", $goodClock);
$fs = piratebox_fs_load($now);
t('not installed: flagged', $fs['installed'] === false);
t('not installed: summary state', piratebox_fs_summary($fs)['state'] === 'not_installed');
$al = piratebox_fs_alerts($fs);
t('not installed: no alert data (never "no alerts")', $al['any_data'] === false && $al['active'] === []);

// ------------------------------------------------------------ never synced, daemon running
put("$root/run/status.json", ['updated_at' => $now - 5, 'phase' => 'offline', 'uplink' => ['state' => 'no_link'],
    'stats' => ['last_success_at' => null], 'providers' => ['nws_alerts_local' => ['name' => 'Local', 'interval_min' => 10]]]);
$fs = piratebox_fs_load($now);
t('running daemon detected', $fs['running'] === true);
t('never synced: summary', piratebox_fs_summary($fs)['state'] === 'never');
t('never synced: freshness never', piratebox_fs_freshness($fs['providers']['nws_alerts_local'], $now)['class'] === 'never');

// ------------------------------------------------------------ stale daemon status
put("$root/run/status.json", ['updated_at' => $now - 3600, 'phase' => 'internet', 'stats' => ['last_success_at' => $now - 100]]);
t('stale status.json = daemon not running', piratebox_fs_load($now)['running'] === false);

// ------------------------------------------------------------ alerts
$providers = [
    'nws_alerts_local' => ['name' => 'Local', 'interval_min' => 10, 'last_success' => $now - 300, 'last_attempt' => $now - 300],
    'nws_alerts_state' => ['name' => 'State', 'interval_min' => 15, 'last_success' => $now - 300, 'last_attempt' => $now - 300],
];
put("$root/run/status.json", ['updated_at' => $now - 5, 'phase' => 'complete', 'uplink' => ['state' => 'internet'],
    'stats' => ['last_success_at' => $now - 300], 'providers' => $providers, 'last_session' => ['result' => 'complete']]);
put("$root/state/data/nws_alerts_local.json", ['items' => [
    ['id' => 'A1', 'event' => 'Flood Warning', 'severity' => 'Severe', 'expires' => $now + 3600, 'scope' => 'local'],
    ['id' => 'A2', 'event' => 'Old Advisory', 'severity' => 'Minor', 'expires' => $now - 60, 'scope' => 'local'],
    ['id' => 'A3', 'event' => 'Ends Soon', 'severity' => 'Moderate', 'expires' => $now + 99999, 'ends' => $now - 10, 'scope' => 'local'],
    ['id' => 'A4', 'event' => 'Cancelled', 'severity' => 'Severe', 'expires' => $now + 3600, 'msg_type' => 'Cancel', 'scope' => 'local'],
]]);
put("$root/state/data/nws_alerts_state.json", ['items' => [
    ['id' => 'A1', 'event' => 'Flood Warning', 'severity' => 'Severe', 'expires' => $now + 3600, 'scope' => 'state'],
    ['id' => 'S1', 'event' => '<script>x</script>', 'severity' => 'Extreme', 'expires' => $now + 600, 'scope' => 'state'],
]]);
$fs = piratebox_fs_load($now);
$al = piratebox_fs_alerts($fs);
$ids = static fn($l) => array_map(static fn($a) => $a['id'], $l);
t('active alerts: only unexpired, de-duplicated', $ids($al['active']) === ['S1', 'A1']);
t('severity ordering: Extreme first', $al['active'][0]['severity'] === 'Extreme');
t('de-dup keeps local scope', $al['active'][1]['scope'] === 'local');
t('expired by expires', in_array('A2', $ids($al['expired']), true));
t('expired by ends even when expires is later', in_array('A3', $ids($al['expired']), true));
t('cancelled message is never active', in_array('A4', $ids($al['expired']), true));
t('summary complete', piratebox_fs_summary($fs)['state'] === 'complete');

// untrusted clock: nothing can be called active
put("$root/sys-status.json", ['time_source' => ['ntp_synchronized' => false, 'rtc_detected' => false]]);
$fs = piratebox_fs_load($now);
$al = piratebox_fs_alerts($fs);
t('no time source: clock untrusted', $fs['clock']['trusted'] === false && $fs['clock']['note'] !== null);
t('untrusted clock: no alert claimed active', $al['active'] === [] && count($al['unknown']) >= 2);
t('untrusted clock: cancelled still expired', in_array('A4', $ids($al['expired']), true));
// big skew from a verified HTTPS Date header also untrusts the clock
put("$root/sys-status.json", $goodClock);
put("$root/run/status.json", ['updated_at' => $now - 5, 'phase' => 'complete', 'providers' => $providers,
    'stats' => ['last_success_at' => $now - 300], 'clock' => ['skew_s' => -4000]]);
t('large skew untrusts clock', piratebox_fs_load($now)['clock']['trusted'] === false);
t('wildly wrong year untrusts clock', piratebox_fs_clock([], 946684800)['trusted'] === false);

// ------------------------------------------------------------ freshness
$p = ['interval_min' => 10];
t('fresh', piratebox_fs_freshness($p + ['last_success' => $now - 600], $now)['class'] === 'fresh');
t('cached', piratebox_fs_freshness($p + ['last_success' => $now - 7200], $now)['class'] === 'cached');
t('stale', piratebox_fs_freshness($p + ['last_success' => $now - 90000], $now)['class'] === 'stale');
t('failing flag when last attempt failed after success',
    piratebox_fs_freshness($p + ['last_success' => $now - 600, 'last_attempt' => $now - 60, 'last_error' => 'x'], $now)['failing'] === true);

// ------------------------------------------------------------ summary states
$mk = static function (array $st) use ($root, $now) {
    put("$root/run/status.json", $st + ['updated_at' => $now - 5]);
    return piratebox_fs_summary(piratebox_fs_load($now))['state'];
};
t('syncing', $mk(['phase' => 'syncing', 'session' => ['done' => 2, 'total' => 9], 'stats' => ['last_success_at' => $now - 50]]) === 'syncing');
t('routine background session is not "syncing"', $mk(['phase' => 'syncing', 'uplink' => ['state' => 'internet'], 'session' => ['done' => 1, 'total' => 3, 'prominent' => false], 'stats' => ['last_success_at' => $now - 300]]) === 'updating');
t('prominent session still "syncing"', $mk(['phase' => 'syncing', 'session' => ['done' => 1, 'total' => 3, 'prominent' => true], 'stats' => ['last_success_at' => $now - 300]]) === 'syncing');
put("$root/run/status.json", ['updated_at' => $now - 5, 'phase' => 'complete', 'uplink' => ['state' => 'internet'], 'stats' => ['last_success_at' => $now - 60],
    'schedule' => ['profile' => 'home', 'automatic' => true, 'next_due_at' => $now + 240]]);
t('complete mentions automatic refresh', str_contains(piratebox_fs_summary(piratebox_fs_load($now))['detail'], 'refreshes automatically'));
t('partial', $mk(['phase' => 'partial', 'uplink' => ['state' => 'internet'], 'last_session' => ['result' => 'partial'], 'stats' => ['last_success_at' => $now - 50]]) === 'partial');
t('captive', $mk(['phase' => 'captive', 'uplink' => ['state' => 'captive'], 'stats' => ['last_success_at' => $now - 50]]) === 'captive');
t('ethernet without internet', $mk(['phase' => 'uplink', 'uplink' => ['state' => 'local_only'], 'stats' => ['last_success_at' => $now - 50]]) === 'uplink');
t('offline cached', $mk(['phase' => 'offline', 'uplink' => ['state' => 'no_link'], 'stats' => ['last_success_at' => $now - 3600]]) === 'offline');
t('outdated', $mk(['phase' => 'offline', 'uplink' => ['state' => 'no_link'], 'stats' => ['last_success_at' => $now - 200000]]) === 'outdated');

// ------------------------------------------------------------ config validation
[$c, $e] = piratebox_fs_clean_location(['country' => 'us', 'subdivision' => 'or', 'lat' => '45.5', 'lon' => '-122.43', 'timezone' => 'America/Los_Angeles', 'city' => '<b>Gresham</b>']);
t('location: valid input accepted and cleaned', $e === null && $c['country'] === 'US' && $c['subdivision'] === 'OR' && $c['city'] === 'Gresham');
t('location: bad lat rejected', piratebox_fs_clean_location(['lat' => '95', 'lon' => '1'])[1] !== null);
t('location: lat without lon rejected', piratebox_fs_clean_location(['lat' => '45'])[1] !== null);
t('location: unknown timezone rejected', piratebox_fs_clean_location(['timezone' => 'Mars/Base'])[1] !== null);
t('location: bad country rejected', piratebox_fs_clean_location(['country' => 'USA'])[1] !== null);

// requests file
$r = piratebox_fs_request('sync_now');
$req = json_decode((string) file_get_contents("$root/requests.json"), true);
t('sync request written', $r['ok'] && is_int($req['sync_now']['at'] ?? null));
t('unknown request refused', piratebox_fs_request('reboot')['ok'] === false);
t('data id validated', piratebox_fs_data('../state') === null);

// ------------------------------------------------------------ page render
put("$root/sys-status.json", $goodClock);
put("$root/run/status.json", ['updated_at' => time() - 5, 'phase' => 'complete', 'uplink' => ['state' => 'internet'],
    'stats' => ['last_success_at' => time() - 300], 'providers' => $providers + ['news_x' => ['name' => 'News X', 'scope' => 'global', 'interval_min' => 60, 'last_success' => time() - 60]],
    'location' => ['city' => 'Testville', 'subdivision_name' => 'Teststate', 'timezone' => 'UTC']]);
put("$root/state/data/news_x.json", ['items' => [['title' => 'Headline <img src=x onerror=alert(1)>', 'published' => time() - 100]]]);
$out = shell_exec('cd ' . escapeshellarg(__DIR__ . '/../var/www/html/public/situation') . ' && PIRATEBOX_FS_TEST_ROOT=' . escapeshellarg($root) . ' php -d display_errors=1 index.php 2>&1');
t('situation page renders without warnings', is_string($out) && !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $out)); if (preg_match('/(Warning|Notice|Fatal|Deprecated):.*/', (string) $out, $wm)) echo $wm[0], "\n";
t('situation page: location heading', str_contains((string) $out, 'Testville, Teststate'));
t('situation page: escapes alert text', !str_contains((string) $out, '<script>x</script>') && str_contains((string) $out, '&lt;script&gt;'));
t('situation page: escapes news', !str_contains((string) $out, '<img src=x'));
t('situation page: news labelled unofficial', str_contains((string) $out, 'Not official emergency information'));
t('situation page: every section present', substr_count((string) $out, 'class="sit-card') >= 5);

// station observation without a temperature is still shown, honestly
put("$root/state/data/nws_forecast.json", ['periods' => [], 'hourly' => [], 'observation' => ['at' => time() - 600, 'text' => 'Cloudy', 'temp_c' => null,
    'dewpoint_c' => null, 'wind_kmh' => null, 'wind_dir' => null, 'gust_kmh' => null, 'humidity' => null, 'pressure_pa' => null, 'visibility_m' => 16090, 'station' => 'KTTD', 'station_name' => 'Troutdale']]);
put("$root/run/status.json", ['updated_at' => time() - 5, 'phase' => 'complete', 'stats' => ['last_success_at' => time() - 300], 'providers' => ['nws_forecast' => ['name' => 'F', 'interval_min' => 60, 'last_success' => time() - 300]], 'location' => ['city' => 'T', 'timezone' => 'UTC']]);
$out = shell_exec('cd ' . escapeshellarg(__DIR__ . '/../var/www/html/public/situation') . ' && PIRATEBOX_FS_TEST_ROOT=' . escapeshellarg($root) . ' php -d display_errors=1 index.php 2>&1');
t('observation without temperature still shown', str_contains((string) $out, 'Cloudy') && str_contains((string) $out, 'did not report a temperature') && !str_contains((string) $out, 'No recent observation'));
t('observation without temperature: no warnings', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', (string) $out));

rmrf($root);
@mkdir($root, 0700, true);
$out = shell_exec('cd ' . escapeshellarg(__DIR__ . '/../var/www/html/public/situation') . ' && PIRATEBOX_FS_TEST_ROOT=' . escapeshellarg($root) . ' php -d display_errors=1 index.php 2>&1');
t('empty install renders', is_string($out) && !preg_match('/(Warning|Notice|Fatal):/', $out));
t('empty install says no data is not "no alerts"', str_contains((string) $out, 'does <em>not</em> mean there are no warnings'));
rmrf($root);

echo "FieldSync web tests: $pass passed, " . count($fail) . " failed.\n";
foreach ($fail as $f) echo "  - $f\n";
exit($fail ? 1 : 0);
