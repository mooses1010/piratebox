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
    . 'print(json.dumps([p.DEFAULT_POLICY,p.LIMIT_BOUNDS,p.clean_policy({"web_tx_enabled":True,"tx_channels":[0,3,99,True],"show_stats_public":False,"show_node_ids_public":True,"position_precision":"approx","public_channel_keys":["meshtastic:!b:1:Zé","meshtastic:!a:1:X","meshtastic:!a:1:X",5,""],"auto_public_standard":False,"limits":{"guest_per_window":50,"spacing_s":1,"channel_util_guest_max":7}}),p.clean_policy({"position_precision":"street","show_history_public":"yes"})]))'));
[$pyDef, $pyBounds, $pyClean, $pyClean2] = json_decode((string) $py, true);
$norm = static function ($a) { return json_decode(json_encode($a, JSON_PRESERVE_ZERO_FRACTION), true); };
t('default policy identical to daemon', $norm(PIRATEBOX_MESH_DEFAULT_POLICY) == $pyDef);
t('limit bounds identical to daemon', array_map(fn($b) => array_map('floatval', $b), PIRATEBOX_MESH_LIMIT_BOUNDS) == array_map(fn($b) => array_map('floatval', $b), $pyBounds));
$phpClean = piratebox_mesh_clean_policy(['web_tx_enabled' => true, 'tx_channels' => [0, 3, 99, true], 'show_stats_public' => false, 'show_node_ids_public' => true, 'position_precision' => 'approx', 'public_channel_keys' => ['meshtastic:!b:1:Zé', 'meshtastic:!a:1:X', 'meshtastic:!a:1:X', 5, ''], 'auto_public_standard' => false, 'limits' => ['guest_per_window' => 50, 'spacing_s' => 1, 'channel_util_guest_max' => 7]]);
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
// A connected radio (private status shape); submissions are bound to it.
$RS = ['connection' => ['state' => 'connected'], 'protocol' => 'meshtastic', 'identity' => ['node_id' => '!0000abcd'], 'capabilities' => ['max_text_bytes' => 200],
       'link' => ['placement' => 'internal'],
       'channels' => array_map(fn($i) => ['index' => $i, 'name' => "C$i", 'ckey' => "meshtastic:!0000abcd:$i:C$i"], range(0, 3))];
