<?php
declare(strict_types=1);
// Voyage Computer on the web side (docs/VOYAGE-COMPUTER.md): the real pages on
// PHP's own web server, with temporary files. Looks for anything private at
// each permission level. Run: php tools/test_trip_web.php

$tmp = sys_get_temp_dir() . '/pb-trip-' . getmypid();
mkdir($tmp);
mkdir("$tmp/pol");
mkdir("$tmp/t");
$web = dirname(__DIR__) . '/var/www/html';
$defs = ['PIRATEBOX_ESP32_PUBLIC_FILE' => "$tmp/esp32.json", 'PIRATEBOX_GNSS_PRIVATE_FILE' => "$tmp/private.json", 'PIRATEBOX_GNSS_POLICY_FILE' => "$tmp/pol/policy.json",
    'PIRATEBOX_TRAVEL_UNITS_FILE' => "$tmp/pol/units.json", 'PIRATEBOX_TRIP_REQUEST_FILE' => "$tmp/pol/request.json"];
$pre = '<?php ';
foreach ($defs as $k => $v) {
    define($k, $v);
    $pre .= "define('$k', " . var_export($v, true) . ');';
}
file_put_contents("$tmp/pre.php", $pre . 'if (isset($_SERVER["HTTP_X_TEST_IP"])) $_SERVER["REMOTE_ADDR"] = $_SERVER["HTTP_X_TEST_IP"];');
require_once $web . '/includes/trip.php';

$pass = $fail = 0;
function ok(string $what, bool $cond): void
{
    global $pass, $fail;
    $cond ? $pass++ : $fail++;
    if (!$cond) echo "FAIL: $what\n";
}
$now = time();
$sensor = ['ok' => true, 'state' => 'fix', 'systems' => ['GPS' => ['in_view' => 9, 'tracked' => 8, 'used' => 7, 'cn0_avg' => 35, 'cn0_max' => 44]],
    'in_view' => 9, 'tracked' => 8, 'used' => 7, 'utc' => '2026-12-18T07:00:00Z', 'utc_confirmed' => true, 'pps' => ['state' => 'ok', 'count' => 9, 'interval_us' => 1000000],
    'searching' => ['GPS', 'Galileo'], 'link' => ['baud' => 115200, 'config' => 'ok', 'bad_checksum' => 1, 'malformed' => 0], 'lost_fix_s' => null,
    'dim' => 3, 'quality' => 1, 'hdop' => 0.8, 'pdop' => 1.1, 'err_h_m' => 2.5];

$meter = ['id' => 7, 'kind' => 'trip', 'n' => null, 'started' => $now - 7384, 'ended' => null, 'how' => null, 'paused' => false, 'elapsed' => 7384.0, 'moving' => 6500.0, 'stopped' => 800.0,
    'dist' => 98765.0, 'up' => 1357.0, 'down' => 1246.0, 'top' => 31.77, 'hi' => 1876.0, 'lo' => 432.0, 'profile' => ['step' => 800, 'points' => [[0, 433.5], [50000, 1876.2], [98000, 999.9]]],
    'wh' => 12.34, 'battery_s' => 7384.0, 'external_s' => 0.0, 'provisional' => true, 'env' => ['t' => [18.4, 31.6], 'h' => [22.0, 48.0], 'p' => [811.0, 963.0]], 'mesh' => 17, 'interruptions' => 1];
