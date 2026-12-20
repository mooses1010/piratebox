<?php
declare(strict_types=1);
// The touch panel on the admin site (docs/TOUCH-PANEL.md): the same rules for
// settings in PHP and Python, the real page over HTTP, the lock, and the preview
// through a real socket. Temporary files only; no GPIO, no I2C.
// Run: php tools/test_touch_web.php

$repo = dirname(__DIR__);
$web = "$repo/var/www/html";
$tmp = sys_get_temp_dir() . '/pb-touch-' . getmypid();
mkdir($tmp);
mkdir("$tmp/d");
mkdir("$tmp/t");
foreach (['PIRATEBOX_LCD_FILE' => 'd/lcd.json', 'PIRATEBOX_LCD_SOCKET' => 'lcd.sock', 'PIRATEBOX_LCD_HEART' => 'd/lcd-heart.json', 'PIRATEBOX_TOUCH_FILE' => 'd/touch.json', 'PIRATEBOX_TOUCH_LOCK' => 'd/touch-lock.json'] as $k => $v) define($k, "$tmp/$v");
require_once "$web/includes/touch.php";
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
$cases = [[], ['enabled' => true, 'reply' => false], ['enabled' => 1, 'timeout' => '30', 'trips' => null], ['timeout' => 9], ['timeout' => 600, 'min_ms' => 20, 'max_ms' => 3000, 'gap_ms' => 500, 'lock_after' => 240],
    ['lock_after' => 241, 'max_ms' => 399], ['lock_after' => 5.5], ['unlock' => '1353'], ['unlock' => '1212'], ['unlock' => '13131'], ['unlock' => "514253\n"], ['unlock' => 514253], ['unlock' => '135135135'], ['timeout' => true],
    ['unlock12' => '1 2 3 4 5'], ['unlock12' => '3 10 2 12 1 8'], ['unlock12' => "1 12 3 10 6 4\n"], ['thresholds' => '12'], ['thresholds' => '2'], ['thresholds' => 12], ['thresholds' => '9 9 9 9 9 9 9 9 9 9 9 60'], ['thresholds' => '9 9'],
    ['key10' => 'shows', 'key11' => 'none', 'key12' => 'reboot'], ['key10' => null, 'key11' => ['x']]];
$there = json_decode($py('print(json.dumps([l.touch.settings(c if isinstance(c, dict) else {}) for c in json.load(sys.stdin)]))', json_encode($cases)), true);
foreach ($cases as $i => $c) {
    $here = piratebox_touch_clean($c);
    ksort($here);
    ksort($there[$i]);
    ok("settings case $i: " . json_encode([$here, $there[$i]]), $here === $there[$i]);
}
$all = [];
for ($n = 0; $n < 400; $n++) {
    $code = '';
    for ($i = 0, $len = 3 + $n % 7; $i < $len; $i++) $code .= (string) (($n * 7 + $i * ($n % 5 + 2)) % 6 + ($n % 3 ? 1 : 0));
    $all[] = $code;
}
ok('the same unlock sequences are allowed', json_decode($py('print(json.dumps([l.touch.good_unlock(c) for c in json.load(sys.stdin)]))', json_encode($all)), true) === array_map('piratebox_touch_good_unlock', $all));
$all = [];
for ($n = 0; $n < 500; $n++) {
    $code = [];
    for ($i = 0, $len = 4 + $n % 6; $i < $len; $i++) $code[] = ($n * 5 + $i * (5 + $n % 7)) % 13;
    $all[] = implode(' ', $code);
}
$both = json_decode($py('print(json.dumps([l.touch.good_unlock12(c) for c in json.load(sys.stdin)]))', json_encode($all)), true);
ok('the same keypad sequences are allowed, some of each', $both === array_map('piratebox_touch_good_unlock12', $all) && in_array(true, $both, true) && in_array(false, $both, true));
$there = json_decode($py('import piratebox_mpr121 as m; print(json.dumps([[[k[0], k[1]] for k in l.touch.KEYS.values()], l.touch.CHOICES, l.touch.CHOSEN, l.touch.UNLOCK12, m.ELECTRODES, l.touch.Hardware("").electrodes]))'), true);
ok('the same keys, choices and electrodes', $there === [array_map(static fn($k) => [$k[0], $k[1]], array_values(PIRATEBOX_TOUCH_KEYS)), PIRATEBOX_TOUCH_CHOICES, PIRATEBOX_TOUCH_CHOSEN, PIRATEBOX_TOUCH_UNLOCK12,
    array_column(PIRATEBOX_TOUCH_KEYS, 2), array_column(PIRATEBOX_TOUCH_KEYS, 2)]);