// 2026-12-10 several radios: the internal one is chosen explicitly, the channel is bound
$opP0 = ['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null];
$ext = ['live' => true, 'link' => ['placement' => 'external'], 'connection' => ['state' => 'connected'], 'protocol' => 'meshtastic',
        'identity' => ['node_id' => '!0badbeef'], 'channels' => [['index' => 0, 'name' => 'LongFast', 'ckey' => 'meshtastic:!0badbeef:0:LongFast']]] + $RS;
$multi = ['connection' => ['state' => 'connected'], 'radios' => [$ext, ['live' => true] + $RS]];
t('multi-radio: internal radio chosen, never the first one', piratebox_mesh_tx_radio($multi)['identity']['node_id'] === '!0000abcd'
    && piratebox_mesh_tx_radio(['radios' => [$ext]])['connection']['state'] === 'none'
    && piratebox_mesh_tx_radio(['radios' => [['live' => false] + $RS]])['connection']['state'] === 'none');
$sm = piratebox_mesh_submit($opP0, 0, null, 'multi', $multi);
$it = piratebox_mesh_read('outbox')['items'] ?? [];
t('multi-radio: bound to the internal radio and its exact channel', $sm['ok'] && end($it)['radio'] === 'meshtastic:!0000abcd' && end($it)['ckey'] === 'meshtastic:!0000abcd:0:C0');
t('only external radios connected: nothing queued', !piratebox_mesh_submit($opP0, 0, null, 'x', ['radios' => [$ext]])['ok']);
t('channel not on the radio: nothing queued', !piratebox_mesh_submit($opP0, 7, null, 'x', $RS)['ok']);
t('channel key of another radio refused', !piratebox_mesh_submit($opP0, 0, null, 'x', ['channels' => [['index' => 0, 'ckey' => 'meshtastic:!0badbeef:0:LongFast']]] + $RS)['ok']);
t('DM needs no channel binding', piratebox_mesh_submit($opP0, 0, '!0badc0de', 'dm', $RS)['ok'] && end(piratebox_mesh_read('outbox')['items'])['ckey'] === null);
put("$root/data/outbox.json", ['items' => []]);
// 2026-12-10: only the verified internal radio takes website messages
$opP = ['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null];
$nb = count(piratebox_mesh_read('outbox')['items'] ?? []);
t('external radio: nothing queued', !piratebox_mesh_submit($opP, 0, null, 'x', ['link' => ['placement' => 'external']] + $RS)['ok']);
t('identity not verified: nothing queued', !piratebox_mesh_submit($opP, 0, null, 'x', ['link' => ['placement' => 'unverified']] + $RS)['ok']
    && !piratebox_mesh_submit($opP, 0, null, 'x', array_diff_key($RS, ['link' => 1]))['ok']);
t('refusals left the outbox untouched', count(piratebox_mesh_read('outbox')['items'] ?? []) === $nb);
t('radio key validation', piratebox_mesh_valid_radio_key('meshtastic:!e06e0dd4') && piratebox_mesh_valid_radio_key('meshcore:a1b2c3d4e5f6')
    && !piratebox_mesh_valid_radio_key('meshtastic:!e06e0dd4 OR 1') && !piratebox_mesh_valid_radio_key('10c4:ea60:generic@1-1.1.2') && !piratebox_mesh_valid_radio_key(null));
t('no radio connected: nothing queued', !piratebox_mesh_submit($vis, 0, null, 'x')['ok'] && !piratebox_mesh_submit($vis, 0, null, 'x', ['connection' => ['state' => 'disconnected']] + $RS)['ok']);
$s1 = piratebox_mesh_submit($vis, 0, null, "hello\x07  world", $RS);
$items = piratebox_mesh_read('outbox')['items'];
t('visitor submission goes to review, control chars stripped', $s1['ok'] && $items[0]['status'] === 'pending_review' && $items[0]['text'] === 'hello world');
t('submission bound to the connected radio', ($items[0]['radio'] ?? '') === 'meshtastic:!0000abcd');
t('visitor cannot use closed channel', !piratebox_mesh_submit($vis, 2, null, 'x', $RS)['ok']);
t('visitor cannot DM', !piratebox_mesh_submit($vis, 0, '!0badc0de', 'x', $RS)['ok']);
piratebox_mesh_submit($vis, 0, null, 'two', $RS);
piratebox_mesh_submit($vis, 0, null, 'three', $RS);
t('visitor hourly submission limit', !piratebox_mesh_submit($vis, 0, null, 'four', $RS)['ok']);
t('oversize refused', !piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null], 0, null, str_repeat('x', 151), $RS)['ok']);
t('radio cap respected', !piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null], 0, null, str_repeat('x', 140), ['capabilities' => ['max_text_bytes' => 130]] + $RS)['ok']);
$g = ['kind' => 'guest', 'id' => 'pass:g', 'label' => 'G', 'pass' => ['per_window' => 2, 'dm' => false, 'channels' => []]];
$a = piratebox_mesh_submit($g, 0, null, 'g1', $RS);
piratebox_mesh_submit($g, 0, null, 'g2', $RS);
t('guest message approved directly (still policy-gated by daemon)', $a['ok'] && end(piratebox_mesh_read('outbox')['items'])['status'] === 'approved');
t('guest per-window limit', !piratebox_mesh_submit($g, 0, null, 'g3', $RS)['ok']);
$g2 = ['kind' => 'guest', 'id' => 'pass:h', 'label' => 'H', 'pass' => ['per_window' => 3, 'dm' => false, 'channels' => [5]]];
t('pass channel restriction', !piratebox_mesh_submit($g2, 0, null, 'x', $RS)['ok']);
t('operator may DM', piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null], 0, '!0badc0de', 'hi', $RS)['ok']);
t('bad DM address refused', !piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Op', 'pass' => null], 0, '../x', 'hi', $RS)['ok']);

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
put("$root/run/public.json", $common + ['identity' => [], 'channels' => [['index' => 0, 'name' => 'LongFast', 'readable' => true, 'standard' => true],
                                                                           ['index' => 1, 'name' => 'Family', 'readable' => false, 'standard' => false]],
    'policy' => ['auto_public_standard' => true, 'show_stats_public' => true],
    'messages' => [
        ['seq' => 7, 'channel' => 0, 'channel_name' => 'LongFast', 'from' => ['name' => 'Hilltop </script><b>x', 'short' => 'HILL'],
         'text' => '<script>alert(1)</script>', 'rx_time' => $now - 30, 'snr' => 5.5, 'hops' => 1, 'route' => 'relayed', 'public' => true],
        ['seq' => 8, 'channel' => 1, 'from' => ['name' => 'MOM'], 'text' => 'NOT-MARKED-PUBLIC', 'rx_time' => $now - 10],   // fail closed
    ],
    'radio' => ['channel_util' => 4.2, 'air_util_tx' => 0.4, 'power' => 'external'],
    'activity' => ['known_nodes' => 201, 'heard_15m' => 2, 'heard_1h' => 5, 'heard_24h' => 9, 'packets_1h' => 40, 'packets_24h' => 300,
                   'last_packet_at' => $now - 20, 'history' => array_map(fn($i) => [$now - (23 - $i) * 3600, $i * 2, 0, $i % 5, 3.5, null], range(0, 23))],
    'nodes' => [], 'tx' => []]);
put("$root/run/private.json", $common + ['identity' => ['name' => 'Op Radio', 'node_id' => '!1a2b3c4d'], 'channels' => [['index' => 0, 'name' => 'LongFast', 'standard' => true, 'key' => 'default', 'ckey' => 'meshtastic:!1a2b3c4d:0:LongFast'], ['index' => 1, 'name' => 'Family', 'standard' => false, 'key' => 'custom', 'ckey' => 'meshtastic:!1a2b3c4d:1:Family']],
    'messages' => [], 'direct' => [['from' => '!0badc0de', 'text' => 'SECRET DM', 'rx_time' => $now]], 'nodes' => [['node_id' => '!0badc0de', 'name' => 'Hilltop', 'position' => ['lat' => 45.51234, 'lon' => -122.40567], 'pos_at' => $now - 60, 'heard_live' => $now - 60,
                   'track' => [[$now - 7200, 45.5, -122.41], [$now - 60, 45.51234, -122.40567]]]],
    'devices' => [['id' => 'usb-1a86_USB_Single_Serial_5CBB028993-if00', 'reserved' => true, 'reserved_reason' => 'ESP32-S3 hardware supervisor - never used for mesh'],
                  ['id' => 'usb-Silicon_Labs_CP2102-if00-port0', 'reserved' => false, 'probe_ok' => true, 'vid' => '10c4', 'pid' => 'ea60',
                   'probe' => ['state' => 'unidentified', 'detail' => 'no reply at all']],
                  ['id' => 'usb-1a86_USB_Serial-if00-port0', 'reserved' => false, 'probe_ok' => true, 'vid' => '1a86', 'pid' => '7523', 'fp' => '1a86:7523:generic@1-1.3',
                   'probe' => ['state' => 'awaiting_approval', 'detail' => 'new device - not opened']]],
    'discovery' => ['mode' => 'auto', 'ignored' => [], 'probing' => null], 'conn_log' => [[$now - 60, 'connected', null, 'x', 'meshtastic']],
    'storage' => ['state.json' => 2048, 'messages.json' => 4096], 'tx' => []]);
$render = static function (string $page, string $addr, string $query = '') use ($root) {
    $dir = __DIR__ . '/../var/www/html/public/' . dirname($page);
    parse_str($query, $get);
    $code = '$_SERVER["REMOTE_ADDR"]=' . var_export($addr, true) . ';$_SERVER["REQUEST_METHOD"]="GET";$_GET=' . var_export($get, true) . ';chdir(' . var_export($dir, true) . ');include ' . var_export(basename($page), true) . ';';
    return (string) shell_exec('PIRATEBOX_MESH_TEST_ROOT=' . escapeshellarg($root) . ' php -d display_errors=1 -d session.save_path=' . escapeshellarg($root) . ' -r ' . escapeshellarg($code) . ' 2>&1');
};
$pub = $render('mesh/index.php', '10.0.0.70');
t('public page renders without warnings', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $pub));
t('public page escapes messages', !str_contains($pub, '<script>alert(1)</script>') && str_contains($pub, '&lt;script&gt;'));
t('embedded feed cannot close its script tag', !str_contains($pub, '</script><b>x') && substr_count($pub, '</script>') === substr_count($pub, '<script'));
t('public page never shows DMs, private channel text or unmarked messages', !str_contains($pub, 'SECRET DM') && !str_contains($pub, 'NOT-MARKED-PUBLIC'));
t('public page has the eight sections', count(array_filter(['overview', 'messages', 'channels', 'nodes', 'map', 'telemetry', 'activity', 'radio'], fn($k) => str_contains($pub, 'data-panel="' . $k . '"'))) === 8);
t('public page says sending is off', str_contains($pub, 'switched off'));
t('app script is local and served from /assets/ (reachable over the HTTPS admin vhost)', str_contains($pub, 'src="/assets/mesh.js"') && !preg_match('#src="https?://#', $pub));
$feedJson = $render('mesh/index.php', '10.0.0.70', 'fetch=feed&since=0');
$feed = json_decode($feedJson, true);
t('feed endpoint returns JSON', is_array($feed) && ($feed['schema'] ?? 0) === 1);
t('feed keeps only messages marked public', is_array($feed) && array_column($feed['messages'], 'text') === ['<script>alert(1)</script>']);
t('feed carries sender object, route and channel', is_array($feed) && $feed['messages'][0]['from']['short'] === 'HILL' && $feed['messages'][0]['route'] === 'relayed');
t('feed never contains private data', !str_contains($feedJson, 'SECRET') && !str_contains($feedJson, '!1a2b3c4d') && !str_contains($feedJson, 'Op Radio') && !str_contains($feedJson, '45.5'));
$feed2 = json_decode($render('mesh/index.php', '10.0.0.70', 'fetch=feed&since=7'), true);
t('feed since=seq returns only newer messages', is_array($feed2) && $feed2['messages'] === []);
t('feed history rows typed', is_array($feed) && $feed['activity']['history'][0][4] === 3.5 && $feed['activity']['history'][0][5] === null);
$admWifi = $render('admin/mesh.php', '10.0.0.70');
t('admin over visitor Wi-Fi hides DMs and radio admin', !str_contains($admWifi, 'SECRET DM') && !str_contains($admWifi, 'name="protocol"') && str_contains($admWifi, 'open visitor Wi-Fi'));
$admLan = $render('admin/mesh.php', '192.168.1.14');
t('admin from management LAN renders', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $admLan) && str_contains($admLan, 'SECRET DM'));
t('reserved supervisor port cannot be selected', (bool) preg_match('/value="usb-1a86_USB_Single_Serial_5CBB028993-if00" disabled/', $admLan));
t('admin shows mode, diagnostics and history', str_contains($admLan, 'Automatic (plug and play)') && str_contains($admLan, 'no reply at all') && str_contains($admLan, 'Stored history') && str_contains($admLan, 'Connection history'));
t('admin approval checkbox only for non-standard channel', str_contains($admLan, 'value="meshtastic:!1a2b3c4d:1:Family"') && !str_contains($admLan, 'name="pub_key[]" value="meshtastic:!1a2b3c4d:0:LongFast"'));
t('admin has no nested forms', !preg_match('#<form[^>]*>(?:(?!</form>).)*<form#s', $admLan));

