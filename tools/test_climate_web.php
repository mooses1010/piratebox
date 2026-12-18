<?php
declare(strict_types=1);
// Enclosure climate (BME280) on the web side: includes/climate.php, the
// history catalog, the admin table, the Live Display feed and the real
// Environment page run against a temporary export and history directory.
// Run: php tools/test_climate_web.php

$tmp = sys_get_temp_dir() . '/pb-climate-' . getmypid();
mkdir($tmp);
register_shutdown_function(static function () use ($tmp): void {
    foreach (glob($tmp . '/*') ?: [] as $f) {
        unlink($f);
    }
    rmdir($tmp);
});
define('PIRATEBOX_ESP32_PUBLIC_FILE', $tmp . '/esp32.json');
define('PIRATEBOX_HISTORY_DIR', $tmp);
define('PIRATEBOX_TEMP_UNIT_FILE', $tmp . '/unit.json');
$web = __DIR__ . '/../var/www/html';
require_once $web . '/includes/climate.php';
require_once $web . '/includes/live_display.php';
require_once $web . '/includes/capability_state.php';

$pass = $fail = 0;
function ok(string $what, bool $cond): void
{
    global $pass, $fail;
    $cond ? $pass++ : $fail++;
    if (!$cond) {
        echo "FAIL: $what\n";
    }
}
$now = time();
$good = ['ok' => true, 'temp_c' => 25.0, 'humidity_pct' => 50.4, 'pressure_hpa' => 1008.31, 'dew_point_c' => 13.9, 'age_s' => 2, 'chip_id' => '0x60'];
$commissioned = [];
foreach (range(1, 5) as $i) {
    $commissioned["28000000000000a$i"] = ['name' => null, 'physical_index' => $i];
}
$make = static fn(array $over = []): array => $over + [
    'generated_at' => $now, 'connected' => true, 'stale' => false, 'fw_version' => '0.3.0', 'uptime_ms' => 1000,
    'capabilities' => ['temp_internal', 'bme280'], 'known_capabilities' => ['bme280'],
    'sensors' => ['temp_internal' => ['ok' => true, 'value' => 40.0], 'bme280' => $good,
                  'ds18b20' => ['bus_ok' => null, 'probes' => [], 'commissioned' => $commissioned]],
];
$ex = static fn(array $d, bool $stale = false): array => ['data' => $d, 'stale' => $stale];
$history = static function (string $id, array $points) use ($tmp): void {
    file_put_contents("$tmp/$id.json", json_encode(['raw' => array_map(static fn($p) => ['t' => $p[0], 'v' => $p[1]], $points), 'hourly' => [], 'daily' => []]));
};

// --- reading -----------------------------------------------------------
$c = piratebox_get_climate($ex($make()));
ok('good reading available', $c['available'] && $c['installed'] && $c['temp_c'] === 25.0 && $c['dew_point_c'] === 13.9);
ok('no problem text for a good reading', piratebox_climate_problem($c) === '');
$cases = [
    'disconnected' => [['capabilities' => ['bme280'], 'sensors' => ['bme280' => ['ok' => false, 'err' => 'disconnected']]], false, 'disconnected'],
    'wrong chip' => [['capabilities' => [], 'known_capabilities' => [], 'sensors' => ['bme280' => ['ok' => false, 'err' => 'wrong_chip', 'chip_id' => '0x58']]], false, 'wrong sensor type (not a BME280)'],
    'unplugged at boot' => [['capabilities' => [], 'sensors' => []], false, 'disconnected'],
    'heartbeat stale' => [['stale' => true], false, 'not updating'],
    'link down' => [['connected' => false], false, 'disconnected'],
    'export stale' => [[], true, 'disconnected'],
];
foreach ($cases as $name => [$over, $stale, $text]) {
    $c = piratebox_get_climate($ex($make($over), $stale));
    ok("$name: still listed", $c['installed']);
    ok("$name: no value shown", !$c['available'] && $c['temp_c'] === null && $c['pressure_hpa'] === null);
    ok("$name: says '$text' (got '" . piratebox_climate_problem($c) . "')", piratebox_climate_problem($c) === $text);
}
$c = piratebox_get_climate($ex($make(['capabilities' => [], 'known_capabilities' => [], 'sensors' => []])));
ok('never had one: not listed', !$c['installed']);

