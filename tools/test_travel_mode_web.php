<?php
declare(strict_types=1);

// Travel Mode and the home location (docs/TRAVEL-MODE-DESIGN.md, "FieldSync
// and the home location"): with Travel Mode on, no public page may show the
// home place names, coordinates, home-area sources or distances from home.
// Invented fixtures only (Testville, Exampleshire); nothing real is read.
// Run: php tools/test_travel_mode_web.php

$root = sys_get_temp_dir() . '/pbtravel-' . getmypid();
putenv("PIRATEBOX_FS_TEST_ROOT=$root");
$WEB = realpath(__DIR__ . '/../var/www/html');

$pass = 0;
$fail = [];
function t(string $label, bool $ok, string $detail = ''): void
{
    global $pass, $fail;
    $ok ? $pass++ : $fail[] = $label . ($detail !== '' ? "  [$detail]" : '');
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

// ------------------------------------------------------------------ fixtures
$now = time();
$loc = ['label' => 'Home', 'profile' => 'home', 'city' => 'Testville', 'county' => 'Fixture County',
        'region' => 'Testland Valley', 'subdivision' => 'XS', 'subdivision_name' => 'Exampleshire',
        'country' => 'US', 'country_name' => 'United States', 'lat' => 45.6789, 'lon' => -122.3456,
        'timezone' => 'America/Los_Angeles'];
$TOKENS = ['Testville', 'Fixture County', 'Testland Valley', 'Exampleshire', '45.68', '-122.35', '45.679', '-122.346',
           'Exampleshire Public Radio', 'Fixture Fire', 'Testville Flood'];
$prov = static fn(string $name, array $extra = []) => ['name' => $name, 'interval_min' => 30, 'last_success' => $now - 600,
    'last_attempt' => $now - 600, 'enabled' => true] + $extra;
$providers = [
    'nws_alerts_local' => $prov('Local weather alerts', ['needs' => ['latlon', 'us'], 'official' => true, 'tier' => 1]),
    'nws_alerts_state' => $prov('Statewide weather alerts', ['needs' => ['us_state'], 'official' => true, 'tier' => 1]),
    'nws_forecast' => $prov('Forecast and current conditions', ['needs' => ['latlon', 'us'], 'official' => true, 'tier' => 2]),
    'usgs_quakes' => $prov('Earthquakes', ['official' => true, 'tier' => 3]),
    'nifc_fires' => $prov('Active wildfire incidents (state)', ['needs' => ['us_state'], 'official' => true, 'tier' => 3]),
    'gdacs' => $prov('Global disaster alerts', ['official' => true, 'tier' => 5]),
    'news_national' => $prov('National news', ['scope' => 'national', 'category' => 'news', 'tier' => 5]),
    'news_state' => $prov('Exampleshire Public Radio', ['scope' => 'state', 'category' => 'news', 'tier' => 5]),
    'news_noscope' => $prov('Testville Gazette', ['category' => 'news', 'tier' => 5]),
    'future_thing' => $prov('A future source', ['tier' => 6]),
];
rmrf($root);
put("$root/sys-status.json", ['time_source' => ['ntp_synchronized' => true, 'rtc_detected' => true]]);
put("$root/run/status.json", ['updated_at' => $now - 5, 'phase' => 'complete', 'uplink' => ['state' => 'internet'],
    'stats' => ['last_success_at' => $now - 600, 'sessions' => 3], 'providers' => $providers, 'location' => $loc,
    'last_session' => ['result' => 'complete', 'results' => array_fill_keys(array_keys($providers), 'updated')]]);
put("$root/state/state.json", ['location' => $loc, 'providers' => []]);
$data = static fn(array $items) => ['location' => $loc, 'fetched_at' => $now - 600, 'items' => $items];
put("$root/state/data/nws_alerts_local.json", $data([['id' => 'L1', 'event' => 'Testville Flood Warning', 'severity' => 'Severe',
    'expires' => $now + 3600, 'scope' => 'local', 'area' => 'Fixture County']]));
put("$root/state/data/nws_alerts_state.json", $data([['id' => 'S1', 'event' => 'Wind Advisory', 'severity' => 'Minor',
    'expires' => $now + 3600, 'scope' => 'state', 'area' => 'Exampleshire coast']]));
put("$root/state/data/nws_forecast.json", $data(['observation' => ['temp_c' => 12, 'text' => 'Fair'], 'meta' => ['near' => 'Testville']]));
put("$root/state/data/usgs_quakes.json", $data([
    ['id' => 'Q1', 'mag' => 3.1, 'place' => '10 km N of Testville', 'published' => $now - 900, 'dist_km' => 12.0, 'lat' => 45.7, 'lon' => -122.3, 'scope' => 'regional'],
    ['id' => 'Q2', 'mag' => 5.6, 'place' => 'Far Ocean Ridge', 'published' => $now - 900, 'dist_km' => 8000.0, 'lat' => -30.0, 'lon' => 170.0, 'scope' => 'global'],
]));
put("$root/state/data/nifc_fires.json", $data([['id' => 'F1', 'title' => 'Fixture Fire', 'acres' => 10, 'contained' => 50,
    'county' => 'Fixture', 'dist_km' => 30.0, 'lat' => 45.5, 'lon' => -122.1, 'scope' => 'state', 'published' => $now - 900]]));
put("$root/state/data/gdacs.json", $data([['id' => 'G1', 'title' => 'Cyclone Faraway', 'level' => 'Orange', 'kind' => 'Cyclone',
    'country' => 'Farland', 'published' => $now - 900, 'lat' => -15.0, 'lon' => 120.0, 'scope' => 'global']]));
put("$root/state/data/news_national.json", $data([['id' => 'N1', 'title' => 'National headline', 'scope' => 'national']]));
put("$root/state/data/news_state.json", $data([['id' => 'N2', 'title' => 'Exampleshire budget passes', 'scope' => 'state']]));
put("$root/state/data/news_noscope.json", $data([['id' => 'N3', 'title' => 'Testville fair opens']]));
put("$root/state/data/future_thing.json", $data([['id' => 'X1', 'title' => 'Something in Testville', 'scope' => 'global']]));

require $WEB . '/includes/fieldsync.php';

// ------------------------------------------------------------------ the data layer
putenv('PIRATEBOX_FS_TEST_TRAVEL=0');
$fs = piratebox_fs_load($now);
t('normal: home location available', ($fs['location']['city'] ?? '') === 'Testville' && empty($fs['travel']));
t('normal: all sources listed', count($fs['providers']) === count($providers));
t('normal: forecast readable', piratebox_fs_data('nws_forecast') !== null);
t('normal: distances kept', (piratebox_fs_data('usgs_quakes')['items'][0]['dist_km'] ?? null) == 12);

putenv('PIRATEBOX_FS_TEST_TRAVEL=1');
$fs = piratebox_fs_load($now);
t('travel: flagged', $fs['travel'] === true);
t('travel: location keeps only the timezone', $fs['location'] === ['hidden' => true, 'timezone' => 'America/Los_Angeles'], json_encode($fs['location']));
t('travel: only location-free sources listed',
    array_keys($fs['providers']) === ['usgs_quakes', 'gdacs', 'news_national'], implode(',', array_keys($fs['providers'])));
t('travel: status/state copies carry no location', !isset($fs['status']['location']) && !isset($fs['state']['location']));
t('travel: raw status providers filtered too', array_keys($fs['status']['providers']) === array_keys($fs['providers']));
t('travel: session results filtered', array_keys($fs['status']['last_session']['results']) === array_keys($fs['providers']));
foreach (['nws_alerts_local', 'nws_alerts_state', 'nws_forecast', 'nifc_fires', 'news_state', 'news_noscope', 'future_thing'] as $id) {
    t("travel: $id not readable", piratebox_fs_data($id) === null);
}
$q = piratebox_fs_data('usgs_quakes');
t('travel: home-area quake dropped, distant one kept', array_column($q['items'], 'id') === ['Q2']);
t('travel: distance from home blanked', array_key_exists('dist_km', $q['items'][0]) && $q['items'][0]['dist_km'] === null);
t('travel: data file location removed', !isset($q['location']) && !isset(piratebox_fs_data('gdacs')['location']));
t('travel: national news kept', (piratebox_fs_data('news_national')['items'][0]['id'] ?? '') === 'N1');
$al = piratebox_fs_alerts($fs);
t('travel: no alerts (and none claimed as "no alerts")', $al['active'] === [] && $al['any_data'] === false);

// ------------------------------------------------------------------ pages, rendered as a visitor would get them
function render(string $file, string $script, array $get, bool $travel): array
{
    global $root;
    $code = '$_SERVER["SCRIPT_NAME"] = ' . var_export($script, true) . '; $_SERVER["REQUEST_METHOD"] = "GET"; $_SERVER["REMOTE_ADDR"] = "10.0.0.50";'
        . ' $_GET = ' . var_export($get, true) . '; chdir(' . var_export(dirname($file), true) . '); include ' . var_export($file, true) . ';';
    // TMPDIR: the Live Display cache goes to the test folder, never the live one.
    $env = ['PIRATEBOX_FS_TEST_ROOT' => $root, 'PIRATEBOX_FS_TEST_TRAVEL' => $travel ? '1' : '0', 'PATH' => getenv('PATH'), 'TMPDIR' => $root];
    $p = proc_open(['php', '-d', 'display_errors=stderr', '-d', 'session.save_path=' . $root, '-r', $code],
        [1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes, null, $env);
    $out = stream_get_contents($pipes[1]);
    $err = stream_get_contents($pipes[2]);
    proc_close($p);
    return [$out, $err];
}
$pages = [
    ['public/situation/index.php', '/situation/index.php', []],
    ['public/situation/index.php', '/situation/index.php', ['scope' => 'state']],
    ['public/situation/index.php', '/situation/index.php', ['scope' => 'local']],
    ['public/index.php', '/index.php', []],
    ['public/display/index.php', '/display/index.php', ['fetch' => 'data']],
    ['public/mesh/index.php', '/mesh/index.php', []],
];
foreach ($pages as [$rel, $script, $get]) {
    $label = $script . ($get ? '?' . http_build_query($get) : '');
    [$out, $err] = render("$WEB/$rel", $script, $get, true);
    $hits = array_values(array_filter($GLOBALS['TOKENS'], static fn($tok) => str_contains($out, $tok)));
    t("travel page $label renders", strlen($out) > 500, substr($err, 0, 200));
    t("travel page $label shows nothing about home", $hits === [], implode(', ', $hits));
    t("travel page $label: no PHP warnings", !preg_match('/(Warning|Fatal|Deprecated)/', $err), substr($err, 0, 300));
}
[$out] = render("$WEB/public/situation/index.php", '/situation/index.php', [], true);
t('travel situation page says local information is hidden, and why', str_contains($out, 'Travel Mode is on') && str_contains($out, 'does <em>not</em> mean there are no warnings'));
t('travel situation page still shows distant hazards', str_contains($out, 'Far Ocean Ridge') && str_contains($out, 'Cyclone Faraway'));
[$out] = render("$WEB/public/index.php", '/index.php', [], true);
t('travel homepage chip says Travel Mode', str_contains($out, 'Travel Mode: local alerts hidden'));
[$out] = render("$WEB/public/display/index.php", '/display/index.php', ['fetch' => 'data'], true);
$d = json_decode($out, true);
t('travel Live Display feed: travel flag, empty location', ($d['meta']['travel'] ?? null) === true
    && array_filter($d['meta']['location'] ?? ['x' => 1], static fn($v) => $v !== null && $v !== '') === []);
t('travel Live Display feed: no sunrise from home coordinates', empty($d['clock']['sun']));
// Normal mode still shows everything (the change hides nothing when Travel Mode is off).
[$out] = render("$WEB/public/situation/index.php", '/situation/index.php', [], false);
t('normal situation page shows the home place and local sources', str_contains($out, 'Testville') && str_contains($out, 'Exampleshire Public Radio'));

rmrf($root);

echo "$pass passed, " . count($fail) . " failed\n";
foreach ($fail as $f) echo "FAIL $f\n";
exit($fail ? 1 : 0);