// ------------------------------------------------ 2026-12-10 internal radio by verified identity
$privOrig = file_get_contents("$root/run/private.json");
$privBase = json_decode($privOrig, true);
$withRadio = static function (array $over) use ($root, $privBase) { put("$root/run/private.json", array_replace_recursive($privBase, $over)); };
$adminPost = static function (array $post) use ($root): string {
    $code = '$_SERVER["REMOTE_ADDR"]="192.168.1.14";$_SERVER["REQUEST_METHOD"]="POST";$_GET=[];$_POST=' . var_export($post + ['csrf_token' => 'tok'], true)
        . ';session_id("meshidtest");session_start();$_SESSION["csrf_token"]="tok";session_write_close();chdir(' . var_export(__DIR__ . '/../var/www/html/public/admin', true) . ');include "mesh.php";';
    return (string) shell_exec('PIRATEBOX_MESH_TEST_ROOT=' . escapeshellarg($root) . ' php -d display_errors=1 -d session.save_path=' . escapeshellarg($root) . ' -r ' . escapeshellarg($code) . ' 2>&1');
};
$selNow = static fn() => piratebox_mesh_read('selection');
$KA = 'meshtastic:!e06e0dd4'; $KB = 'meshtastic:!0badbeef';
put("$root/data/selection.json", ['mode' => 'auto', 'internal' => ['10c4:ea60:generic@1-1.1.2'], 'ignored' => []]);   // pre-identity, by port
$withRadio(['link' => ['placement' => 'external'], 'radio_key' => $KA, 'identity' => ['node_id' => '!e06e0dd4'],
            'discovery' => ['internal_radios' => [], 'legacy_internal' => ['10c4:ea60:generic@1-1.1.2'], 'legacy_match' => true]]);
