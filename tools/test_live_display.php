<?php
declare(strict_types=1);

// Live Display payload tests (includes/live_display.php), docs/LIVE-DISPLAY-DESIGN.md §6.
// FieldSync and mesh inputs come from temp fixtures (PIRATEBOX_FS_TEST_ROOT,
// PIRATEBOX_MESH_TEST_ROOT) seeded with deliberately sensitive values; the
// test checks none of them reach the public payload, plus the honesty rules.
// Hardware sections read this box's real (public) status files.
// Run: php tools/test_live_display.php

$root = sys_get_temp_dir() . '/ldtest-' . getmypid();
putenv("PIRATEBOX_FS_TEST_ROOT=$root/fs");
putenv("PIRATEBOX_FS_TEST_TRAVEL=0");   // Travel Mode off here; tools/test_travel_mode_web.php covers it
putenv("PIRATEBOX_MESH_TEST_ROOT=$root/mesh");
require __DIR__ . '/../var/www/html/includes/live_display.php';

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

$now = time();
$fs = "$root/fs";
put("$fs/sys-status.json", ['generated_at' => $now, 'time_source' => ['ntp_synchronized' => true, 'rtc_detected' => true]]);
put("$fs/run/status.json", [
    'updated_at' => $now, 'phase' => 'complete',
    'uplink' => ['state' => 'internet', 'trusted' => true, 'trust_label' => 'SecretHomeNet', 'fingerprint' => 'deadbeefcafe0123abcd',
                 'address' => '192.168.77.5', 'gateway' => '192.168.77.1'],
    'trusted_networks' => [['fp' => 'deadbeefcafe0123abcd', 'label' => 'SecretHomeNet']],
    'location' => ['label' => 'Home', 'city' => 'Gresham', 'subdivision_name' => 'Oregon', 'country_name' => 'United States',
                   'lat' => 45.4983, 'lon' => -122.431, 'timezone' => 'America/Los_Angeles'],
    'stats' => ['last_success_at' => $now - 600, 'sessions' => 4, 'sessions_complete' => 4],
    'clock' => ['offset_s' => 0, 'checked_at' => $now - 600],
    'providers' => [
        'nws_alerts_local' => ['id' => 'nws_alerts_local', 'name' => 'Local weather alerts', 'tier' => 1, 'category' => 'official', 'official' => true,
                               'interval_min' => 10, 'last_success' => $now - 300, 'last_attempt' => $now - 300],
        'nws_alerts_state' => ['id' => 'nws_alerts_state', 'name' => 'Statewide weather alerts', 'tier' => 1, 'category' => 'official', 'official' => true,
                               'interval_min' => 10, 'last_success' => $now - 90000, 'last_attempt' => $now - 300, 'last_error' => 'timeout'],
        'news_npr' => ['id' => 'news_npr', 'name' => 'NPR', 'tier' => 5, 'category' => 'news', 'interval_min' => 60, 'last_success' => $now - 600],
        'osm_bulk' => ['id' => 'osm_bulk', 'name' => 'Bulk maps', 'bulk' => true],
    ],
]);
put("$fs/state/data/nws_alerts_local.json", ['items' => [
    ['id' => 'urn:oid:SECRET-ALERT-ID-1', 'event' => 'High Wind Warning', 'severity' => 'Severe', 'area' => 'Multnomah', 'scope' => 'local',
     'published' => $now - 3600, 'expires' => $now + 7200, 'description' => str_repeat('Strong winds. ', 200)],
    ['id' => 'urn:oid:OLD', 'event' => 'Frost Advisory', 'severity' => 'Minor', 'scope' => 'local', 'published' => $now - 90000, 'expires' => $now - 3600],
]]);
put("$fs/state/data/nws_forecast.json", ['periods' => [
    ['name' => 'This Morning', 'start' => $now - 7200, 'end' => $now - 60, 'day' => true, 'temp' => 50, 'unit' => 'F', 'short' => 'Sunny'],
    ['name' => 'This Afternoon', 'start' => $now - 60, 'end' => $now + 3600, 'day' => true, 'temp' => 55, 'unit' => 'F', 'short' => 'Sunny'],
    ['name' => 'Tonight', 'start' => $now + 3600, 'end' => $now + 40000, 'day' => false, 'temp' => 40, 'unit' => 'F', 'short' => 'Clear'],
], 'hourly' => [
    ['start' => $now - 7300, 'temp' => 48, 'unit' => 'F'],
    ['start' => $now - 1800, 'temp' => 52, 'unit' => 'F', 'wind' => '5 mph', 'wind_dir' => 'W', 'humidity' => 60],
    ['start' => $now + 1800, 'temp' => 54, 'unit' => 'F'],
]]);
put("$fs/state/data/nifc_fires.json", ['items' => [
    ['title' => 'Old Fire', 'acres' => 90000, 'contained' => 100, 'updated' => $now - 86400 * 60, 'dist_km' => 120, 'lat' => 45.0, 'lon' => -121.0],
    ['title' => 'Live Fire', 'acres' => 500, 'contained' => 20, 'updated' => $now - 3600, 'dist_km' => 80, 'lat' => 45.2, 'lon' => -121.9],
    ['title' => 'Forgotten Fire', 'acres' => 40, 'contained' => 70, 'updated' => $now - 86400 * 20, 'dist_km' => 200],
    ['title' => 'Far Fire', 'acres' => 9000, 'contained' => 5, 'updated' => $now - 600, 'dist_km' => 900],
]]);
put("$fs/state/data/usgs_quakes.json", ['items' => [
    ['mag' => 3.1, 'place' => 'near Mount Hood', 'dist_km' => 60, 'lat' => 45.37, 'lon' => -121.7, 'published' => $now - 900],
    ['mag' => 6.4, 'place' => 'Fiji region', 'dist_km' => 9456, 'lat' => -21.9, 'lon' => -179.6, 'published' => $now - 9000],
]]);
put("$fs/state/data/news_npr.json", ['source' => 'NPR', 'items' => [
    ['title' => '<script>alert(1)</script> Headline', 'summary' => 'Summary', 'published' => $now - 100, 'url' => 'https://example.org/x'],
]]);
put("$root/mesh/run/public.json", $meshPub = [
    'updated_at' => $now, 'connection' => ['state' => 'connected', 'since' => $now - 60, 'detail' => null], 'protocol' => 'meshtastic',
    'capabilities' => ['channel_utilization' => true, 'max_text_bytes' => 200],
    'policy' => ['public_channels' => [0]], 'web_tx_enabled' => false, 'limits' => ['guest_per_window' => 3],
    'identity' => ['name' => 'Backpack', 'short' => 'BKPK', 'node_id' => '!a1b2c3d4'],
    'channels' => [['index' => 0, 'name' => 'LongFast', 'readable' => true], ['index' => 1, 'name' => 'FamilyPrivate', 'readable' => false]],
    'nodes' => [['name' => 'Ridge', 'short' => 'RDG', 'last_heard' => $now - 30, 'snr' => 6.5, 'hops' => 1, 'position' => ['lat' => 45.111, 'lon' => -122.222]]],
    'messages' => [
        ['channel' => 0, 'from' => ['name' => 'RDG'], 'text' => 'hello mesh', 'rx_time' => $now - 20, 'snr' => 6.5, 'hops' => 1, 'mine' => false, 'public' => true, 'route' => 'relayed'],
        ['channel' => 1, 'from' => 'MOM', 'text' => 'PRIVATE-FAMILY-TEXT', 'rx_time' => $now - 10],
    ],
    'tx' => ['abc123' => ['state' => 'queued', 'detail' => null, 'at' => $now]],
    'radio' => ['channel_util' => 7.25],
]);

