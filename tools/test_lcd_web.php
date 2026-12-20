<?php
declare(strict_types=1);
// The optional 20x4 LCD on the admin site (docs/LCD-20X4.md): the same rules for
// settings in PHP and Python, the real page over HTTP, and the preview through a
// real socket. Temporary files only; no I2C bus.
// Run: php tools/test_lcd_web.php

$repo = dirname(__DIR__);
$web = "$repo/var/www/html";
$tmp = sys_get_temp_dir() . '/pb-lcd-' . getmypid();
mkdir($tmp);
mkdir("$tmp/d");
mkdir("$tmp/t");
define('PIRATEBOX_LCD_FILE', "$tmp/d/lcd.json");
define('PIRATEBOX_LCD_SOCKET', "$tmp/lcd.sock");
define('PIRATEBOX_LCD_HEART', "$tmp/d/lcd-heart.json");
require_once "$web/includes/lcd.php";
$pass = $fail = 0;
function ok(string $what, bool $cond): void
{
    global $pass, $fail;
    $cond ? $pass++ : $fail++;
    if (!$cond) echo "FAIL: $what\n";
}
$py = static function (string $code, string $in = '') use ($repo): string {
    $p = proc_open(['python3', '-c', "import sys,json\nsys.path.insert(0,'$repo')\nimport piratebox_lcd as l\n" . $code], [['pipe', 'r'], ['pipe', 'w']], $io);
    fwrite($io[0], $in);
    fclose($io[0]);
    $out = stream_get_contents($io[1]);
    proc_close($p);
    return (string) $out;
};

// --- PHP and Python agree ------------------------------------------------------
$cases = [[], ['enabled' => true], ['enabled' => 1, 'seconds' => '9', 'mode' => 'x'], ['pages' => []], ['pages' => ['time', 'time', 'nope', 4, 'power']],
    ['seconds' => 3], ['seconds' => 120, 'durations' => ['time' => 30, 'power' => 500, 'zz' => 9]], ['night' => true, 'night_from' => '24:00', 'night_to' => "06:30"],
    ['night_to' => "06:30\n"], ['heart' => 'rare', 'backlight' => 'off', 'motion' => 'visitors', 'stealth' => true, 'saver' => false, 'page' => 'mesh', 'personality' => 'no'],
    ['saver' => false, 'saver_5v' => true, 'hold_5v' => 300], ['saver_5v' => false, 'hold_5v' => 9], ['hold_5v' => 1801], ['hold_5v' => '60'],
    ['uv_mode' => 'strict', 'saver_5v' => false], ['uv_mode' => 'x', 'saver_5v' => false], ['uv_mode' => ['off'], 'sustain_5v' => 5], ['uv_mode' => 'off', 'sustain_5v' => 121], ['sustain_5v' => '30', 'saver_5v' => true],
    ['flair' => 'max', 'fl_still' => 1, 'fl_often' => 'always', 'fl_speed' => 'fast', 'flair_at' => 'ab12'], ['flair' => 3, 'fl_turns' => false, 'flair_at' => "ab\n"],
    ['mode' => ['auto'], 'page' => null, 'pages' => 'time', 'durations' => 'x'], PIRATEBOX_LCD_DEFAULTS];
$there = json_decode($py('print(json.dumps([l.settings(c) for c in json.load(sys.stdin)]))', json_encode($cases)), true);
foreach ($cases as $i => $c) {
    $here = piratebox_lcd_clean($c);
    $other = $there[$i];
    ksort($here);
    ksort($other);
    ok("settings case $i: " . json_encode([$here, $other]), $here == $other);
}
ok('the same pages', json_decode($py('print(json.dumps({k:t for k,(t,_) in l.pages.PAGES.items()}))'), true) === PIRATEBOX_LCD_PAGES);
ok('off by default', piratebox_lcd_settings()['enabled'] === false);
file_put_contents(PIRATEBOX_LCD_FILE, '{broken');
ok('damaged file means off', piratebox_lcd_settings()['enabled'] === false);