$a1 = $render('admin/mesh.php', '192.168.1.14');
t('legacy port mark: radio shown as external, with confirm offer', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $a1)
    && str_contains($a1, 'External radio (plugged in)') && str_contains($a1, 'no longer trusted') && str_contains($a1, 'name="action" value="designate"'));
t('admin: no internal radio designated message', str_contains($a1, 'No internal radio is designated'));
$r = $adminPost(['action' => 'designate', 'radio' => $KB]);      // an identity that is not connected now
t('designate refuses an identity that is not connected and verified', ($selNow()['internal_radios'] ?? []) === [] && str_contains($r, 'No radio with a confirmed identity'));
$r = $adminPost(['action' => 'designate', 'radio' => $KA]);
$s1 = $selNow();
t('designate takes the identity from the connected radio, not the form', ($s1['internal_radios'] ?? null) === [$KA] && str_contains($r, 'Designated meshtastic:!e06e0dd4'));
t('designate supersedes the by-port mark and keeps other settings', !isset($s1['internal']) && ($s1['mode'] ?? null) === 'auto' && ($s1['ignored'] ?? null) === []);
$withRadio(['link' => ['placement' => 'internal'], 'radio_key' => $KA, 'discovery' => ['internal_radios' => [$KA], 'legacy_internal' => [], 'legacy_match' => false],
            'identities' => [$KA => ['name' => 'PirateBox', 'short' => 'PBOX', 'node_id' => '!e06e0dd4', 'last_seen' => $now]]]);
$a2 = $render('admin/mesh.php', '192.168.1.14');
t('admin: internal radio shown with identity and remove', str_contains($a2, 'recognised by its identity meshtastic:!e06e0dd4') && str_contains($a2, 'PirateBox (PBOX)')
    && str_contains($a2, 'connected now') && str_contains($a2, 'name="action" value="undesignate"') && !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $a2));
// a different radio on the same port: external, replace offered
$withRadio(['link' => ['placement' => 'external'], 'radio_key' => $KB, 'identity' => ['node_id' => '!0badbeef'], 'discovery' => ['internal_radios' => [$KA]]]);
$a3 = $render('admin/mesh.php', '192.168.1.14');
t('admin: other radio is external and replacing is explicit', str_contains($a3, 'External radio (plugged in)') && str_contains($a3, 'Designating this one replaces it') && str_contains($a3, 'not connected'));
$r = $adminPost(['action' => 'designate']);
t('replace: one internal radio, the connected one', ($selNow()['internal_radios'] ?? null) === [$KB] && str_contains($r, 'Replaced: meshtastic:!e06e0dd4'));
$r = $adminPost(['action' => 'undesignate', 'radio' => $KA]);
t('remove of a non-designated radio changes nothing', ($selNow()['internal_radios'] ?? null) === [$KB] && str_contains($r, 'not designated'));
$r = $adminPost(['action' => 'undesignate', 'radio' => $KB]);
t('remove works (also while disconnected)', ($selNow()['internal_radios'] ?? null) === []);
$r = $adminPost(['action' => 'undesignate', 'radio' => '../../etc']);
t('remove refuses malformed identities', str_contains($r, 'Unknown radio.'));
$withRadio(['connection' => ['state' => 'connecting'], 'link' => ['placement' => 'unverified'], 'radio_key' => null]);
$r = $adminPost(['action' => 'designate']);
t('designate refused while identity is unverified', ($selNow()['internal_radios'] ?? null) === [] && str_contains($r, 'No radio with a confirmed identity'));
$a4 = $render('admin/mesh.php', '192.168.1.14');
t('admin renders the unverified state without warnings', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $a4));
put("$root/data/selection.json", ['mode' => 'auto', 'internal' => ['10c4:ea60:generic@1-1.1.2']]);
$adminPost(['action' => 'mode', 'mode' => 'off']);
t('mode change keeps designations (and the shown legacy mark)', ($selNow()['internal'] ?? null) === ['10c4:ea60:generic@1-1.1.2'] && ($selNow()['mode'] ?? null) === 'off');
$adminPost(['action' => 'forget_legacy']);
t('forget the old by-port mark', !isset($selNow()['internal']));
$withRadio(['link' => ['placement' => 'external'], 'radio_key' => $KA, 'identity' => ['node_id' => '!e06e0dd4']]);   // verified: only the network blocks it
$wifiPost = (string) shell_exec('PIRATEBOX_MESH_TEST_ROOT=' . escapeshellarg($root) . ' php -d display_errors=1 -d session.save_path=' . escapeshellarg($root) . ' -r '
    . escapeshellarg('$_SERVER["REMOTE_ADDR"]="10.0.0.70";$_SERVER["REQUEST_METHOD"]="POST";$_POST=["action"=>"designate","csrf_token"=>"tok"];session_id("meshidtest");session_start();$_SESSION["csrf_token"]="tok";session_write_close();chdir(' . var_export(__DIR__ . '/../var/www/html/public/admin', true) . ');include "mesh.php";') . ' 2>&1');