ok('the same pins', json_decode($py('print(json.dumps(["GPIO%d" % p for p in l.touch.PINS]))'), true) === array_column(PIRATEBOX_TOUCH_PINS, 0));
$wiring = array_column(json_decode((string) file_get_contents("$web/data/gpio-wiring.json"), true), null, 'bcm');
foreach (PIRATEBOX_TOUCH_PINS as [$gpio, $pin]) ok("$gpio in the wiring table", ($wiring[$gpio]['physical_pin'] ?? '') === (string) $pin);
ok('off by default', piratebox_touch_settings()['enabled'] === false);

// --- over HTTP -----------------------------------------------------------------
// The socket answers with the real program, one process per question, as systemd does.
$sock = proc_open(['python3', '-c', <<<PY
import os, socket, subprocess, sys
# this box's own LCD, if it has one, stays out of it
RUN = "import sys; sys.path.insert(0, sys.argv[1]); import piratebox_lcd as l; l.HARDWARE, l.STATE, l.touch.HARDWARE, l.touch.STATE = sys.argv[2:6]; l.main(['answer'])"
s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(4)
while True:
    c, _ = s.accept()
    subprocess.run([sys.executable, "-c", RUN, *sys.argv[2:7]], stdin=c, stdout=c); c.close()
PY, PIRATEBOX_LCD_SOCKET, $repo, "$tmp/d/lcd.conf", "$tmp/d/state.json", "$tmp/d/touch.conf", "$tmp/d/touch-state.json"], [], $x);
$defs = '';
foreach (['PIRATEBOX_LCD_FILE', 'PIRATEBOX_LCD_HEART', 'PIRATEBOX_TOUCH_FILE', 'PIRATEBOX_TOUCH_LOCK'] as $k) $defs .= "define('$k', " . var_export(constant($k), true) . ');';
file_put_contents("$tmp/pre.php", "<?php $defs" . 'define("PIRATEBOX_LCD_SOCKET", (string) (isset($_SERVER["HTTP_X_NO_SOCKET"]) ? "/nowhere" : ' . var_export(PIRATEBOX_LCD_SOCKET, true) . '));');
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
$get = static function (string $path, array|string|null $post = null, array $headers = []) use ($port, &$cookie): array {
    $h = array_merge($headers, $cookie !== '' ? ["Cookie: $cookie"] : []);
    if ($post !== null) $h[] = 'Content-Type: ' . (is_string($post) ? 'application/json' : 'application/x-www-form-urlencoded');
    $body = @file_get_contents("http://127.0.0.1:$port$path", false, stream_context_create(['http' => ['ignore_errors' => true, 'timeout' => 60, 'follow_location' => 0,
        'method' => $post === null ? 'GET' : 'POST', 'header' => $h, 'content' => is_array($post) ? http_build_query($post) : (string) $post]]));
    foreach ($http_response_header ?? [] as $l) if (preg_match('/^Set-Cookie: ([^;]+)/i', $l, $m)) $cookie = $m[1];
    return [(string) $body, implode("\n", $http_response_header ?? [])];
};
for ($i = 0; $i < 50 && (@fsockopen('127.0.0.1', $port) === false || !file_exists(PIRATEBOX_LCD_SOCKET)); $i++) usleep(100000);

