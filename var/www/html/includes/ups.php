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
            'alert' => null,
            'calibration_verified' => false,
            'problems' => [],
            'read_at' => null,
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
        $level = $ups['alert']['level'] ?? null;
        $out['alert'] = in_array($level, ['normal', 'low', 'critical'], true) ? $level : null;
        $out['calibration_verified'] = ($calibration['shunt_scale_verified'] ?? false) === true
            && ($calibration['sign_convention_verified'] ?? false) === true;
        $out['problems'] = is_array($ups['problems'] ?? null) ? array_values(array_filter($ups['problems'], 'is_string')) : [];
        $out['read_at'] = is_int($ups['read_at'] ?? null) ? $ups['read_at'] : null;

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
        if (in_array($ups['alert'], ['low', 'critical'], true)) {
            $parts[] = strtoupper($ups['alert']) . ' battery warning';
        }
        return implode(', ', $parts);
    }
}