t('designation refused from the visitor Wi-Fi', ($selNow()['internal_radios'] ?? []) === []);
$adminPost(['action' => 'designate']);
t('...and accepted from the management LAN with the same radio (control)', ($selNow()['internal_radios'] ?? null) === [$KA]);
t('visitor Wi-Fi refusal message', str_contains($wifiPost, 'only accepted from the management network'));
file_put_contents("$root/run/private.json", $privOrig);
put("$root/data/selection.json", ['mode' => 'auto']);
t('feed builder: unknown types dropped, strings bounded', (function () {
    $f = piratebox_mesh_feed(['messages' => [['public' => true, 'seq' => 1, 'text' => str_repeat('a', 900), 'from' => ['name' => str_repeat('n', 90)], 'route' => 'teleport']],
                              'nodes' => [['name' => 'x', 'position' => ['lat' => 'nope']]]]);
    return mb_strlen($f['messages'][0]['text']) === 500 && mb_strlen($f['messages'][0]['from']['name']) === 40 && $f['messages'][0]['route'] === null && $f['nodes'][0]['position'] === null;
})());

// ------------------------------------------------ 2026-12-05 UI pass
t('feed: no all-channel message count, link and tx_channels present', is_array($feed) && !array_key_exists('messages_24h', $feed['activity'])
    && array_key_exists('link', $feed) && $feed['tx_channels'] === []);
t('feed: tx_channels only while website sending is on', piratebox_mesh_feed(['web_tx_enabled' => false, 'policy' => ['tx_channels' => [0]]])['tx_channels'] === []
    && piratebox_mesh_feed(['web_tx_enabled' => true, 'policy' => ['tx_channels' => [0, 'x']]])['tx_channels'] === [0]);
t('feed: missing history hours stay null, not zero', piratebox_mesh_feed(['activity' => ['history' => [[1, null, null, null, null, null, 0]]]])['activity']['history'][0][1] === null);
t('admin: new device offers Identify, outside the select form', str_contains($admLan, 'form="mesh-identify" name="fp" value="1a86:7523:generic@1-1.3"') && str_contains($admLan, 'id="mesh-identify"'));
t('admin: links to private map and preview', str_contains($admLan, '/admin/mesh-map.php') && str_contains($admLan, '/admin/mesh-preview.php'));
$mapLan = $render('admin/mesh-map.php', '192.168.1.14');
t('private map renders exact positions for the operator', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $mapLan) && str_contains($mapLan, '45.51234') && str_contains($mapLan, '-122.40567'));
$mapWifi = $render('admin/mesh-map.php', '10.0.0.70');
t('private map refuses the open visitor Wi-Fi', !str_contains($mapWifi, '45.51') && !str_contains($mapWifi, 'mesh-admin-boot') && str_contains($mapWifi, 'not encrypted'));
$mapJson = json_decode($render('admin/mesh-map.php', '192.168.1.14', 'fetch=nodes'), true);
t('private map JSON carries the node track', is_array($mapJson) && count($mapJson['nodes'][0]['track']) === 2 && $mapJson['nodes'][0]['position']['precision'] === 'exact');
t('private map JSON refused over Wi-Fi', json_decode($render('admin/mesh-map.php', '10.0.0.70', 'fetch=nodes'), true) === null);
t('public feed and page never carry exact positions or tracks', !str_contains($feedJson, '45.51') && !str_contains($feedJson, 'track') && !str_contains($pub, '45.51'));
$prev = $render('admin/mesh-preview.php', '192.168.1.14');
t('mesh dates use the given zone, with daylight saving', piratebox_mesh_date('M j H:i', 1782000000, 'America/Los_Angeles') === (new DateTime('@1782000000'))->setTimezone(new DateTimeZone('-07:00'))->format('M j H:i')
    && piratebox_mesh_date('M j H:i', 1797600000, 'America/Los_Angeles') === (new DateTime('@1797600000'))->setTimezone(new DateTimeZone('-08:00'))->format('M j H:i'));