[$b, $head] = $get('/admin/panel.php');
ok('page answers, not cached', str_contains($head, ' 200 ') && str_contains($head, 'no-store'));
ok('no PHP errors', !preg_match('~(Warning|Notice|Fatal error|Deprecated)</b>~', $b));
ok('says that no panel is approved', str_contains($b, 'No panel is approved'));
ok('no lock button without the LCD program', !str_contains($b, 'name="lock"'));
ok('never 5 V, and every pin', str_contains($b, 'never 5 V') && str_contains($b, 'Never 5 V') && str_contains($b, 'GPIO5, pin 29') && str_contains($b, '<td>GPIO26</td><td>37</td>'));
ok('nothing about hardware can be set here', !preg_match('/name="(approved|order|pins?|bus|address|electrodes|panel)"/', $b));
ok('the safe shutdown is only allowed or forbidden here', str_contains($b, 'name="off"') && !preg_match('/<button[^>]*name="off"/', $b));
ok('no shutdown, restart or mode switch is offered', !preg_match('/name="[^"]*(shutdown|reboot|poweroff|emergency)/i', $b));
[$x] = $get('/admin/panel.php', null, ['X-No-Socket: 1']);
ok('without the software: plain words, the form still works', str_contains($x, 'not installed') && str_contains($x, 'name="unlock"') && !str_contains($x, '</b>:'));
preg_match('/name="csrf_token" value="([0-9a-f]+)"/', $b, $m);
$form = ['csrf_token' => $m[1], 'enabled' => 1, 'trips' => 1, 'timeout' => '45', 'lock_after' => '10', 'unlock' => '2 4 1 5 3', 'min_ms' => '50', 'max_ms' => '1000', 'gap_ms' => '150',
    'unlock12' => '3, 10, 2, 12, 1, 8', 'thresholds' => '9 9 9 9 9 9 9 9 9 9 9 14', 'key10' => 'shows', 'key11' => 'display', 'key12' => 'lock'];

[, $head] = $get('/admin/panel.php', ['csrf_token' => 'bad'] + $form);
ok('CSRF', str_contains($head, ' 403 ') && !file_exists(PIRATEBOX_TOUCH_FILE));
$get('/admin/panel.php', $form);
$s = piratebox_touch_settings();
ok('saved', $s === ['enabled' => true, 'reply' => false, 'play' => false, 'trips' => true, 'off' => false, 'night_wake' => false, 'hints' => false, 'timeout' => 45, 'min_ms' => 50, 'max_ms' => 1000, 'gap_ms' => 150, 'lock_after' => 10, 'unlock' => '24153',
    'unlock12' => '3 10 2 12 1 8', 'thresholds' => '9 9 9 9 9 9 9 9 9 9 9 14', 'key10' => 'shows', 'key11' => 'display', 'key12' => 'lock']);
ok('the programs read the same', json_decode($py('print(json.dumps(l.touch.settings(l.touch.read_json(sys.stdin.read()))))', PIRATEBOX_TOUCH_FILE), true) == $s);
$get('/admin/panel.php', ['unlock' => '1 2 3 4'] + $form);
[$b] = $get('/admin/panel.php');
ok('a weak sequence is refused with a reason, the old one stays', str_contains($b, 'too easy to touch by accident') && piratebox_touch_settings() === $s);
foreach ([['unlock12' => '1 2 3 4 5'], ['thresholds' => '99'], ['thresholds' => ['x']], ['key10' => 'reboot'], ['key12' => ['lock']]] as $i => $bad) {
    $get('/admin/panel.php', $bad + $form);
    [$b] = $get('/admin/panel.php');
    ok("bad keypad setting $i changes nothing", str_contains($b, 'Nothing was changed') && piratebox_touch_settings() === $s);
}
$get('/admin/panel.php', ['timeout' => '5'] + $form);
[$b] = $get('/admin/panel.php');
ok('a number outside its limits too', str_contains($b, 'outside its limits') && piratebox_touch_settings() === $s);

