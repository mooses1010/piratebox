<?php
declare(strict_types=1);

// Mesh web-side tests (includes/mesh.php, /mesh/, /admin/mesh.php),
// docs/MESH-DESIGN.md §10. Temp fixtures only. Run: php tools/test_mesh_web.php

$root = sys_get_temp_dir() . '/meshweb-' . getmypid();
putenv("PIRATEBOX_MESH_TEST_ROOT=$root");
require __DIR__ . '/../var/www/html/includes/mesh.php';

$pass = 0;
$fail = [];
function t(string $l, bool $ok): void { global $pass, $fail; $ok ? $pass++ : $fail[] = $l; }
function rmrf(string $d): void { if (!is_dir($d)) return; foreach (scandir($d) as $f) { if ($f === '.' || $f === '..') continue; is_dir("$d/$f") ? rmrf("$d/$f") : unlink("$d/$f"); } rmdir($d); }
function put(string $p, $d): void { @mkdir(dirname($p), 0700, true); file_put_contents($p, json_encode($d)); }
rmrf($root);
@mkdir("$root/data", 0700, true);
$_SESSION = [];
$_SERVER['REMOTE_ADDR'] = '10.0.0.23';

// ------------------------------------------------ policy parity with the daemon
$py = shell_exec('cd ' . escapeshellarg(__DIR__ . '/..') . ' && python3 -I -c ' . escapeshellarg(
    'import sys,json;sys.path.insert(0,".");import piratebox_mesh_policy as p;'
    . 'print(json.dumps([p.DEFAULT_POLICY,p.LIMIT_BOUNDS,p.clean_policy({"web_tx_enabled":True,"tx_channels":[0,3,99,True],"show_stats_public":False,"show_node_ids_public":True,"position_precision":"approx","limits":{"guest_per_window":50,"spacing_s":1,"channel_util_guest_max":7}}),p.clean_policy({"position_precision":"street","show_history_public":"yes"})]))'));
[$pyDef, $pyBounds, $pyClean, $pyClean2] = json_decode((string) $py, true);
$norm = static function ($a) { return json_decode(json_encode($a, JSON_PRESERVE_ZERO_FRACTION), true); };
t('default policy identical to daemon', $norm(PIRATEBOX_MESH_DEFAULT_POLICY) == $pyDef);
t('limit bounds identical to daemon', array_map(fn($b) => array_map('floatval', $b), PIRATEBOX_MESH_LIMIT_BOUNDS) == array_map(fn($b) => array_map('floatval', $b), $pyBounds));
$phpClean = piratebox_mesh_clean_policy(['web_tx_enabled' => true, 'tx_channels' => [0, 3, 99, true], 'show_stats_public' => false, 'show_node_ids_public' => true, 'position_precision' => 'approx', 'limits' => ['guest_per_window' => 50, 'spacing_s' => 1, 'channel_util_guest_max' => 7]]);
t('clean_policy identical to daemon', $norm($phpClean) == $pyClean);
t('clean_policy rejects bad visibility values like the daemon', $norm(piratebox_mesh_clean_policy(['position_precision' => 'street', 'show_history_public' => 'yes'])) == $pyClean2);
t('defaults: anonymous counts on, identifying off', PIRATEBOX_MESH_DEFAULT_POLICY['show_stats_public'] && PIRATEBOX_MESH_DEFAULT_POLICY['show_history_public']
    && !PIRATEBOX_MESH_DEFAULT_POLICY['show_node_ids_public'] && !PIRATEBOX_MESH_DEFAULT_POLICY['show_channel_names_public'] && !PIRATEBOX_MESH_DEFAULT_POLICY['show_nodes_public']);
t('defaults: transmission off, nothing public', !piratebox_mesh_policy()['web_tx_enabled'] && piratebox_mesh_policy()['public_channels'] === []);

// ------------------------------------------------ operator network gate
$p = piratebox_mesh_policy();
t('operator blocked from visitor Wi-Fi', !piratebox_mesh_operator_net_ok($p, '10.0.0.23'));
t('operator allowed from management LAN', piratebox_mesh_operator_net_ok($p, '192.168.1.14'));
t('operator gate fails closed without address', !piratebox_mesh_operator_net_ok($p, ''));
t('operator over Wi-Fi only when explicitly allowed', piratebox_mesh_operator_net_ok(['allow_operator_over_wifi' => true] + $p, '10.0.0.23'));

