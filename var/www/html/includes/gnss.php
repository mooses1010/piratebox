<?php

declare(strict_types=1);

// GNSS receiver on the web side (2026-12-17, docs/GNSS-DESIGN.md).
//
// PRIVACY. Where this PirateBox is stays private unless the operator says
// otherwise on /admin/gnss.php. Every page and feed gets its data from
// piratebox_gnss_view(), which takes an explicit list of what may be shown
// and leaves the rest out (absent, not blanked). Four separate permissions:
//   status    fix state, satellite counts, signal, time, PPS - no location
//   motion    ground speed, course, altitude
//   trip      distance and time of the trip in progress (includes/trip.php)
//   position  coordinates, last fix, map, and satellite directions (with the
//             time, those alone give the position to tens of kilometres)
// Coordinates exist only in the supervisor's RAM file (0640, www-data).
// Nothing here writes, caches or logs them.

require_once __DIR__ . '/esp32_supervisor.php';

if (!defined('PIRATEBOX_GNSS_PRIVATE_FILE')) {
    define('PIRATEBOX_GNSS_PRIVATE_FILE', '/run/piratebox-esp32/gnss-private.json');
}
if (!defined('PIRATEBOX_GNSS_POLICY_FILE')) {
    define('PIRATEBOX_GNSS_POLICY_FILE', __DIR__ . '/../data/gnss-policy.json');
}
const PIRATEBOX_GNSS_DEFAULT_POLICY = ['status' => true, 'motion' => false, 'trip' => false, 'position' => false];
const PIRATEBOX_GNSS_OPERATOR = ['status' => true, 'motion' => true, 'trip' => true, 'position' => true];

