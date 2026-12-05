<?php

declare(strict_types=1);

// Homepage power indicator (2026-12-03) - a compact, visitor-facing
// summary of the UPS HAT (D) state, shown inline in the homepage status
// line in both Normal and Emergency Mode.
//
// Source of truth: status.json's "ups" block, through includes/ups.php
// (piratebox_parse_ups_block). This file only decides what a visitor
// can honestly be told. The decision is made server-side, by one pure
// function, and reused for the first page render and for the 30 s
// poll (index.php?fetch=power). scripts.js only swaps in the HTML it
// gets back, so no telemetry interpretation is duplicated in JS.
//
// Honesty rules (docs/POWER-UPS-DESIGN.md §12):
//   - Never show volts, amps or watts here - the Stats and admin pages
//     have those.
//   - The percentage is a voltage-curve estimate: always "~", and
//     screen readers hear "about".
//   - Power source is INFERRED from current direction. Charging and
//     discharging are shown, because their direction is corroborated
//     on this unit (charging + rising voltage on known external power,
//     rounds 3-4). Near-zero current ("idle") is ambiguous while the
//     shunt scale is unverified - a real on-battery draw could read
//     below the threshold if the shunt is 0.01 ohm, not 0.05 ohm - so
//     it is shown as "power source not confirmed", never as "external
//     power" or "fully charged", until calibration is verified.
//   - Old data is never shown as current: a reading older than
//     PIRATEBOX_HOME_POWER_STALE_SECONDS, or a stale status helper,
//     replaces the whole indicator with "not available".
//   - Runtime (2026-12-05): shown only as the RANGE piratebox_ups.py
//     publishes from the observed 2026-12-05 discharge, after 10 min on
//     battery and at a load like the reference run ("about 3-4.5 h
//     left"); never a single precise number.
//   - Provisional calibration (2026-12-05): the full discharge showed
//     the real on-battery draw reads 12-19 mV on the shunt, never near
//     the 7.5 mV discharge threshold, so "idle" now reliably means the
//     load is externally supplied. "Battery charged" is shown when idle
//     near the charge ceiling with the provisional (or a verified)
//     calibration.

require_once __DIR__ . '/ups.php';

// 4 missed 30 s status polls. Shorter than the helper's general
// 300 s staleness rule: a battery state should not linger.
if (!defined('PIRATEBOX_HOME_POWER_STALE_SECONDS')) {
    define('PIRATEBOX_HOME_POWER_STALE_SECONDS', 120);
}
// Flip only after a supervised endurance run validates the runtime
// estimate (POWER-UPS-DESIGN.md §10d step 6). Needs calibration too.
if (!defined('PIRATEBOX_HOME_POWER_SHOW_RUNTIME')) {
    define('PIRATEBOX_HOME_POWER_SHOW_RUNTIME', true);
}
// Idle near the 4.20 V charge ceiling = charge terminated. Only used
// once calibration is verified (see header).
if (!defined('PIRATEBOX_HOME_POWER_FULL_VOLTAGE')) {
    define('PIRATEBOX_HOME_POWER_FULL_VOLTAGE', 4.10);
}