// ------------------------------------------------ passes
$r = piratebox_mesh_create_pass('guest', '<b>Sam</b>', 2, 99, true, [0]);
$code = $r['code'];
t('pass created with code', $r['ok'] && preg_match('/^[A-Z2-9]{5}-[A-Z2-9]{5}$/', $code) === 1);
$stored = json_encode(piratebox_mesh_read('passes'));
t('code never stored in clear', !str_contains($stored, str_replace('-', '', $code)) && !str_contains($stored, $code));
t('guest pass: label cleaned, per-window clamped, DM refused', $r['pass']['label'] === 'Sam' && $r['pass']['per_window'] === 10 && $r['pass']['dm'] === false);
t('wrong code refused', !piratebox_mesh_redeem('AAAAA-BBBBB')['ok']);
t('right code accepted (case/dash-insensitive)', piratebox_mesh_redeem(strtolower(str_replace('-', ' ', $code)))['ok']);
$who = piratebox_mesh_principal();
t('principal is guest', $who['kind'] === 'guest' && $who['label'] === 'Sam');
$_SERVER['REMOTE_ADDR'] = '10.0.0.99';
t('pass bound to redeeming address (stolen cookie elsewhere = visitor)', piratebox_mesh_principal()['kind'] === 'visitor');
$_SERVER['REMOTE_ADDR'] = '10.0.0.23';
piratebox_mesh_revoke_pass($r['pass']['id']);
t('revoked pass stops working immediately', piratebox_mesh_principal()['kind'] === 'visitor');
t('revoked code cannot be redeemed', !piratebox_mesh_redeem($code)['ok']);
$_SERVER['REMOTE_ADDR'] = '10.0.0.50';
$blocked = false;
for ($i = 0; $i < 8; $i++) { $x = piratebox_mesh_redeem('ZZZZZ-ZZZZ' . $i); if (str_contains($x['msg'], 'Too many')) $blocked = true; }
t('brute force limited per address', $blocked);
$exp = piratebox_mesh_create_pass('trusted', 'Old', 0.25, 6, true, []);
t('trusted pass may have DM', $exp['pass']['dm'] === true);
$_SERVER['REMOTE_ADDR'] = '10.0.0.51';
piratebox_mesh_redeem($exp['code']);
t('trusted principal', piratebox_mesh_principal()['kind'] === 'trusted');
t('expired pass ignored', piratebox_mesh_principal(time() + 3600)['kind'] === 'visitor');

// ------------------------------------------------ submissions
put("$root/data/policy.json", ['tx_channels' => [0], 'public_channels' => [0]]);
$_SESSION = [];
$_SERVER['REMOTE_ADDR'] = '10.0.0.60';
$vis = piratebox_mesh_principal();
$s1 = piratebox_mesh_submit($vis, 0, null, "hello\x07  world");
$items = piratebox_mesh_read('outbox')['items'];
t('visitor submission goes to review, control chars stripped', $s1['ok'] && $items[0]['status'] === 'pending_review' && $items[0]['text'] === 'hello world');
t('visitor cannot use closed channel', !piratebox_mesh_submit($vis, 2, null, 'x')['ok']);
t('visitor cannot DM', !piratebox_mesh_submit($vis, 0, '!0badc0de', 'x')['ok']);
piratebox_mesh_submit($vis, 0, null, 'two');
piratebox_mesh_submit($vis, 0, null, 'three');
t('visitor hourly submission limit', !piratebox_mesh_submit($vis, 0, null, 'four')['ok']);
t('oversize refused', !piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null], 0, null, str_repeat('x', 151))['ok']);
t('radio cap respected', !piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null], 0, null, str_repeat('x', 140), ['capabilities' => ['max_text_bytes' => 130]])['ok']);
$g = ['kind' => 'guest', 'id' => 'pass:g', 'label' => 'G', 'pass' => ['per_window' => 2, 'dm' => false, 'channels' => []]];
$a = piratebox_mesh_submit($g, 0, null, 'g1');
piratebox_mesh_submit($g, 0, null, 'g2');
t('guest message approved directly (still policy-gated by daemon)', $a['ok'] && end(piratebox_mesh_read('outbox')['items'])['status'] === 'approved');
t('guest per-window limit', !piratebox_mesh_submit($g, 0, null, 'g3')['ok']);
$g2 = ['kind' => 'guest', 'id' => 'pass:h', 'label' => 'H', 'pass' => ['per_window' => 3, 'dm' => false, 'channels' => [5]]];
t('pass channel restriction', !piratebox_mesh_submit($g2, 0, null, 'x')['ok']);
t('operator may DM', piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null], 0, '!0badc0de', 'hi')['ok']);
t('bad DM address refused', !piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null], 0, '../x', 'hi')['ok']);

