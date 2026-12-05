<?php

declare(strict_types=1);

// UPS HAT (D) battery status (2026-12-03) - read side.
//
// Reads ONLY status.json's "ups" block, which piratebox_ups.py publishes
// through the root status helper (see that module's header for the
// hardware facts and its read-only I2C design). PHP never touches the
// I2C bus. This file just normalises the block for display and keeps
// piratebox_ups.py's own measured / derived / inferred / estimated
// separation intact, so no page can present an estimate as a
// measurement. Design record: docs/POWER-UPS-DESIGN.md §5-§9.

require_once __DIR__ . '/metrics.php';

if (!function_exists('piratebox_parse_autoshutdown_block')) {
    /**
     * Pure. status.json's ups.autoshutdown block (piratebox_ups_shutdown.py,
     * 2026-12-03, docs/POWER-UPS-DESIGN.md §13) -> normalised array.
     * `published` false = an older piratebox_ups.py without autoshutdown
     * (or no ups block at all): protection status genuinely unknown.
     *
     * state: disabled | no_data | armed | monitoring | pending | triggered
     *        | error | unknown
     *
     * @return array<string, mixed>
     */
    function piratebox_parse_autoshutdown_block($a): array
    {
        $out = [
            'published' => false, 'mode' => 'unknown', 'state' => 'unknown', 'dry_run' => false,
            'threshold_v' => null, 'floor_v' => null, 'pending_since' => null, 'triggered_at' => null,
            'trigger_kind' => null, 'note' => null, 'config_error' => null, 'boot_grace_remaining_s' => null,
        ];
        if (!is_array($a)) {
            return $out;
        }
        $num = static fn($v) => (is_int($v) || is_float($v)) ? (float) $v : null;
        $int = static fn($v) => is_int($v) ? $v : null;
        $str = static fn($v) => is_string($v) ? $v : null;
        $out['published'] = true;
        $mode = $str($a['mode'] ?? null);
        $out['mode'] = in_array($mode, ['disabled', 'dry-run', 'enabled'], true) ? $mode : 'unknown';
        $state = $str($a['state'] ?? null);
        $out['state'] = in_array($state, ['disabled', 'no_data', 'armed', 'monitoring', 'pending', 'triggered', 'error'], true) ? $state : 'unknown';
        $out['dry_run'] = ($a['dry_run'] ?? false) === true;
        $out['threshold_v'] = $num($a['threshold_v'] ?? null);
        $out['floor_v'] = $num($a['floor_v'] ?? null);
        $out['pending_since'] = $int($a['pending_since'] ?? null);
        $out['triggered_at'] = $int($a['triggered_at'] ?? null);
        $out['trigger_kind'] = $str($a['trigger_kind'] ?? null);
        $out['note'] = $str($a['note'] ?? null);
        $out['config_error'] = $str($a['config_error'] ?? null);
        $out['boot_grace_remaining_s'] = $int($a['boot_grace_remaining_s'] ?? null);
        return $out;
    }
}

if (!function_exists('piratebox_autoshutdown_label')) {
    /** Plain-language protection status for the Stats/admin pages. */
    function piratebox_autoshutdown_label(array $a): string
    {
        if (!$a['published']) {
            return 'Status unknown (protection not reporting)';
        }
        $dry = $a['dry_run'] ? ' (dry run - would not power off)' : '';
        $live = ($a['mode'] ?? null) === 'enabled' && !$a['dry_run'];
        return match ($a['state']) {
            'disabled' => 'Disabled',
            'armed' => $live ? 'Enabled - armed, on external power' : 'Armed - on external power' . $dry,
            'monitoring' => $live ? 'Enabled - watching battery voltage, will power off cleanly' : 'Monitoring battery voltage' . $dry,
            'pending' => 'Low battery - shutdown pending' . $dry,
            'triggered' => ($a['trigger_kind'] === 'test' ? 'Test shutdown in progress' : ($a['dry_run'] || $a['trigger_kind'] === 'dry-run' ? 'Would have shut down (dry run)' : 'Shutting down - low battery')),
            'no_data' => 'No battery reading - cannot protect right now' . $dry,
            'error' => 'Error - protection not running',
            default => 'Status unknown',
        };
    }
}