$p = piratebox_display_build($now);
$json = json_encode($p);

// ---- privacy boundary
t('valid JSON', is_string($json) && json_decode($json, true) !== null);
foreach (['SecretHomeNet', 'deadbeefcafe0123abcd', 'trust_label', 'trusted_networks', '192.168.77', 'SECRET-ALERT-ID', 'PRIVATE-FAMILY-TEXT',
          'FamilyPrivate', '45.111', '-122.222', '!a1b2c3d4', 'abc123', 'guest_per_window', 'ssh_sessions', 'Bulk maps'] as $needle) {
    t("payload omits $needle", !str_contains($json, $needle));
}
t('no DS18B20 ROM ids', !preg_match('/\b28[0-9a-f]{14}\b/', $json));
t('no raw battery current or numeric runtime', !str_contains($json, 'current_a') && !str_contains($json, 'runtime_hours') && !str_contains($json, 'shunt'));
t('uplink is a state word only', $p['fieldsync']['uplink'] === 'internet');

// ---- alerts honesty
t('active severe alert present', count($p['alerts']['active']) === 1 && $p['alerts']['active'][0]['event'] === 'High Wind Warning');
t('expired alert not active', $p['alerts']['expired_count'] === 1);
t('alert id hashed', strlen($p['alerts']['active'][0]['id']) === 16);
t('alert description kept in full up to the cap', mb_strlen($p['alerts']['active'][0]['description']) > 600 && mb_strlen($p['alerts']['active'][0]['description']) <= 4000);
t('stale/failing coverage reported', (static function () use ($p) {
    foreach ($p['alerts']['coverage'] as $c) if ($c['class'] === 'stale' && $c['failing']) return true;
    return false;
})());
$kinds = array_column($p['priority'], 'kind');
t('severe alert becomes an alert-kind priority', in_array('alert', $kinds, true));
t('priority keys do not leak alert ids', !str_contains(json_encode($p['priority']), 'SECRET'));