$put = static function (array $trips = [], ?array $log = null) use ($sensor, $meter, $now): void {
    file_put_contents(PIRATEBOX_ESP32_PUBLIC_FILE, json_encode(['generated_at' => time(), 'connected' => true, 'stale' => false, 'fw_version' => '0.4.1', 'uptime_ms' => 1000,
        'capabilities' => ['gnss'], 'known_capabilities' => ['gnss'], 'sensors' => ['gnss' => $sensor]]));
    $fix = ['lat' => 48.1173456, 'lon' => -11.5166789, 'quality' => 1, 'dim' => 3, 'alt_m' => 1545.4, 'speed_ms' => 5.14, 'course_deg' => 84.4, 'at' => $now, 'used' => 7];
    $file = PIRATEBOX_GNSS_PRIVATE_FILE . '.tmp';
    file_put_contents($file, json_encode(['generated_at' => time(), 'state' => 'fix', 'fix' => $fix, 'last_fix' => $fix, 'sky' => [],
        'trips' => $trips + ['trip' => $meter, 'voyage' => null, 'life' => ['dist' => 543210.0, 'moving' => 40000.0, 'up' => 7531.0, 'down' => 7000.0, 'since' => 1], 'ack' => null, 'saved_at' => $now - 30,
            'now' => ['moving' => true, 'speed_ms' => 21.37, 'course_deg' => 271.2, 'alt_m' => 1234.0, 'alt_by' => 'satellites and pressure'], 'filter' => ['moving' => true, 'jumps' => 3, 'pressure' => true]],
        'trip_log' => $log ?? ['trips' => [['id' => 3, 'ended' => $now - 90000, 'how' => 'ended', 'started' => $now - 99000, 'dist' => 23456.0] + $meter],
            'voyages' => [['id' => 4, 'kind' => 'voyage', 'n' => 5, 'ended' => $now - 50000, 'how' => 'ended', 'started' => $now - 60000, 'dist' => 34567.0] + $meter],
            'records' => ['dist' => ['v' => 98700.0, 't' => 1], 'moving' => ['v' => 9000.0, 't' => 1], 'up' => ['v' => 1400.0, 't' => 1], 'top' => ['v' => 35.5, 't' => 1], 'hi' => ['v' => 2222.0, 't' => 1]]]]));
    rename($file, PIRATEBOX_GNSS_PRIVATE_FILE);
};
$put();

// --- view ------------------------------------------------------------------
$policy = static fn(bool $trip, bool $motion = false, bool $status = true): array => ['status' => $status, 'motion' => $motion, 'trip' => $trip, 'position' => false];
ok('off by default', piratebox_trip_view(piratebox_gnss_policy()) === null && piratebox_trip_display() === null);
ok('not without status', piratebox_trip_view($policy(true, true, false)) === null);
$v = piratebox_trip_view($policy(true));
$motionKeys = ['top', 'avg', 'avg_moving', 'up', 'down', 'hi', 'lo', 'profile', 'pressure'];
$operatorKeys = ['started', 'ended', 'how', 'interruptions'];
ok('distance and time only', $v['meters'][0]['dist'] === 98765.0 && $v['now'] === null && !array_intersect($motionKeys, array_keys($v['meters'][0])) && !array_intersect($operatorKeys, array_keys($v['meters'][0])) && !isset($v['life'], $v['filter']));
$v = piratebox_trip_view($policy(true, true));
ok('with motion', $v['meters'][0]['avg_moving'] === round(98765 / 6500, 2) && count($v['meters'][0]['profile']) === 3 && $v['now']['course_deg'] === 271.0 && !array_intersect($operatorKeys, array_keys($v['meters'][0])));
$t = piratebox_trip_text(['unit' => 'metric'] + $v);
ok('metric ' . $t['trip.dist'], $t['trip.dist'] === '98.8 km' && $t['now.speed'] === '76.9 km/h' && $t['now.alt'] === '1,234 m' && $t['trip.elapsed'] === '2 h 03 min' && $t['now.course'] === '271° west' && $t['trip.coverage'] === '98%');
ok('energy is an estimate ' . $t['trip.energy_per'], $t['trip.energy'] === '≈ 12.3 Wh' && $t['trip.energy_per'] === '≈ 0.12 Wh per km · estimate');
$t = piratebox_trip_text(['unit' => 'imperial'] + $v);
ok('imperial', $t['trip.dist'] === '61.4 mi' && $t['now.speed'] === '47.8 mph' && $t['now.alt'] === '4,049 ft');
$t = piratebox_trip_text(['unit' => 'nautical'] + $v);
ok('nautical', $t['trip.dist'] === '53.3 nmi' && $t['now.speed'] === '41.5 kn' && $t['trip.up'] === '4,452 ft');
$m = piratebox_trip_meter(['battery_s' => 3000.0, 'external_s' => 4384.0] + $meter, true, false);
ok('no cost per km when charged on the way', $m['wh'] === 12.3 && $m['wh_per_km'] === null);
ok('no cost per km over a few metres', piratebox_trip_meter(['dist' => 400.0] + $meter, true, false)['wh_per_km'] === null);
$put(['trip' => null, 'voyage' => ['kind' => 'voyage', 'dist' => 20.0] + $meter, 'now' => null]);
$v = piratebox_trip_view($policy(true, true));
ok('a voyage that has not begun is not shown', $v['meters'] === [] && $v['fix'] === false && $v['now']['speed_ms'] === null);
$put(['now' => ['moving' => false, 'speed_ms' => 0.0, 'course_deg' => null, 'alt_m' => 5.0, 'alt_by' => 'satellites']]);
ok('no course at rest', piratebox_trip_text(piratebox_trip_view($policy(true, true)))['now.course'] === 'Not moving');
foreach (['', '[]', '{"generated_at":' . time() . ',"trips":{"trip":{"kind":"trip","dist":"x","env":5,"profile":[1]},"now":7,"life":3},"trip_log":{"trips":[1,"x"],"records":4}}'] as $junk) {
    file_put_contents(PIRATEBOX_GNSS_PRIVATE_FILE, $junk);
    $v = piratebox_trip_view($policy(true, true), true);
    ok('damaged file ' . strlen($junk), $v === null || ($v['meters'][0]['dist'] === 0.0 && piratebox_trip_log(true, true)['trips'] === [] && piratebox_trip_text($v) !== []));
}
foreach ([['', 'auto'], ['{"unit":"parsec"}', 'auto'], ['{"unit":["metric"]}', 'auto'], ['{"unit":"nautical"}', 'nautical']] as [$raw, $want]) {
    file_put_contents(PIRATEBOX_TRAVEL_UNITS_FILE, $raw);
    ok("units from '$raw'", piratebox_travel_unit_choice() === $want);
}
ok('unknown unit refused', !piratebox_set_travel_unit('parsec') && piratebox_set_travel_unit('metric'));