if (!function_exists('piratebox_parse_ups_block')) {
    /**
     * Pure. `$ups` is status.json's "ups" value (array, or null when
     * absent); `$helperAvailable` is whether status.json itself is fresh.
     *
     * state: AVAILABLE / DEGRADED / UNAVAILABLE / UNKNOWN (the shared
     * capability vocabulary). DEGRADED also covers a debounced battery
     * low/critical alert - same precedent as power_monitoring, where a
     * real undervoltage condition is DEGRADED. NOT_INSTALLED is never
     * returned: the HAT is physically installed on this unit, so a
     * missing block means "monitoring not reporting", not "no UPS".
     *
     * Every value key is null unless the block actually carries it.
     *
     * @return array<string, mixed>
     */
    function piratebox_parse_ups_block($ups, bool $helperAvailable): array
    {
        $out = [
            'state' => 'UNKNOWN',
            'reason' => null,
            'monitor' => null,
            'voltage_v' => null,
            'current_a' => null,
            'power_w' => null,
            'flow' => null,
            'power_source' => null,
            'percent_estimate' => null,
            'runtime_hours_estimate' => null,
            'runtime_basis' => null,
            'runtime_range_hours' => null,
            'percent_kind' => null,
            'percent_basis' => null,
            'alert' => null,
            'calibration_verified' => false,
            'calibration_provisional' => false,
            'shunt_ohms' => null,
            'calibration_basis' => null,
            'problems' => [],
            'read_at' => null,
            'autoshutdown' => piratebox_parse_autoshutdown_block(null),
        ];

        if (!$helperAvailable) {
            $out['state'] = 'UNAVAILABLE';
            $out['reason'] = 'status helper snapshot stale or missing';
            return $out;
        }
        if (!is_array($ups)) {
            $out['reason'] = 'no UPS block published - piratebox_ups.py not installed yet, or it failed this cycle';
            return $out;
        }

        $num = static fn($v) => (is_int($v) || is_float($v)) ? (float) $v : null;
        $measured = is_array($ups['measured'] ?? null) ? $ups['measured'] : [];
        $derived = is_array($ups['derived'] ?? null) ? $ups['derived'] : [];
        $inferred = is_array($ups['inferred'] ?? null) ? $ups['inferred'] : [];
        $estimated = is_array($ups['estimated'] ?? null) ? $ups['estimated'] : [];
        $calibration = is_array($ups['calibration'] ?? null) ? $ups['calibration'] : [];

        $monitor = is_string($ups['monitor'] ?? null) ? $ups['monitor'] : null;
        $out['monitor'] = $monitor;
        $out['voltage_v'] = $num($measured['battery_voltage_v'] ?? null);
        $out['current_a'] = $num($derived['battery_current_a'] ?? null);
        $out['power_w'] = $num($derived['battery_power_w'] ?? null);
        $out['flow'] = is_string($inferred['flow'] ?? null) ? $inferred['flow'] : null;
        $out['power_source'] = is_string($inferred['power_source'] ?? null) ? $inferred['power_source'] : null;
        $out['percent_estimate'] = is_int($estimated['percent'] ?? null) ? $estimated['percent'] : null;
        $out['runtime_hours_estimate'] = $num($estimated['runtime_hours'] ?? null);
        $out['runtime_basis'] = is_string($estimated['runtime_basis'] ?? null) ? $estimated['runtime_basis'] : null;
        $rr = $estimated['runtime_range_hours'] ?? null;
        if (is_array($rr) && count($rr) === 2 && $num($rr[0] ?? null) !== null && $num($rr[1] ?? null) !== null
            && $rr[0] >= 0 && $rr[1] > $rr[0] && $rr[1] <= 48) {
            $out['runtime_range_hours'] = [(float) $rr[0], (float) $rr[1]];
        }
        $out['percent_kind'] = in_array($estimated['percent_kind'] ?? null, ['state_of_charge', 'usable_before_shutdown'], true)
            ? $estimated['percent_kind'] : null;
        $out['percent_basis'] = is_string($estimated['percent_basis'] ?? null) ? $estimated['percent_basis'] : null;
        $out['calibration_provisional'] = ($calibration['provisional'] ?? false) === true;
        $out['shunt_ohms'] = $num($calibration['shunt_ohms'] ?? null);
        $out['calibration_basis'] = is_string($calibration['basis'] ?? null) ? $calibration['basis'] : null;
        $level = $ups['alert']['level'] ?? null;
        $out['alert'] = in_array($level, ['normal', 'low', 'critical'], true) ? $level : null;
        $out['calibration_verified'] = ($calibration['shunt_scale_verified'] ?? false) === true
            && ($calibration['sign_convention_verified'] ?? false) === true;
        $out['problems'] = is_array($ups['problems'] ?? null) ? array_values(array_filter($ups['problems'], 'is_string')) : [];
        $out['read_at'] = is_int($ups['read_at'] ?? null) ? $ups['read_at'] : null;
        $out['autoshutdown'] = piratebox_parse_autoshutdown_block($ups['autoshutdown'] ?? null);

        if (in_array($monitor, ['AVAILABLE', 'DEGRADED', 'UNAVAILABLE', 'UNKNOWN'], true)) {
            $out['state'] = $monitor;
        }
        if ($out['state'] === 'AVAILABLE' && in_array($out['alert'], ['low', 'critical'], true)) {
            $out['state'] = 'DEGRADED';
        }
        if ($out['state'] === 'UNAVAILABLE') {
            $error = is_string($ups['error'] ?? null) ? $ups['error'] : 'no response';
            $out['reason'] = 'battery monitor (INA219 @ 0x43) not answering: ' . $error;
        } elseif ($out['state'] === 'DEGRADED' && $out['problems'] !== []) {
            $out['reason'] = 'implausible reading: ' . implode(', ', $out['problems']);
        }
        return $out;
    }
}

