<?php

declare(strict_types=1);

// Voyage Computer on the web side (2026-12-18, docs/VOYAGE-COMPUTER.md).
// The figures come from the supervisor (piratebox_trip.py) through the same
// private file as the position, but contain no place.
//
// PRIVACY. Pages use piratebox_trip_view(), which leaves out what is not
// allowed:
//   trip    distance and times of the trip in progress, battery, mesh, climate
//   motion  additionally everything that tells speed, altitude or pressure
//   $operator  additionally start times, finished trips, lifetime, diagnostics
// Without `trip` a visitor gets nothing at all.

require_once __DIR__ . '/gnss.php';
require_once __DIR__ . '/temp_unit.php';

if (!defined('PIRATEBOX_TRAVEL_UNITS_FILE')) {
    define('PIRATEBOX_TRAVEL_UNITS_FILE', __DIR__ . '/../data/travel-units.json');
}
if (!defined('PIRATEBOX_TRIP_REQUEST_FILE')) {
    define('PIRATEBOX_TRIP_REQUEST_FILE', __DIR__ . '/../data/trip-request.json');
}
const PIRATEBOX_TRAVEL_UNITS = [       // name, size in metres (or factor from m/s, m)
    'metric' => ['dist' => ['km', 1000.0], 'speed' => ['km/h', 3.6], 'alt' => ['m', 1.0]],
    'imperial' => ['dist' => ['mi', 1609.344], 'speed' => ['mph', 2.236936], 'alt' => ['ft', 3.28084]],
    'nautical' => ['dist' => ['nmi', 1852.0], 'speed' => ['kn', 1.943844], 'alt' => ['ft', 3.28084]],
];
const PIRATEBOX_TRIP_ACTIONS = ['start', 'pause', 'resume', 'end', 'reset', 'clear'];