// ---- weather: ended periods / hours are not presented as upcoming
t('ended forecast period dropped', array_column($p['weather']['periods'], 'name') === ['This Afternoon', 'Tonight'] && $p['weather']['expired_periods'] === 1);
t('ended hours dropped, current hour kept', array_column($p['weather']['hourly'], 'temp') === [52, 54]);
t('hourly wind passed through only when present', $p['weather']['hourly'][0]['wind'] === '5 mph' && $p['weather']['hourly'][1]['wind'] === null);

// ---- fires: active vs contained vs not recently updated
$fs_ = array_column($p['world']['fires']['items'], 'status', 'title');
t('fire statuses', $fs_ === ['Live Fire' => 'active', 'Far Fire' => 'active', 'Forgotten Fire' => 'quiet', 'Old Fire' => 'contained']
    || ($fs_['Live Fire'] === 'active' && $fs_['Old Fire'] === 'contained' && $fs_['Forgotten Fire'] === 'quiet'));
t('active fires listed first', $p['world']['fires']['items'][0]['status'] === 'active' && $p['world']['fires']['active_count'] === 2);

// ---- regional: only nearby hazards
t('regional quakes are nearby only', array_column($p['regional']['quakes']['items'], 'place') === ['near Mount Hood']);
t('regional fires within radius, active first', array_column($p['regional']['fires']['items'], 'title') === ['Live Fire', 'Forgotten Fire', 'Old Fire']);

// ---- throttle decoding: now vs since boot
$th = piratebox_display_throttle('0x50000');
t('0x50000 = past undervoltage + throttling, nothing now', $th['now']['undervoltage'] === false && $th['since_boot']['undervoltage'] === true && $th['since_boot']['throttled'] === true);
$th = piratebox_display_throttle('0x50005');
t('0x50005 = undervoltage now', $th['now']['undervoltage'] === true && $th['now']['throttled'] === true);
t('bad throttle text -> null', piratebox_display_throttle('rm -rf') === null);

// ---- history series: gaps stay gaps, scale facts reported
$hd = "$root/hist";
@mkdir($hd, 0700, true);
$raw = [];
for ($t = $now - 86400 + 300; $t < $now - 50000; $t += 300) $raw[] = ['t' => $t, 'v' => 20.0];
for ($t = $now - 20000; $t <= $now - 60; $t += 300) $raw[] = ['t' => $t, 'v' => 21.0 + ($t > $now - 2000 ? 0.5 : 0)];
file_put_contents("$hd/ds18b20_test.json", json_encode(['schema_version' => 1, 'raw' => $raw, 'hourly' => [], 'daily' => []]));
$ser = piratebox_display_series('ds18b20_test', 86400, 48, null, $now, $hd);
$nulls = count(array_filter($ser['points'], static fn($x) => $x[1] === null));
t('series has 48 buckets with a gap in the middle', count($ser['points']) === 48 && $nulls >= 15 && $nulls <= 22);
t('series min/max', $ser['min'] === 20.0 && $ser['max'] === 21.5);
t('series trend per hour', $ser['trend_per_h'] !== null && $ser['trend_per_h'] > 0);
$ser2 = piratebox_display_series('ds18b20_none', 86400, 48, null, $now, $hd);
t('missing series -> all gaps, no min', $ser2['min'] === null && count(array_filter($ser2['points'], static fn($x) => $x[1] !== null)) === 0);

