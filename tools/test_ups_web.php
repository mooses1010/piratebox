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
ups_assert_eq('summary: no reading', piratebox_ups_summary($down), 'no reading (UNAVAILABLE)');
ups_assert_eq('summary: low warning', str_ends_with(piratebox_ups_summary($low), 'LOW battery warning'), true);
ups_assert_eq('flow label: idle', piratebox_ups_flow_label('idle'), 'External power, battery idle/full');
ups_assert_eq('flow label: null', piratebox_ups_flow_label(null), 'Unknown');

echo "\n";
if ($failures) {
    echo "FAILURES:\n";
    foreach ($failures as $f) echo "  - $f\n";
    echo "\nUPS web tests: $passCount passed, " . count($failures) . " failed.\n";
    exit(1);
}
echo "UPS web tests: $passCount passed, 0 failed.\n";