// --- units ---------------------------------------------------------------
$c = piratebox_get_climate($ex($make()));
$t = piratebox_climate_text($c, ['delta_hpa' => -2.1, 'text' => 'Falling'], 'C');
ok('Celsius text', $t['temp'] === '25.0 °C' && $t['pressure'] === '1008.3 hPa' && $t['tendency'] === 'Falling (−2.1 hPa in 3 h)');
$t = piratebox_climate_text($c, null, 'F');
ok('Fahrenheit text', $t['temp'] === '77.0 °F' && $t['dew_point'] === '57.0 °F' && $t['pressure'] === '1008.3 hPa (29.78 inHg)');
ok('trend admits missing data', $t['tendency'] === 'Not enough data yet');

// --- tendency --------------------------------------------------------------
foreach ([[0.3, 'Steady'], [1.0, 'Rising slowly'], [-2.0, 'Falling'], [4.0, 'Rising quickly'], [-7.0, 'Falling very rapidly']] as [$d, $word]) {
    $history('bme280_pressure', [[$now - 10830, 1000.0], [$now - 5400, 1005.0], [$now - 30, 1000.0 + $d]]);
    $got = piratebox_pressure_tendency($now, $tmp);
    ok("$d hPa -> $word", $got !== null && $got['text'] === $word && abs($got['delta_hpa'] - $d) < 0.01);
}
$history('bme280_pressure', [[$now - 7200, 1000.0], [$now - 30, 1003.0]]);
ok('two hours of data: no trend', piratebox_pressure_tendency($now, $tmp) === null);
$history('bme280_pressure', [[$now - 12800, 1000.0], [$now - 2000, 1003.0]]);
ok('recording stopped: no trend', piratebox_pressure_tendency($now, $tmp) === null);

// --- probes ------------------------------------------------------------------
$p = piratebox_get_ds18b20_probes($ex($make()));
ok('five commissioned probes listed as disconnected', count($p['probes']) === 5
    && array_column($p['probes'], 'connected') === array_fill(0, 5, false) && $p['probes'][0]['label'] === 'Probe 1');
$d = $make();
$d['capabilities'][] = 'ds18b20';
$d['sensors']['ds18b20']['probes'] = ['28000000000000a2' => ['ok' => true, 'value' => 21.0, 'name' => null, 'physical_index' => 2],
                                      '28000000000000a3' => ['ok' => false, 'err' => 'uninit_85c', 'name' => null, 'physical_index' => 3]];
$p = piratebox_get_ds18b20_probes($ex($d))['probes'];
ok('mixed: connected flags', array_column($p, 'connected') === [false, true, true, false, false]);
ok('mixed: a failing probe is connected but not ok', $p[2]['ok'] === false && $p[1]['ok'] === true);
ok('no ROM address in public output', !str_contains(json_encode($p), '28000000'));
$bus = piratebox_classify_ds18b20_bus(piratebox_get_esp32_supervisor_status($ex($make())), $make());
ok('admin: all five counted as missing', $bus['state'] === 'UNAVAILABLE' && $bus['probes_expected'] === 5 && count($bus['missing_commissioned']) === 5);

// --- catalog, Live Display feed, admin table, all from the files ------------
file_put_contents(PIRATEBOX_ESP32_PUBLIC_FILE, json_encode($make()));
foreach (['bme280_temp' => 25.0, 'bme280_dew_point' => 13.9, 'bme280_humidity' => 50.4, 'bme280_pressure' => 1008.3] as $id => $v) {
    $history($id, [[$now - 10830, $v], [$now - 400, $v], [$now - 90, $v]]);
}
ok('charts offered', piratebox_history_catalog()['climate'] === ['current_state' => 'AVAILABLE']);
$e = piratebox_display_environment('F');
ok('Live Display converts temperature, not pressure', $e['climate']['temp'] === 77.0 && $e['climate']['pressure'] === 1008.3
    && $e['climate']['history']['temp']['max'] === 77.0 && $e['climate']['tendency']['text'] === 'Steady');