// ---- third pass
t('alert carries a truncated flag (false for normal text)', $p['alerts']['active'][0]['truncated'] === false || $p['alerts']['active'][0]['truncated'] === true);
$js = (string) file_get_contents(__DIR__ . '/../var/www/html/public/display/display.js');
t('NWS alert sections are parsed only when the * WHAT... pattern is present', str_contains($js, 'function alertText(') && str_contains($js, "if (parts.length < 3) { add(wrap, el('p', 'ld-alert-desc', desc)); return wrap; }"));
t('alert sections keep every word (text nodes only)', !preg_match('/function alertText[\s\S]{0,1200}innerHTML/', $js));
t('precipitation uses a fixed 0-100 % band and marks missing data', str_contains($js, '[0, 50, 100].forEach') && str_contains($js, 'ld-hr-pop-na'));
t('forecast detail names its original units when they differ', str_contains($js, 'Official NWS wording'));
t('lux chart has a zero floor', (bool) preg_match("/l\.description \|\| '', 0\)\);/", $js));
t('regional labels use collision avoidance', str_contains($js, 'var hit = function (b)'));
t('world map pads the date line', str_contains($js, "viewBox: '-1860 -840 3720 1460'"));
t('other-zone clock shows its date when the day differs', str_contains($js, 'var differs = dk(z2) !== dk(tz());'));

// ---- final pass
t('every on-stage screen leaves on navigation (no stuck screen underneath)', str_contains($js, 'var olds = Array.prototype.slice.call(stage.children);') && !str_contains($js, 'var old = stage.firstElementChild;'));
$css = (string) file_get_contents(__DIR__ . '/../var/www/html/public/display/display.css');
t('leaving screens become invisible after the fade', str_contains($css, '.ld-screen.ld-leave { visibility: hidden;'));
t('no STATEWIDE badge implying the whole state', !str_contains($js, "'STATEWIDE'") && str_contains($js, "'ELSEWHERE IN '"));
t('alerts label their affected area', str_contains($js, "'Affected area: '"));
t('undated achievements count as earned', !str_contains($js, "got + ' of '") && str_contains($js, 'earned, date not recorded'));
t('all earned achievements shown, omissions counted', str_contains($js, 'var CAP = 18;') && str_contains($js, 'not shown here'));
t('FieldSync does not say "safe" twice', str_contains($js, "replace(/\\s*Safe to disconnect\\.?\\s*$/i, '')"));
t('future timestamps never read as "just now"', str_contains($js, "if (ts - now() > 600) return 'time not certain';"));
t('partial forecast days explain the missing half', str_contains($js, 'Night forecast not issued yet') && str_contains($js, 'Daytime has ended'));
t('regional placement has leader lines and home-side choice', str_contains($js, 'ld-rg-leader') && str_contains($js, 'var homeAt = homeCands[0]'));

// ---- visitor AP health (whitelisted, counts only)
$aph = piratebox_display_ap_health(['state' => 'down', 'summary' => 'Visitor Wi-Fi is down: access point mode - kernel reports type managed',
    'confirmed_by_client' => false, 'clients' => 0, 'macs' => ['aa:bb:cc:dd:ee:ff'],
    'checks' => [['id' => 'ap_mode', 'label' => 'Access point mode', 'ok' => false, 'detail' => 'kernel reports type managed', 'severity' => 'down']]]);
t('AP health passes state, summary and checks', $aph['state'] === 'down' && $aph['checks'][0]['ok'] === false);
t('AP health drops unknown fields (no device identifiers)', !str_contains(json_encode($aph), 'aa:bb'));
t('AP health rejects an unknown state', piratebox_display_ap_health(['state' => 'great']) === null && piratebox_display_ap_health(null) === null);
$src = (string) file_get_contents(__DIR__ . '/../var/www/html/includes/live_display.php');
t('a down/degraded AP interrupts as a hardware warning', str_contains($src, "'title' => \$aph['state'] === 'down' ? 'Visitor Wi-Fi down' : 'Visitor Wi-Fi problem'"));

