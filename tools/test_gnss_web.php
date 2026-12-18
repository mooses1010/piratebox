<?php
declare(strict_types=1);
// GNSS on the web side (docs/GNSS-DESIGN.md). Serves the real pages from
// PHP's own web server against a temporary export, private file and policy,
// and looks for the position in everything a visitor can fetch.
// Run: php tools/test_gnss_web.php

$tmp = sys_get_temp_dir() . '/pb-gnss-' . getmypid();
mkdir($tmp);
mkdir($tmp . '/pol');
define('PIRATEBOX_ESP32_PUBLIC_FILE', $tmp . '/esp32.json');
define('PIRATEBOX_GNSS_PRIVATE_FILE', $tmp . '/private.json');
define('PIRATEBOX_GNSS_POLICY_FILE', $tmp . '/pol/policy.json');
$web = dirname(__DIR__) . '/var/www/html';
require_once $web . '/includes/gnss.php';
require_once $web . '/includes/capability_state.php';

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
$fix = ['lat' => 48.1173456, 'lon' => -11.5166789, 'quality' => 1, 'dim' => 3, 'alt_m' => 1545.4, 'speed_ms' => 5.14, 'course_deg' => 84.4, 'at' => $now, 'used' => 7];
$put = static function (array $sensorOver = [], array $privOver = [], array $exportOver = []) use ($now, $sensor, $fix): void {
    $s = $sensorOver + $sensor;
    file_put_contents(PIRATEBOX_ESP32_PUBLIC_FILE, json_encode($exportOver + ['generated_at' => time(), 'connected' => true, 'stale' => false, 'fw_version' => '0.4.0',
        'uptime_ms' => 1000, 'capabilities' => ['gnss'], 'known_capabilities' => ['gnss'], 'sensors' => ['gnss' => $s]]));
    file_put_contents(PIRATEBOX_GNSS_PRIVATE_FILE, json_encode($privOver + ['generated_at' => time(), 'state' => $s['state'], 'fix' => $fix, 'last_fix' => $fix,
        'sky' => [['GPS', 5, 72, 271, 42, true], ['GPS', 6, null, null, 0, false]], 'odometer' => ['run' => 1, 'metres' => 77123, 'climb_m' => 88]]));
};
$put();

// --- filter ----------------------------------------------------------------
ok('default policy is status only', piratebox_gnss_policy() === ['status' => true, 'motion' => false, 'trip' => false, 'position' => false]);
foreach (['', '{', '[]', '{"position":1,"motion":"true"}', '{"position":"yes"}'] as $bad) {
    file_put_contents(PIRATEBOX_GNSS_POLICY_FILE, $bad);
    ok("damaged policy '$bad' stays private", piratebox_gnss_policy() === PIRATEBOX_GNSS_DEFAULT_POLICY);
}
unlink(PIRATEBOX_GNSS_POLICY_FILE);
$v = piratebox_gnss_view(piratebox_gnss_policy());
ok('status view has no position keys at all', !array_intersect(['position', 'last_fix', 'sky', 'private_readable'], array_keys($v)) && $v['motion'] === null);
ok('status view is useful', $v['state_text'] === '3D satellite fix' && $v['used'] === 7 && $v['systems'][0]['cn0_max'] === 44 && $v['pps'] === 'ok');
$v = piratebox_gnss_view(['status' => true, 'motion' => true, 'trip' => false, 'position' => false]);
ok('motion without position', $v['motion']['course_name'] === 'east' && $v['motion']['alt_m'] === 1545.0 && !isset($v['sky']));
$op = piratebox_gnss_view(PIRATEBOX_GNSS_OPERATOR);
ok('operator sees everything', $op['position']['text'] === '48.11735, -11.51668' && count($op['sky']) === 2 && $op['last_fix'] === null);
$t = piratebox_gnss_text($op);
ok('speed units', $t['speed'] === '18.5 km/h · 11.5 mph · 10.0 kn');
ok('altitude units', $t['alt'] === '1,545 m (5,069 ft)');
ok('course is named', $t['course'] === '084° (east)');
ok('dms', piratebox_gnss_dms(48.1173, 'N', 'S') === '48°07\'02.3" N' && piratebox_gnss_dms(-0.99999999, 'N', 'S') === '1°00\'00.0" S');
ok('compass wraps', piratebox_gnss_compass(359.0) === 'north' && piratebox_gnss_compass(337.4) === 'north-west' && piratebox_gnss_compass(0.0) === 'north');