if (!function_exists('piratebox_gnss_policy')) {
    /** What visitors may see. Missing or damaged file, or any value but a real true: the default. */
    function piratebox_gnss_policy(): array
    {
        $raw = json_decode((string) @file_get_contents(PIRATEBOX_GNSS_POLICY_FILE), true);
        $out = PIRATEBOX_GNSS_DEFAULT_POLICY;
        if (is_array($raw)) {
            foreach ($out as $k => $default) {
                $out[$k] = is_bool($raw[$k] ?? null) ? $raw[$k] : $default;
            }
        }
        return $out;
    }

    function piratebox_gnss_set_policy(array $policy): bool
    {
        $clean = [];
        foreach (PIRATEBOX_GNSS_DEFAULT_POLICY as $k => $_) {
            $clean[$k] = ($policy[$k] ?? false) === true;
        }
        $tmp = PIRATEBOX_GNSS_POLICY_FILE . '.tmp.' . getmypid();
        if (@file_put_contents($tmp, json_encode($clean, JSON_PRETTY_PRINT)) === false || !@rename($tmp, PIRATEBOX_GNSS_POLICY_FILE)) {
            @unlink($tmp);
            return false;
        }
        // Live Display keeps its last answer for some seconds; a permission
        // withdrawn must take effect now.
        foreach (glob(rtrim(sys_get_temp_dir(), '/') . '/piratebox-display-*.json') ?: [] as $f) {
            @unlink($f);
        }
        return true;
    }

    function piratebox_gnss_private(?int $now = null): array
    {
        $d = json_decode((string) @file_get_contents(PIRATEBOX_GNSS_PRIVATE_FILE), true);
        if (!is_array($d)) return ['readable' => false, 'fix' => null, 'last_fix' => null, 'sky' => []];
        $fresh = abs(($now ?? time()) - (int) ($d['generated_at'] ?? 0)) <= PIRATEBOX_ESP32_STALE_AFTER;
        $fix = static function ($f): ?array {
            if (!is_array($f) || !is_numeric($f['lat'] ?? null) || !is_numeric($f['lon'] ?? null)
                || abs($f['lat']) > 90 || abs($f['lon']) > 180) return null;
            return $f;
        };
        return ['readable' => true, 'trips' => $fresh && is_array($d['trips'] ?? null) ? $d['trips'] : null,
                'trip_log' => is_array($d['trip_log'] ?? null) ? $d['trip_log'] : [], 'fix' => $fresh ? $fix($d['fix'] ?? null) : null, 'last_fix' => $fix($d['last_fix'] ?? null),
                'sky' => $fresh && is_array($d['sky'] ?? null) ? $d['sky'] : []];
    }

    function piratebox_gnss_compass(float $deg): string
    {
        $names = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];
        return $names[(int) (fmod($deg + 22.5, 360) / 45) % 8];
    }

    /** 48.117300 N -> 48°07'02.3" N */
    function piratebox_gnss_dms(float $v, string $pos, string $neg): string
    {
        $t = (int) round(abs($v) * 36000);            // tenths of an arc second
        return sprintf('%d°%02d\'%02d.%d" %s', intdiv($t, 36000), intdiv($t, 600) % 60, intdiv($t, 10) % 60, $t % 10, $v < 0 ? $neg : $pos);
    }

    /**
     * Everything a page or feed may use, filtered by $access (see the header).
     * @param array{status: bool, motion: bool, position: bool} $access
     */
    function piratebox_gnss_view(array $access, ?array $export = null, ?array $private = null, ?int $now = null): array
    {
        $now = $now ?? time();
        $export = $export ?? piratebox_get_esp32_public();
        $data = $export['data'];
        $health = piratebox_classify_simple_sensor(piratebox_get_esp32_supervisor_status($export), $data, 'gnss');
        $known = array_merge(is_array($data['capabilities'] ?? null) ? $data['capabilities'] : [],
            is_array($data['known_capabilities'] ?? null) ? $data['known_capabilities'] : []);
        $g = is_array($data['sensors']['gnss'] ?? null) ? $data['sensors']['gnss'] : [];
        $installed = in_array('gnss', $known, true) || $g !== [];
        $out = ['now' => $now, 'installed' => $installed, 'visible' => $access['status'] === true];
        if (!$installed || !$out['visible']) return $out;

        $int = static fn($v): int => is_numeric($v) ? (int) $v : 0;
        $num = static fn($v, int $dp): ?float => is_numeric($v) ? round((float) $v, $dp) : null;
        $esp32 = piratebox_get_esp32_supervisor_status($export);
        $link = piratebox_classify_esp32_link($esp32);
        $state = $link !== 'AVAILABLE' ? 'offline' : (in_array($g['state'] ?? null, ['acquiring', 'fix', 'stale', 'invalid'], true) ? $g['state'] : 'disconnected');
        $talking = in_array($state, ['acquiring', 'fix', 'stale'], true);
        $tracked = $talking ? $int($g['tracked'] ?? 0) : 0;
        $systems = [];
        foreach ($talking && is_array($g['systems'] ?? null) ? $g['systems'] : [] as $name => $s) {
            if (!is_array($s)) continue;
            $systems[] = ['name' => (string) $name, 'in_view' => $int($s['in_view'] ?? 0), 'tracked' => $int($s['tracked'] ?? 0),
                          'used' => $int($s['used'] ?? 0), 'cn0_avg' => $int($s['cn0_avg'] ?? 0), 'cn0_max' => $int($s['cn0_max'] ?? 0)];
        }
        $pps = (string) ($talking ? ($g['pps']['state'] ?? 'none') : 'none');
        $lost = $num($g['lost_fix_s'] ?? null, 0);
        $out += [
            'health' => $health, 'state' => $state, 'talking' => $talking,
            'state_text' => ['offline' => 'Not available', 'disconnected' => 'Receiver not responding', 'invalid' => 'Unreadable data',
                'acquiring' => 'Searching for satellites', 'stale' => 'Satellite fix lost',
                'fix' => ($g['dim'] ?? 2) === 3 ? '3D satellite fix' : '2D satellite fix'][$state],
            'hint' => ['offline' => $esp32['usb_unusable'] ? piratebox_esp32_usb_hint() : 'The hardware supervisor that the receiver is connected to is not reporting.',
                'disconnected' => 'Nothing is arriving from the receiver. It may be unplugged or without power.',
                'invalid' => 'Something is arriving from the receiver, but not valid navigation data.',
                'acquiring' => $tracked === 0 ? 'The receiver is working but hears no satellites. That is normal indoors: the antenna needs a view of the sky.'
                    : 'The receiver is working and hears some satellites, but not enough for a position yet. A clear view of the sky helps; a first fix can take several minutes.',
                'stale' => 'There was a position until recently. The receiver is working and will recover by itself when satellites are in view again.',
                'fix' => ($g['dim'] ?? 2) === 3 ? 'Position and altitude are being measured.' : 'Position is being measured, but too few satellites for altitude.'][$state],
            'systems' => $systems, 'in_view' => $talking ? $int($g['in_view'] ?? 0) : 0, 'tracked' => $tracked,
            'used' => $state === 'fix' ? $int($g['used'] ?? 0) : 0,
            'searching' => is_array($g['searching'] ?? null) ? array_values(array_filter($g['searching'], 'is_string')) : [],
            'utc' => $talking && is_string($g['utc'] ?? null) ? $g['utc'] : null, 'utc_confirmed' => ($g['utc_confirmed'] ?? false) === true,
            'pps' => $pps,
            'pps_text' => ['ok' => 'Steady, once a second', 'irregular' => 'Irregular', 'stopped' => 'Stopped', 'noisy' => 'Electrical noise'][$pps]
                ?? ($state === 'fix' ? 'None received' : 'Waits for a fix'),
            'accuracy_m' => $state === 'fix' ? $num($g['err_h_m'] ?? null, 0) : null,
            'hdop' => $state === 'fix' ? $num($g['hdop'] ?? null, 1) : null,
            'differential' => $state === 'fix' && ($g['quality'] ?? 1) === 2,
            'lost_s' => $lost === null ? null : (int) $lost,
            'age_s' => max(0, $now - $int($data['generated_at'] ?? $now)),
            'motion' => null,
        ];
        if ($access['motion'] !== true && $access['position'] !== true) return $out;

        $p = $private ?? piratebox_gnss_private($now);
        $fix = $state === 'fix' ? $p['fix'] : null;
        if ($access['motion'] === true && $fix !== null) {
            // The Voyage Computer's steadied figures, so that every page shows the same ones.
            $n = is_array($p['trips']['now'] ?? null) ? $p['trips']['now'] : $fix;
            $course = $num($n['course_deg'] ?? null, 0);
            $out['motion'] = ['speed_ms' => $num($n['speed_ms'] ?? null, 2), 'course_deg' => $course,
                              'course_name' => $course === null ? null : piratebox_gnss_compass($course), 'alt_m' => $num($n['alt_m'] ?? null, 0)];
        }
        if ($access['position'] !== true) return $out;
        $place = static fn(?array $f): ?array => $f === null ? null : [
            'lat' => round((float) $f['lat'], 5), 'lon' => round((float) $f['lon'], 5), 'at' => (int) ($f['at'] ?? 0),
            'text' => sprintf('%.5f, %.5f', $f['lat'], $f['lon']),
            'dms' => piratebox_gnss_dms((float) $f['lat'], 'N', 'S') . '  ' . piratebox_gnss_dms((float) $f['lon'], 'E', 'W')];
        $sky = [];
        foreach ($p['sky'] as $s) {
            if (is_array($s) && count($s) === 6 && is_string($s[0]) && is_int($s[1])) {
                $sky[] = ['sys' => $s[0], 'id' => $s[1], 'el' => is_int($s[2]) ? $s[2] : null, 'az' => is_int($s[3]) ? $s[3] : null, 'cn0' => $int($s[4]), 'used' => $s[5] === true];
            }
        }
        return $out + ['private_readable' => $p['readable'], 'position' => $place($fix), 'last_fix' => $fix === null ? $place($p['last_fix']) : null, 'sky' => $sky];
    }

    /** Live Display: never coordinates or satellite directions, whatever the policy. */
    function piratebox_gnss_display(): array
    {
        return piratebox_gnss_view(['position' => false] + piratebox_gnss_policy());
    }

    function piratebox_gnss_text(array $v): array
    {
        $m = $v['motion'] ?? null;
        $dash = '—';
        return [
            'state' => $v['state_text'], 'used' => (string) $v['used'], 'tracked' => $v['tracked'] . ' of ' . $v['in_view'],
            'accuracy' => $v['accuracy_m'] === null ? $dash : sprintf('±%d m (%d ft)', $v['accuracy_m'], round($v['accuracy_m'] * 3.28084)),
            'utc' => $v['utc'] === null ? $dash : str_replace('T', ' ', rtrim($v['utc'], 'Z')) . ' UTC' . ($v['utc_confirmed'] ? '' : ' (not confirmed)'),
            'pps' => $v['pps_text'],
            'lost' => $v['state'] === 'fix' ? 'Now' : ($v['lost_s'] === null ? 'None since the receiver started' : piratebox_gnss_ago($v['lost_s'])),
            'speed' => ($m['speed_ms'] ?? null) === null ? $dash : sprintf('%.1f km/h · %.1f mph · %.1f kn', $m['speed_ms'] * 3.6, $m['speed_ms'] * 2.23694, $m['speed_ms'] * 1.94384),
            'course' => ($m['course_deg'] ?? null) === null ? ($m === null ? $dash : 'Not moving') : sprintf('%03d° (%s)', $m['course_deg'], $m['course_name']),
            'alt' => ($m['alt_m'] ?? null) === null ? $dash : sprintf('%s m (%s ft)', number_format($m['alt_m']), number_format($m['alt_m'] * 3.28084)),
            'position' => $v['position']['text'] ?? $dash, 'dms' => $v['position']['dms'] ?? $dash,
            'last' => ($v['last_fix'] ?? null) === null ? $dash : $v['last_fix']['text'] . ' (' . piratebox_gnss_ago($v['now'] - $v['last_fix']['at']) . ')',
            'age' => $v['age_s'] <= 10 ? 'Just now' : piratebox_gnss_ago($v['age_s']),
        ];
    }

    function piratebox_gnss_ago(int $s): string
    {
        $s = max(0, $s);
        return $s < 90 ? "$s seconds ago" : ($s < 5400 ? round($s / 60) . ' minutes ago' : ($s < 172800 ? round($s / 3600) . ' hours ago' : round($s / 86400) . ' days ago'));
    }

    /** JSON for the page's own refresh. */
    function piratebox_gnss_send_json(array $view): void
    {
        header('Content-Type: application/json');
        header('Cache-Control: no-store');
        if (isset($view['state'])) $view['text'] = piratebox_gnss_text($view);
        echo json_encode($view, JSON_UNESCAPED_UNICODE);
    }

    /** Shared by /utility/navigation/ and /admin/gnss.php: draws only what is in $v. */
    function piratebox_gnss_render(array $v, string $feed, bool $motion = true): void
    {
        $h = static fn($s): string => htmlspecialchars((string) $s, ENT_QUOTES);
        $t = piratebox_gnss_text($v);
        $card = static function (string $label, string $key, string $sub = '') use ($t, $h): void {
            echo '<div class="stat-card"><span class="stat-label">', $h($label), '</span><span class="stat-value" data-gnss="', $key, '">', $h($t[$key]), '</span>',
                $sub !== '' ? '<span class="stat-sub">' . $h($sub) . '</span>' : '', "</div>\n";
        };
        ?>
        <div id="gnss" data-feed="<?= $h($feed) ?>">
        <h2>Receiver</h2>
        <p class="gnss-state"><strong id="gnss-state" class="<?= $v['state'] === 'fix' ? 'status-ok' : (in_array($v['state'], ['acquiring', 'stale'], true) ? '' : 'status-bad') ?>"><?= $h($v['state_text']) ?></strong> <span id="gnss-hint"><?= $h($v['hint']) ?></span></p>
        <div class="stat-grid">
            <?php
            $card('Satellites used', 'used');
            $card('Satellites heard', 'tracked', 'of those above the horizon');
            $card('Estimated accuracy', 'accuracy', 'horizontal, as reported by the receiver');
            $card('Last valid fix', 'lost');
            $card('Satellite time', 'utc');
            $card('Time pulse (PPS)', 'pps', 'sent only while there is a fix');
            $card('Data received', 'age');
            ?>
        </div>
        <p class="muted">Satellite time is shown for information only. It does not set this PirateBox's clock.</p>

        <?php if (isset($v['sky'])): ?>
        <h2>Position</h2>
        <div class="stat-grid">
            <?php $card('Latitude, longitude', 'position', 'decimal degrees, WGS 84'); $card('Degrees, minutes, seconds', 'dms'); $card('Last known position', 'last', 'kept in memory only, until power-off'); ?>
        </div>
        <div class="mesh-map gnss-map" id="gnss-map" hidden></div>
        <p class="muted sit-small" id="gnss-map-note"></p>
        <?php endif; ?>

        <?php if ($motion): ?>
        <h2 id="gnss-motion-h"<?= $v['motion'] === null ? ' hidden' : '' ?>>Motion</h2>
        <div id="gnss-motion"<?= $v['motion'] === null ? ' hidden' : '' ?>>
        <div class="stat-grid">
            <?php $card('Ground speed', 'speed'); $card('Course over ground', 'course'); $card('Altitude', 'alt', 'above mean sea level'); ?>
        </div>
        <p class="muted">Course over ground is the direction PirateBox is travelling, worked out from its movement. It is not a compass: it says nothing about which way the box is facing, and there is none while standing still. Satellite altitude is less exact than position and can be off by tens of metres.</p>
        </div>
        <?php endif; ?>

        <h2>Satellites</h2>
        <div class="gnss-sats">
            <?php if (isset($v['sky'])): ?><div id="gnss-sky" class="gnss-sky"></div><?php endif; ?>
            <div class="gnss-table-wrap">
            <table class="gnss-table">
                <thead><tr><th scope="col">System</th><th scope="col">Used</th><th scope="col">Heard</th><th scope="col">Above horizon</th><th scope="col">Signal, average</th><th scope="col">Best</th></tr></thead>
                <tbody id="gnss-systems">
                    <?php foreach ($v['systems'] as $s): ?>
                    <tr><th scope="row"><?= $h($s['name']) ?></th><td><?= $s['used'] ?></td><td><?= $s['tracked'] ?></td><td><?= $s['in_view'] ?></td><td><?= $s['cn0_avg'] ?: '—' ?></td><td><?= $s['cn0_max'] ?: '—' ?></td></tr>
                    <?php endforeach; ?>
                    <?php if (!$v['systems']): ?><tr><td colspan="6">No satellites reported.</td></tr><?php endif; ?>
                </tbody>
            </table>
            <p class="muted">Signal strength is in dB-Hz: above 35 is strong, below 25 is weak.<?php if ($v['searching']): ?> The receiver searches for <?= $h(implode(', ', $v['searching'])) ?>.<?php endif; ?> The receiver lists at most 12 satellites per sentence as "used", so the per-system counts can add up to less than the total above.</p>
            </div>
        </div>
        <script type="application/json" id="gnss-boot"><?= json_encode($v, JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT) ?></script>
        </div>
        <?php if (isset($v['sky'])): ?><script src="/assets/pb-geo.js"></script><?php endif; ?>
        <script src="/assets/gnss.js"></script>
        <?php
    }
}