// --- pages -----------------------------------------------------------------
preg_match('/^open_basedir *= *(\S+)/m', (string) file_get_contents(dirname(__DIR__) . '/etc/php/8.4/fpm/php.ini'), $m);      // as on the real server
$basedir = implode(':', array_merge(array_diff(explode(':', $m[1] ?? ''), ['/tmp', '/run/piratebox-esp32/gnss-private.json']), [$web, $tmp]));
$port = 20000 + (getmypid() + 7000) % 20000;
$srv = proc_open([PHP_BINARY, '-d', "open_basedir=$basedir", '-d', "auto_prepend_file=$tmp/pre.php", '-d', "sys_temp_dir=$tmp/t", '-d', "session.save_path=$tmp/t", '-d', 'display_errors=1',
    '-S', "127.0.0.1:$port", '-t', "$web/public"], [1 => ['file', "$tmp/log", 'w'], 2 => ['file', "$tmp/log", 'w']], $pipes);
register_shutdown_function(static function () use ($tmp, $srv): void {
    proc_terminate($srv);
    foreach (array_merge(glob("$tmp/t/*") ?: [], glob("$tmp/pol/*") ?: [], glob("$tmp/*.*") ?: [], ["$tmp/log"]) as $f) @unlink($f);
    @rmdir("$tmp/t");
    @rmdir("$tmp/pol");
    @rmdir($tmp);
});
$cookie = '';
$get = static function (string $path, ?array $post = null, array $headers = []) use ($port, &$cookie): array {
    $h = array_merge($headers, $cookie !== '' ? ["Cookie: $cookie"] : []);
    if ($post !== null) $h[] = 'Content-Type: application/x-www-form-urlencoded';
    $body = @file_get_contents("http://127.0.0.1:$port$path", false, stream_context_create(['http' => ['ignore_errors' => true, 'timeout' => 60, 'follow_location' => 0,
        'method' => $post === null ? 'GET' : 'POST', 'header' => $h, 'content' => $post === null ? '' : http_build_query($post)]]));
    foreach ($http_response_header ?? [] as $l) if (preg_match('/^Set-Cookie: ([^;]+)/i', $l, $m)) $cookie = $m[1];
    return [(string) $body, implode("\n", $http_response_header ?? [])];
};
for ($i = 0; $i < 50 && @fsockopen('127.0.0.1', $port) === false; $i++) usleep(100000);


