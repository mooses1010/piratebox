<?php
declare(strict_types=1);
// OLED Flair on the admin site (docs/OLED-FLAIR.md): the same rules for settings in
// PHP and Python, the real page over HTTP, and the preview through a real socket.
// Temporary files only; no I2C bus. Run: php tools/test_oled_web.php

$repo = dirname(__DIR__);
$web = "$repo/var/www/html";
$tmp = sys_get_temp_dir() . '/pb-oled-' . getmypid();
mkdir($tmp);
mkdir("$tmp/d");
mkdir("$tmp/t");
define('PIRATEBOX_OLED_FILE', "$tmp/d/oled.json");
define('PIRATEBOX_OLED_ASK', "$tmp/d/oled-ask.json");
define('PIRATEBOX_OLED_SOCKET', "$tmp/oled.sock");
require_once "$web/includes/oled.php";
$pass = $fail = 0;
function ok(string $what, bool $cond): void
{
    global $pass, $fail;
    $cond ? $pass++ : $fail++;
    if (!$cond) echo "FAIL: $what\n";
}
$py = static function (string $code, string $in = '') use ($repo): string {
    $p = proc_open(['python3', '-c', "import sys,json\nsys.path.insert(0,'$repo')\nimport piratebox_oled_flair as o\n" . $code], [['pipe', 'r'], ['pipe', 'w']], $io);
    fwrite($io[0], $in);
    fclose($io[0]);
    $out = stream_get_contents($io[1]);
    proc_close($p);
    return (string) $out;
};

// --- PHP and Python agree ------------------------------------------------------
$cases = [[], ['level' => 'max', 'often' => 'often', 'speed' => 'fast', 'light' => 'soft'], ['level' => 'MAX', 'acts' => 0, 'scenes' => 'no'], ['level' => ['max'], 'at' => "ab\n"],
    ['acts' => false, 'duet' => false, 'saver' => false, 'at' => 'ab12'], ['at' => str_repeat('a', 33), 'light' => null, 'x' => 1], PIRATEBOX_OLED_DEFAULTS];
$there = json_decode($py('print(json.dumps([o.settings(c) for c in json.load(sys.stdin)]))', json_encode($cases)), true);
foreach ($cases as $i => $c) ok("settings case $i", piratebox_oled_clean($c) == $there[$i]);
$know = json_decode($py('print(json.dumps([o.CHOICES, o.SWITCHES, o.DEFAULTS]))'), true);
ok('the same choices', array_map('array_keys', PIRATEBOX_OLED_CHOICES) == array_map('array_values', $know[0]) && array_keys(PIRATEBOX_OLED_SWITCHES) == $know[1] && PIRATEBOX_OLED_DEFAULTS == $know[2]);
file_put_contents(PIRATEBOX_OLED_FILE, '{broken');
ok('a damaged file means Normal', piratebox_oled_settings()['level'] === 'normal');
@unlink(PIRATEBOX_OLED_FILE);
$say = static fn(array $r): string => implode(' | ', piratebox_oled_report($r));
ok('report: figures', str_contains($say(['level' => 'max', 'now' => 'max', 'why' => '', 'playing' => 'scene:rain-window', 'fps' => 10.5, 'bytes_s' => 2100, 'bus' => 0.16, 'draw_ms' => 7.1]), 'Maximum Flair. | On the glass at the last report: scene, rain window. | 10.5 pictures per second, 2.1 kB'));
ok('report: why not more', str_contains($say(['level' => 'max', 'now' => 'normal', 'why' => 'low battery', 'broken' => ['act:x', 3]]), 'at the moment Normal because: low battery. | Left out because of a drawing fault (see the service log): act:x.'));
ok('report: odd', piratebox_oled_report(['level' => ['x'], 'fps' => 'y', 'broken' => 'z', 'playing' => 4])[1] === 'Mode: unknown.');