if (!function_exists('piratebox_home_power_view')) {
    /**
     * Pure. `$ups` is piratebox_parse_ups_block()'s output, `$helperFresh`
     * whether status.json itself is fresh, `$now` the current time.
     *
     * Returns:
     *   state    charging | battery | low | critical | full | uncertain
     *            | unreliable | stale | unavailable | shutdown_pending
     *            | shutting_down
     *   tone     ok | neutral | warn | bad | muted
     *   icon     charging | plug | battery | unknown
     *   primary  short headline
     *   detail   ?string, plain text after the headline (no percent)
     *   percent  ?int estimate, rendered "~N%" (+ " remaining" on battery)
     *   remaining bool - append "remaining" after the percent
     *   percent_first bool - percent before the detail (uncertain state)
     *   runtime_hours ?float - only when enabled AND calibration verified
     *
     * @return array<string, mixed>
     */
    function piratebox_home_power_view(array $ups, bool $helperFresh, int $now): array
    {
        $view = [
            'state' => 'unavailable', 'tone' => 'muted', 'icon' => 'unknown',
            'primary' => 'Power status unavailable', 'detail' => null,
            'percent' => null, 'remaining' => false, 'percent_first' => false, 'runtime_hours' => null,
            'runtime_text' => null, 'percent_title' => 'Estimated from battery voltage',
        ];

        if (!$helperFresh) {
            return array_merge($view, ['state' => 'stale', 'detail' => 'Status data is out of date']);
        }
        $state = $ups['state'] ?? 'UNKNOWN';
        if ($state === 'UNAVAILABLE') {
            return array_merge($view, ['detail' => 'Battery monitor not responding']);
        }
        if (!in_array($state, ['AVAILABLE', 'DEGRADED'], true)) {
            return array_merge($view, ['detail' => 'Battery monitor not reporting']);
        }
        $readAt = $ups['read_at'] ?? null;
        if (!is_int($readAt) || $now - $readAt > PIRATEBOX_HOME_POWER_STALE_SECONDS || $readAt - $now > 60) {
            return array_merge($view, ['state' => 'stale', 'detail' => 'Reading out of date']);
        }
        // Low-battery graceful shutdown (2026-12-03, POWER-UPS-DESIGN.md
        // §13): when a real (not dry-run) shutdown is pending or under
        // way, that is the one thing a visitor needs to know.
        $auto = is_array($ups['autoshutdown'] ?? null) ? $ups['autoshutdown'] : [];
        $autoState = $auto['state'] ?? null;
        $autoReal = ($auto['published'] ?? false) && !($auto['dry_run'] ?? false)
            && (($auto['mode'] ?? null) === 'enabled' || ($auto['trigger_kind'] ?? null) === 'test');
        if ($autoReal && $autoState === 'triggered') {
            return array_merge($view, [
                'state' => 'shutting_down', 'tone' => 'bad', 'icon' => 'battery',
                'primary' => 'Shutting down safely',
                'detail' => ($auto['trigger_kind'] ?? null) === 'test' ? 'Planned test' : 'Low battery',
                'percent' => null,
            ]);
        }
        if ($autoReal && $autoState === 'pending' && ($auto['mode'] ?? null) === 'enabled') {
            return array_merge($view, [
                'state' => 'shutdown_pending', 'tone' => 'bad', 'icon' => 'battery',
                'primary' => 'Low battery', 'detail' => 'Preparing to shut down safely',
                'percent' => null,
            ]);
        }
        if (($ups['voltage_v'] ?? null) === null || ($ups['problems'] ?? []) !== []) {
            return array_merge($view, [
                'state' => 'unreliable', 'primary' => 'Power status uncertain',
                'detail' => 'Battery reading looks unreliable',
            ]);
        }

        $pct = is_int($ups['percent_estimate'] ?? null) ? max(0, min(100, $ups['percent_estimate'])) : null;
        $flow = $ups['flow'] ?? null;
        $alert = $ups['alert'] ?? null;
        $verified = ($ups['calibration_verified'] ?? false) === true;
        $calibrated = $verified || ($ups['calibration_provisional'] ?? false) === true;
        $view['percent'] = $pct;
        if (($ups['percent_kind'] ?? null) === 'usable_before_shutdown') {
            $view['percent_title'] = 'Estimated usable charge before the automatic safe shutdown, from battery voltage';
        }
        $runtimeText = (PIRATEBOX_HOME_POWER_SHOW_RUNTIME && $flow === 'discharging')
            ? piratebox_ups_runtime_text($ups['runtime_range_hours'] ?? null) : null;
        $view['runtime_text'] = $runtimeText;
        $view['icon'] = 'battery';

        // Debounced voltage alerts first: they only arise when not on
        // confirmed external power, and they matter most to a visitor.
        if ($alert === 'critical' || $alert === 'low') {
            $critical = $alert === 'critical';
            return array_merge($view, [
                'state' => $alert, 'tone' => $critical ? 'bad' : 'warn',
                'primary' => $flow === 'discharging' ? 'Running on battery' : ($critical ? 'Battery critical' : 'Battery low'),
                'detail' => $flow === 'discharging' ? ($critical ? 'Critically low' : 'Low battery') : null,
                'remaining' => true, 'runtime_text' => $runtimeText,
            ]);
        }
        if ($flow === 'discharging') {
            $runtime = $ups['runtime_hours_estimate'] ?? null;
            return array_merge($view, [
                'state' => 'battery', 'tone' => 'neutral', 'primary' => 'Running on battery',
                'remaining' => true,
                'runtime_hours' => ($runtimeText !== null && is_float($runtime) && $runtime > 0) ? $runtime : null,
                'runtime_text' => $runtimeText,
            ]);
        }
        if ($flow === 'charging') {
            return array_merge($view, [
                'state' => 'charging', 'tone' => 'ok', 'icon' => 'charging',
                'primary' => 'External power', 'detail' => 'Battery charging',
            ]);
        }
        if ($flow === 'idle' && $calibrated && $ups['voltage_v'] >= PIRATEBOX_HOME_POWER_FULL_VOLTAGE) {
            return array_merge($view, [
                'state' => 'full', 'tone' => 'ok', 'icon' => 'plug',
                'primary' => 'External power', 'detail' => $verified ? 'Battery fully charged' : 'Battery charged', 'percent' => null,
            ]);
        }
        // idle while unverified, or no usable flow: don't guess.
        return array_merge($view, [
            'state' => 'uncertain', 'tone' => 'neutral', 'primary' => 'Battery',
            'detail' => 'power source not confirmed', 'percent_first' => true,
        ]);
    }
}