$get('/admin/panel.php', ['csrf_token' => 'bad', 'lock' => 'open']);
ok('the lock needs the token', !file_exists(PIRATEBOX_TOUCH_LOCK));
file_put_contents("$tmp/d/touch.conf", "approved=yes\n");
file_put_contents("$tmp/d/state.json", json_encode(['at' => time(), 'state' => 'showing', 'connects' => 1, 'errors' => 0, 'panel' => ['enabled' => true, 'locked' => true, 'by' => 'panel', 'since' => time()]]));
file_put_contents("$tmp/d/touch-state.json", json_encode(['at' => time(), 'levels' => [0, 1, 0, 0, 0], 'out' => [null, null, null, null, null], 'taps' => [1, 2, 3, 4, 5], 'refused' => (object) [], 'pairs' => (object) [], 'last' => []]));
[$b] = $get('/admin/panel.php');
ok('locked: says so and offers to open', str_contains($b, '<strong>locked</strong> (panel') && str_contains($b, 'value="open"') && str_contains($b, 'The panel is in use.'));
$get('/admin/panel.php', ['csrf_token' => $m[1], 'lock' => 'open']);
$r = json_decode((string) file_get_contents(PIRATEBOX_TOUCH_LOCK), true);
ok('asked to open', $r['locked'] === false && preg_match('/^[0-9a-f]{16}$/', $r['id']) === 1 && abs($r['at'] - time()) < 5 && piratebox_touch_settings() === $s);
[$x] = $get('/admin/panel.php?fetch=state');
$d = json_decode($x, true);
ok('live state', $d['touch']['state']['levels'] === [0, 1, 0, 0, 0] && $d['panel']['locked'] === true);

$q = ['pad' => 5, 'data' => 'home', 'edges' => [[500, 5, 1], [620, 5, 0]], 'until' => 800];
[, $head] = $get('/admin/panel.php?fetch=preview', json_encode($q));
ok('the preview needs the token', str_contains($head, ' 403 '));
$tok = ["X-CSRF-Token: $m[1]"];
[$x] = $get('/admin/panel.php?fetch=preview', json_encode($q), $tok);
$d = json_decode($x, true);
ok('the preview opens the menu', ($d['ok'] ?? false) && $d['steps'][0]['k'][4] === 'Close menu' && implode('', $d['code']) === '24153' && count($d['steps'][0]['p']['cells']) === 80);
file_put_contents("$tmp/t/answer.json", $x);
[$x] = $get('/admin/panel.php?fetch=preview', json_encode(['data' => 'home', 'edges' => [[500, 3, 1], [620, 3, 0]], 'until' => 800]), $tok);
$d = json_decode($x, true);
ok('the keypad is the usual preview, with the chosen key', ($d['ok'] ?? false) && count($d['steps'][0]['k']) === 12 && $d['steps'][0]['k'][9] === 'Shows' && $d['code'][1] === 'SHOWS');
[$b] = $get('/admin/panel-labels.php');
ok('labels: real size, every word', str_contains($b, 'width="58.3mm"') && str_contains($b, '>SHOWS</text>') && substr_count($b, '<g transform') === 12 && !str_contains($b, '</b>:'));
[$b] = $get('/admin/panel-labels.php?w=50,5&dx=99&look=dark&h=<x>');
ok('labels: odd measures fall back', str_contains($b, 'width="60.5mm"') && str_contains($b, 'value="15.24"') && !str_contains($b, '<x>'));
foreach (['', '[]', '{"edges":[["a",1,1],[1,2],{"x":1}],"data":["x"],"until":"z","locked":1}', str_repeat('[', 5000)] as $i => $odd) {
    [$x] = $get('/admin/panel.php?fetch=preview', $odd === '' ? ' ' : $odd, $tok);
    ok("odd question $i", (json_decode($x, true)['ok'] ?? null) === true);
}
[$x] = $get('/admin/panel.php?fetch=preview', json_encode($q), array_merge($tok, ['X-No-Socket: 1']));
ok('preview without the software says so', json_decode($x, true)['ok'] === false);
[$b] = $get('/admin/lcd.php');
ok('also beside the LCD preview', str_contains($b, 'id="panel-preview"') && str_contains($b, 'id="lcd-preview"') && !str_contains($b, '</b>:'));

echo "$pass passed, $fail failed\n";
exit($fail ? 1 : 0);