if (!function_exists('piratebox_get_ups_status')) {
    /** @return array<string, mixed> see piratebox_parse_ups_block() */
    function piratebox_get_ups_status(): array
    {
        $helper = piratebox_get_helper_status();
        $status = $helper['status'];
        $available = $status !== null && !$helper['stale'];
        return piratebox_parse_ups_block($available ? ($status['ups'] ?? null) : null, $available);
    }
}

if (!function_exists('piratebox_ups_flow_label')) {
    /** Plain-language power source, always marked as inferred. */
    function piratebox_ups_flow_label(?string $flow): string
    {
        return match ($flow) {
            'charging' => 'External power, charging',
            'idle' => 'External power, battery idle/full',
            'discharging' => 'Running on battery',
            default => 'Unknown',
        };
    }
}

if (!function_exists('piratebox_ups_summary')) {
    /** One plain-text line for stats tables/exports; labels travel with values. */
    function piratebox_ups_summary(array $ups): string
    {
        if ($ups['voltage_v'] === null) {
            return 'no reading (' . $ups['state'] . ')';
        }
        $parts = [number_format($ups['voltage_v'], 2) . ' V (measured)'];
        if ($ups['percent_estimate'] !== null) {
            $parts[] = '~' . $ups['percent_estimate'] . '% (estimate)';
        }
        $parts[] = strtolower(piratebox_ups_flow_label($ups['flow'])) . ' (inferred)';
        if ($ups['power_w'] !== null && $ups['flow'] === 'discharging'
            && (($ups['calibration_verified'] ?? false) || ($ups['calibration_provisional'] ?? false))) {
            $parts[] = number_format($ups['power_w'], 1) . ' W (' . piratebox_ups_current_label($ups) . ')';
        }
        $rt = piratebox_ups_runtime_text($ups['runtime_range_hours'] ?? null);
        if ($rt !== null) {
            $parts[] = $rt . ' to automatic shutdown (estimate)';
        }
        if (in_array($ups['alert'], ['low', 'critical'], true)) {
            $parts[] = strtoupper($ups['alert']) . ' battery warning';
        }
        return implode(', ', $parts);
    }
}

if (!function_exists('piratebox_ups_runtime_text')) {
    /** "about 3-4.5 h" / "under 1 h" from a published range, or null. */
    function piratebox_ups_runtime_text(?array $range): ?string
    {
        if ($range === null) {
            return null;
        }
        $f = static fn(float $x): string => rtrim(rtrim(number_format($x, 1), '0'), '.');
        if ($range[1] <= 1.0) {
            return 'under 1 h';
        }
        return 'about ' . $f($range[0]) . "\u{2013}" . $f($range[1]) . ' h';
    }
}

if (!function_exists('piratebox_ups_current_label')) {
    /** How a calculated current/power must be qualified, given the calibration. */
    function piratebox_ups_current_label(array $ups): string
    {
        if ($ups['calibration_verified'] ?? false) {
            return 'calculated';
        }
        if ($ups['calibration_provisional'] ?? false) {
            return 'calculated, provisional calibration';
        }
        return 'calculated, calibration unverified';
    }
}