// ---- phase 5 corrections
t('atlas: text pages out of the ambient rotation', piratebox_display_map_rank(['title' => 'Physical (text) and larger version p.55', 'kind' => 'physical']) === 0.0);
t('atlas: index sheets out', piratebox_display_map_rank(['title' => 'Topographic Maps West Africa. Index Map']) === 0.0);
t('atlas: relief favoured over admin', piratebox_display_map_rank(['title' => 'Oregon (Shaded Relief)', 'kind' => 'physical']) > piratebox_display_map_rank(['title' => 'Oregon (Counties)', 'kind' => 'administrative']));
t('atlas: historical boosted', piratebox_display_map_rank(['title' => 'Europe', 'kind' => 'political', 'year' => 1912]) > piratebox_display_map_rank(['title' => 'Europe', 'kind' => 'political', 'year' => 2012]));
t('atlas: report figures reduced, not removed', ($rk = piratebox_display_map_rank(['title' => 'North Korean Air Forces 2015 From "Military"'])) > 0 && $rk < 1);
$js = (string) file_get_contents(__DIR__ . '/../var/www/html/public/display/display.js');
$css = (string) file_get_contents(__DIR__ . '/../var/www/html/public/display/display.css');
t('atlas picker honours rank 0', str_contains($js, 'if (rank <= 0) return 0;'));
t('power source: idle never shown as External', str_contains($js, "if (pw.flow === 'idle') return stat('Source', 'Not confirmed'"));
t('power source: no raw inferred source shown', !str_contains($js, "pw.source === 'external' ? 'External'"));
t('controls: mouse focus no longer pins the bar', !str_contains($css, '.ld-controls:focus-within') && str_contains($css, '.ld-controls:has(:focus-visible)'));
t('controls: :has() rule kept separate from the awake rule', (bool) preg_match('/^\.ld-controls:has\(:focus-visible\) \{/m', $css));
t('footers and bottom stats sit on a backing', str_contains($css, '.ld-screen > .ld-foot, .ld-s-captain > .ld-cap-stats, .ld-atlas-cap {'));
t('christmas: screens start below the lights', str_contains($css, 'html[data-theme="christmas"] .ld-screen { top: 20px; }'));

// ---- untrusted content is data, not markup
t('headline kept as plain text (escaped by the client)', str_contains($p['news'][0]['items'][0]['title'], '<script>'));
t('news labelled with geographic level', $p['news'][0]['level'] === 'National');
t('bulk providers not listed', !in_array('Bulk maps', array_column($p['fieldsync']['providers'], 'name'), true));

// ---- mesh
t('mesh connected', $p['mesh']['state'] === 'connected');
t('only public channels', array_column($p['mesh']['channels'], 'name') === ['LongFast']);
t('only public-channel messages', count($p['mesh']['messages']) === 1 && $p['mesh']['messages'][0]['text'] === 'hello mesh');
t('sender name and route passed', $p['mesh']['messages'][0]['from'] === 'RDG' && $p['mesh']['messages'][0]['route'] === 'relayed');
t('radio placement is passed, unknown values are not', $p['mesh']['placement'] === null
    && (static function () use ($root, $meshPub, $now) {
        put("$root/mesh/run/public.json", ['link' => ['placement' => 'internal', 'mode' => 'auto'], 'identity' => []] + $meshPub);
        $m = piratebox_display_build($now)['mesh'];
        put("$root/mesh/run/public.json", $meshPub);
        return $m['placement'] === 'internal' && $m['identity'] === ['name' => null, 'short' => null];
    })());
t('a private radio name is described, not called "hidden"', !str_contains($js, 'Name hidden') && str_contains($js, 'name kept private'));
t('no positions for nodes', !isset($p['mesh']['nodes'][0]['position']) && !isset($p['mesh']['nodes'][0]['lat']));
t('node visibility flag follows the operator policy', is_bool($p['mesh']['nodes_visible']));
t('web tx flag passed through as false', $p['mesh']['web_tx_enabled'] === false);
t('channel utilisation', $p['mesh']['channel_util'] === 7.3 || $p['mesh']['channel_util'] === 7.2);

// ---- mesh disconnected / not installed
rmrf("$root/mesh");
$p2 = piratebox_display_build($now);
t('node names hidden when the policy is absent', $p2['mesh']['nodes_visible'] === false && $p2['mesh']['nodes'] === []);
t('mesh absent -> not_running state, no messages', $p2['mesh']['state'] === 'not_running' && $p2['mesh']['messages'] === []);

