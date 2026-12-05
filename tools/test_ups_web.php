<?php

declare(strict_types=1);

// Deterministic tests for includes/ups.php (UPS HAT (D), 2026-12-03) -
// the PHP read side of status.json's "ups" block. Matches the project's
// dependency-free tools/test_*.php convention. Run with:
//   php tools/test_ups_web.php

require_once __DIR__ . '/../var/www/html/includes/ups.php';

$failures = [];
$passCount = 0;

function ups_assert_eq(string $label, $actual, $expected): void
{
    global $failures, $passCount;
    if ($actual !== $expected) {
        $failures[] = "$label: expected " . var_export($expected, true) . ", got " . var_export($actual, true);
        return;
    }
    $passCount++;
}

function ups_block(array $over = []): array
{
    return array_replace_recursive([
        'monitor' => 'AVAILABLE',
        'read_at' => 1000,
        'error' => null,
        'problems' => [],
        'measured' => ['battery_voltage_v' => 3.912, 'shunt_mv' => 42.0],
        'derived' => ['battery_current_a' => -0.84, 'battery_power_w' => 3.29],
        'inferred' => ['flow' => 'discharging', 'power_source' => 'battery'],
        'estimated' => ['percent' => 77, 'runtime_hours' => null, 'runtime_basis' => 'withheld until the shunt calibration is physically verified'],
        'alert' => ['level' => 'normal'],
        'calibration' => ['shunt_ohms' => 0.05, 'shunt_scale_verified' => false, 'sign_convention_verified' => false],
    ], $over);
}

// --- state mapping -------------------------------------------------------

$stale = piratebox_parse_ups_block(ups_block(), false);
ups_assert_eq('stale helper -> UNAVAILABLE', $stale['state'], 'UNAVAILABLE');
ups_assert_eq('stale helper -> no voltage shown', $stale['voltage_v'], null);

$missing = piratebox_parse_ups_block(null, true);
ups_assert_eq('no block -> UNKNOWN, never NOT_INSTALLED', $missing['state'], 'UNKNOWN');
ups_assert_eq('no block -> reason given', is_string($missing['reason']), true);

$ok = piratebox_parse_ups_block(ups_block(), true);
ups_assert_eq('healthy -> AVAILABLE', $ok['state'], 'AVAILABLE');
ups_assert_eq('voltage carried', $ok['voltage_v'], 3.912);
ups_assert_eq('current carried', $ok['current_a'], -0.84);
ups_assert_eq('percent carried', $ok['percent_estimate'], 77);
ups_assert_eq('runtime withheld stays null', $ok['runtime_hours_estimate'], null);
ups_assert_eq('calibration unverified', $ok['calibration_verified'], false);

$low = piratebox_parse_ups_block(ups_block(['alert' => ['level' => 'low']]), true);
ups_assert_eq('low alert -> DEGRADED', $low['state'], 'DEGRADED');

$down = piratebox_parse_ups_block(['monitor' => 'UNAVAILABLE', 'error' => '[Errno 5] Input/output error', 'measured' => null], true);
ups_assert_eq('monitor down -> UNAVAILABLE', $down['state'], 'UNAVAILABLE');
ups_assert_eq('monitor down -> no voltage', $down['voltage_v'], null);
ups_assert_eq('monitor down -> reason names the chip', str_contains((string) $down['reason'], '0x43'), true);

$bad = piratebox_parse_ups_block(['monitor' => 'DEGRADED', 'problems' => ['shunt_saturated'], 'measured' => ['battery_voltage_v' => 3.7]], true);
ups_assert_eq('degraded reading -> reason lists problems', $bad['reason'], 'implausible reading: shunt_saturated');
ups_assert_eq('degraded reading -> voltage still shown', $bad['voltage_v'], 3.7);
ups_assert_eq('degraded reading -> no current', $bad['current_a'], null);

$weird = piratebox_parse_ups_block(['monitor' => 'BANANA', 'alert' => ['level' => 'meltdown'], 'measured' => ['battery_voltage_v' => '3.9']], true);
ups_assert_eq('unknown monitor value -> UNKNOWN', $weird['state'], 'UNKNOWN');
ups_assert_eq('unknown alert level dropped', $weird['alert'], null);
ups_assert_eq('non-numeric voltage dropped', $weird['voltage_v'], null);

$verified = piratebox_parse_ups_block(ups_block(['calibration' => ['shunt_scale_verified' => true, 'sign_convention_verified' => true]]), true);
ups_assert_eq('both flags -> calibration verified', $verified['calibration_verified'], true);

// --- summary text keeps labels attached -----------------------------------