$trip = ['98.8 km', '98765', '2 h 03', '7384', '543.2', '543210'];
$motion = ['76.9', '21.37', '1,234', '1876', '1,876', '1357', '31.77', '114.4', '271°', '811 to', '963 hPa', '2,222', '2222', '127.8'];
$operator = ['23.5 km', '23456', (string) ($now - 7384), date('Y-m-d H:i', $now - 7384)];
$place = ['48.11735', '48.1173456', '11.51668', '11.5166789', "48\u{b0}07", '1545', '"az"'];
// A bare number must stand alone: 1876 is not found inside a timestamp.
$find = static fn(string $b, string $s): bool => preg_match('/(?<![\d.,])' . preg_quote($s, '/') . '(?!\d)/', $b, $x, PREG_OFFSET_CAPTURE) === 1;
$has = static fn(string $b, array $list): array => array_values(array_map(static fn($s) => $s . ' in ' . substr($b, max(0, (int) strpos($b, $s) - 40), 80),
    array_filter($list, static fn($s) => $find($b, $s))));
$pages = ['/utility/navigation/', '/utility/navigation/?fetch=1', '/utility/navigation/?fetch=trip', '/display/?fetch=data', '/utility/captains-log/', '/utility/', '/'];
ok('the search finds a bare number', $has('a"dist":98765,"x":5.14', ['98765']) !== [] && $has('1797598765123', ['98765']) === []);
$levels = [[$policy(false), array_merge($trip, $motion, $operator, $place)], [$policy(false, true), array_merge($trip, ['31.77', '1357', '1876', '2222'], $operator, $place)],
    [$policy(true), array_merge($motion, $operator, $place)], [$policy(true, true), array_merge($operator, $place)], [$policy(true, true, false), array_merge($trip, $motion, $operator, $place)]];
foreach ($levels as $i => [$pol, $never]) {
    piratebox_gnss_set_policy($pol);
    foreach (glob("$tmp/t/piratebox-display-*") ?: [] as $f) unlink($f);
    $put();
    foreach ($pages as $path) {
        [$b, $head] = $get($path);
        ok("level $i $path answers", str_contains($head, ' 200 '));
        ok("level $i $path keeps quiet about " . json_encode($has($b, $never)), $has($b, $never) === []);
        ok("level $i $path no PHP errors " . (preg_match('~(Warning|Notice|Fatal error|Deprecated)</b>.{0,200}~s', $b, $e) ? $e[0] : ''), !preg_match('~(Warning|Notice|Fatal error|Deprecated)</b>~', $b));
    }
}
piratebox_gnss_set_policy($policy(true));
[$b] = $get('/utility/navigation/');
ok('section shown', str_contains($b, 'Voyage Computer') && str_contains($b, '98.8 km') && str_contains($b, 'Satellites used') && !str_contains($b, 'Elevation') && !str_contains($b, 'id="trip-dial"'));
piratebox_gnss_set_policy($policy(true, true));
[$b] = $get('/utility/navigation/');
ok('instruments shown, once', str_contains($b, 'trip-dial') && str_contains($b, '76.9 km/h') && !str_contains($b, 'gnss-motion') && str_contains($b, 'Signal, average'));
[$b] = $get('/utility/captains-log/');
ok('travels in the log', str_contains($b, 'Travels') && str_contains($b, '543.2 km') && str_contains($b, 'Highest point travelled'));
piratebox_gnss_set_policy($policy(false));
[$b] = $get('/utility/captains-log/');
ok('not in the log when private', !str_contains($b, 'Travels'));