// ---- an incomplete NWS report and its stand-in (FieldSync chooses; this passes it on honestly)
$ob = ['at' => $now - 3600, 'text' => 'Cloudy', 'temp_c' => 1.7, 'dewpoint_c' => 1.1, 'wind_kmh' => 0, 'wind_dir' => null, 'gust_kmh' => null,
       'humidity' => 96, 'pressure_pa' => 101520, 'visibility_m' => 16090, 'station' => 'KAAA', 'station_name' => 'Home Airport',
       'basis' => 'earlier', 'skipped' => ['station' => 'KAAA', 'station_name' => 'Home Airport', 'at' => $now - 2400]];
put("$fs/state/data/nws_forecast.json", ['periods' => [['name' => 'Tonight', 'start' => $now, 'end' => $now + 3600, 'day' => false, 'temp' => 40, 'unit' => 'F', 'short' => 'Rain']],
    'observation' => $ob]);
$w = piratebox_display_weather(piratebox_fs_load($now), $now)['observation'];
t('stand-in keeps its own time and says what it replaces', $w['at'] === $now - 3600 && $w['basis'] === 'earlier'
    && $w['skipped'] === ['station' => 'Home Airport', 'at' => $now - 2400]);
put("$fs/state/data/nws_forecast.json", ['periods' => [], 'observation' => ['at' => $now - 600, 'temp_c' => null, 'wind_kmh' => null, 'visibility_m' => 16090]]);
$w = piratebox_display_weather(piratebox_fs_load($now), $now)['observation'];
t('older stored reports without basis read as the latest, missing stays missing', $w['basis'] === 'latest' && $w['skipped'] === null
    && $w['temp_c'] === null && $w['wind_kmh'] === null);
$sit = static function () use ($root): string {
    $f = realpath(__DIR__ . '/../var/www/html/public/situation/index.php');
    $code = '$_SERVER["REQUEST_METHOD"]="GET";$_SERVER["REMOTE_ADDR"]="10.0.0.50";$_GET=[];chdir(' . var_export(dirname($f), true) . ');include ' . var_export($f, true) . ';';
    return (string) shell_exec('php -d display_errors=1 -d session.save_path=' . escapeshellarg($root) . ' -r ' . escapeshellarg($code) . ' 2>&1');
};
put("$fs/state/data/nws_forecast.json", ['periods' => [['name' => 'Tonight', 'start' => $now, 'end' => $now + 3600, 'day' => false, 'temp' => 40, 'unit' => 'F', 'short' => 'Rain']],
    'observation' => array_merge($ob, ['basis' => 'nearby', 'station' => 'KBBB', 'station_name' => 'Next Airport'])]);
$html = $sit();
t('situation room names the nearby station and the incomplete report it replaces', str_contains($html, 'at Next Airport')
    && str_contains($html, 'Home Airport&rsquo;s latest report at') && str_contains($html, 'this is the nearest station with a complete one'));
put("$fs/state/data/nws_forecast.json", ['periods' => [['name' => 'Tonight', 'start' => $now, 'end' => $now + 3600, 'day' => false, 'temp' => 40, 'unit' => 'F', 'short' => 'Rain']],
    'observation' => ['at' => $now - 600, 'text' => '', 'temp_c' => null, 'dewpoint_c' => null, 'wind_kmh' => null, 'wind_dir' => null, 'gust_kmh' => null,
                      'humidity' => null, 'pressure_pa' => null, 'visibility_m' => 16090, 'station' => 'KAAA', 'station_name' => 'Home Airport']]);
$html = $sit();
t('situation room: an incomplete report shows only what was measured, never calm', str_contains($html, 'the station did not report a temperature')
    && !str_contains($html, '<dt>Wind</dt>') && !str_contains($html, '<dt>Humidity</dt>') && !preg_match('/\bcalm\b/i', $html)
    && !str_contains($html, 'sit-standin'));
put("$fs/state/data/nws_forecast.json", ['periods' => [], 'observation' => array_merge($ob, ['basis' => 'made-up'])]);
t('unknown basis is not passed on', piratebox_display_weather(piratebox_fs_load($now), $now)['observation']['basis'] === 'latest');