ok('Live Display probes flagged disconnected', count($e['probes']) === 5 && array_filter(array_column($e['probes'], 'connected')) === []);
$caps = piratebox_get_capability_state();
$caps = $caps['capabilities'] ?? $caps;
ok('admin row', ($caps['enclosure_climate']['state'] ?? null) === 'AVAILABLE' && $caps['enclosure_climate']['detail']['chip_id'] === '0x60');

// --- the real page, in its own process (it sends headers and exits) ----------
$page = static function (array $get, string $unit) use ($web, $tmp): string {
    file_put_contents("$tmp/unit.json", json_encode(['unit' => $unit]));
    $code = 'define("PIRATEBOX_ESP32_PUBLIC_FILE", ' . var_export("$tmp/esp32.json", true) . ');define("PIRATEBOX_HISTORY_DIR", ' . var_export($tmp, true)
        . ');define("PIRATEBOX_TEMP_UNIT_FILE", ' . var_export("$tmp/unit.json", true) . ');$_GET=' . var_export($get, true)
        . ';$_SERVER["REQUEST_METHOD"]="GET";$_SERVER["REQUEST_URI"]="/utility/environment/";ini_set("display_errors","1");require '
        . var_export("$web/public/utility/environment/index.php", true) . ';';
    return (string) shell_exec(escapeshellarg(PHP_BINARY) . ' -d session.save_path=' . escapeshellarg($tmp) . ' -r ' . escapeshellarg($code) . ' 2>&1');
};
$html = $page([], 'F');
foreach (['Enclosure Climate', '77.0 °F', '50 %', '57.0 °F', '1008.3 hPa (29.78 inHg)', 'Steady (', 'not the weather outside', 'not adjusted to sea level',
          'data-history-group="climate_temp"', 'data-history-group="climate_humidity"', 'data-history-group="climate_pressure"', 'Probe 5'] as $want) {
    ok("page shows: $want", str_contains($html, $want));
}
ok('page: five probes disconnected', substr_count($html, '>disconnected</span>') === 5);
ok('page: no PHP errors', !preg_match('/(Warning|Notice|Deprecated|Fatal error):/', $html));
ok('page never mentions an altitude reading', !preg_match('/altitude\s*[:=]|elevation/i', strip_tags($html)));
$j = json_decode($page(['fetch' => '1'], 'C'), true);
ok('refresh feed', $j['climate']['text']['temp'] === '25.0 °C' && $j['climate']['problem'] === '' && $j['probes'][0]['connected'] === false);
$j = json_decode($page(['history' => '1', 'group' => 'climate_temp', 'range' => '24h'], 'F'), true);
ok('temperature history converted, dew point beside it', count($j['series']) === 2 && abs($j['series'][0]['points'][0]['v'] - 77.0) < 0.01);
$j = json_decode($page(['history' => '1', 'group' => 'climate_pressure', 'range' => '24h'], 'F'), true);
ok('pressure history never unit-converted', $j['series'][0]['points'][0]['v'] == 1008.3);
file_put_contents(PIRATEBOX_ESP32_PUBLIC_FILE, json_encode($make(['capabilities' => [], 'sensors' => []])));
$html = $page([], 'C');
ok('unplugged sensor: section stays, says Disconnected, dashes not numbers', str_contains($html, '>Disconnected</span>')
    && str_contains($html, 'data-climate="temp">—<') && str_contains($html, 'showing past history only'));

echo "Climate web tests: $pass passed, $fail failed.\n";
exit($fail ? 1 : 0);