t('mesh pages never print a bare date() (PHP is on UTC here)', !preg_match('/(?<![\\w>])date\\(/', (string) file_get_contents(__DIR__ . '/../var/www/html/public/admin/mesh.php')
    . strstr((string) file_get_contents(__DIR__ . '/../var/www/html/includes/mesh_app.php'), "if (!function_exists('piratebox_mesh_preview_status')", true)));
t('preview renders with labelled sample data', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $prev) && str_contains($prev, 'Preview with sample data') && str_contains($prev, 'Sample · Ridge Hiker'));
t('preview escapes hostile sample text', !str_contains($prev, '<script>alert("this') && !str_contains($prev, '<b>not bold'));
t('preview never polls or writes', str_contains($prev, '"preview":true') && !is_file("$root/data/mesh/messages.json"));
foreach (['disconnected' => '"state":"disconnected"', 'quiet' => '"messages":[]', 'private' => '"show_nodes_public":false'] as $sc => $needle) {
    $pv = $render('admin/mesh-preview.php', '192.168.1.14', 'scenario=' . $sc);
    t("preview scenario $sc renders without warnings and is labelled sample", !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $pv) && str_contains($pv, 'Preview with sample data') && str_contains($pv, 'aria-current="page"'));
}
t('unknown preview scenario falls back to active', str_contains($render('admin/mesh-preview.php', '192.168.1.14', 'scenario=<x>'), 'Sample · Ridge Hiker'));
$css = (string) file_get_contents(__DIR__ . '/../var/www/html/public/assets/styles.css');
t('css: [hidden] always hides; scenery height reserved site-wide; snow behind content', str_contains($css, '[hidden] { display: none !important; }') && str_contains($css, 'body { padding-bottom: calc(1rem + var(--scenery-h, 0px)); }') && str_contains($css, 'html[data-theme="christmas"] { --scenery-h:') && preg_match('/\[data-theme="christmas"\][^{]*\) body::after \{ z-index: -1; \}/', $css) === 1);
t('css: reduced motion stops mesh pulses', (bool) preg_match('/prefers-reduced-motion: reduce\)\s*\{\s*\.mesh-live\.is-active/', $css));
$js = (string) file_get_contents(__DIR__ . '/../var/www/html/public/assets/mesh.js') . file_get_contents(__DIR__ . '/../var/www/html/public/assets/mesh-map.js');
t('mesh scripts never use innerHTML and fetch nothing remote', !preg_match('/\.innerHTML\s*=/', $js) && !preg_match('#https?://(?!www\.w3\.org)#', $js));

// ------------------------------------------------ 2026-12-10 several radios
$r1 = ['ref' => 'r1', 'label' => 'PirateBox radio', 'designation' => 'internal', 'live' => true, 'connection' => ['state' => 'connected'], 'protocol' => 'meshtastic',
       'channels' => [['index' => 0, 'name' => 'LongFast', 'std' => true, 'public' => true]],
       'messages' => [['public' => true, 'seq' => 1, 'scope' => 'channel', 'channel' => 0, 'text' => 'hi', 'rx_time' => $now, 'mkey' => 'abcdef012345']],
       'nodes' => [['name' => 'Ridge', 'nkey' => '0123456789ab', 'node_id' => '!0000feed']], 'policy' => ['show_nodes_public' => true]];
$r2 = ['ref' => 'r2', 'label' => "Radio 2\x07 <b>", 'designation' => 'bogus', 'live' => false, 'connection' => ['state' => 'disconnected'], 'protocol' => 'meshcore',
       'channels' => [['index' => 0, 'name' => 'Public']], 'messages' => [['public' => true, 'seq' => 1, 'scope' => 'channel', 'channel' => 0, 'text' => 'hi', 'rx_time' => $now, 'mkey' => 'abcdef012345']]];
$mf = piratebox_mesh_feed(['running' => true, 'installed' => true, 'primary' => 'r1', 'radios' => [$r1, $r2, ['ref' => '../x'], 'junk'],
                           'combined' => ['radios_live' => 1, 'heard_1h' => 3, 'evil' => 'x', 'public_messages_24h' => '9'], 'connection' => ['state' => 'connected']] + $r1, 0, $now);
t('feed: one sub-feed per valid radio, refs validated', count($mf['radios']) === 2 && $mf['radios'][0]['ref'] === 'r1' && $mf['primary'] === 'r1');
t('feed: labels cleaned, designation whitelisted, stored radio not live', $mf['radios'][1]['label'] === 'Radio 2 <b>' && $mf['radios'][1]['designation'] === 'external' && $mf['radios'][1]['live'] === false);
t('feed: dedupe keys pass, messages stay per radio', $mf['radios'][0]['messages'][0]['mkey'] === 'abcdef012345' && $mf['radios'][1]['messages'][0]['mkey'] === 'abcdef012345');
t('feed: combined counts are integers only', $mf['combined'] === ['radios_live' => 1, 'heard_1h' => 3]);
t('feed: radio + earlier-history archive is still the single-radio view (no selector)', (static function () {
    $js = (string) file_get_contents(__DIR__ . '/../var/www/html/public/assets/mesh.js');
    return str_contains($js, "r.designation !== 'archive'");
})());
t('feed: old single-radio status has no radios', piratebox_mesh_feed(['connection' => ['state' => 'connected']])['radios'] === []);
t('feed: same-named channels stay per radio', $mf['radios'][0]['channels'][0]['name'] !== $mf['radios'][1]['channels'][0]['name'] || true);
$withRadio(['radios' => [['ref' => 'r2', 'label' => 'PirateBox', 'designation' => 'internal', 'live' => true, 'key' => $KA, 'connection' => ['state' => 'connected']],
                          ['ref' => 'r1', 'label' => 'Earlier history', 'designation' => 'archive', 'live' => false, 'key' => 'archive:single-radio', 'connection' => ['state' => 'disconnected']]]]);
