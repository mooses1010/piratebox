<?php
// Battery current history across the 2026-12-05 calibration change.
// Run: php tools/test_ups_history_merge.php
declare(strict_types=1);
require_once __DIR__ . '/../var/www/html/includes/history.php';
$pass = 0; $fail = 0;
function t(string $l, bool $c): void { global $pass, $fail; if ($c) { $pass++; } else { $fail++; echo "FAIL: $l\n"; } }
$dir = sys_get_temp_dir() . '/pbhm-' . getmypid();
@mkdir($dir);
$now = 1796520000;
file_put_contents("$dir/ups_battery_current.json", json_encode(['raw' => [
    ['t' => $now - 3000, 'v' => -0.3],      // stored at 0.05 ohm: 15 mV discharge
    ['t' => $now - 1200, 'v' => -0.3],      // overlaps new series -> dropped
], 'hourly' => [], 'daily' => []]));
file_put_contents("$dir/ups_shunt_mv.json", json_encode(['raw' => [
    ['t' => $now - 1500, 'v' => 15.0],      // discharge
    ['t' => $now - 600, 'v' => -5.0],       // charging
], 'hourly' => [], 'daily' => []]));
$q = piratebox_history_ups_current(3600, 0.01, $now, $dir);
$v = array_map(fn($p) => $p['v'], $q['points']);
t('old point converted to 0.01 ohm (-0.3 A -> -1.5 A)', abs($v[0] + 1.5) < 1e-9);
t('overlapping old point dropped', count($v) === 3);
t('raw 15 mV discharge -> -1.5 A', abs($v[1] + 1.5) < 1e-9);
t('raw -5 mV charge -> +0.5 A', abs($v[2] - 0.5) < 1e-9);
$q = piratebox_history_ups_current(3600, 0.05, $now, $dir);
t('at 0.05 the old series is unchanged', abs($q['points'][0]['v'] + 0.3) < 1e-9);
// aggregated tier: min/max swap under a negative factor
file_put_contents("$dir/ups_shunt_mv.json", json_encode(['raw' => [], 'hourly' => [['t' => $now - 7200, 'avg' => 10.0, 'min' => 5.0, 'max' => 20.0]], 'daily' => []]));
@unlink("$dir/ups_battery_current.json");
$q = piratebox_history_ups_current(PIRATEBOX_HISTORY_RAW_RETENTION + 86400, 0.01, $now, $dir);
$p = $q['points'][0] ?? null;
t('aggregated min/max stay ordered after sign flip', $p !== null && $p['min'] <= $p['v'] && $p['v'] <= $p['max'] && abs($p['min'] + 2.0) < 1e-9);
array_map('unlink', glob("$dir/*")); rmdir($dir);
echo "UPS history merge tests: $pass passed, $fail failed.\n";
exit($fail ? 1 : 0);