// --- states ------------------------------------------------------------------
foreach ([
    [['state' => 'acquiring', 'tracked' => 0, 'in_view' => 0, 'systems' => []], ['fix' => null], [], 'acquiring', 'normal indoors'],
    [['state' => 'stale', 'lost_fix_s' => 60], ['fix' => null], [], 'stale', 'recover by itself'],
    [['state' => 'disconnected'], ['fix' => null], [], 'disconnected', 'unplugged'],
    [['state' => 'invalid'], ['fix' => null], [], 'invalid', 'not valid'],
    [[], [], ['connected' => false], 'offline', 'supervisor'],
    [[], [], ['stale' => true], 'offline', 'supervisor'],
    [[], [], ['generated_at' => $now - 600], 'offline', 'supervisor'],
] as [$s, $p, $e, $want, $hint]) {
    $put($s, $p, $e);
    $v = piratebox_gnss_view(PIRATEBOX_GNSS_OPERATOR);
    ok("state $want", $v['state'] === $want && str_contains($v['hint'], $hint));
    ok("$want: no current position, speed or used count", $v['position'] === null && $v['motion'] === null && $v['used'] === 0 && $v['accuracy_m'] === null);
    ok("$want: last position kept for the operator", $v['last_fix']['lat'] === 48.11735);
}
$put([], ['generated_at' => $now - 600]);
ok('an old private file is not a current position', piratebox_gnss_view(PIRATEBOX_GNSS_OPERATOR)['position'] === null);
$put([], ['fix' => ['lat' => 'x', 'lon' => 1], 'sky' => ['junk', [1, 2]]]);
$v = piratebox_gnss_view(PIRATEBOX_GNSS_OPERATOR);
ok('damaged private file', $v['position'] === null && $v['sky'] === []);
file_put_contents(PIRATEBOX_ESP32_PUBLIC_FILE, json_encode(['generated_at' => $now, 'connected' => true, 'capabilities' => [], 'sensors' => []]));
ok('no receiver: not installed', piratebox_gnss_view(PIRATEBOX_GNSS_OPERATOR)['installed'] === false);

// --- every page, over HTTP --------------------------------------------------
file_put_contents("$tmp/pre.php", '<?php define("PIRATEBOX_ESP32_PUBLIC_FILE", ' . var_export(PIRATEBOX_ESP32_PUBLIC_FILE, true) . ');define("PIRATEBOX_GNSS_PRIVATE_FILE", '
    . var_export(PIRATEBOX_GNSS_PRIVATE_FILE, true) . ');define("PIRATEBOX_GNSS_POLICY_FILE", ' . var_export(PIRATEBOX_GNSS_POLICY_FILE, true)
    . ');if (isset($_SERVER["HTTP_X_TEST_IP"])) $_SERVER["REMOTE_ADDR"] = $_SERVER["HTTP_X_TEST_IP"];');
mkdir("$tmp/t");
$port = 20000 + getmypid() % 20000;
// Same file restrictions as the real server (2026-12-18: the live page could not
// open the private file because only open_basedir, not its mode, was in the way).
preg_match('/^open_basedir *= *(\S+)/m', (string) file_get_contents(dirname(__DIR__) . '/etc/php/8.4/fpm/php.ini'), $m);
$allowed = explode(':', $m[1] ?? '');
ok('php.ini lets the web server open the private file, not its folder', in_array('/run/piratebox-esp32/gnss-private.json', $allowed, true) && !in_array('/run/piratebox-esp32', $allowed, true));
$basedir = implode(':', array_merge(array_diff($allowed, ['/tmp', '/run/piratebox-esp32/gnss-private.json']),
    [$web, "$tmp/t", "$tmp/pre.php", PIRATEBOX_ESP32_PUBLIC_FILE, PIRATEBOX_GNSS_PRIVATE_FILE, dirname(PIRATEBOX_GNSS_POLICY_FILE)]));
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

$put();
$secrets = ['48.11', '11.51', "48\u{b0}07", '1545', '1,545', '5,069', '5.14', '77123', '"sky"', '"az"'];
$leaks = static fn(string $body): array => array_values(array_filter($secrets, static fn($s) => str_contains($body, (string) $s)));
$public = ['/utility/navigation/', '/utility/navigation/?fetch=1', '/display/?fetch=data', '/display/', '/utility/', '/utility/about/', '/utility/environment/?fetch=1',
    '/utility/captains-log/', '/utility/status/', '/'];
foreach ($public as $path) {
    [$b, $head] = $get($path);
    ok("$path answers", str_contains($head, ' 200 ') && strlen($b) > 50);
    ok("$path: private by default" . json_encode($leaks($b)), $leaks($b) === []);
    ok("$path: no PHP errors " . (preg_match('~(Warning|Notice|Fatal error|Deprecated)</b>.{0,200}~s', $b, $e) ? $e[0] : ''), !preg_match('~(Warning|Notice|Fatal error|Deprecated)</b>~', $b));
}
[$b, $head] = $get('/utility/navigation/');
ok('status page works', str_contains($b, '3D satellite fix') && str_contains($b, 'stays private') && !str_contains($b, 'gnss-map') && str_contains($head, 'no-store'));
[$b] = $get('/display/?fetch=data');
$d = json_decode($b, true);
ok('Live Display has the receiver', ($d['gnss']['state'] ?? null) === 'fix' && $d['gnss']['motion'] === null);