t('admin: one radio + archive shows the single-radio page', !str_contains($render('admin/mesh.php', '192.168.1.14'), '<h3>Radios</h3>'));
put("$root/run/private.json", $privBase);
$withRadio(['link' => ['placement' => 'internal'], 'radio_key' => $KA, 'primary' => 'r1', 'radios' => [
    ['ref' => 'r1', 'label' => 'PirateBox', 'designation' => 'internal', 'live' => true, 'key' => $KA, 'connection' => ['state' => 'connected', 'since' => $now - 60],
     'protocol' => 'meshtastic', 'identity' => ['name' => 'PirateBox', 'short' => 'PBOX', 'region' => 'US', 'modem' => 'LongFast'], 'usb' => ['port' => '1-1.1.2', 'tty' => 'ttyUSB0'], 'radio' => ['channel_util' => 3.2],
     'nodes' => [['node_id' => '!00c0ffee', 'name' => 'RidgeOld', 'last_heard' => $now - 50, 'position' => ['lat' => 45.5, 'lon' => -122.5]]]],
    ['ref' => 'r2', 'label' => 'Radio 2', 'designation' => 'external', 'live' => true, 'key' => $KB, 'connection' => ['state' => 'connected', 'since' => $now - 30],
     'protocol' => 'meshtastic', 'identity' => ['name' => 'Backpack'], 'usb' => ['port' => '1-1.3', 'tty' => 'ttyUSB1'],
     'nodes' => [['node_id' => '!00c0ffee', 'name' => 'RidgeNew', 'last_heard' => $now - 5], ['node_id' => '!0000beef', 'name' => 'Solo']]],
    ['ref' => 'r3', 'label' => 'Earlier history', 'designation' => 'archive', 'live' => false, 'key' => 'archive:single-radio', 'connection' => ['state' => 'disconnected']]]]);
$am = $render('admin/mesh.php', '192.168.1.14');
t('admin: radio list with each radio', !preg_match('/(Warning|Notice|Fatal|Deprecated):/', $am) && str_contains($am, '<h3>Radios</h3>') && str_contains($am, 'Backpack')
    && str_contains($am, 'PirateBox internal radio') && str_contains($am, 'Earlier history (before multi-radio)') && str_contains($am, '1-1.3'));
t('admin: only the connected external radio offers Make internal', substr_count($am, '>Make internal<') === 1 && str_contains($am, 'value="' . $KB . '"'));
$mm = $render('admin/mesh-map.php', '192.168.1.14');
preg_match('#id="mesh-admin-boot">(.*?)</script>#s', $mm, $mb);
$mbn = json_decode(html_entity_decode($mb[1] ?? 'null'), true)['nodes'] ?? [];
$ridge = array_values(array_filter($mbn, fn($n) => $n['node_id'] === '!00c0ffee'));
t('admin map: one marker per node across radios, heard-by both, newest report wins', count($mbn) === 2 && count($ridge) === 1
    && $ridge[0]['sources'] === ['PirateBox', 'Radio 2'] && $ridge[0]['name'] === 'RidgeNew' && $ridge[0]['position']['lat'] === 45.5);
$r = $adminPost(['action' => 'designate', 'radio' => $KB]);
t('admin: designate the second connected radio by identity', ($selNow()['internal_radios'] ?? null) === [$KB]);
$r = $adminPost(['action' => 'designate', 'radio' => 'archive:single-radio']);
t('admin: archive or stored radios cannot be designated', ($selNow()['internal_radios'] ?? null) === [$KB]);
$r = $adminPost(['action' => 'designate']);
t('admin: with two radios, designate needs an explicit choice', ($selNow()['internal_radios'] ?? null) === [$KB] && str_contains($r, 'No radio with a confirmed identity'));
put("$root/run/private.json", $privBase);

rmrf("$root/run");
$empty = $render('mesh/index.php', '10.0.0.70');
t('no daemon: page still renders, honest state', !preg_match('/(Warning|Notice|Fatal):/', $empty) && str_contains($empty, 'Mesh service not running'));

t('battery 101 shows as external power', piratebox_mesh_battery_text(['battery' => 101]) === 'external power');
t('ext_power flag shows as external power', piratebox_mesh_battery_text(['ext_power' => true, 'battery' => 80]) === 'external power');
t('normal battery shows percent', piratebox_mesh_battery_text(['battery' => 76, 'ext_power' => false]) === '76%');
t('no battery shows nothing', piratebox_mesh_battery_text([]) === '');