// --- operator --------------------------------------------------------------
[$b] = $get('/admin/gnss.php');
ok('operator sees everything' . json_encode($has($b, ['98.8 km', '76.9 km/h', '23.5 km', 'Voyage 5', '2,222 m', 'End and save'])), count($has($b, ['98.8 km', '76.9 km/h', '23.5 km', 'Voyage 5', '2,222 m', 'End and save'])) === 6);
ok('operator position unharmed', str_contains($b, '48.11735, -11.51668'));
ok('admin: no PHP errors ' . (preg_match('~(Warning|Notice|Fatal error|Deprecated)</b>.{0,300}~s', $b, $e) ? $e[0] : ''), !isset($e[0]));
[$w] = $get('/admin/gnss.php', null, ['X-Test-IP: 10.0.0.42']);
ok('over open Wi-Fi: controls, no figures' . json_encode($has($w, array_merge($trip, $motion, $operator, $place))), str_contains($w, 'End and save') && !str_contains($w, 'Delete the trip') && $has($w, array_merge($trip, $motion, $operator, $place)) === []);
[$w] = $get('/admin/gnss.php?fetch=trip', null, ['X-Test-IP: 10.0.0.42']);
ok('nor in the feed', $w === '{"off":true}');
preg_match('/name="csrf_token" value="([0-9a-f]+)"/', $b, $mm);
$tok = $mm[1] ?? '';
[, $head] = $get('/admin/gnss.php', ['csrf_token' => 'bad', 'trip_action' => 'start']);
ok('CSRF enforced', str_contains($head, ' 403 ') && !is_file(PIRATEBOX_TRIP_REQUEST_FILE));
[, $head] = $get('/admin/gnss.php', ['csrf_token' => $tok, 'trip_action' => 'reset']);
[$b] = $get('/admin/gnss.php');
ok('reset needs the tick', str_contains($head, ' 303 ') && str_contains($b, 'tick the box') && !is_file(PIRATEBOX_TRIP_REQUEST_FILE));
[, $head] = $get('/admin/gnss.php', ['csrf_token' => $tok, 'trip_action' => 'clear', 'sure' => 1], ['X-Test-IP: 10.0.0.42']);
ok('no deleting over open Wi-Fi', !is_file(PIRATEBOX_TRIP_REQUEST_FILE));
[, $head] = $get('/admin/gnss.php', ['csrf_token' => $tok, 'trip_action' => 'rm']);
ok('unknown action', !is_file(PIRATEBOX_TRIP_REQUEST_FILE));
$get('/admin/gnss.php', ['csrf_token' => $tok, 'unit' => 'nautical']);
[$b] = $get('/admin/gnss.php');
ok('units saved', str_contains($b, '53.3 nmi'));
// the supervisor, answering
$helper = proc_open([PHP_BINARY, '-r', '$r=$argv[1];$p=$argv[2];for($i=0;$i<100;$i++){usleep(50000);clearstatcache();if(!is_file($r))continue;$q=json_decode(file_get_contents($r),true);$d=json_decode(file_get_contents($p),true);'
    . '$d["trips"]["ack"]=["id"=>$q["id"],"ok"=>true,"text"=>"Trip paused."];file_put_contents("$p.t",json_encode($d));rename("$p.t",$p);exit;}', PIRATEBOX_TRIP_REQUEST_FILE, PIRATEBOX_GNSS_PRIVATE_FILE], [], $x);
$get('/admin/gnss.php', ['csrf_token' => $tok, 'trip_action' => 'pause']);
proc_close($helper);
[$b] = $get('/admin/gnss.php');
$q = json_decode(file_get_contents(PIRATEBOX_TRIP_REQUEST_FILE), true);
ok('command carried out', str_contains($b, 'Trip paused.') && $q['action'] === 'pause' && preg_match('/^[0-9a-f]{16}$/', $q['id']) === 1 && abs($q['at'] - time()) < 10);
[$b] = $get('/admin/gnss.php');
ok('said once', !str_contains($b, 'Trip paused.'));
[$done, $text] = piratebox_trip_command('end', 0.3);
ok('no supervisor: says so', !$done && str_contains($text, 'No answer'));

echo "$pass passed, $fail failed\n";
exit($fail ? 1 : 0);
