<?php

declare(strict_types=1);

// Enclosure climate (BME280, 2026-12-17): temperature, relative humidity,
// station pressure and dew point of the air INSIDE the PirateBox case.
//
// NOT WEATHER: the case runs warmer (so drier in %RH) than its surroundings.
// Nothing here may feed, replace or be labelled as outdoor conditions -
// those come only from FieldSync.
//
// PRESSURE is the actual pressure at the box, not corrected to sea level,
// so it reads lower than a weather report anywhere above sea level. No
// altitude is ever derived from it. Its CHANGE over time is the useful part.
//
// Reads only the supervisor's cached export and the stored history. Values
// stay Celsius/hPa until piratebox_climate_text() formats them.

require_once __DIR__ . '/esp32_supervisor.php';
require_once __DIR__ . '/history.php';
require_once __DIR__ . '/temp_unit.php';

if (!function_exists('piratebox_get_climate')) {
    /**
     * @param ?array{data: array<string, mixed>, stale: bool} $export Injectable for tests.
     * @return array{installed: bool, available: bool, state: string, err: ?string,
     *   temp_c: ?float, humidity_pct: ?float, pressure_hpa: ?float,
     *   dew_point_c: ?float, age_seconds: ?float}
     *   Values are null unless the reading is current and good.
     */
    function piratebox_get_climate(?array $export = null): array
    {
        $export = $export ?? piratebox_get_esp32_public();
        $data = $export['data'];
        $state = piratebox_classify_simple_sensor(piratebox_get_esp32_supervisor_status($export), $data, 'bme280');
        $r = is_array($data['sensors']['bme280'] ?? null) ? $data['sensors']['bme280'] : [];
        $num = static fn(string $k): ?float => $state === 'AVAILABLE' && is_numeric($r[$k] ?? null) ? (float) $r[$k] : null;
        $seen = array_merge(
            is_array($data['capabilities'] ?? null) ? $data['capabilities'] : [],
            is_array($data['known_capabilities'] ?? null) ? $data['known_capabilities'] : []
        );
        $age = $num('age_s');
        return [
            // A link outage must not make a sensor we do have disappear.
            'installed' => in_array('bme280', $seen, true) || $state === 'DEGRADED' && $r !== [],
            'available' => $num('temp_c') !== null && $num('humidity_pct') !== null && $num('pressure_hpa') !== null,
            'state' => $state,
            'err' => $state !== 'AVAILABLE' && is_string($r['err'] ?? null) ? $r['err'] : null,
            'temp_c' => $num('temp_c'),
            'humidity_pct' => $num('humidity_pct'),
            'pressure_hpa' => $num('pressure_hpa'),
            'dew_point_c' => $num('dew_point_c'),
            'age_seconds' => $age === null ? null : $age + max(0, time() - (int) ($data['generated_at'] ?? 0)),
        ];
    }
}

if (!function_exists('piratebox_pressure_tendency')) {
    /**
     * Pressure change over three hours, the standard interval for a
     * barometric tendency, from the stored history. Wording follows the UK
     * Met Office bands, except that under 0.5 hPa is called steady. Null
     * until there are three hours of data, or if recording has stopped.
     *
     * @return ?array{delta_hpa: float, text: string}
     */
    function piratebox_pressure_tendency(?int $now = null, ?string $historyDir = null): ?array
    {
        $now = $now ?? time();
        $points = piratebox_history_query('bme280_pressure', 4 * 3600, $now, $historyDir)['points'];
        $last = $points !== [] ? $points[count($points) - 1] : null;
        if ($last === null || $now - $last['t'] > 900) {
            return null;
        }
        $then = null;
        foreach ($points as $p) {
            $off = abs($last['t'] - 10800 - $p['t']);
            if ($off <= 1200 && ($then === null || $off < abs($last['t'] - 10800 - $then['t']))) {
                $then = $p;
            }
        }
        if ($then === null) {
            return null;
        }
        $delta = round($last['v'] - $then['v'], 1);
        $a = abs($delta);
        $pace = $a > 6.0 ? ' very rapidly' : ($a > 3.5 ? ' quickly' : ($a > 1.5 ? '' : ' slowly'));
        return [
            'delta_hpa' => $delta,
            'text' => $a < 0.5 ? 'Steady' : ($delta > 0 ? 'Rising' : 'Falling') . $pace,
        ];
    }
}

if (!function_exists('piratebox_climate_text')) {
    /**
     * Display strings in the chosen unit - the one formatter, used by the
     * page itself and by its ?fetch=1 refresh. inHg accompanies hPa only
     * for Fahrenheit users, who are the ones likely to know it.
     *
     * @return array<string, string>
     */
    function piratebox_climate_text(array $c, ?array $tendency, string $unit): array
    {
        $symbol = $unit === 'F' ? '°F' : '°C';
        $temp = static fn(?float $v): string => $v === null ? '—' : number_format((float) piratebox_convert_temp_c($v, $unit), 1) . ' ' . $symbol;
        $hpa = $c['pressure_hpa'];
        return [
            'temp' => $temp($c['temp_c']),
            'humidity' => $c['humidity_pct'] === null ? '—' : number_format($c['humidity_pct'], 0) . ' %',
            'dew_point' => $temp($c['dew_point_c']),
            'pressure' => $hpa === null ? '—' : number_format($hpa, 1, '.', '') . ' hPa'
                . ($unit === 'F' ? ' (' . number_format($hpa * 0.0295299831, 2) . ' inHg)' : ''),
            'tendency' => $tendency === null ? 'Not enough data yet'
                : $tendency['text'] . ' (' . ($tendency['delta_hpa'] > 0 ? '+' : ($tendency['delta_hpa'] < 0 ? '−' : ''))
                    . number_format(abs($tendency['delta_hpa']), 1) . ' hPa in 3 h)',
        ];
    }
}

if (!function_exists('piratebox_climate_problem')) {
    /** Plain words for why there is no current reading; '' when there is one. */
    function piratebox_climate_problem(array $c): string
    {
        if ($c['available']) {
            return '';
        }
        return match (true) {
            $c['err'] === 'wrong_chip' => 'wrong sensor type (not a BME280)',
            $c['err'] === 'invalid_data' => 'giving invalid data',
            $c['err'] === 'read_failed' => 'not responding',
            $c['err'] === 'disconnected' => 'disconnected',
            $c['state'] === 'DEGRADED' => 'not updating',   // supervisor heartbeat or export gone quiet
            $c['state'] === 'UNKNOWN' => 'not reported yet',
            default => 'disconnected',
        };
    }
}