$dark = static fn(array $r): string => piratebox_lcd_dark($r, 1000.0);
ok('light on: nothing said', $dark(['dark_because' => null, 'light_at' => null]) === '' && $dark([]) === '');
ok('why it is off, and for how long', str_contains($dark(['dark_because' => '5 V supply was low', 'light_at' => 1041.2]), '5 V supply was low. On again in about 42 s')
    && str_contains($dark(['dark_because' => '5 V supply was low', 'light_at' => 990]), 'in a moment') && $dark(['dark_because' => 'night hours']) === 'Backlight off: night hours.');

// --- over HTTP -----------------------------------------------------------------
// The socket answers with the real program, one process per question, as systemd does.
$sock = proc_open(['python3', '-c', <<<PY
import os, socket, subprocess, sys
# this box's own LCD, if it has one, stays out of it
RUN = "import sys; sys.path.insert(0, sys.argv[1]); import piratebox_lcd as l; l.HARDWARE, l.STATE = sys.argv[2:4]; l.main(['answer'])"
s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(4)
while True:
    c, _ = s.accept()
    subprocess.run([sys.executable, "-c", RUN, *sys.argv[2:5]], stdin=c, stdout=c); c.close()
PY, PIRATEBOX_LCD_SOCKET, $repo, "$tmp/d/lcd.conf", "$tmp/d/state.json"], [], $x);
file_put_contents("$tmp/pre.php", '<?php define("PIRATEBOX_LCD_FILE", ' . var_export(PIRATEBOX_LCD_FILE, true) . ');define("PIRATEBOX_LCD_HEART", ' . var_export(PIRATEBOX_LCD_HEART, true) . ');define("PIRATEBOX_LCD_SOCKET", (string) (isset($_SERVER["HTTP_X_NO_SOCKET"]) ? "/nowhere" : '
    . var_export(PIRATEBOX_LCD_SOCKET, true) . '));if (isset($_SERVER["HTTP_X_TEST_IP"])) $_SERVER["REMOTE_ADDR"] = $_SERVER["HTTP_X_TEST_IP"];');
$ini = (string) file_get_contents("$repo/etc/php/8.4/fpm/php.ini");
preg_match('/^open_basedir *= *(\S+)/m', $ini, $m);
preg_match('/^disable_functions *= *(\S+)/m', $ini, $f);
$port = 20000 + getmypid() % 20000;
// The real server's restrictions: the socket itself must not need an open_basedir entry.
$srv = proc_open([PHP_BINARY, '-d', 'open_basedir=' . implode(':', array_merge(array_diff(explode(':', $m[1]), ['/tmp']), [$web, "$tmp/t", "$tmp/d", "$tmp/pre.php"])),
    '-d', "disable_functions=$f[1]", '-d', "auto_prepend_file=$tmp/pre.php", '-d', "sys_temp_dir=$tmp/t", '-d', "session.save_path=$tmp/t", '-d', 'display_errors=1',
    '-S', "127.0.0.1:$port", '-t', "$web/public"], [1 => ['file', "$tmp/log", 'w'], 2 => ['file', "$tmp/log", 'w']], $pipes);