if (!function_exists('piratebox_trip_view')) {
    function piratebox_trip_write_json(string $file, array $data): bool
    {
        $tmp = $file . '.tmp.' . getmypid();
        if (@file_put_contents($tmp, json_encode($data)) === false || !@rename($tmp, $file)) {
            @unlink($tmp);
            return false;
        }
        return true;
    }

    /** What the operator chose: auto (goes with the temperature unit), metric, imperial or nautical. */
    function piratebox_travel_unit_choice(): string
    {
        $u = json_decode((string) @file_get_contents(PIRATEBOX_TRAVEL_UNITS_FILE), true)['unit'] ?? null;
        return is_string($u) && isset(PIRATEBOX_TRAVEL_UNITS[$u]) ? $u : 'auto';
    }

    function piratebox_travel_unit(): string
    {
        $u = piratebox_travel_unit_choice();
        return $u !== 'auto' ? $u : (piratebox_get_temp_unit() === 'F' ? 'imperial' : 'metric');
    }

    function piratebox_set_travel_unit(string $u): bool
    {
        return ($u === 'auto' || isset(PIRATEBOX_TRAVEL_UNITS[$u])) && piratebox_trip_write_json(PIRATEBOX_TRAVEL_UNITS_FILE, ['unit' => $u]);
    }

    /** One meter or finished trip, reduced to what may be shown. */
    function piratebox_trip_meter($m, bool $motion, bool $operator): ?array
    {
        if (!is_array($m) || !in_array($m['kind'] ?? null, ['trip', 'voyage'], true)) return null;
        $n = static fn(string $k): float => is_numeric($m[$k] ?? null) ? (float) $m[$k] : 0.0;
        $elapsed = $n('elapsed');
        $measured = min($elapsed, $n('moving') + $n('stopped'));
        $battery = $n('battery_s');
        $range = static function ($r): ?array {
            return is_array($r) && count($r) === 2 && is_numeric($r[0]) && is_numeric($r[1]) ? [(float) $r[0], (float) $r[1]] : null;
        };
        $out = [
            'id' => (int) $n('id'), 'kind' => $m['kind'], 'n' => is_int($m['n'] ?? null) ? $m['n'] : null, 'paused' => ($m['paused'] ?? false) === true,
            'dist' => round($n('dist')), 'elapsed' => (int) $elapsed, 'moving' => (int) min($elapsed, $n('moving')),
            'stopped' => (int) $n('stopped'), 'coverage' => $elapsed >= 10 ? round($measured / $elapsed, 3) : null,
            'wh' => $battery > 0 ? round($n('wh'), 1) : null,
            // Only a trip run (nearly) entirely from the battery says what a kilometre costs.
            'wh_per_km' => $n('dist') >= 1000 && $battery >= 0.95 * $elapsed ? round($n('wh') / ($n('dist') / 1000), 2) : null,
            'mesh' => is_int($m['mesh'] ?? null) ? $m['mesh'] : null,
            'temp' => $range($m['env']['t'] ?? null), 'humidity' => $range($m['env']['h'] ?? null),
        ];
        if ($motion) {
            $points = [];
            foreach (is_array($m['profile']['points'] ?? null) ? $m['profile']['points'] : [] as $p) {
                if ($range($p)) $points[] = [(int) $p[0], round((float) $p[1], 1)];
            }
            $out += [
                'top' => $n('top') > 0 ? round($n('top'), 2) : null,
                'avg' => $measured >= 60 ? round($n('dist') / $measured, 2) : null,
                'avg_moving' => $n('moving') >= 60 ? round($n('dist') / $n('moving'), 2) : null,
                'up' => round($n('up')), 'down' => round($n('down')),
                'hi' => is_numeric($m['hi'] ?? null) ? round((float) $m['hi']) : null, 'lo' => is_numeric($m['lo'] ?? null) ? round((float) $m['lo']) : null,
                'profile' => $points, 'pressure' => $range($m['env']['p'] ?? null),
            ];
        }
        if ($operator) {
            $out += ['started' => (int) $n('started'), 'ended' => is_numeric($m['ended'] ?? null) ? (int) $m['ended'] : null,
                     'how' => is_string($m['how'] ?? null) ? $m['how'] : null, 'interruptions' => (int) $n('interruptions'),
                     'battery_s' => (int) $battery, 'external_s' => (int) $n('external_s')];
        }
        return $out;
    }

    /** null: not allowed, or no Voyage Computer running. `meters`: in progress, the one to show first. */
    function piratebox_trip_view(array $access, bool $operator = false, ?array $private = null): ?array
    {
        if (($access['trip'] ?? false) !== true || $access['status'] !== true) return null;
        $p = $private ?? piratebox_gnss_private();
        $t = $p['trips'] ?? null;
        if (!is_array($t)) return null;
        $motion = $access['motion'] === true;
        $meters = [];
        foreach (['trip', 'voyage'] as $k) {
            $m = piratebox_trip_meter($t[$k] ?? null, $motion, $operator);
            // Progression has not called it a voyage yet: no number, and it may come to nothing.
            if ($m !== null && ($k === 'trip' || $m['n'] !== null || $m['dist'] >= 100)) $meters[] = $m;
        }
        $now = is_array($t['now'] ?? null) ? $t['now'] : null;
        $num = static fn($v, int $dp): ?float => is_numeric($v) ? round((float) $v, $dp) : null;
        $out = ['unit' => piratebox_travel_unit(), 'temp_unit' => piratebox_get_temp_unit(), 'meters' => $meters, 'fix' => $now !== null,
                'now' => !$motion ? null : ['speed_ms' => $num($now['speed_ms'] ?? null, 2), 'course_deg' => $num($now['course_deg'] ?? null, 0),
                    'alt_m' => $num($now['alt_m'] ?? null, 0), 'alt_by' => is_string($now['alt_by'] ?? null) ? $now['alt_by'] : null]];
        if ($operator) {
            $f = is_array($t['filter'] ?? null) ? $t['filter'] : [];
            $out += ['life' => is_array($t['life'] ?? null) ? $t['life'] : [], 'ack' => is_array($t['ack'] ?? null) ? $t['ack'] : null,
                     'saved_at' => is_numeric($t['saved_at'] ?? null) ? (int) $t['saved_at'] : null,
                     'filter' => ['moving' => ($f['moving'] ?? false) === true, 'jumps' => (int) ($f['jumps'] ?? 0), 'pressure' => ($f['pressure'] ?? false) === true]];
        }
        return $out;
    }

    /**
     * Finished trips, finished voyages and records, newest first. $motion:
     * whether speed and altitude may be in it. The caller has checked `trip`.
     */
    function piratebox_trip_log(bool $motion, bool $operator = false, ?array $private = null): array
    {
        $p = $private ?? piratebox_gnss_private();
        $log = $p['trip_log'] ?? [];
        $out = ['trips' => [], 'voyages' => [], 'records' => [], 'life' => []];
        foreach (['trips', 'voyages'] as $k) {
            foreach (is_array($log[$k] ?? null) ? $log[$k] : [] as $m) {
                $m = piratebox_trip_meter($m, $motion, $operator);
                if ($m !== null) $out[$k][] = $m;
            }
        }
        foreach (['dist', 'moving', 'up', 'top', 'hi'] as $k) {
            $v = $log['records'][$k]['v'] ?? null;
            if (is_numeric($v) && ($motion || in_array($k, ['dist', 'moving'], true))) $out['records'][$k] = (float) $v;
        }
        foreach (['dist', 'moving', 'up', 'down'] as $k) {
            $v = $p['trips']['life'][$k] ?? null;
            if (is_numeric($v) && ($motion || in_array($k, ['dist', 'moving'], true))) $out['life'][$k] = (float) $v;
        }
        return $out;
    }

    /** Live Display: what visitors may see, in the display's own units. */
    function piratebox_trip_display(): ?array
    {
        return piratebox_trip_view(piratebox_gnss_policy());
    }

    /** Hands a command to the supervisor and waits briefly for its answer: [done, text]. */
    function piratebox_trip_command(string $action, float $wait = 4.0): array
    {
        if (!in_array($action, PIRATEBOX_TRIP_ACTIONS, true)) return [false, 'Unknown request.'];
        $id = bin2hex(random_bytes(8));
        if (!piratebox_trip_write_json(PIRATEBOX_TRIP_REQUEST_FILE, ['id' => $id, 'action' => $action, 'at' => time()])) {
            return [false, 'Could not be saved - nothing was changed.'];
        }
        for ($end = microtime(true) + $wait; microtime(true) < $end; usleep(200000)) {
            $ack = piratebox_gnss_private()['trips']['ack'] ?? null;
            if (is_array($ack) && ($ack['id'] ?? null) === $id) return [($ack['ok'] ?? false) === true, (string) ($ack['text'] ?? '')];
        }
        return [false, 'No answer from the hardware supervisor yet. If it answers within two minutes the request is still carried out; after that it is dropped. Reload this page to see.'];
    }

    // -- text

    function piratebox_trip_duration(?int $s): string
    {
        if ($s === null) return '—';
        return $s < 3600 ? sprintf('%d:%02d min', intdiv($s, 60), $s % 60) : ($s < 360000 ? sprintf('%d h %02d min', intdiv($s, 3600), intdiv($s, 60) % 60) : number_format($s / 3600) . ' h');
    }

    function piratebox_trip_value(string $kind, ?float $v, ?string $unit = null): string
    {
        if ($v === null) return '—';
        [$name, $k] = PIRATEBOX_TRAVEL_UNITS[$unit ?? piratebox_travel_unit()][$kind];
        $x = $kind === 'dist' ? $v / $k : $v * $k;
        return number_format($x, $kind === 'alt' || $x >= 1000 ? 0 : ($kind === 'dist' && $x < 10 ? 2 : 1)) . ' ' . $name;
    }

    function piratebox_trip_name(array $m): string
    {
        return $m['kind'] === 'trip' ? 'Trip' : ($m['n'] === null ? 'Voyage (just setting out)' : 'Voyage ' . $m['n']);
    }

    /** Every figure as text, by key; also what the page refreshes itself with. */
    function piratebox_trip_text(array $v): array
    {
        $u = $v['unit'];
        $val = static fn(string $k, ?float $x): string => piratebox_trip_value($k, $x, $u);
        $out = [];
        if ($v['now'] !== null) {
            $n = $v['now'];
            $out['now.speed'] = $val('speed', $n['speed_ms']);
            $out['now.course'] = $n['course_deg'] === null ? ($v['fix'] ? 'Not moving' : '—') : sprintf('%03d° %s', $n['course_deg'], piratebox_gnss_compass($n['course_deg']));
            $out['now.alt'] = $val('alt', $n['alt_m']);
            $out['now.alt_by'] = $n['alt_by'] === null ? 'not available right now' : 'above sea level, estimated from ' . $n['alt_by'];
        }
        $f = $v['temp_unit'] === 'F';
        foreach ($v['meters'] as $m) {
            $k = $m['kind'] . '.';
            $out[$k . 'dist'] = $val('dist', $m['dist']);
            $out[$k . 'elapsed'] = piratebox_trip_duration($m['elapsed']);
            $out[$k . 'moving'] = piratebox_trip_duration($m['moving']);
            $out[$k . 'stopped'] = piratebox_trip_duration($m['stopped']);
            $out[$k . 'coverage'] = $m['coverage'] === null ? '—' : floor($m['coverage'] * 100) . '%';
            $out[$k . 'energy'] = $m['wh'] === null ? 'None' : '≈ ' . number_format($m['wh'], 1) . ' Wh';
            $per = $m['wh_per_km'] === null ? null : $m['wh_per_km'] * PIRATEBOX_TRAVEL_UNITS[$u]['dist'][1] / 1000;
            $out[$k . 'energy_per'] = $per === null ? 'estimate, not calibrated' : '≈ ' . number_format($per, $per < 10 ? 2 : 1) . ' Wh per ' . PIRATEBOX_TRAVEL_UNITS[$u]['dist'][0] . ' · estimate';
            $out[$k . 'mesh'] = $m['mesh'] === null ? '—' : (string) $m['mesh'];
            $r = static fn(?array $x, int $dp, string $unit): string => $x === null ? '—' : number_format($x[0], $dp) . ' to ' . number_format($x[1], $dp) . $unit;
            $out[$k . 'temp'] = $r($m['temp'] !== null && $f ? array_map(static fn($c) => $c * 9 / 5 + 32, $m['temp']) : $m['temp'], 0, $f ? ' °F' : ' °C');
            $out[$k . 'humidity'] = $r($m['humidity'], 0, '%');
            if (!array_key_exists('top', $m)) continue;
            foreach (['top', 'avg', 'avg_moving'] as $s) $out[$k . $s] = $val('speed', $m[$s]);
            foreach (['up', 'down', 'hi', 'lo'] as $s) $out[$k . $s] = $val('alt', $m[$s]);
            $out[$k . 'pressure'] = $r($m['pressure'], 0, ' hPa');
        }
        return $out;
    }

    /** Lifetime totals and records as [label, value, note], from piratebox_trip_log(). */
    function piratebox_trip_totals(array $log, ?string $unit = null): array
    {
        $out = [];
        foreach (['life' => ['dist' => ['Distance, lifetime', 'dist'], 'moving' => ['Time on the move, lifetime', ''], 'up' => ['Climbed, lifetime', 'alt'], 'down' => ['Descended, lifetime', 'alt']],
                  'records' => ['dist' => ['Longest journey', 'dist'], 'moving' => ['Longest time on the move', ''], 'up' => ['Most climbed in one journey', 'alt'],
                                'top' => ['Top speed', 'speed'], 'hi' => ['Highest point travelled', 'alt']]] as $part => $rows) {
            foreach ($rows as $k => [$label, $kind]) {
                if (!isset($log[$part][$k])) continue;
                $v = $log[$part][$k];
                $out[] = [$label, $kind === '' ? piratebox_trip_duration((int) $v) : piratebox_trip_value($kind, $v, $unit),
                          $part === 'life' ? 'since the Voyage Computer was fitted' : 'record'];
            }
        }
        return $out;
    }

    function piratebox_trip_send_json(?array $v): void
    {
        header('Content-Type: application/json');
        header('Cache-Control: no-store');
        unset($v['ack'], $v['life']);
        echo json_encode($v === null ? ['off' => true] : $v + ['text' => piratebox_trip_text($v)], JSON_UNESCAPED_UNICODE);
    }

    /** The section on /utility/navigation/ and /admin/gnss.php. */
    function piratebox_trip_render(array $v, string $feed): void
    {
        $h = static fn($s): string => htmlspecialchars((string) $s, ENT_QUOTES);
        $t = piratebox_trip_text($v);
        $card = static function (string $label, string $key, string $sub = '', string $subKey = '') use ($t, $h): void {
            if (!isset($t[$key])) return;
            echo '<div class="stat-card"><span class="stat-label">', $h($label), '</span><span class="stat-value" data-trip="', $key, '">', $h($t[$key]), '</span>';
            if ($subKey !== '') echo '<span class="stat-sub" data-trip="', $subKey, '">', $h($t[$subKey]), '</span>';
            elseif ($sub !== '') echo '<span class="stat-sub">', $h($sub), '</span>';
            echo "</div>\n";
        };
        ?>
        <section id="trip" class="trip" data-feed="<?= $h($feed) ?>">
        <h2>Voyage Computer</h2>
        <p class="status-bad" id="trip-note" hidden></p>
        <?php if ($v['now'] !== null): ?>
        <div class="trip-now">
            <div id="trip-dial" class="trip-dial"></div>
            <div class="stat-grid trip-main">
                <?php $card('Ground speed', 'now.speed'); $card('Course over ground', 'now.course', 'direction of travel, not a compass'); $card('Altitude', 'now.alt', '', 'now.alt_by'); ?>
            </div>
        </div>
        <?php endif; ?>
        <?php if (!$v['meters']): ?><p class="muted">No trip or voyage is in progress.</p><?php endif; ?>
        <?php foreach ($v['meters'] as $m): $k = $m['kind']; ?>
        <h3><?= $h(piratebox_trip_name($m)) ?><?= $m['paused'] ? ' <span class="section-tag">' . ($k === 'trip' ? 'paused' : 'in port') . '</span>' : '' ?></h3>
        <div class="stat-grid trip-main">
            <?php $card('Distance', "$k.dist"); $card('Elapsed time', "$k.elapsed"); $card('Moving', "$k.moving"); $card('Stopped', "$k.stopped"); ?>
        </div>
        <?php if (isset($m['profile'])): ?>
        <figure class="trip-profile" data-profile="<?= $k ?>"></figure>
        <?php endif; ?>
        <div class="stat-grid trip-more">
            <?php
            $card('Average, moving', "$k.avg_moving");
            $card('Average, with stops', "$k.avg");
            $card('Top speed', "$k.top", 'held for several seconds');
            $card('Climbed', "$k.up", 'estimate');
            $card('Descended', "$k.down", 'estimate');
            $card('Highest', "$k.hi");
            $card('Lowest', "$k.lo");
            $card('Time with a good fix', "$k.coverage", 'the rest is not measured');
            $card('Battery energy used', "$k.energy", '', "$k.energy_per");
            $card('Mesh stations heard', "$k.mesh", 'different ones, by radio');
            $card('Temperature', "$k.temp", 'inside the case');
            $card('Humidity', "$k.humidity", 'inside the case');
            $card('Air pressure', "$k.pressure");
            ?>
        </div>
        <?php endforeach; ?>
        <p class="muted sit-small">Only measured movement counts: nothing is added while standing still, or for stretches without a good satellite fix, so distances can be a little short but not too long.<?php if ($v['now'] !== null): ?> Climb and altitude combine satellite altitude with air pressure and are estimates.<?php endif; ?></p>
        <script type="application/json" id="trip-boot"><?= json_encode(array_diff_key($v, ['ack' => 1, 'life' => 1]), JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT) ?></script>
        </section>
        <script src="/assets/trip.js"></script>
        <?php
    }
}