// moderation
$pid = $items[0]['id'];
t('approve pending', piratebox_mesh_moderate($pid, 'approve')['ok']);
t('cannot approve twice', !piratebox_mesh_moderate($pid, 'approve')['ok']);
$last = array_values(array_filter(piratebox_mesh_read('outbox')['items'], fn($e) => $e['status'] === 'pending_review'))[0]['id'];
piratebox_mesh_moderate($last, 'delete');
$del = array_values(array_filter(piratebox_mesh_read('outbox')['items'], fn($e) => $e['id'] === $last))[0];
t('delete removes text', $del['status'] === 'deleted' && $del['text'] === '');
$pr = piratebox_mesh_prune([['id' => 'o', 'status' => 'pending_review', 'created' => time() - 86400, 'text' => 'old']], piratebox_mesh_policy()['limits'], time());
t('stale submissions expire and lose text', $pr[0]['status'] === 'expired' && $pr[0]['text'] === '');

// honest states
$st = piratebox_mesh_entry_state(['id' => 'z', 'status' => 'approved'], ['z' => ['state' => 'accepted', 'detail' => null]]);
t('accepted is not called delivered', str_contains($st['label'], 'Accepted by the radio') && !str_contains(strtolower($st['label']), 'deliver'));
t('approved with no daemon record shows queued', piratebox_mesh_entry_state(['id' => 'q', 'status' => 'approved'], [])['state'] === 'queued');

// ------------------------------------------------ page renders
$now = time();
$common = ['schema' => 1, 'updated_at' => $now, 'connection' => ['state' => 'connected', 'since' => $now], 'protocol' => 'meshtastic',
    'capabilities' => ['snr' => true, 'hops' => true, 'max_text_bytes' => 200, 'direct_messages' => true], 'web_tx_enabled' => false];
put("$root/run/public.json", $common + ['identity' => [], 'channels' => [['index' => 0, 'name' => 'LongFast']],
    'messages' => [['channel' => 0, 'from' => 'HILL', 'text' => '<script>alert(1)</script>', 'rx_time' => $now - 30, 'snr' => 5.5, 'hops' => 1]],
    'nodes' => [], 'tx' => []]);
put("$root/run/private.json", $common + ['identity' => ['name' => 'Op Radio', 'node_id' => '!1a2b3c4d'], 'channels' => [['index' => 0, 'name' => 'LongFast'], ['index' => 1, 'name' => 'Family']],
    'messages' => [], 'direct' => [['from' => '!0badc0de', 'text' => 'SECRET DM', 'rx_time' => $now]], 'nodes' => [['node_id' => '!0badc0de', 'name' => 'Hilltop', 'position' => ['lat' => 45.5, 'lon' => -122.4]]],
    'devices' => [['id' => 'usb-1a86_USB_Single_Serial_5CBB028993-if00', 'reserved' => true, 'reserved_reason' => 'ESP32-S3 hardware supervisor - never used for mesh']], 'tx' => []]);