register_shutdown_function(static function () use ($tmp, $srv, $sock): void {
    proc_terminate($srv);
    proc_terminate($sock);
    foreach (array_merge(glob("$tmp/t/*") ?: [], glob("$tmp/d/*") ?: [], glob("$tmp/*.*") ?: [], ["$tmp/log"]) as $f) @unlink($f);
    foreach (["$tmp/t", "$tmp/d", $tmp] as $d) @rmdir($d);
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
for ($i = 0; $i < 50 && (@fsockopen('127.0.0.1', $port) === false || !file_exists(PIRATEBOX_LCD_SOCKET)); $i++) usleep(100000);

[$b, $head] = $get('/admin/lcd.php');
ok('page answers, not cached', str_contains($head, ' 200 ') && str_contains($head, 'no-store'));
ok('no PHP errors', !preg_match('~(Warning|Notice|Fatal error|Deprecated)</b>~', $b));
ok('says that no LCD is approved', str_contains($b, 'No LCD is approved'));
ok('every page is offered', count(array_filter(array_keys(PIRATEBOX_LCD_PAGES), static fn($p) => str_contains($b, "name=\"p[$p][on]\""))) === 13);
[$b] = $get('/admin/lcd.php', null, ['X-No-Socket: 1']);
ok('without the software: a plain explanation, the form still works', str_contains($b, 'not installed') && str_contains($b, 'name="enabled"') && !str_contains($b, '</b>:'));
[$b] = $get('/admin/lcd.php?fetch=preview&what=heart&data=home', null, ['X-No-Socket: 1']);
ok('preview without the software says so', json_decode($b, true)['ok'] === false);

foreach ([['heart', 'home', 37], ['power', 'voyage', 2], ['rotation', 'emergency', 4]] as [$what, $data, $n]) {
    [$b, $head] = $get("/admin/lcd.php?fetch=preview&what=$what&data=$data");
    $d = json_decode($b, true);
    ok("preview $what: " . substr($b, 0, 80), ($d['ok'] ?? false) && $d['demo'] && count($d['steps']) >= $n && count($d['steps'][0]['p']['cells']) === 80 && str_contains($head, 'application/json'));
}
[$b] = $get('/admin/lcd.php?fetch=preview&what=navigation&data=live', null, ['X-Test-IP: 10.0.0.42']);
$d = json_decode($b, true);
$cells = implode('', array_map('chr', $d['steps'][0]['p']['cells']));
ok('speed is not given to the open visitor Wi-Fi: ' . $cells, $d['ok'] && !preg_match('/\d+ (mph|km|kn)/', $cells) && !str_contains($cells, 'Course'));
[$b] = $get('/admin/lcd.php?fetch=preview&what[]=x&data=../../etc');
ok('odd questions are refused', json_decode($b, true)['ok'] === false);

[$b] = $get('/admin/lcd.php');
preg_match('/name="csrf_token" value="([0-9a-f]+)"/', $b, $m);
@unlink(PIRATEBOX_LCD_FILE);
[, $head] = $get('/admin/lcd.php', ['csrf_token' => 'bad', 'enabled' => 1]);
ok('CSRF', str_contains($head, ' 403 ') && !file_exists(PIRATEBOX_LCD_FILE));
[, $head] = $get('/admin/lcd.php', ['csrf_token' => $m[1], 'enabled' => 1, 'mode' => 'auto', 'page' => 'time', 'seconds' => '12', 'heart' => 'rare', 'backlight' => 'auto',
    'motion' => 'hide', 'uv_mode' => 'strict', 'sustain_5v' => '30', 'hold_5v' => '1200', 'night' => 1, 'night_from' => '21:30', 'night_to' => '06:00',
    'p' => ['time' => ['on' => 1, 'order' => 2, 'seconds' => '30'], 'mesh' => ['on' => 1, 'order' => 1, 'seconds' => ''], 'power' => ['order' => 3]]]);
$s = piratebox_lcd_settings();
ok('saved, then redirected', str_contains($head, ' 303 ') && $s['enabled'] && $s['pages'] === ['mesh', 'time'] && $s['durations'] === ['time' => 30] && $s['seconds'] === 12
    && $s['night'] && $s['night_from'] === '21:30' && $s['heart'] === 'rare' && $s['motion'] === 'hide' && !$s['personality'] && !$s['stealth']);
ok('low battery and 5 V are separate choices', !$s['saver'] && $s['uv_mode'] === 'strict' && $s['sustain_5v'] === 30 && $s['hold_5v'] === 1200);
$kept = static fn(): mixed => json_decode((string) file_get_contents(PIRATEBOX_LCD_FILE), true)['saver_5v'];
ok('the program before the modes would still understand it', $kept() === true);
ok('the LCD program reads the same', json_decode($py('print(json.dumps(l.settings(json.load(open(sys.stdin.read())))))', PIRATEBOX_LCD_FILE), true) == $s);
[$b] = $get('/admin/lcd.php');
ok('shown as saved', str_contains($b, 'Saved.') && str_contains($b, 'value="21:30"') && strpos($b, 'name="p[mesh][on]"') < strpos($b, 'name="p[time][on]"'));
ok('no heart button without a running LCD', !str_contains($b, 'name="heart_now"'));
$before = file_get_contents(PIRATEBOX_LCD_FILE);
$get('/admin/lcd.php', ['csrf_token' => 'bad', 'heart_now' => 1]);
ok('the heart needs the token too', !file_exists(PIRATEBOX_LCD_HEART));
$get('/admin/lcd.php', ['csrf_token' => $m[1], 'heart_now' => 1]);
ok('the heart is asked for, settings stay', abs((json_decode((string) @file_get_contents(PIRATEBOX_LCD_HEART), true)['at'] ?? 0) - time()) < 5
    && file_get_contents(PIRATEBOX_LCD_FILE) === $before);
file_put_contents("$tmp/d/lcd.conf", "approved=yes\n");
file_put_contents("$tmp/d/state.json", json_encode(['at' => time(), 'state' => 'showing', 'page' => 'time', 'dark_because' => '5 V supply was low', 'light_at' => time() + 30,
    'error' => null, 'errors' => 0, 'connects' => 1, 'retry_in_s' => null]));
[$live] = $get('/admin/lcd.php');
ok('a running LCD: heart button, why it is dark, when it returns', str_contains($live, 'name="heart_now"')
    && preg_match('/Backlight off: 5 V supply was low. On again in about (2\d|30) s/', $live) === 1 && !str_contains($live, '</b>:'));
ok('both light protections on the page', str_contains($live, 'name="saver"') && str_contains($live, 'name="uv_mode"') && str_contains($live, 'value="strict" selected') && str_contains($live, 'name="sustain_5v"') && str_contains($live, 'name="hold_5v"'));
ok('no Flair note before something was chosen on the box', !str_contains($live, 'Changed in the onboard menu'));
ok('one animation can be asked for', str_contains($live, 'name="show_now"') && !str_contains($b, 'name="show_now"'));
$get('/admin/lcd.php', ['csrf_token' => 'bad', 'show_now' => 'kraken']);
ok('not without the token', !isset(json_decode((string) file_get_contents(PIRATEBOX_LCD_HEART), true)['show']));
$get('/admin/lcd.php', ['csrf_token' => $m[1], 'show_now' => 'kraken']);
ok('asked for by name', json_decode((string) file_get_contents(PIRATEBOX_LCD_HEART), true)['show'] === 'kraken');
$get('/admin/lcd.php', ['csrf_token' => $m[1], 'show_now' => '../../x']);
ok('only names', json_decode((string) file_get_contents(PIRATEBOX_LCD_HEART), true)['show'] === 'kraken');
$sup = static fn(array $p): string => implode(' | ', piratebox_lcd_supply(['supply' => $p]));
$p = ['mode' => 'adaptive', 'source' => 'kernel', 'low' => false, 'low_s' => null, 'acting' => false, 'why' => null, 'last_why' => 'low for 12 seconds without a break', 'dips' => 17, 'tolerated' => 16,
    'interventions' => 1, 'longest_s' => 26, 'low_total_s' => 90, 'usb_away' => 0, 'watched_s' => 90000];
ok('supply: figures', str_contains($sup($p), 'not low. | Protection is not stepping in. | Watched for 25 h') && str_contains($sup($p), '17 dips, 16 of them tolerated. Protection stepped in 1 time(s), last because: low for 12'));
ok('supply: acting, and why', str_contains($sup(['low' => true, 'low_s' => 14, 'acting' => true, 'why' => 'low for 12 seconds without a break'] + $p), 'LOW, for 14 s. | Protection is stepping in: low for 12'));
ok('supply: unknown, disabled, other source', str_contains($sup(['low' => null, 'mode' => 'off', 'source' => 'report', 'usb_away' => 1] + $p), 'unknown') && str_contains($sup(['mode' => 'off'] + $p), 'disabled; the supply is only watched')
    && str_contains($sup(['source' => 'report'] + $p), 'two reports in a row') && str_contains($sup(['usb_away' => 1] + $p), 'unplugging'));
ok('supply: odd or missing report', piratebox_lcd_supply([]) === [] && piratebox_lcd_supply(['supply' => 'x']) === [] && str_contains($sup(['dips' => ['x'], 'why' => 3]), 'no dip'));
file_put_contents("$tmp/d/state.json", json_encode(['at' => time(), 'state' => 'showing', 'page' => 'time', 'dark_because' => null, 'errors' => 0, 'connects' => 1, 'supply' => ['last_why' => '<b>x'] + $p]));
[$live] = $get('/admin/lcd.php');
ok('supply: on the page, escaped', str_contains($live, '16 of them tolerated') && str_contains($live, '&lt;b&gt;x'));
$get('/admin/lcd.php', ['csrf_token' => $m[1], 'enabled' => 1, 'uv_mode' => 'off', 'hold_5v' => '20']);
ok('disabled, also for the program before', piratebox_lcd_settings()['uv_mode'] === 'off' && $kept() === false);
$get('/admin/lcd.php', ['csrf_token' => $m[1], 'enabled' => 1, 'hold_5v' => '20']);
ok('a page from before the update, switch off: stays off', piratebox_lcd_settings()['uv_mode'] === 'off');
$get('/admin/lcd.php', ['csrf_token' => $m[1], 'enabled' => 1, 'saver_5v' => 1, 'hold_5v' => '20']);
ok('a page from before the update, switch on: adaptive', piratebox_lcd_settings()['uv_mode'] === 'adaptive' && piratebox_lcd_settings()['hold_5v'] === 20);
$was = piratebox_lcd_settings()['flair_at'];
$get('/admin/lcd.php', ['csrf_token' => $m[1], 'enabled' => 1, 'flair' => 'max', 'fl_big' => 1, 'fl_often' => 'rare', 'fl_speed' => 'slow']);
$s = piratebox_lcd_settings();
ok('Flair is saved', $s['flair'] === 'max' && $s['fl_big'] && !$s['fl_turns'] && $s['fl_often'] === 'rare' && $s['fl_speed'] === 'slow' && strlen($s['flair_at']) === 16 && $s['flair_at'] !== $was);
ok('the LCD program reads the same Flair', json_decode($py('print(json.dumps(l.settings(json.load(open(sys.stdin.read())))))', PIRATEBOX_LCD_FILE), true) == $s);
file_put_contents("$tmp/d/state.json", json_encode(['at' => time(), 'state' => 'showing', 'page' => 'time', 'dark_because' => null, 'errors' => 0, 'connects' => 1,
    'flair' => ['flair' => 'flair', 'fl_often' => 'often', 'fl_still' => true, 'onboard' => true]]));
[$live] = $get('/admin/lcd.php');
ok('a choice made on the box is shown', str_contains($live, 'Changed in the onboard menu') && str_contains($live, 'value="flair" selected') && str_contains($live, 'name="fl_still" value="1" checked'));
[$g] = $get('/admin/lcd.php?fetch=preview&what=show:ship&data=home&level=max');
$d = json_decode($g, true);
ok('gallery answer', $d['ok'] && count($d['steps']) > 20 && count($d['gallery']) === 8);
ok('default is Normal', PIRATEBOX_LCD_DEFAULTS['flair'] === 'normal');
ok('no hardware setting on the page', !preg_match('/name="(approved|address|pinmap|bus)"/', $b));

echo "$pass passed, $fail failed\n";
exit($fail ? 1 : 0);