if (!function_exists('piratebox_home_power_icon')) {
    /** Inline SVG, currentColor, decorative (the text carries the meaning). */
    function piratebox_home_power_icon(string $icon, ?int $percent): string
    {
        $open = '<svg class="power-status-icon" viewBox="0 0 24 14" width="22" height="13" aria-hidden="true" focusable="false">';
        if ($icon === 'plug') {
            return '<svg class="power-status-icon" viewBox="0 0 24 14" width="22" height="13" aria-hidden="true" focusable="false">'
                . '<path d="M8 1v4M14 1v4M6 5h10v3a5 5 0 0 1-10 0zM11 13v1" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
        }
        $outline = '<rect x="1" y="1.5" width="19" height="11" rx="2" fill="none" stroke="currentColor" stroke-width="1.5"/>'
            . '<rect x="21" y="5" width="2" height="4" rx="0.8" fill="currentColor"/>';
        if ($icon === 'unknown') {
            return $open . $outline . '<path d="M7 7h7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
        }
        // Fill quantised to quarters: an estimate shouldn't draw finer
        // than it can claim.
        $quarters = $percent === null ? 0 : (int) max(1, min(4, (int) ceil($percent / 25)));
        $fill = $quarters > 0
            ? '<rect x="3" y="3.5" width="' . (15 * $quarters / 4) . '" height="7" rx="0.8" fill="currentColor" opacity="0.55"/>'
            : '';
        $bolt = $icon === 'charging'
            ? '<path d="M11.8 2.6 7.6 7.6h3l-1 3.8 4.3-5h-3z" fill="currentColor" stroke="var(--bg-page)" stroke-width="0.7" stroke-linejoin="round"/>'
            : '';
        return $open . $outline . $fill . $bolt . '</svg>';
    }
}

if (!function_exists('piratebox_home_power_inner_html')) {
    /** Escaped inner HTML for the indicator (icon + text). */
    function piratebox_home_power_inner_html(array $view): string
    {
        $h = static fn(string $s): string => htmlspecialchars($s, ENT_QUOTES, 'UTF-8');
        $parts = ['<span class="power-status-primary">' . $h($view['primary']) . '</span>'];
        $percent = null;
        if ($view['percent'] !== null) {
            $pct = (int) $view['percent'];
            $percent = '<span title="' . $h((string) ($view['percent_title'] ?? 'Estimated from battery voltage')) . '">'
                . '<span aria-hidden="true">~' . $pct . '%</span>'
                . '<span class="visually-hidden">about ' . $pct . ' percent</span>'
                . ($view['remaining'] ? ' remaining' : '') . '</span>';
        }
        if ($percent !== null && ($view['percent_first'] ?? false)) {
            $parts[] = $percent;
            $percent = null;
        }
        if ($view['detail'] !== null) {
            $parts[] = $h($view['detail']);
        }
        if ($percent !== null) {
            $parts[] = $percent;
        }
        if (($view['runtime_text'] ?? null) !== null) {
            $parts[] = '<span title="Estimated range to the automatic safe shutdown, from one observed discharge">'
                . $h($view['runtime_text'] . ' left') . '</span>';
        }
        return piratebox_home_power_icon($view['icon'], $view['percent'])
            . '<span class="power-status-text">' . implode(' <span aria-hidden="true">&middot;</span> ', $parts) . '</span>';
    }
}

if (!function_exists('piratebox_get_home_power_view')) {
    /** @return array<string, mixed> live view from status.json */
    function piratebox_get_home_power_view(?int $now = null): array
    {
        $helper = piratebox_get_helper_status();
        $fresh = $helper['status'] !== null && !$helper['stale'];
        $ups = piratebox_parse_ups_block($fresh ? ($helper['status']['ups'] ?? null) : null, $fresh);
        return piratebox_home_power_view($ups, $fresh, $now ?? time());
    }
}