// operator page
[$b] = $get('/admin/gnss.php');
ok('no permission warning', !str_contains($b, 'cannot be read by the web server'));
ok('operator sees the position', str_contains($b, '48.11735, -11.51668') && str_contains($b, 'gnss-map') && str_contains($b, 'gnss-sky'));
[$w, ] = $get('/admin/gnss.php', null, ['X-Test-IP: 10.0.0.42']);
ok('not over open visitor Wi-Fi' . json_encode($leaks($w)), $leaks($w) === [] && str_contains($w, 'not over the open visitor Wi-Fi'));
[$w] = $get('/admin/gnss.php?fetch=1', null, ['X-Test-IP: 10.0.0.42']);
ok('nor in its feed', $leaks($w) === [] && str_contains($w, '"state":"fix"'));
preg_match('/name="csrf_token" value="([0-9a-f]+)"/', $b, $m);
$tok = $m[1] ?? '';
[, $head] = $get('/admin/gnss.php', ['csrf_token' => 'bad', 'status' => 1, 'position' => 1, 'confirm' => 1]);
ok('CSRF enforced', str_contains($head, ' 403 ') && !is_file(PIRATEBOX_GNSS_POLICY_FILE));
[$b] = $get('/admin/gnss.php', ['csrf_token' => $tok, 'status' => 1, 'position' => 1]);
ok('position needs the confirmation', str_contains($b, 'Not changed') && !is_file(PIRATEBOX_GNSS_POLICY_FILE));
$get('/admin/gnss.php', ['csrf_token' => $tok, 'position' => 1, 'confirm' => 1]);
ok('position needs status', !is_file(PIRATEBOX_GNSS_POLICY_FILE));

$get('/admin/gnss.php', ['csrf_token' => $tok, 'status' => 1, 'motion' => 1]);
ok('motion alone', piratebox_gnss_policy() === ['status' => true, 'motion' => true, 'trip' => false, 'position' => false]);
[$b] = $get('/utility/navigation/?fetch=1');
ok('motion shown, position not', str_contains($b, '"course_name":"east"') && !array_intersect($leaks($b), ['48.11', '11.51', '"sky"', '"az"']));
[$b] = $get('/display/?fetch=data');
ok('Live Display cache dropped on a policy change', json_decode($b, true)['gnss']['motion']['alt_m'] == 1545);

$get('/admin/gnss.php', ['csrf_token' => $tok, 'status' => 1, 'position' => 1, 'confirm' => 1]);
[$b] = $get('/utility/navigation/');
ok('position public once confirmed', str_contains($b, '48.11735, -11.51668') && !str_contains($b, 'stays private'));
[$b] = $get('/display/?fetch=data');
ok('Live Display never has it, even then' . json_encode($leaks($b)), $leaks($b) === []);
$get('/admin/gnss.php', ['csrf_token' => $tok]);
[$b] = $get('/utility/navigation/');
[$j] = $get('/utility/navigation/?fetch=1');
[$l] = $get('/display/?fetch=data');
ok('everything off', str_contains($b, 'private on this PirateBox') && !str_contains($j, 'state') && $leaks($b . $j . $l) === [] && !isset(json_decode($l, true)['gnss']['state']));
$cached = implode('', array_map(static fn($f) => str_starts_with(basename($f), 'sess_') ? '' : file_get_contents($f), glob("$tmp/t/*") ?: []));
ok('no cached file holds it', $leaks($cached) === []);
ok('policy file holds only switches', json_decode(file_get_contents(PIRATEBOX_GNSS_POLICY_FILE), true) === ['status' => false, 'motion' => false, 'trip' => false, 'position' => false]);

// --- admin table ---------------------------------------------------------------
foreach ([[[], 'AVAILABLE'], [['state' => 'acquiring'], 'AVAILABLE'], [['ok' => false, 'state' => 'disconnected', 'err' => 'disconnected'], 'DEGRADED']] as [$s, $want]) {
    $put($s);
    $row = piratebox_get_capability_state()['gnss_receiver'] ?? [];
    ok("capability table $want (" . ($row['state'] ?? 'missing') . ')', ($row['state'] ?? '') === $want && $leaks(json_encode($row)) === []);
}
echo "$pass passed, $fail failed\n";
exit($fail ? 1 : 0);