$render = static function (string $page, string $addr) use ($root) {
    $dir = __DIR__ . '/../var/www/html/public/' . dirname($page);
    $code = '$_SERVER["REMOTE_ADDR"]=' . var_export($addr, true) . ';$_SERVER["REQUEST_METHOD"]="GET";chdir(' . var_export($dir, true) . ');include ' . var_export(basename($page), true) . ';';
    return (string) shell_exec('PIRATEBOX_MESH_TEST_ROOT=' . escapeshellarg($root) . ' php -d display_errors=1 -d session.save_path=' . escapeshellarg($root) . ' -r ' . escapeshellarg($code) . ' 2>&1');
};
$pub = $render('mesh/index.php', '10.0.0.70');
t('public page renders without warnings', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $pub));
t('public page escapes messages', !str_contains($pub, '<script>alert(1)</script>') && str_contains($pub, '&lt;script&gt;'));
t('public page never shows DMs or private channels', !str_contains($pub, 'SECRET DM') && !str_contains($pub, 'Family'));
t('public page says sending is off', str_contains($pub, 'switched off'));
$admWifi = $render('admin/mesh.php', '10.0.0.70');
t('admin over visitor Wi-Fi hides DMs and radio admin', !str_contains($admWifi, 'SECRET DM') && !str_contains($admWifi, 'name="protocol"') && str_contains($admWifi, 'open visitor Wi-Fi'));
$admLan = $render('admin/mesh.php', '192.168.1.14');
t('admin from management LAN renders', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $admLan) && str_contains($admLan, 'SECRET DM'));
t('reserved supervisor port cannot be selected', (bool) preg_match('/value="usb-1a86_USB_Single_Serial_5CBB028993-if00" disabled/', $admLan));
// activity, name-only channels, node IDs and rounded positions (2026-12-05)
put("$root/run/public.json", $common + ['identity' => [], 'channels' => [['index' => 0, 'name' => 'LongFast', 'readable' => true], ['index' => 1, 'name' => 'Family', 'readable' => false]],
    'messages' => [], 'tx' => [], 'radio' => ['channel_util' => 4.2, 'air_util_tx' => 0.4, 'power' => 'external'],
    'activity' => ['known_nodes' => 201, 'heard_15m' => 2, 'heard_1h' => 5, 'heard_24h' => 9, 'packets_1h' => 40, 'packets_24h' => 300,
                   'last_packet_at' => $now - 20, 'history' => array_map(fn($i) => [$now - (23 - $i) * 3600, $i * 2, 0, $i % 5], range(0, 23))],
    'nodes' => [['name' => 'Hilltop', 'short' => 'HILL', 'last_heard' => $now - 60, 'snr' => 4.0, 'hops' => 1, 'node_id' => '!0badc0de', 'position' => ['lat' => 45.5, 'lon' => -122.4, 'precision' => 'area']]]]);
$pub2 = $render('mesh/index.php', '10.0.0.70');
t('activity card renders counts and chart', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $pub2) && str_contains($pub2, 'Mesh activity') && str_contains($pub2, 'class="mesh-hist"') && str_contains($pub2, '201 nodes'));
t('stored list is not presented as active', str_contains($pub2, 'not who is active or reachable now'));
t('name-only channel listed apart from readable ones', str_contains($pub2, 'Family') && str_contains($pub2, 'names only'));
t('node id and rounded position shown only when present', str_contains($pub2, '!0badc0de') && str_contains($pub2, '~10 km'));
t('radio on external power shown', str_contains($pub2, 'External power'));

rmrf("$root/run");
$empty = $render('mesh/index.php', '10.0.0.70');
t('no daemon: page still renders, honest state', !preg_match('/(Warning|Notice|Fatal):/', $empty) && str_contains($empty, 'Mesh service not running'));

t('battery 101 shows as external power', piratebox_mesh_battery_text(['battery' => 101]) === 'external power');
t('ext_power flag shows as external power', piratebox_mesh_battery_text(['ext_power' => true, 'battery' => 80]) === 'external power');
t('normal battery shows percent', piratebox_mesh_battery_text(['battery' => 76, 'ext_power' => false]) === '76%');
t('no battery shows nothing', piratebox_mesh_battery_text([]) === '');

rmrf($root);
echo "Mesh web tests: $pass passed, " . count($fail) . " failed.\n";
foreach ($fail as $f) echo "  - $f\n";
exit($fail ? 1 : 0);
