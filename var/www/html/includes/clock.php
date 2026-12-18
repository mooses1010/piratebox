<?php

declare(strict_types=1);

// What keeps PirateBox's clock, in words (2026-12-18, docs/TIMEKEEPING.md).
// One view for the homepage dropdown, Field Tools, Live Display and the admin
// page. Two inputs: the status helper's "clock" block (chronyd, RTC, last
// synchronizations) and the supervisor's satellite measurement. Read-only.
//
// PRIVACY: satellite figures follow the operator's "Receiver status" switch
// (includes/gnss.php). Nothing here knows a position.

require_once __DIR__ . '/fieldtools_time.php';
require_once __DIR__ . '/gnss.php';

if (!function_exists('piratebox_clock_view')) {
    /** 4.2 -> "4 ms", 1530 -> "1.5 s", 7200000 -> "2 h" (always without a sign) */
    function piratebox_clock_span(float $ms): string
    {
        $ms = abs($ms);
        if ($ms < 1000) return round($ms) . ' ms';
        if ($ms < 90000) return round($ms / 1000, 1) . ' s';
        return $ms < 5400000 ? round($ms / 60000) . ' min' : ($ms < 172800000 ? round($ms / 3600000) . ' h' : number_format(round($ms / 86400000)) . ' days');
    }

    /**
     * The operator sees everything; visitors see satellite figures only if
     * the GNSS "status" switch is on.
     */
    function piratebox_clock_view(bool $operator = false, ?array $timeSource = null, ?array $export = null, ?int $now = null): array
    {
        $now = $now ?? time();
        $src = $timeSource ?? piratebox_get_time_source_status();
        $c = $src['clock'] ?? null;
        $export = $export ?? piratebox_get_esp32_public();
        $g = piratebox_gnss_view($operator ? PIRATEBOX_GNSS_OPERATOR : ['motion' => false, 'trip' => false, 'position' => false] + piratebox_gnss_policy(), $export, ['readable' => false, 'fix' => null, 'last_fix' => null, 'sky' => []], $now);
        $m = $g['visible'] && ($g['talking'] ?? false) && is_array($export['data']['sensors']['gnss']['clock'] ?? null) ? $export['data']['sensors']['gnss']['clock'] : null;
        $num = static fn($v): ?float => is_numeric($v) ? (float) $v : null;
        $ago = static fn($t): ?string => is_int($t) && $t > 0 && $t <= $now + 60 ? piratebox_gnss_ago($now - $t) : null;
        $conf = piratebox_time_confidence($src, $g['visible']);
        $source = is_array($c) ? $c['source'] : null;
        $net = is_array($c) ? array_values(array_filter($c['sources'], static fn($s) => $s['kind'] === 'network')) : [];
        $netUp = $source === 'network' || array_filter($net, static fn($s) => $s['reachable'] && $s['use'] !== 'rejected') !== [];

        $cards = [];
        $kept = $source ?? ['synced' => 'network', 'rtc' => 'rtc'][$conf['level']] ?? null;      // older status helper
        $cards['source'] = ['Clock kept by', ['network' => 'Network time', 'satellite' => $g['visible'] ? 'Satellite time' : 'Its own reference', 'holdover' => 'Itself, for now (holdover)',
            'rtc' => 'Hardware clock (RTC)', 'unsynchronized' => 'Nothing confirmed'][$kept] ?? 'Unknown', $conf['short'],
            ['network' => 'ok', 'satellite' => 'ok', 'holdover' => $conf['level'] === 'holdover' ? 'ok' : 'warn', 'rtc' => 'warn', 'unsynchronized' => 'bad'][$kept] ?? 'warn'];

        // --- network
        $at = is_array($c) ? $ago($c['last_sync']['network'] ?? null) : null;
        $lastNet = $c === null ? 'last time not known' : ($at === null ? 'no synchronization recorded' : 'last synchronized ' . $at);
        if ($src['ntp_synchronized'] === null) {
            $cards['network'] = ['Network time (NTP)', 'Unknown', 'the status report is missing or old', 'warn'];
        } elseif ($source === 'network' || ($source === null && $src['ntp_synchronized'])) {
            $cards['network'] = ['Network time (NTP)', 'Synchronized', $lastNet, 'ok'];
        } else {
            $cards['network'] = ['Network time (NTP)', $netUp ? 'Reachable' : 'Not available', ($netUp ? 'not steering the clock; ' : 'normal without Internet; ') . $lastNet, ''];
        }

        // --- satellites
        $satMs = $m !== null ? $num($m['offset_ms'] ?? null) : null;
        $err = $m !== null ? $num($m['uncertainty_ms'] ?? null) : null;
        $sat = null;
        if ($g['installed'] && $g['visible']) {
            $confirmed = $g['talking'] && $g['state'] === 'fix' && $g['utc_confirmed'] && $g['utc'] !== null;
            $state = $m['state'] ?? ($confirmed ? 'unmeasured' : ($g['talking'] ? 'searching' : 'no_receiver'));
            [$value, $sub, $tone] = [
                'good' => ['Valid', $source === 'satellite' ? 'steering the clock' : 'ready to take over if the network goes away', 'ok'],
                'settling' => ['Valid', 'measuring how steady it is', ''],
                'unmeasured' => ['Valid', 'shown only; not compared with the clock', ''],
                'disagrees' => ['Not trusted', 'differs too much from a clock that was known good, so it is ignored', 'bad'],
                'searching' => [$g['state'] === 'stale' ? 'Lost for now' : 'Not yet', 'needs a satellite fix', ''],
                'no_pulse' => ['Incomplete', 'fix, but no steady time pulse', 'warn'],
                'no_time' => ['Incomplete', 'the receiver sends no usable time', 'warn'],
                'bad_date' => ['Not trusted', 'the receiver reports an impossible date', 'bad'],
                'no_receiver' => ['Not available', 'the receiver is not reporting', 'warn'],
            ][$state] ?? ['Unknown', '', 'warn'];
            $sat = ['state' => $state, 'offset_ms' => $satMs, 'uncertainty_ms' => $err, 'utc' => $g['utc'], 'utc_confirmed' => $g['utc_confirmed'], 'age_s' => $g['age_s'],
                    'last' => is_array($c) ? $ago($c['last_sync']['satellite'] ?? null) : null];
            $cards['satellite'] = ['Satellite time', $value, $sub . ($source === 'satellite' || $sat['last'] === null ? '' : '; last used ' . $sat['last']), $tone];
            if ($satMs !== null) {
                $within = abs($satMs) <= $err;
                $cards['difference'] = ['Clock against satellites', $within ? 'No measurable difference' : piratebox_clock_span($satMs) . ($satMs > 0 ? ' behind' : ' ahead'),
                    ($within ? 'reads ' . ($satMs > 0 ? '−' : '+') . piratebox_clock_span($satMs) . ', ' : '') . 'measurement good to about ±' . piratebox_clock_span($err), abs($satMs) > 1000 ? 'bad' : (abs($satMs) > 250 ? 'warn' : 'ok')];
            }
            $cards['pulse'] = ['Time pulse (PPS)', $g['pps_text'], 'reaches the ESP32, not the Pi', ['ok' => 'ok', 'irregular' => 'warn', 'noisy' => 'warn'][$g['pps']] ?? ''];
        }

        // --- RTC
        $r = is_array($c) ? $c['rtc'] : null;
        if ($r === null) {
            $cards['rtc'] = ['Hardware clock (RTC)', $src['rtc_detected'] === null ? 'Unknown' : ($src['rtc_detected'] ? 'Detected' : 'Not detected'), '', $src['rtc_detected'] ? '' : 'warn'];
        } else {
            $diff = $num($r['minus_system_ms']);
            $cmp = $diff === null ? '' : (abs($diff) <= 15 ? 'agrees with the clock' : piratebox_clock_span($diff) . ($diff > 0 ? ' ahead of the clock' : ' behind the clock'));
            [$value, $tone] = ['good' => ['Healthy', 'ok'], 'watch' => ['Keeps time', 'ok'], 'differs' => ['Differs', 'warn'], 'wrong' => ['Wrong time', 'bad'],
                'poor' => ['Lost time while off', 'bad'], 'absent' => ['Not detected', 'warn']][$r['health']] ?? ['Not checked yet', ''];
            $cards['rtc'] = ['Hardware clock (RTC)', $value, $cmp . ($r['health'] === 'watch' ? ($cmp !== '' ? '; ' : '') . 'power-loss flag seen' : ''), $tone];
        }
        return [
            'now' => $now, 'level' => $conf['level'], 'label' => $conf['label'], 'short' => $conf['short'], 'detail' => $conf['detail'],
            'source' => $source, 'offline' => $source !== null && $source !== 'network' && !$netUp, 'conflict' => is_array($c) && $c['conflict'],
            'cards' => $cards, 'sat' => $sat, 'sat_offset_ms' => $satMs, 'clock' => $operator ? $c : null,
        ];
    }

    /**
     * The zone's present UTC offset and its next changes, so that a browser
     * can tick across a daylight-saving change without knowing any zone.
     * @return list<array{0:int,1:int,2:string}> [from unix time, offset in s, abbreviation]
     */
    function piratebox_clock_offsets(string $tz, int $now): array
    {
        $t = (new DateTimeZone($tz))->getTransitions($now, $now + 400 * 86400) ?: [];
        return array_map(static fn($x) => [$x['ts'], $x['offset'], $x['abbr']], $t);
    }

    /** Short text for small screens: "Network time", "Satellite time, no network", ... */
    function piratebox_clock_display(array $fsSource, ?array $export = null, ?int $now = null): array
    {
        $v = piratebox_clock_view(false, $fsSource, $export, $now);
        $pick = static fn(string $k): ?array => isset($v['cards'][$k]) ? ['value' => $v['cards'][$k][1], 'sub' => $v['cards'][$k][2], 'tone' => $v['cards'][$k][3]] : null;
        return ['source' => $pick('source'), 'network' => $pick('network'), 'satellite' => $pick('satellite'), 'difference' => $pick('difference'), 'rtc' => $pick('rtc')];
    }
}