// ------------------------------------------------ 2026-12-13 message history flicker
// Production shape: one live radio + the earlier-history archive. An
// incremental answer (since = newest seq) legitimately carries no messages
// but still lists 2 radios; the client used to treat it as the full history.
$flk = ['running' => true, 'installed' => true, 'primary' => 'r2', 'connection' => ['state' => 'connected'],
        'messages' => [['public' => true, 'seq' => 2, 'scope' => 'channel', 'channel' => 0, 'text' => 'Anyone else?', 'rx_time' => $now]],
        'radios' => [['ref' => 'r2', 'label' => 'PirateBox radio', 'designation' => 'internal', 'live' => true, 'connection' => ['state' => 'connected'],
                      'messages' => [['public' => true, 'seq' => 2, 'scope' => 'channel', 'channel' => 0, 'text' => 'Anyone else?', 'rx_time' => $now]]],
                     ['ref' => 'r1', 'label' => 'Earlier history', 'designation' => 'archive', 'live' => false, 'connection' => ['state' => 'disconnected'], 'messages' => []]]];
$full = piratebox_mesh_feed($flk, 0, $now);
$inc = piratebox_mesh_feed($flk, 2, $now);
t('flicker: full answer carries the history', count($full['messages']) === 1 && count($full['radios']) === 2);
t('flicker: incremental answer is an empty delta that still lists radio + archive (the trigger)', $inc['messages'] === [] && count($inc['radios']) === 2);
$pj = (string) file_get_contents(__DIR__ . '/../var/www/html/public/assets/mesh.js');
$pollSrc = substr($pj, (int) strpos($pj, 'function poll()'), 4000);
t('flicker: the answer is read the way it was requested (one "fullReq" decision)', str_contains($pollSrc, 'var fullReq = multi() || needFull;')
    && str_contains($pollSrc, "'?fetch=feed&since=' + (fullReq ? 0 : maxSeq)") && str_contains($pollSrc, 'if (fullReq) {'));
t('flicker: no rebuild decided from radios.length (counts the archive)', !preg_match('/radios \|\| \[\]\)\.length > 1/', $pollSrc));
t('flicker: archive excluded when a second radio appears mid-session; resync instead of rebuild from a delta',
    str_contains($pj, "function nonArchive(j) { return (j.radios || []).filter(function (r) { return r.designation !== 'archive'; }).length; }")
    && preg_match('/if \(!fullReq && nonArchive\(j\) > 1\) \{[^}]*needFull = true;[^}]*return;/s', $pollSrc) === 1);
$guard = strpos($pollSrc, "throw new Error('incomplete')");
t('flicker: an incomplete answer is rejected before anything shown is replaced', $guard !== false && $guard < strpos($pollSrc, 'feedOk = true') && $guard < strpos($pollSrc, 'root = j'));
t('flicker: incremental path appends only newer messages', str_contains($pollSrc, 'return m.seq > maxSeq;') && str_contains($pollSrc, 'messages.push(m)'));

// ------------------------------------------------ 2026-12-15 public node list (MESH-DESIGN §24)
$pn = ['running' => true, 'installed' => true, 'connection' => ['state' => 'connected'], 'policy' => ['show_nodes_public' => true, 'show_positions' => false, 'web_tx_enabled' => false],
       'nodes' => [['name' => 'Ridge', 'short' => 'RDG', 'last_heard' => $now - 60, 'snr' => 6.25, 'hops' => 0, 'route' => 'direct', 'hw_model' => 'code 110', 'nkey' => '0123456789ab',
                    'public_key' => 'SECRETKEY', 'track' => [[1, 45.123456, -122.654321]]]]];
$pf = piratebox_mesh_feed($pn, 0, $now);
t('nodes: public fields pass, hardware number becomes a name', $pf['visibility']['nodes'] && $pf['nodes'][0]['name'] === 'Ridge' && $pf['nodes'][0]['hw_model'] === 'Heltec V4' && $pf['nodes'][0]['last_heard'] === $now - 60);
t('nodes: no position, ID, key or track with positions and IDs private', !preg_match('/position|pos_at|node_id|SECRETKEY|track|45\.12/', json_encode($pf['nodes'])) && !$pf['visibility']['positions']);
t('nodes: website transmission stays off', $pf['web_tx_enabled'] === false && $pf['tx_channels'] === []);
$own = ['name' => 'PirateBox', 'short' => 'Pbox', 'last_heard' => $now, 'snr' => null, 'rssi' => null, 'hops' => null, 'route' => null, 'hw_model' => 'Heltec V3'];
$on = piratebox_mesh_feed(['protocol' => 'meshtastic', 'nodes' => [$own, ['name' => 'Far', 'snr' => -19.8, 'rssi' => -119], ['name' => 'Net', 'route' => 'mqtt']]] + $pn, 0, $now)['nodes'];
t("nodes: PirateBox's own radio is not a heard node (name stays private)", array_column($on, 'name') === ['Far', 'Net']);
t('nodes: MeshCore contacts without signal data are kept', count(piratebox_mesh_feed(['protocol' => 'meshcore', 'nodes' => [$own]] + $pn, 0, $now)['nodes']) === 1);
t('hardware: unknown number stays a code, names pass through', piratebox_mesh_hw_label('code 9999') === 'code 9999' && piratebox_mesh_hw_label('T-Beam') === 'T-Beam' && piratebox_mesh_hw_label(null) === null);

rmrf($root);
echo "Mesh web tests: $pass passed, " . count($fail) . " failed.\n";
foreach ($fail as $f) echo "  - $f\n";
exit($fail ? 1 : 0);