// --- over HTTP, with the real server's restrictions -----------------------------
$sock = proc_open(['python3', '-c', <<<PY
import os, socket, subprocess, sys
RUN = "import sys; sys.path.insert(0, sys.argv[1]); import piratebox_oled_flair as o; o.STATE, o.KEPT, o.MIRROR = sys.argv[2:5]; o.main(['answer'])"
s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(4)
while True:
    c, _ = s.accept()
    subprocess.run([sys.executable, "-c", RUN, *sys.argv[2:6]], stdin=c, stdout=c); c.close()
PY, PIRATEBOX_OLED_SOCKET, $repo, "$tmp/d/state.json", "$tmp/d/flair.json", "$tmp/d/now"], [], $x);
file_put_contents("$tmp/pre.php", '<?php define("PIRATEBOX_OLED_FILE", ' . var_export(PIRATEBOX_OLED_FILE, true) . ');define("PIRATEBOX_OLED_ASK", ' . var_export(PIRATEBOX_OLED_ASK, true)
    . ');define("PIRATEBOX_OLED_SOCKET", (string) (isset($_SERVER["HTTP_X_NO_SOCKET"]) ? "/nowhere" : ' . var_export(PIRATEBOX_OLED_SOCKET, true) . '));');
$ini = (string) file_get_contents("$repo/etc/php/8.4/fpm/php.ini");
preg_match('/^open_basedir *= *(\S+)/m', $ini, $m);
preg_match('/^disable_functions *= *(\S+)/m', $ini, $f);
$port = 20000 + getmypid() % 20000;
$srv = proc_open([PHP_BINARY, '-d', 'open_basedir=' . implode(':', array_merge(array_diff(explode(':', $m[1]), ['/tmp']), [$web, "$tmp/t", "$tmp/d", "$tmp/pre.php"])),
    '-d', "disable_functions=$f[1]", '-d', "auto_prepend_file=$tmp/pre.php", '-d', "sys_temp_dir=$tmp/t", '-d', "session.save_path=$tmp/t", '-d', 'display_errors=1',
    '-S', "127.0.0.1:$port", '-t', "$web/public"], [1 => ['file', "$tmp/log", 'w'], 2 => ['file', "$tmp/log", 'w']], $pipes);