ups_assert_eq('summary: on battery', piratebox_ups_summary($ok), '3.91 V (measured), ~77% (estimate), running on battery (inferred)');
// 2026-12-05: power + runtime range only with a provisional/verified calibration
$prov = piratebox_parse_ups_block(ups_block(['calibration' => ['shunt_ohms' => 0.01, 'provisional' => true],
    'estimated' => ['percent' => 77, 'runtime_range_hours' => [2.5, 4.0], 'percent_kind' => 'usable_before_shutdown']]), true);
ups_assert_eq('provisional calibration parsed', [$prov['calibration_provisional'], $prov['shunt_ohms']], [true, 0.01]);
ups_assert_eq('summary with provisional calibration', piratebox_ups_summary($prov),
    '3.91 V (measured), ~77% (estimate), running on battery (inferred), ' . number_format($prov['power_w'], 1) . " W (calculated, provisional calibration), about 2.5\u{2013}4 h to automatic shutdown (estimate)");
ups_assert_eq('runtime text short', piratebox_ups_runtime_text([0.0, 1.0]), 'under 1 h');
ups_assert_eq('bogus range dropped', piratebox_parse_ups_block(ups_block(['estimated' => ['runtime_range_hours' => ['x', 2]]]), true)['runtime_range_hours'], null);
ups_assert_eq('summary: no reading', piratebox_ups_summary($down), 'no reading (UNAVAILABLE)');
ups_assert_eq('summary: low warning', str_ends_with(piratebox_ups_summary($low), 'LOW battery warning'), true);
ups_assert_eq('flow label: idle', piratebox_ups_flow_label('idle'), 'External power, battery idle/full');
ups_assert_eq('flow label: null', piratebox_ups_flow_label(null), 'Unknown');

echo "\n";
// --- autoshutdown block (2026-12-03) ---------------------------------------

$noAuto = piratebox_parse_ups_block(ups_block(), true);
ups_assert_eq('old helper: autoshutdown unpublished', $noAuto['autoshutdown']['published'], false);
ups_assert_eq('old helper: label says unknown', piratebox_autoshutdown_label($noAuto['autoshutdown']), 'Status unknown (protection not reporting)');
$withAuto = piratebox_parse_ups_block(ups_block(['autoshutdown' => [
    'mode' => 'enabled', 'state' => 'pending', 'dry_run' => false, 'threshold_v' => 3.4, 'floor_v' => 3.25,
    'pending_since' => 990, 'note' => null, 'config_error' => null,
]]), true);
ups_assert_eq('autoshutdown state carried', $withAuto['autoshutdown']['state'], 'pending');
ups_assert_eq('autoshutdown threshold carried', $withAuto['autoshutdown']['threshold_v'], 3.4);
ups_assert_eq('pending label', piratebox_autoshutdown_label($withAuto['autoshutdown']), 'Low battery - shutdown pending');
$bogus = piratebox_parse_autoshutdown_block(['mode' => 'on', 'state' => '<script>', 'dry_run' => 'yes']);
ups_assert_eq('unknown mode normalised', $bogus['mode'], 'unknown');
ups_assert_eq('unknown state normalised', $bogus['state'], 'unknown');
ups_assert_eq('dry_run must be a real boolean', $bogus['dry_run'], false);
$dry = piratebox_parse_autoshutdown_block(['mode' => 'dry-run', 'state' => 'triggered', 'dry_run' => true, 'trigger_kind' => 'dry-run']);
ups_assert_eq('dry-run trigger label', piratebox_autoshutdown_label($dry), 'Would have shut down (dry run)');
// 2026-12-05: when really enabled (not dry-run) the label says so.
foreach (['disabled' => 'Disabled', 'armed' => 'Enabled - armed, on external power', 'monitoring' => 'Enabled - watching battery voltage, will power off cleanly', 'no_data' => 'No battery reading - cannot protect right now'] as $st => $label) {
    ups_assert_eq("label $st", piratebox_autoshutdown_label(piratebox_parse_autoshutdown_block(['mode' => 'enabled', 'state' => $st])), $label);
}
ups_assert_eq('stale helper: autoshutdown unknown', piratebox_parse_ups_block(ups_block(['autoshutdown' => ['mode' => 'enabled', 'state' => 'armed']]), false)['autoshutdown']['state'], 'unknown');

if ($failures) {
    echo "FAILURES:\n";
    foreach ($failures as $f) echo "  - $f\n";
    echo "\nUPS web tests: $passCount passed, " . count($failures) . " failed.\n";
    exit(1);
}
echo "UPS web tests: $passCount passed, 0 failed.\n";