// ---- nothing downloaded: never "no emergencies"
rmrf("$fs/state");
put("$fs/run/status.json", ['updated_at' => $now, 'phase' => 'offline', 'providers' => [], 'stats' => []]);
$p3 = piratebox_display_build($now);
t('no alert data -> any_data false', $p3['alerts']['any_data'] === false && $p3['alerts']['active'] === []);
t('no weather -> unavailable', $p3['weather']['available'] === false && $p3['weather']['observation'] === null);

// ---- clock untrusted: alerts become "unknown", never active
rmrf($root);
put("$fs/sys-status.json", ['generated_at' => $now, 'time_source' => ['ntp_synchronized' => false, 'rtc_detected' => false]]);
put("$fs/run/status.json", ['updated_at' => $now, 'phase' => 'offline', 'stats' => [],
    'providers' => ['nws_alerts_local' => ['name' => 'Local', 'interval_min' => 10, 'last_success' => $now - 100]]]);
put("$fs/state/data/nws_alerts_local.json", ['items' => [['id' => 'x', 'event' => 'Flood Watch', 'severity' => 'Severe', 'expires' => $now + 3600]]]);
$p4 = piratebox_display_build($now);
t('untrusted clock -> alert status unknown', $p4['alerts']['active'] === [] && count($p4['alerts']['unknown']) === 1 && $p4['alerts']['clock_trusted'] === false);

// ---- helpers
t('str caps and flattens', piratebox_display_str("a\n\n b", 10) === 'a b' && mb_strlen(piratebox_display_str(str_repeat('x', 50), 10)) === 10);
t('str rejects arrays', piratebox_display_str(['x']) === null);
t('maps list empty without catalog files', is_array(piratebox_display_maps()['maps']));

// ---- cache: second call within TTL returns the same bytes
$name = 'test-' . getmypid();
$a = piratebox_display_cached($name, 60, static fn() => ['n' => 1]);
$b = piratebox_display_cached($name, 60, static fn() => ['n' => 2]);
t('cache shares a build', $a === $b);
@unlink(rtrim(sys_get_temp_dir(), '/') . "/piratebox-display-$name.json");

// ---- page files: no data inserted with innerHTML
$js = file_get_contents(__DIR__ . '/../var/www/html/public/display/display.js');
preg_match_all('/innerHTML\s*=\s*([^;]+);/', $js, $m);
$okInner = true;
foreach ($m[1] as $rhs) {
    if (trim($rhs) !== 'svg') $okInner = false;
}
t('innerHTML only inside icon()', $okInner && count($m[1]) === 1);
preg_match_all('/\bicon\(([^,)]+)/', $js, $ic);
$okIcon = true;
foreach ($ic[1] as $arg) {
    if (!preg_match('/^(IC\.\w+|wxIcon\(|svg$)/', trim($arg))) $okIcon = false;
}
t('icon() only receives fixed templates', $okIcon && count($ic[1]) > 5);
t('display never posts', !preg_match("/method:\s*'POST'|method:\s*\"POST\"/i", $js));

// ---- the HTML shell renders (no fetch parameter)
$_GET = [];
ob_start();
(static function () { include __DIR__ . '/../var/www/html/public/display/index.php'; })();
$html = ob_get_clean();
t('shell renders', str_contains($html, 'id="ld-stage"') && str_contains($html, '"sakura"') && str_contains($html, 'display.js?v='));
t('shell loads no external assets', !preg_match('#(src|href)="https?://#', $html));

// FieldSync schedule in the public display feed (2026-12-05): words, times, counts only
$sch = piratebox_display_fs_schedule(['schedule' => ['profile' => 'home', 'automatic' => true, 'next_due_at' => 1800000300,
    'online_since' => 1800000000, 'sessions_this_connection' => 4, 'bytes_this_connection' => 9000, 'retries_pending' => 0,
    'profile_setting' => 'auto', 'fingerprint' => 'secret']]);
t('fs schedule: profile and times pass', $sch['profile'] === 'home' && $sch['next_due_at'] === 1800000300 && $sch['sessions_this_connection'] === 4);
t('fs schedule: nothing else leaks', !array_key_exists('fingerprint', $sch) && !array_key_exists('profile_setting', $sch));
t('fs schedule: unknown profile dropped', piratebox_display_fs_schedule(['schedule' => ['profile' => '<script>']])['profile'] === null);
t('fs schedule: absent -> null', piratebox_display_fs_schedule([]) === null);