register_shutdown_function(static function () use ($tmp, $srv, $sock): void {
    proc_terminate($srv);
    proc_terminate($sock);
    foreach (array_merge(glob("$tmp/t/*") ?: [], glob("$tmp/d/*") ?: [], ["$tmp/pre.php", "$tmp/oled.sock", "$tmp/log"]) as $f) @unlink($f);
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
for ($i = 0; $i < 50 && (@fsockopen('127.0.0.1', $port) === false || !file_exists(PIRATEBOX_OLED_SOCKET)); $i++) usleep(100000);

[$b, $head] = $get('/admin/oled.php');
ok('page answers, not cached, no PHP errors', str_contains($head, ' 200 ') && str_contains($head, 'no-store') && !preg_match('~(Warning|Notice|Fatal error|Deprecated)</b>~', $b));
ok('every choice is offered', !array_filter(array_keys(PIRATEBOX_OLED_SWITCHES + PIRATEBOX_OLED_CHOICES), static fn($k) => !str_contains($b, "name=\"$k\"")));
ok('service silent: said so, nothing to play on', str_contains($b, 'has not reported') && !str_contains($b, 'name="play_now"') && str_contains($b, 'id="oled-preview"'));
[$n] = $get('/admin/oled.php', null, ['X-No-Socket: 1']);
ok('without the software: explained, the form still works', str_contains($n, 'not installed') && str_contains($n, 'name="level"') && !str_contains($n, 'id="oled-preview"'));
[$n] = $get('/admin/oled.php?fetch=preview&what=rotation', null, ['X-No-Socket: 1']);
ok('preview without the software says so', json_decode($n, true)['ok'] === false);

[$n, $head] = $get('/admin/oled.php?fetch=preview&what=act:hats&level=flair&speed=fast');
$d = json_decode($n, true);
ok('a film of whole pictures', ($d['ok'] ?? false) && $d['frames'] > 15 && strlen(base64_decode($d['p'])) === 1024 * $d['frames'] && $d['fps'] == 8 && str_contains($head, 'application/json'));
[$n] = $get('/admin/oled.php?fetch=preview&what=gallery');
$d = json_decode($n, true);
ok('gallery', $d['ok'] && count($d['gallery']) === 10 && count($d['gallery']['Little activities']) > 40 && $d['gallery']['Found'] === [] && $d['hidden'] > 0);
foreach (['what[]=x', 'what=../../etc', 'what=act:', 'what=now', ''] as $q) {
    [$n] = $get("/admin/oled.php?fetch=preview&$q");
    ok("refused: $q", (json_decode($n, true)['ok'] ?? null) === false);
}

preg_match('/name="csrf_token" value="([0-9a-f]+)"/', $b, $m);
[, $head] = $get('/admin/oled.php', ['csrf_token' => 'bad', 'level' => 'max']);
ok('CSRF', str_contains($head, ' 403 ') && !file_exists(PIRATEBOX_OLED_FILE));
[, $head] = $get('/admin/oled.php', ['csrf_token' => $m[1], 'level' => 'max', 'often' => 'rare', 'speed' => 'odd', 'light' => 'soft', 'acts' => 1, 'pages' => 1]);
$s = piratebox_oled_settings();
ok('saved, then redirected', str_contains($head, ' 303 ') && $s['level'] === 'max' && $s['often'] === 'rare' && $s['speed'] === 'normal' && $s['light'] === 'soft' && $s['acts'] && $s['pages'] && !$s['scenes'] && strlen($s['at']) === 16);
ok('the OLED reads the same', json_decode($py('print(json.dumps(o.settings(json.load(open(sys.stdin.read())))))', PIRATEBOX_OLED_FILE), true) == $s);
file_put_contents("$tmp/d/state.json", json_encode(['at' => time(), 'level' => 'flair', 'now' => 'flair', 'why' => '', 'often' => 'often', 'onboard' => true, 'display' => true, 'playing' => '<b>x', 'seen' => [], 'broken' => []]));
file_put_contents("$tmp/d/now", str_repeat("\x01", 1024));
[$b] = $get('/admin/oled.php');
ok('a running OLED: its own words, escaped; the keypad choice shown', str_contains($b, '&lt;b&gt;x') && str_contains($b, 'Changed on the keypad') && str_contains($b, 'value="flair" selected') && str_contains($b, 'name="play_now"') && str_contains($b, 'Saved.'));
[$n] = $get('/admin/oled.php?fetch=preview&what=now');
$d = json_decode($n, true);
ok('the live picture', $d['ok'] && base64_decode($d['p']) === str_repeat("\x01", 1024));
$before = file_get_contents(PIRATEBOX_OLED_FILE);
$get('/admin/oled.php', ['csrf_token' => 'bad', 'play_now' => 'act:hats']);
ok('playing needs the token', !file_exists(PIRATEBOX_OLED_ASK));
$get('/admin/oled.php', ['csrf_token' => $m[1], 'play_now' => '../../x']);
ok('only names', !file_exists(PIRATEBOX_OLED_ASK));
$get('/admin/oled.php', ['csrf_token' => $m[1], 'play_now' => 'act:hats']);
$ask = json_decode((string) @file_get_contents(PIRATEBOX_OLED_ASK), true);
ok('asked for, settings stay', $ask['play'] === 'act:hats' && abs($ask['at'] - time()) < 5 && file_get_contents(PIRATEBOX_OLED_FILE) === $before);
[$b] = $get('/admin/index.php');
ok('in the admin menu', str_contains($b, '/admin/oled.php'));

echo "$pass passed, $fail failed\n";
exit($fail ? 1 : 0);