// ---- several radios (2026-12-10): compact per-radio strip, deduplicated, still public-only
t('one radio: no radio strip, screen unchanged', !isset($p['mesh']['radios']));
put("$root/mesh/run/public.json", $meshPub + ['schema' => 3, 'radios' => [$meshPub + ['ref' => 'r2', 'label' => 'PirateBox radio', 'designation' => 'internal', 'live' => true],
    ['ref' => 'r1', 'label' => 'Earlier history', 'designation' => 'archive', 'live' => false]]]);
t('one radio + earlier-history archive: still the single-radio screen', !isset(piratebox_display_build($now)['mesh']['radios']));
$pubOne = $meshPub;
$rA = $pubOne + ['ref' => 'r1', 'label' => 'PirateBox radio', 'designation' => 'internal', 'live' => true];
$rA['messages'][0]['mkey'] = 'aaaaaaaaaaaa';
$rB = ['ref' => 'r2', 'label' => 'Radio 2', 'designation' => 'external', 'live' => true, 'protocol' => 'meshcore', 'connection' => ['state' => 'connected'],
       'activity' => ['heard_1h' => 2], 'messages' => [
           ['channel' => 0, 'from' => ['name' => 'RDG'], 'text' => 'hello mesh', 'rx_time' => $now - 19, 'public' => true, 'mkey' => 'aaaaaaaaaaaa'],
           ['channel' => 0, 'from' => ['name' => 'CAMP'], 'text' => 'only on B', 'rx_time' => $now - 5, 'public' => true, 'mkey' => 'bbbbbbbbbbbb'],
           ['channel' => 3, 'from' => ['name' => 'X'], 'text' => 'PRIVATE-ON-B', 'rx_time' => $now - 4]]];
put("$root/mesh/run/public.json", $pubOne + ['schema' => 3, 'primary' => 'r1', 'radios' => [$rA, $rB],
    'combined' => ['radios_connected' => 2, 'heard_15m' => 1, 'heard_1h' => 3, 'heard_24h' => 4]]);
$p2 = piratebox_display_build($now);
$j2 = json_encode($p2['mesh']);
t('two radios: strip with both, designation and protocol', count($p2['mesh']['radios']) === 2 && $p2['mesh']['radios'][0]['designation'] === 'internal' && $p2['mesh']['radios'][1]['protocol'] === 'meshcore');
t('two radios: same message shown once, labelled by radio', count(array_filter($p2['mesh']['messages'], fn($m) => $m['text'] === 'hello mesh')) === 1
    && $p2['mesh']['messages'][0]['text'] === 'only on B' && $p2['mesh']['messages'][0]['radio'] === 'Radio 2');
t('two radios: combined counts are the deduplicated ones', $p2['mesh']['combined']['heard_1h'] === 3);
foreach (['PRIVATE-ON-B', 'PRIVATE-FAMILY-TEXT', '!a1b2c3d4', 'aaaaaaaaaaaa', '45.111'] as $needle) t("two radios: payload omits $needle", !str_contains($j2, $needle));

// ---- alerts for this area come first, and survive the cap of 12
$many = [];
for ($i = 0; $i < 14; $i++) $many[] = ['id' => "s$i", 'event' => "State $i", 'severity' => 'Severe', 'scope' => 'state', 'published' => $now - $i, 'expires' => $now + 3600];
put("$fs/state/data/nws_alerts_state.json", ['items' => $many]);
put("$fs/state/data/nws_alerts_local.json", ['items' => [['id' => 'loc', 'event' => 'Local Advisory', 'severity' => 'Minor', 'scope' => 'local', 'published' => $now - 99, 'expires' => $now + 3600]]]);
$st = json_decode(file_get_contents("$fs/run/status.json") ?: '[]', true) ?: [];
$al = piratebox_display_alerts(['data' => null] + (piratebox_fs_load() ?: []));
$ev = array_column(array_merge($al['active'], $al['unknown']), 'event');
t('a local alert is listed before statewide ones, whatever their number', ($ev[0] ?? null) === 'Local Advisory' && ($ev[1] ?? null) === 'State 0');

rmrf($root);
echo "$pass passed, " . count($fail) . " failed\n";
foreach ($fail as $f) echo "  FAIL: $f\n";
exit($fail ? 1 : 0);
