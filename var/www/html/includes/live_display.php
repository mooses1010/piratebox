<?php

declare(strict_types=1);

// PirateBox Live Display - data payload (2026-12-04, docs/LIVE-DISPLAY-DESIGN.md).
//
// One read-only, public JSON document that every screen of /display/ is
// drawn from. It is assembled ONLY from data PirateBox already collects
// (status helper, UPS, ESP32 supervisor, sensor history, FieldSync cache,
// progression, mesh public export) - no new collection, no new daemon.
//
// PUBLIC BOUNDARY: every field below is copied into a fresh array by an
// explicit allow-list. Whole upstream documents are never passed through,
// so new upstream fields can't leak by accident. Deliberately absent:
// trusted-network fingerprints/labels, uplink addresses, admin state,
// mesh private data (DMs, private channels, keys, device paths, positions,
// tx outbox), DS18B20 ROM addresses, raw battery current/runtime (shunt
// calibration unverified), SSH counters and any visitor identifiers.
//
// Downloaded text (alerts, headlines, radio messages) is passed as plain
// strings, length-capped; the page renders it with textContent only.
//
// Cost: ~15 small local file reads. Several displays share one result via
// a short-lived cache file (PIRATEBOX_DISPLAY_CACHE_TTL), so N viewing
// devices cost about the same as one.

require_once __DIR__ . '/config.php';
require_once __DIR__ . '/mode.php';
require_once __DIR__ . '/metrics.php';
require_once __DIR__ . '/helpers.php';
require_once __DIR__ . '/ups.php';
require_once __DIR__ . '/home_power.php';
require_once __DIR__ . '/home_clock.php';
require_once __DIR__ . '/fieldsync.php';
require_once __DIR__ . '/sensors.php';
require_once __DIR__ . '/esp32_supervisor.php';
require_once __DIR__ . '/gnss.php';
require_once __DIR__ . '/trip.php';
require_once __DIR__ . '/history.php';
require_once __DIR__ . '/climate.php';
require_once __DIR__ . '/temp_unit.php';
require_once __DIR__ . '/progression.php';
require_once __DIR__ . '/mesh.php';
require_once __DIR__ . '/map_library.php';

const PIRATEBOX_DISPLAY_CACHE_TTL = 10;      // seconds a built payload is shared between viewers
const PIRATEBOX_DISPLAY_MAPS_TTL = 3600;     // the atlas list changes only when maps are rebuilt
const PIRATEBOX_DISPLAY_CORE_SERVICES = ['hostapd', 'dnsmasq', 'nginx', 'php8.4-fpm'];

if (!function_exists('piratebox_display_str')) {
    /** Plain, single-spaced, length-capped string (or null). */
    function piratebox_display_str($v, int $max = 200): ?string
    {
        if (!is_string($v) && !is_int($v) && !is_float($v)) {
            return null;
        }
        $s = trim(preg_replace('/\s+/u', ' ', (string) $v) ?? '');
        if ($s === '') {
            return null;
        }
        if (mb_strlen($s) > $max) {
            $s = rtrim(mb_substr($s, 0, $max - 1)) . '…';
        }
        return $s;
    }

    function piratebox_display_num($v, int $dp = 1): ?float
    {
        return (is_int($v) || is_float($v)) && is_finite((float) $v) ? round((float) $v, $dp) : null;
    }

    function piratebox_display_int($v): ?int
    {
        return is_numeric($v) ? (int) $v : null;
    }

    /** Freshness for one FieldSync provider, plus its public name. */
    function piratebox_display_fresh(array $fs, string $pid): array
    {
        $p = $fs['providers'][$pid] ?? [];
        $f = piratebox_fs_freshness($p, $fs['now']);
        return ['name' => piratebox_display_str($p['name'] ?? $pid, 60), 'class' => $f['class'],
                'age_s' => $f['age_s'], 'failing' => $f['failing'],
                'enabled' => (bool) ($p['enabled'] ?? true),
                'interval_min' => piratebox_display_int($p['interval_min'] ?? null),
                'unavailable' => piratebox_display_str($p['unavailable'] ?? null, 120)];
    }

    /**
     * A history series for a small chart: averaged into fixed time buckets
     * across the window. A bucket with no samples is null, so charts break
     * the line instead of drawing across a gap. Also returns the window's
     * min/max and the change over roughly the last hour.
     *
     * @param callable|null $conv value converter (e.g. C -> F)
     */
    function piratebox_display_series(string $signal, int $range = 86400, int $buckets = 48, ?callable $conv = null, ?int $now = null, ?string $historyDir = null): array
    {
        $now = $now ?? time();
        $q = piratebox_history_query($signal, $range, $now, $historyDir);
        $start = $now - $range;
        $w = $range / $buckets;
        $sum = array_fill(0, $buckets, 0.0);
        $cnt = array_fill(0, $buckets, 0);
        $lo = null; $hi = null; $last = null; $hourAgo = null;
        foreach ($q['points'] as $p) {
            $v = $conv ? $conv($p['v']) : $p['v'];
            if ($v === null || !is_finite((float) $v)) continue;
            $v = (float) $v;
            $i = (int) min($buckets - 1, max(0, floor(($p['t'] - $start) / $w)));
            $sum[$i] += $v; $cnt[$i]++;
            $mn = isset($p['min']) && $p['min'] !== null ? ($conv ? $conv($p['min']) : $p['min']) : $v;
            $mx = isset($p['max']) && $p['max'] !== null ? ($conv ? $conv($p['max']) : $p['max']) : $v;
            $lo = $lo === null ? $mn : min($lo, $mn);
            $hi = $hi === null ? $mx : max($hi, $mx);
            if ($p['t'] <= $now - 3300) $hourAgo = [$p['t'], $v];
            $last = [$p['t'], $v];
        }
        $pts = [];
        for ($i = 0; $i < $buckets; $i++) {
            $pts[] = [(int) round($start + ($i + 0.5) * $w), $cnt[$i] ? round($sum[$i] / $cnt[$i], 2) : null];
        }
        $trend = null;
        if ($last && $hourAgo && $last[0] - $hourAgo[0] >= 1800 && $last[0] - $hourAgo[0] <= 7200 && $now - $last[0] < 1800) {
            $trend = round(($last[1] - $hourAgo[1]) * 3600 / ($last[0] - $hourAgo[0]), 2);   // per hour
        }
        return ['points' => $pts, 'min' => $lo === null ? null : round((float) $lo, 2), 'max' => $hi === null ? null : round((float) $hi, 2),
                'last_at' => $last ? (int) $last[0] : null, 'trend_per_h' => $trend, 'range_s' => $range];
    }

    // ------------------------------------------------------------ sections
    function piratebox_display_weather(array $fs, ?int $now = null): array
    {
        $now = $now ?? time();
        $d = piratebox_fs_data('nws_forecast') ?? [];
        $o = is_array($d['observation'] ?? null) ? $d['observation'] : null;
        $out = ['fresh' => piratebox_display_fresh($fs, 'nws_forecast'), 'available' => $d !== [],
                'near' => piratebox_display_str($d['meta']['near'] ?? null, 60),
                'updated' => piratebox_display_int($d['updated'] ?? null), 'observation' => null,
                'periods' => [], 'hourly' => []];
        if ($o) {
            $out['observation'] = [
                'at' => piratebox_display_int($o['at'] ?? null),
                'text' => piratebox_display_str($o['text'] ?? null, 60),
                'temp_c' => piratebox_display_num($o['temp_c'] ?? null),
                'dewpoint_c' => piratebox_display_num($o['dewpoint_c'] ?? null),
                'humidity' => piratebox_display_num($o['humidity'] ?? null, 0),
                'wind_kmh' => piratebox_display_num($o['wind_kmh'] ?? null, 0),
                'wind_dir' => piratebox_display_num($o['wind_dir'] ?? null, 0),
                'gust_kmh' => piratebox_display_num($o['gust_kmh'] ?? null, 0),
                'pressure_hpa' => isset($o['pressure_pa']) && is_numeric($o['pressure_pa']) ? round($o['pressure_pa'] / 100, 1) : null,
                'visibility_km' => isset($o['visibility_m']) && is_numeric($o['visibility_m']) ? round($o['visibility_m'] / 1000, 1) : null,
                'station' => piratebox_display_str($o['station_name'] ?? ($o['station'] ?? null), 80),
                // "earlier": the station's previous complete report, kept because its latest came
                // without measurements; "nearby": another station's. Both name what they stand in for.
                'basis' => in_array($o['basis'] ?? null, ['latest', 'earlier', 'nearby'], true) ? $o['basis'] : 'latest',
                'skipped' => is_array($o['skipped'] ?? null) ? [
                    'station' => piratebox_display_str($o['skipped']['station_name'] ?? ($o['skipped']['station'] ?? null), 80),
                    'at' => piratebox_display_int($o['skipped']['at'] ?? null),
                ] : null,
            ];
        }
        $expired = 0;
        foreach (array_slice(is_array($d['periods'] ?? null) ? $d['periods'] : [], 0, 14) as $p) {
            // A period that has already ended is history, not forecast.
            if (is_numeric($p['end'] ?? null) && (int) $p['end'] <= $now) { $expired++; continue; }
            $out['periods'][] = [
                'name' => piratebox_display_str($p['name'] ?? null, 40),
                'start' => piratebox_display_int($p['start'] ?? null),
                'end' => piratebox_display_int($p['end'] ?? null),
                'day' => (bool) ($p['day'] ?? true),
                'temp' => piratebox_display_int($p['temp'] ?? null),
                'unit' => ($p['unit'] ?? 'F') === 'C' ? 'C' : 'F',
                'pop' => piratebox_display_int($p['pop'] ?? null),
                'wind' => piratebox_display_str($p['wind'] ?? null, 40),
                'short' => piratebox_display_str($p['short'] ?? null, 60),
                'detail' => piratebox_display_str($p['detail'] ?? null, 400),
            ];
        }
        foreach (is_array($d['hourly'] ?? null) ? $d['hourly'] : [] as $hh) {
            if (count($out['hourly']) >= 36) break;
            if (!is_numeric($hh['start'] ?? null) || (int) $hh['start'] + 3600 <= $now) continue;   // hour already over
            $out['hourly'][] = [
                'start' => piratebox_display_int($hh['start'] ?? null),
                'temp' => piratebox_display_int($hh['temp'] ?? null),
                'unit' => ($hh['unit'] ?? 'F') === 'C' ? 'C' : 'F',
                'pop' => piratebox_display_int($hh['pop'] ?? null),
                'short' => piratebox_display_str($hh['short'] ?? null, 40),
                // Present only once FieldSync collects them (else null - never guessed).
                'wind' => piratebox_display_str($hh['wind'] ?? null, 20),
                'wind_dir' => piratebox_display_str($hh['wind_dir'] ?? null, 4),
                'humidity' => piratebox_display_int($hh['humidity'] ?? null),
            ];
        }
        $out['expired_periods'] = $expired;
        $out['forecast_ends'] = $out['periods'] ? end($out['periods'])['end'] : null;
        return $out;
    }

    function piratebox_display_alerts(array $fs): array
    {
        $a = piratebox_fs_alerts($fs);
        $pick = static function (array $x): array {
            return [
                'id' => substr(hash('sha256', (string) ($x['id'] ?? '')), 0, 16),
                'event' => piratebox_display_str($x['event'] ?? null, 80),
                'title' => piratebox_display_str($x['title'] ?? null, 160),
                'area' => piratebox_display_str($x['area'] ?? null, 900),
                'severity' => piratebox_display_str($x['severity'] ?? null, 20),
                'urgency' => piratebox_display_str($x['urgency'] ?? null, 20),
                'certainty' => piratebox_display_str($x['certainty'] ?? null, 20),
                'sender' => piratebox_display_str($x['sender'] ?? null, 80),
                'published' => piratebox_display_int($x['published'] ?? null),
                'expires' => piratebox_display_int(($x['ends'] ?? null) ?: ($x['expires'] ?? null)),
                'scope' => piratebox_display_str($x['scope'] ?? null, 20),
                'status' => $x['status'] ?? 'unknown',
                'msg_type' => piratebox_display_str($x['msg_type'] ?? null, 20),
                'description' => piratebox_display_str($x['description'] ?? null, 4000),
                'instruction' => piratebox_display_str($x['instruction'] ?? null, 1500),
                // Set when either text was shortened, so the screen can point to the full copy.
                'truncated' => mb_strlen((string) ($x['description'] ?? '')) > 4000 || mb_strlen((string) ($x['instruction'] ?? '')) > 1500,
            ];
        };
        $coverage = [];
        foreach ($a['coverage'] as $pid => $c) {
            $coverage[] = piratebox_display_fresh($fs, $pid);
        }
        // Alerts for this area first (severity order within each group), so a busy
        // day elsewhere in the state can never push a local alert off the screen.
        $first = static function (array $l): array {
            usort($l, static fn($x, $y) => (($x['scope'] ?? '') !== 'local') <=> (($y['scope'] ?? '') !== 'local'));
            return array_slice($l, 0, 12);
        };
        return [
            'active' => array_map($pick, $first($a['active'])),
            'unknown' => array_map($pick, $first($a['unknown'])),
            'expired_count' => count($a['expired']),
            'any_data' => $a['any_data'],
            'coverage' => $coverage,
            'clock_trusted' => (bool) ($fs['clock']['trusted'] ?? false),
        ];
    }

    /**
     * NIFC lists every incident of the year. "active": not fully contained
     * and updated in the last 3 days; "quiet": not contained but no update
     * for 3+ days (often a fire nobody has closed out); "contained": 100 %.
     */
    function piratebox_display_fire_status(array $x, int $now): string
    {
        if (is_numeric($x['contained'] ?? null) && (int) $x['contained'] >= 100) return 'contained';
        $u = is_numeric($x['updated'] ?? null) ? (int) $x['updated'] : (int) ($x['published'] ?? 0);
        return ($u && $now - $u <= 3 * 86400) ? 'active' : 'quiet';
    }

    function piratebox_display_fire(array $x): array
    {
        return ['title' => piratebox_display_str($x['title'] ?? null, 80), 'acres' => piratebox_display_int($x['acres'] ?? null),
                'contained' => piratebox_display_int($x['contained'] ?? null), 'county' => piratebox_display_str($x['county'] ?? null, 40),
                'dist_km' => piratebox_display_num($x['dist_km'] ?? null, 0), 'updated' => piratebox_display_int($x['updated'] ?? null),
                'status' => $x['_status'] ?? 'quiet',
                'lat' => piratebox_display_num($x['lat'] ?? null, 3), 'lon' => piratebox_display_num($x['lon'] ?? null, 3)];
    }

    function piratebox_display_world(array $fs, ?int $now = null): array
    {
        $now = $now ?? time();
        $q = piratebox_fs_data('usgs_quakes') ?? [];
        $quakes = is_array($q['items'] ?? null) ? $q['items'] : [];
        usort($quakes, static fn($x, $y) => ($y['mag'] ?? 0) <=> ($x['mag'] ?? 0));
        $g = piratebox_fs_data('gdacs') ?? [];
        $gd = array_values(array_filter(is_array($g['items'] ?? null) ? $g['items'] : [], static fn($x) => !empty($x['current'])));
        $lvl = ['Red' => 0, 'Orange' => 1, 'Green' => 2];
        usort($gd, static fn($x, $y) => [$lvl[$x['level'] ?? ''] ?? 3, -($x['published'] ?? 0)] <=> [$lvl[$y['level'] ?? ''] ?? 3, -($y['published'] ?? 0)]);
        $f = piratebox_fs_data('nifc_fires') ?? [];
        $fires = array_map(static fn($x) => $x + ['_status' => piratebox_display_fire_status($x, $now)], is_array($f['items'] ?? null) ? $f['items'] : []);
        $rank = ['active' => 0, 'quiet' => 1, 'contained' => 2];
        usort($fires, static fn($x, $y) => [$rank[$x['_status']] ?? 3, -($x['acres'] ?? 0)] <=> [$rank[$y['_status']] ?? 3, -($y['acres'] ?? 0)]);
        $st = piratebox_fs_data('nhc_storms') ?? [];
        $sw = piratebox_fs_data('swpc') ?? [];
        $cur = is_array($sw['current'] ?? null) ? $sw['current'] : [];
        $scale = static fn($k) => ['scale' => piratebox_display_int($cur[$k]['scale'] ?? null),
                                   'text' => piratebox_display_str($cur[$k]['text'] ?? null, 30)];
        $swItems = is_array($sw['items'] ?? null) ? $sw['items'] : [];
        usort($swItems, static fn($x, $y) => ($y['published'] ?? 0) <=> ($x['published'] ?? 0));
        return [
            'quakes' => [
                'fresh' => piratebox_display_fresh($fs, 'usgs_quakes'), 'available' => $q !== [], 'count' => count($quakes),
                'items' => array_map(static fn($x) => [
                    'mag' => piratebox_display_num($x['mag'] ?? null), 'place' => piratebox_display_str($x['place'] ?? ($x['title'] ?? null), 90),
                    'published' => piratebox_display_int($x['published'] ?? null), 'depth_km' => piratebox_display_num($x['depth_km'] ?? null, 0),
                    'dist_km' => piratebox_display_num($x['dist_km'] ?? null, 0), 'tsunami' => (bool) ($x['tsunami'] ?? false),
                    'alert' => piratebox_display_str($x['alert'] ?? null, 10), 'scope' => piratebox_display_str($x['scope'] ?? null, 20),
                    'lat' => piratebox_display_num($x['lat'] ?? null, 2), 'lon' => piratebox_display_num($x['lon'] ?? null, 2),
                ], array_slice($quakes, 0, 25)),
            ],
            'disasters' => [
                'fresh' => piratebox_display_fresh($fs, 'gdacs'), 'available' => $g !== [], 'count' => count($gd),
                'items' => array_map(static fn($x) => [
                    'title' => piratebox_display_str($x['title'] ?? null, 120), 'kind' => piratebox_display_str($x['kind'] ?? null, 30),
                    'level' => piratebox_display_str($x['level'] ?? null, 10), 'country' => piratebox_display_str($x['country'] ?? null, 80),
                    'detail' => piratebox_display_str($x['severity_text'] ?? null, 120), 'published' => piratebox_display_int($x['published'] ?? null),
                    'lat' => piratebox_display_num($x['lat'] ?? null, 2), 'lon' => piratebox_display_num($x['lon'] ?? null, 2),
                ], array_slice($gd, 0, 20)),
            ],
            'fires' => [
                'fresh' => piratebox_display_fresh($fs, 'nifc_fires'), 'available' => $f !== [], 'count' => count($fires),
                'active_count' => count(array_filter($fires, static fn($x) => $x['_status'] === 'active')),
                'items' => array_map('piratebox_display_fire', array_slice($fires, 0, 6)),
            ],
            'storms' => [
                'fresh' => piratebox_display_fresh($fs, 'nhc_storms'), 'available' => $st !== [],
                'items' => array_map(static fn($x) => [
                    'title' => piratebox_display_str($x['title'] ?? ($x['name'] ?? null), 100),
                    'detail' => piratebox_display_str($x['classification'] ?? ($x['summary'] ?? null), 120),
                    'published' => piratebox_display_int($x['published'] ?? null),
                ], array_slice(is_array($st['items'] ?? null) ? $st['items'] : [], 0, 6)),
            ],
            'space' => [
                'fresh' => piratebox_display_fresh($fs, 'swpc'), 'available' => $sw !== [],
                'R' => $scale('R'), 'S' => $scale('S'), 'G' => $scale('G'), 'at' => piratebox_display_int($cur['at'] ?? null),
                'items' => array_map(static fn($x) => ['title' => piratebox_display_str($x['title'] ?? null, 100),
                                                     'published' => piratebox_display_int($x['published'] ?? null)], array_slice($swItems, 0, 3)),
            ],
        ];
    }

    /**
     * Regional Watch: hazards near the configured location, from data
     * FieldSync already caches (no extra source). Distances come from the
     * providers themselves (computed from the configured coordinates).
     */
    function piratebox_display_regional(array $fs, int $now): array
    {
        $r = 400;   // km - roughly Oregon plus southern Washington from Portland
        $near = static fn($x, $lim) => is_numeric($x['dist_km'] ?? null) && (float) $x['dist_km'] <= $lim;
        $q = piratebox_fs_data('usgs_quakes') ?? [];
        $quakes = array_values(array_filter(is_array($q['items'] ?? null) ? $q['items'] : [], static fn($x) => $near($x, 400)));
        usort($quakes, static fn($x, $y) => ($x['dist_km'] ?? 0) <=> ($y['dist_km'] ?? 0));
        $f = piratebox_fs_data('nifc_fires') ?? [];
        $fires = [];
        foreach (is_array($f['items'] ?? null) ? $f['items'] : [] as $x) {
            if ($near($x, 450)) $fires[] = $x + ['_status' => piratebox_display_fire_status($x, $now)];
        }
        $rank = ['active' => 0, 'quiet' => 1, 'contained' => 2];
        usort($fires, static fn($x, $y) => [$rank[$x['_status']], $x['dist_km']] <=> [$rank[$y['_status']], $y['dist_km']]);
        $g = piratebox_fs_data('gdacs') ?? [];
        $gd = array_values(array_filter(is_array($g['items'] ?? null) ? $g['items'] : [], static fn($x) => !empty($x['current']) && $near($x, 1000)));
        return [
            'radius_km' => $r,
            'quakes' => ['available' => $q !== [], 'fresh' => piratebox_display_fresh($fs, 'usgs_quakes'),
                         'items' => array_map(static fn($x) => [
                             'mag' => piratebox_display_num($x['mag'] ?? null), 'place' => piratebox_display_str($x['place'] ?? null, 90),
                             'published' => piratebox_display_int($x['published'] ?? null), 'depth_km' => piratebox_display_num($x['depth_km'] ?? null, 0),
                             'dist_km' => piratebox_display_num($x['dist_km'] ?? null, 0),
                             'lat' => piratebox_display_num($x['lat'] ?? null, 3), 'lon' => piratebox_display_num($x['lon'] ?? null, 3)], array_slice($quakes, 0, 15))],
            'fires' => ['available' => $f !== [], 'fresh' => piratebox_display_fresh($fs, 'nifc_fires'),
                        'items' => array_map('piratebox_display_fire', array_slice($fires, 0, 25))],
            'disasters' => array_map(static fn($x) => ['title' => piratebox_display_str($x['title'] ?? null, 120), 'level' => piratebox_display_str($x['level'] ?? null, 10),
                                                       'lat' => piratebox_display_num($x['lat'] ?? null, 2), 'lon' => piratebox_display_num($x['lon'] ?? null, 2)], array_slice($gd, 0, 6)),
        ];
    }

    function piratebox_display_news(array $fs): array
    {
        // Geographic level is a property of the feed, not of each headline.
        $levels = ['news_opb' => 'Regional', 'news_npr' => 'National', 'news_bbc_world' => 'International'];
        $out = [];
        foreach ($fs['providers'] as $pid => $p) {
            if (($p['category'] ?? '') !== 'news' && !str_starts_with((string) $pid, 'news_')) {
                continue;
            }
            $d = piratebox_fs_data((string) $pid);
            $items = [];
            foreach (array_slice(is_array($d['items'] ?? null) ? $d['items'] : [], 0, 8) as $x) {
                $t = piratebox_display_str($x['title'] ?? null, 160);
                if ($t === null) continue;
                $items[] = ['title' => $t, 'summary' => piratebox_display_str($x['summary'] ?? null, 240),
                            'published' => piratebox_display_int($x['published'] ?? null)];
            }
            $out[] = ['source' => piratebox_display_str($d['source'] ?? ($p['source'] ?? $pid), 60),
                      'level' => $levels[$pid] ?? 'News', 'fresh' => piratebox_display_fresh($fs, (string) $pid), 'items' => $items];
        }
        $order = ['Regional' => 0, 'National' => 1, 'International' => 2];
        usort($out, static fn($x, $y) => ($order[$x['level']] ?? 9) <=> ($order[$y['level']] ?? 9));
        return $out;
    }

    function piratebox_display_fieldsync(array $fs): array
    {
        $st = $fs['status'];
        $sum = piratebox_fs_summary($fs);
        $sess = is_array($st['session'] ?? null) ? $st['session'] : null;
        $prov = [];
        foreach ($fs['providers'] as $pid => $p) {
            if (!empty($p['bulk'])) continue;
            $f = piratebox_display_fresh($fs, (string) $pid);
            $prov[] = $f + ['tier' => piratebox_display_int($p['tier'] ?? null),
                            'category' => piratebox_display_str($p['category'] ?? null, 20),
                            'official' => (bool) ($p['official'] ?? false),
                            'items' => piratebox_display_int($p['items'] ?? null)];
        }
        usort($prov, static fn($x, $y) => [$x['tier'] ?? 9, $x['name']] <=> [$y['tier'] ?? 9, $y['name']]);
        $stats = is_array($fs['stats']) ? $fs['stats'] : [];
        return [
            'installed' => $fs['installed'], 'running' => $fs['running'],
            'summary' => ['state' => $sum['state'], 'tone' => $sum['tone'], 'text' => $sum['text'], 'detail' => $sum['detail']],
            // State word only - never addresses, gateway or trusted-network identity.
            'uplink' => piratebox_display_str($st['uplink']['state'] ?? null, 20),
            'phase' => piratebox_display_str($st['phase'] ?? null, 20),
            'safe_to_disconnect' => (bool) ($st['safe_to_disconnect'] ?? false),
            'session' => $sess ? ['done' => (int) ($sess['done'] ?? 0), 'total' => (int) ($sess['total'] ?? 0),
                                  'current' => piratebox_display_str($sess['current_name'] ?? ($sess['current'] ?? null), 60)] : null,
            'last_success' => piratebox_display_int($stats['last_success_at'] ?? null),
            'offline_since' => piratebox_display_int($st['offline_since'] ?? null),
            'sessions' => piratebox_display_int($stats['sessions'] ?? null),
            'sessions_complete' => piratebox_display_int($stats['sessions_complete'] ?? null),
            // full resupplies only (connect, Sync Now, stale data) - not routine per-source checks
            'supply_runs' => piratebox_display_int($stats['supply_runs'] ?? null),
            'bytes_total' => piratebox_display_int($stats['bytes_total'] ?? null),
            'providers' => $prov,
            // Schedule (2026-12-05): profile word, times and counts only.
            'schedule' => piratebox_display_fs_schedule($st),
        ];
    }

    function piratebox_display_fs_schedule(array $st): ?array
    {
        $sc = is_array($st['schedule'] ?? null) ? $st['schedule'] : null;
        if (!$sc) {
            return null;
        }
        $prof = (string) ($sc['profile'] ?? '');
        return [
            'profile' => in_array($prof, ['home', 'field', 'emergency', 'manual'], true) ? $prof : null,
            'automatic' => (bool) ($sc['automatic'] ?? false),
            'next_due_at' => piratebox_display_int($sc['next_due_at'] ?? null),
            'online_since' => piratebox_display_int($sc['online_since'] ?? null),
            'sessions_this_connection' => piratebox_display_int($sc['sessions_this_connection'] ?? null),
            'routine_this_connection' => piratebox_display_int($sc['routine_this_connection'] ?? null),
            'bytes_this_connection' => piratebox_display_int($sc['bytes_this_connection'] ?? null),
            'retries_pending' => piratebox_display_int($sc['retries_pending'] ?? null),
        ];
    }

    function piratebox_display_environment(string $unit): array
    {
        $export = piratebox_get_esp32_public();
        $esp32 = piratebox_get_esp32_supervisor_status($export);
        $link = piratebox_classify_esp32_link($esp32);
        $ds = piratebox_get_ds18b20_probes($export);
        $light = piratebox_get_ambient_light_reading();
        $catalog = piratebox_history_catalog($export);
        $climate = piratebox_get_climate($export);
        $tendency = $climate['available'] ? piratebox_pressure_tendency() : null;
        $sens = is_array($export['data']['sensors'] ?? null) ? $export['data']['sensors'] : [];
        $internal = $sens['temp_internal'] ?? null;
        $conv = static fn($v) => $v === null ? null : piratebox_convert_temp_c((float) $v, $unit);
        $series = static fn(string $signal, bool $isTemp): array => piratebox_display_series($signal, 86400, 48, $isTemp ? $conv : null);
        $probes = [];
        $labels = array_column($ds['probes'], null, 'label');
        foreach ($catalog['probes'] as $slug => $c) {
            $live = $labels[$c['label']] ?? null;
            $label = piratebox_display_str($c['label'], 40);
            $probes[] = ['label' => $label, 'state' => $c['current_state'],
                         'connected' => $link !== 'AVAILABLE' || ($live['connected'] ?? false),
                         // Default labels are "Probe N"; anything else is an operator-assigned role.
                         'role_assigned' => !preg_match('/^Probe \d+$/', (string) $label),
                         'value' => $live && $live['ok'] ? round((float) piratebox_convert_temp_c($live['value_c'], $unit), 2) : null,
                         'history' => $series($c['signal_id'], true)];
        }
        return [
            'link' => $link, 'usb_unusable' => $esp32['usb_unusable'], 'unit' => $unit,
            // BME280: air INSIDE the case, never outdoor weather. Pressure is
            // station pressure (no sea-level or altitude conversion).
            'climate' => $climate['installed'] ? [
                'available' => $climate['available'],
                'problem' => piratebox_climate_problem($climate),
                'temp' => piratebox_display_num($conv($climate['temp_c']), 1),
                'dew_point' => piratebox_display_num($conv($climate['dew_point_c']), 1),
                'humidity' => piratebox_display_num($climate['humidity_pct'], 0),
                'pressure' => piratebox_display_num($climate['pressure_hpa'], 1),
                'tendency' => $tendency,
                'history' => ['temp' => $series('bme280_temp', true), 'humidity' => $series('bme280_humidity', false),
                              'pressure' => $series('bme280_pressure', false)],
            ] : null,
            'probes' => $probes,
            'light' => ['available' => (bool) $light['available'], 'lux' => piratebox_display_num($light['lux'], 1),
                        'label' => piratebox_display_str($light['classification']['label'] ?? null, 30),
                        'description' => piratebox_display_str($light['classification']['description'] ?? null, 140),
                        'history' => $catalog['ambient_light'] ? $series('ambient_lux', false) : []],
            'internal' => ['value' => is_array($internal) && ($internal['ok'] ?? false) ? round((float) piratebox_convert_temp_c((float) $internal['value'], $unit), 1) : null,
                           'history' => $catalog['esp32_temp'] ? $series('esp32_temp_internal', true) : []],
        ];
    }

    /** Decode the Pi firmware's get_throttled bits into plain words. */
    function piratebox_display_throttle($hex): ?array
    {
        if (!is_string($hex) || !preg_match('/^0x[0-9a-fA-F]+$/', $hex)) return null;
        $v = hexdec($hex);
        return ['now' => ['undervoltage' => (bool) ($v & 0x1), 'freq_capped' => (bool) ($v & 0x2), 'throttled' => (bool) ($v & 0x4), 'soft_temp_limit' => (bool) ($v & 0x8)],
                'since_boot' => ['undervoltage' => (bool) ($v & 0x10000), 'freq_capped' => (bool) ($v & 0x20000), 'throttled' => (bool) ($v & 0x40000), 'soft_temp_limit' => (bool) ($v & 0x80000)]];
    }

    function piratebox_display_system(array $helper, int $now): array
    {
        $st = $helper['status'] ?? [];
        $fresh = $st !== [] && !$helper['stale'];
        $ups = piratebox_parse_ups_block($fresh ? ($st['ups'] ?? null) : null, $fresh);
        $pv = piratebox_home_power_view($ups, $fresh, $now);
        $mem = [];
        foreach (preg_split('/\n/', (string) @file_get_contents('/proc/meminfo')) as $line) {
            if (preg_match('/^(MemTotal|MemAvailable|SwapTotal|SwapFree):\s+(\d+)/', $line, $mm)) $mem[$mm[1]] = (int) $mm[2];
        }
        // sys_getloadavg() is a system call, so it works under open_basedir,
        // which blocks /proc/loadavg for the web server.
        $load = function_exists('sys_getloadavg') ? (sys_getloadavg() ?: [null, null, null]) : [null, null, null];
        if ($load === [null, null, null] || $load[0] === null) $load = piratebox_get_loadavg();
        // The web root sits on the root filesystem (same SD card partition);
        // "/" itself is outside open_basedir.
        $root = __DIR__ . '/..';
        $data = __DIR__ . '/../data';
        $disk = static function (string $p): ?array {
            $t = @disk_total_space($p);
            $f = @disk_free_space($p);
            return ($t && $f !== false) ? ['total' => (int) $t, 'free' => (int) $f] : null;
        };
        $services = [];
        foreach (PIRATEBOX_DISPLAY_CORE_SERVICES as $s) {
            $services[$s] = isset($st['services'][$s]) ? (bool) $st['services'][$s] : null;
        }
        $conn = piratebox_get_connection_stats();
        $power = is_array($st['power'] ?? null) ? $st['power'] : [];
        $as = $ups['autoshutdown'] ?? [];
        return [
            'helper_fresh' => $fresh,
            'power' => [
                'state' => $pv['state'], 'tone' => $pv['tone'], 'primary' => piratebox_display_str($pv['primary'], 80),
                'detail' => piratebox_display_str($pv['detail'], 120), 'percent_estimate' => piratebox_display_int($pv['percent']),
                'voltage_v' => $ups['voltage_v'] !== null ? round((float) $ups['voltage_v'], 2) : null,
                'source' => $ups['power_source'], 'flow' => $ups['flow'], 'alert' => $ups['alert'],
                'monitor' => $ups['state'],
                // 2026-12-05: power draw only with a provisional or verified
                // calibration and only on battery; runtime only as the
                // published range, as text. Raw current is never sent.
                'calibration' => $ups['calibration_verified'] ? 'verified' : ($ups['calibration_provisional'] ? 'provisional' : 'unverified'),
                'power_w_calc' => ($ups['flow'] === 'discharging' && ($ups['calibration_verified'] || $ups['calibration_provisional']) && $ups['power_w'] !== null)
                    ? round((float) $ups['power_w'], 1) : null,
                'runtime_text' => $ups['flow'] === 'discharging' ? piratebox_ups_runtime_text($ups['runtime_range_hours']) : null,
                'percent_kind' => $ups['percent_kind'],
                'autoshutdown' => ['mode' => piratebox_display_str($as['mode'] ?? null, 20), 'state' => piratebox_display_str($as['state'] ?? null, 20),
                                   'dry_run' => (bool) ($as['dry_run'] ?? false), 'threshold_v' => is_numeric($as['threshold_v'] ?? null) ? round((float) $as['threshold_v'], 2) : null],
            ],
            'cpu_temp_c' => piratebox_display_num(piratebox_get_cpu_temp_c(), 1),
            'load' => array_map(static fn($v) => piratebox_display_num($v, 2), array_slice(array_values($load), 0, 3)),
            'cpus' => 4,
            'mem' => ['total_kb' => (int) ($mem['MemTotal'] ?? 0), 'avail_kb' => (int) ($mem['MemAvailable'] ?? 0),
                      'swap_total_kb' => (int) ($mem['SwapTotal'] ?? 0), 'swap_free_kb' => (int) ($mem['SwapFree'] ?? 0)],
            'disk' => $disk($root),
            'throttle' => piratebox_display_throttle($st['power']['throttled_hex'] ?? null),
            'history' => [
                'cpu_temp_c' => piratebox_display_series('pi_cpu_temp', 86400, 48, null, $now),
                'mem_avail_mb' => piratebox_display_series('pi_mem_avail_mb', 86400, 48, null, $now),
                'load1' => piratebox_display_series('pi_load1', 86400, 48, null, $now),
                'battery_v' => piratebox_display_series('ups_battery_voltage', 86400, 48, null, $now),
            ],
            'uptime_s' => ($u = piratebox_get_uptime_seconds()) !== null ? (int) $u : null,
            'clients' => piratebox_display_int($st['wifi_clients'] ?? null),
            'visitors_24h' => $conn['last_24h'] ?? null, 'peak_24h' => $conn['peak_24h'] ?? null,
            'services' => $services,
            'throttled' => piratebox_display_str($power['throttled_hex'] ?? null, 12),
            'undervoltage_now' => isset($power['undervoltage_now']) ? (bool) $power['undervoltage_now'] : null,
            'undervoltage_since_boot' => isset($power['undervoltage_since_boot']) ? (bool) $power['undervoltage_since_boot'] : null,
            'oled' => isset($st['hardware']['oled_service_active']) ? (bool) $st['hardware']['oled_service_active'] : null,
            'ap' => is_array($st['visitor_ap'] ?? null) ? piratebox_display_str($st['visitor_ap']['provider'] ?? null, 20) : null,
            'ap_health' => piratebox_display_ap_health($st['ap_health'] ?? null),
            'version' => piratebox_display_str(@file_get_contents(__DIR__ . '/VERSION') ?: null, 40),
        ];
    }

    function piratebox_display_captain(): array
    {
        $raw = @file_get_contents(PIRATEBOX_PROGRESSION_PUBLIC_FILE);
        $d = is_string($raw) ? json_decode($raw, true) : null;
        if (!is_array($d) || empty($d['available'])) {
            return ['available' => false];
        }
        $ach = [];
        foreach (is_array($d['achievements'] ?? null) ? $d['achievements'] : [] as $a) {
            // The export lists earned achievements only. The oldest ones were
            // earned before dates were recorded: a missing date is not "locked".
            $ach[] = ['name' => piratebox_display_str($a['name'] ?? null, 40),
                      'description' => piratebox_display_str($a['description'] ?? null, 140),
                      'unlocked_at' => is_numeric($a['unlocked_at'] ?? null) ? (int) $a['unlocked_at'] : null];
        }
        $statsKeep = ['lifetime_uptime_seconds', 'boots_observed', 'total_client_encounters', 'max_simultaneous_clients',
                      'emergency_exercises', 'rare_events_witnessed', 'silly_days_used'];
        $stats = [];
        foreach ($statsKeep as $k) {
            if (is_numeric($d['stats'][$k] ?? null)) $stats[$k] = $d['stats'][$k] + 0;
        }
        $hist = [];
        foreach (array_slice(is_array($d['history'] ?? null) ? $d['history'] : [], -10) as $h) {
            $hist[] = ['ts' => piratebox_display_int($h['ts'] ?? null), 'kind' => piratebox_display_str($h['kind'] ?? null, 20),
                       'label' => piratebox_display_str($h['label'] ?? null, 80)];
        }
        $traits = [];
        foreach (is_array($d['traits'] ?? null) ? $d['traits'] : [] as $k => $v) {
            $traits[piratebox_display_str($k, 20) ?? 'trait'] = piratebox_display_str($v, 20);
        }
        $xp = is_array($d['xp'] ?? null) ? $d['xp'] : [];
        return [
            'available' => true,
            'stale' => piratebox_progression_is_stale($d, time()),
            'name' => piratebox_display_str($d['device']['name'] ?? 'PirateBox', 40),
            'title' => piratebox_display_str($d['title'] ?? null, 40),
            'level' => piratebox_display_int($xp['level'] ?? null), 'xp' => piratebox_display_int($xp['total'] ?? null),
            'next_level_at' => piratebox_display_int($xp['next_level_at'] ?? null),
            'progress' => piratebox_display_num($xp['progress_fraction'] ?? null, 3),
            'traits' => $traits, 'stats' => $stats, 'achievements' => $ach, 'history' => array_reverse($hist),
            'ship' => array_diff_key(piratebox_parse_ship($d['ship'] ?? null), ['voyages' => 0]),
        ];
    }

    function piratebox_display_mesh(): array
    {
        $m = piratebox_mesh_status('public');
        $conn = is_array($m['connection'] ?? null) ? $m['connection'] : [];
        $caps = [];
        foreach (is_array($m['capabilities'] ?? null) ? $m['capabilities'] : [] as $k => $v) {
            if (is_bool($v)) $caps[piratebox_display_str($k, 40) ?? 'x'] = $v;
        }
        // The daemon decides what is public (standard public channel, or an
        // operator approval bound to this radio) and public.json holds nothing
        // else; the "readable" flag is its verdict.
        $channels = [];
        $pol = is_array($m['policy'] ?? null) ? $m['policy'] : [];
        foreach (is_array($m['channels'] ?? null) ? $m['channels'] : [] as $c) {
            $readable = ($c['readable'] ?? false) === true;
            if ($readable || !empty($pol['show_channel_names_public'])) {
                $channels[] = ['index' => (int) $c['index'], 'name' => piratebox_display_str($c['name'] ?? null, 30), 'readable' => $readable];
            }
        }
        // Anonymous activity (policy: show_stats_public / show_history_public) - counts only.
        $act = is_array($m['activity'] ?? null) ? $m['activity'] : [];
        $activity = [];
        foreach (['known_nodes', 'heard_15m', 'heard_1h', 'heard_24h', 'heard_ever', 'packets_1h', 'packets_24h', 'messages_24h', 'last_packet_at', 'connected_since'] as $k) {
            if (array_key_exists($k, $act)) $activity[$k] = piratebox_display_int($act[$k]);
        }
        if (isset($act['history']) && is_array($act['history'])) {
            $activity['history'] = [];
            foreach (array_slice($act['history'], -24) as $row) {
                if (is_array($row) && count($row) >= 4) {
                    $activity['history'][] = array_map(static fn($v) => piratebox_display_int($v) ?? 0, array_slice(array_values($row), 0, 4));
                }
            }
        }
        $r = is_array($m['radio'] ?? null) ? $m['radio'] : [];
        $rs = is_array($m['radio_settings'] ?? null) ? $m['radio_settings'] : [];
        $msgs = [];
        foreach (array_slice(is_array($m['messages'] ?? null) ? $m['messages'] : [], -20) as $x) {
            if (!is_array($x) || ($x['public'] ?? false) !== true) continue;   // daemon's explicit verdict, fail closed
            $from = is_array($x['from'] ?? null) ? ($x['from']['name'] ?? null) : ($x['from'] ?? null);
            $msgs[] = ['channel' => (int) ($x['channel'] ?? 0), 'channel_name' => piratebox_display_str($x['channel_name'] ?? null, 30),
                       'from' => piratebox_display_str($from, 30), 'route' => in_array($x['route'] ?? null, ['direct', 'relayed', 'mqtt'], true) ? $x['route'] : null,
                       'text' => piratebox_display_str($x['text'] ?? null, 240), 'rx_time' => piratebox_display_int($x['rx_time'] ?? null),
                       'snr' => piratebox_display_num($x['snr'] ?? null, 1), 'hops' => piratebox_display_int($x['hops'] ?? null)];
        }
        $nodes = [];
        foreach (array_slice(piratebox_mesh_heard_nodes($m), 0, 24) as $n) {
            // Positions are never shown on the display, whatever the policy.
            $nodes[] = ['name' => piratebox_display_str($n['name'] ?? null, 30), 'short' => piratebox_display_str($n['short'] ?? null, 8),
                        'last_heard' => piratebox_display_int($n['last_heard'] ?? null), 'snr' => piratebox_display_num($n['snr'] ?? null, 1),
                        'hops' => piratebox_display_int($n['hops'] ?? null),
                        'route' => in_array($n['route'] ?? null, ['direct', 'relayed', 'mqtt'], true) ? $n['route'] : null,
                        'hw_model' => piratebox_mesh_hw_label(piratebox_display_str($n['hw_model'] ?? null, 30))];
        }
        $id = is_array($m['identity'] ?? null) ? $m['identity'] : [];
        return array_replace([
            'installed' => (bool) ($m['installed'] ?? false), 'running' => (bool) ($m['running'] ?? false),
            'state' => piratebox_display_str($conn['state'] ?? 'not_running', 20),
            'detail' => piratebox_display_str($conn['detail'] ?? null, 120),
            'since' => piratebox_display_int($conn['since'] ?? null),
            'protocol' => piratebox_display_str($m['protocol'] ?? null, 20),
            'identity' => ['name' => piratebox_display_str($id['name'] ?? null, 40), 'short' => piratebox_display_str($id['short'] ?? null, 8)],
            // Which kind of radio it is (as on the public Mesh page); its name only if the operator allows it.
            'placement' => in_array($m['link']['placement'] ?? null, ['internal', 'external'], true) ? $m['link']['placement'] : null,
            'capabilities' => $caps, 'channels' => $channels, 'messages' => array_reverse($msgs), 'nodes' => $nodes,
            'nodes_visible' => ($pol['show_nodes_public'] ?? false) === true,
            'channel_util' => piratebox_display_num($r['channel_util'] ?? null, 1),
            'air_util_tx' => piratebox_display_num($r['air_util_tx'] ?? null, 2),
            'radio_power' => in_array($r['power'] ?? null, ['external', 'battery'], true) ? $r['power'] : null,
            'radio_battery' => piratebox_display_int($r['battery'] ?? null),
            'radio_settings' => ['region' => piratebox_display_str($rs['region'] ?? null, 20), 'modem' => piratebox_display_str($rs['modem'] ?? null, 40)],
            'activity' => $activity,
            'web_tx_enabled' => (bool) ($m['web_tx_enabled'] ?? false),
        ], piratebox_display_mesh_radios($m, $msgs));
    }

    /**
     * Several radios (2026-12-10, MESH-DESIGN.md §21): a compact per-radio strip,
     * de-duplicated node counts, and public messages from every radio (the same
     * message heard twice shown once). Only the daemon's public view is used;
     * nothing appears here for a single radio, so that screen is unchanged.
     */
    function piratebox_display_mesh_radios(array $m, array $primaryMsgs): array
    {
        $list = is_array($m['radios'] ?? null) ? $m['radios'] : [];
        if (count(array_filter($list, static fn($x) => is_array($x) && ($x['designation'] ?? '') !== 'archive')) < 2) return [];   // archive is not a radio
        $radios = [];
        $msgs = [];
        $seen = [];
        foreach (array_slice($list, 0, 8) as $r) {
            if (!is_array($r)) continue;
            $label = piratebox_display_str($r['label'] ?? null, 30) ?? 'Radio';
            $rc = is_array($r['connection'] ?? null) ? $r['connection'] : [];
            $rr = is_array($r['radio'] ?? null) ? $r['radio'] : [];
            $ra = is_array($r['activity'] ?? null) ? $r['activity'] : [];
            $radios[] = ['label' => $label, 'designation' => in_array($r['designation'] ?? null, ['internal', 'external', 'archive'], true) ? $r['designation'] : 'external',
                         'protocol' => piratebox_display_str($r['protocol'] ?? null, 20), 'live' => ($r['live'] ?? false) === true,
                         'state' => piratebox_display_str($rc['state'] ?? null, 20), 'channel_util' => piratebox_display_num($rr['channel_util'] ?? null, 1),
                         'heard_1h' => array_key_exists('heard_1h', $ra) ? piratebox_display_int($ra['heard_1h']) : null,
                         'last_packet_at' => piratebox_display_int($ra['last_packet_at'] ?? null)];
            foreach (array_slice(is_array($r['messages'] ?? null) ? $r['messages'] : [], -20) as $x) {
                if (!is_array($x) || ($x['public'] ?? false) !== true) continue;   // fail closed, as above
                $k = is_string($x['mkey'] ?? null) ? $x['mkey'] : null;
                if ($k !== null && isset($seen[$k])) continue;
                if ($k !== null) $seen[$k] = true;
                $from = is_array($x['from'] ?? null) ? ($x['from']['name'] ?? null) : ($x['from'] ?? null);
                $msgs[] = ['channel' => (int) ($x['channel'] ?? 0), 'channel_name' => piratebox_display_str($x['channel_name'] ?? null, 30),
                           'from' => piratebox_display_str($from, 30), 'route' => in_array($x['route'] ?? null, ['direct', 'relayed', 'mqtt'], true) ? $x['route'] : null,
                           'text' => piratebox_display_str($x['text'] ?? null, 240), 'rx_time' => piratebox_display_int($x['rx_time'] ?? null),
                           'snr' => piratebox_display_num($x['snr'] ?? null, 1), 'hops' => piratebox_display_int($x['hops'] ?? null), 'radio' => $label];
            }
        }
        usort($msgs, static fn($a, $b) => ($b['rx_time'] ?? 0) <=> ($a['rx_time'] ?? 0));
        $c = is_array($m['combined'] ?? null) ? $m['combined'] : [];
        $combined = [];
        foreach (['radios_connected', 'heard_15m', 'heard_1h', 'heard_24h'] as $k) {
            if (isset($c[$k]) && is_int($c[$k])) $combined[$k] = $c[$k];
        }
        $out = ['radios' => $radios, 'combined' => $combined, 'messages' => array_slice($msgs, 0, 20)];
        if (($combined['radios_connected'] ?? 0) > 0) $out['state'] = 'connected';
        return $out;
    }

    function piratebox_display_clock(array $fs, int $now): array
    {
        $loc = $fs['location'] ?? [];
        $tz = piratebox_get_device_timezone();
        $view = piratebox_get_home_clock_view($now, null, $tz);
        $sun = null;
        $lat = $loc['lat'] ?? null;
        $lon = $loc['lon'] ?? null;
        if (is_numeric($lat) && is_numeric($lon)) {
            $sun = [];
            foreach ([0, 1] as $dayOff) {
                try {
                    $zone = new DateTimeZone($view['tz_name']);
                } catch (Exception $e) {
                    $zone = new DateTimeZone('UTC');
                }
                $noon = (new DateTimeImmutable('@' . $now))->setTimezone($zone)->setTime(12, 0)->modify("+$dayOff day");
                $i = date_sun_info($noon->getTimestamp(), (float) $lat, (float) $lon);
                $sun[] = ['sunrise' => is_int($i['sunrise'] ?? null) ? $i['sunrise'] : null,
                          'sunset' => is_int($i['sunset'] ?? null) ? $i['sunset'] : null,
                          'dawn' => is_int($i['civil_twilight_begin'] ?? null) ? $i['civil_twilight_begin'] : null,
                          'dusk' => is_int($i['civil_twilight_end'] ?? null) ? $i['civil_twilight_end'] : null];
            }
        }
        return [
            'tz' => $view['tz_name'], 'tz_abbr' => $view['tz_abbr'], 'offset' => $view['offset'], 'tz_source' => $view['tz_source'],
            'confidence' => ['level' => $view['confidence']['level'] ?? 'unknown', 'label' => $view['confidence']['label'] ?? null],
            'rtc' => $view['source']['rtc_detected'] ?? null, 'ntp' => $view['source']['ntp_synchronized'] ?? null,
            'sun' => $sun, 'sources' => is_array($view['source']['clock'] ?? null) ? piratebox_clock_display($view['source'], null, $now) : null,
        ];
    }

    /**
     * Visitor AP health from the status helper (piratebox_ap_health.py):
     * a whitelist of fields, counts only, never device identifiers.
     */
    function piratebox_display_ap_health($a): ?array
    {
        if (!is_array($a) || !in_array($a['state'] ?? null, ['ok', 'degraded', 'down', 'unknown'], true)) {
            return null;
        }
        $checks = [];
        foreach (array_slice(is_array($a['checks'] ?? null) ? $a['checks'] : [], 0, 12) as $c) {
            if (!is_array($c)) continue;
            $checks[] = ['label' => piratebox_display_str($c['label'] ?? null, 60), 'ok' => isset($c['ok']) ? (bool) $c['ok'] : null,
                         'detail' => piratebox_display_str($c['detail'] ?? null, 120)];
        }
        return ['state' => $a['state'], 'summary' => piratebox_display_str($a['summary'] ?? null, 200),
                'confirmed_by_client' => (bool) ($a['confirmed_by_client'] ?? false),
                'clients' => piratebox_display_int($a['clients'] ?? null), 'checks' => $checks];
    }

    /**
     * Ordered list of things that may interrupt or overlay the rotation.
     * Kinds are kept apart on purpose: PirateBox's own hardware, the
     * physical Emergency Mode switch, official external alerts, FieldSync.
     */
    function piratebox_display_priority(array $p): array
    {
        $out = [];
        $sys = $p['system'];
        $pw = $sys['power'];
        if (!$sys['helper_fresh']) {
            $out[] = ['level' => 'warning', 'kind' => 'hardware', 'key' => 'helper_stale',
                      'title' => 'PirateBox status not updating', 'detail' => 'Hardware readings are out of date'];
        }
        if (in_array($pw['alert'], ['low', 'critical'], true)) {
            $out[] = ['level' => 'critical', 'kind' => 'hardware', 'key' => 'battery_' . $pw['alert'],
                      'title' => $pw['alert'] === 'critical' ? 'Battery critical' : 'Battery low',
                      'detail' => 'PirateBox battery ' . ($pw['voltage_v'] !== null ? $pw['voltage_v'] . ' V' : '') . ' - connect power'];
        }
        if (in_array($pw['autoshutdown']['state'], ['pending', 'triggered', 'shutting_down'], true) && $pw['autoshutdown']['mode'] !== 'dry-run') {
            $out[] = ['level' => 'critical', 'kind' => 'hardware', 'key' => 'shutdown', 'title' => 'Low-battery shutdown in progress',
                      'detail' => 'PirateBox will power off to protect its battery'];
        }
        if ($sys['undervoltage_now'] === true) {
            $out[] = ['level' => 'warning', 'kind' => 'hardware', 'key' => 'undervoltage', 'title' => 'Supply voltage low',
                      'detail' => 'The Raspberry Pi is reporting undervoltage right now'];
        }
        $down = array_keys(array_filter($sys['services'], static fn($v) => $v === false));
        if ($down) {
            $out[] = ['level' => 'critical', 'kind' => 'hardware', 'key' => 'svc_' . implode(',', $down), 'title' => 'Core service down',
                      'detail' => implode(', ', $down)];
        }
        $aph = $sys['ap_health'] ?? null;
        if ($sys['helper_fresh'] && is_array($aph) && in_array($aph['state'], ['down', 'degraded'], true)) {
            // Seen on an HDMI/Ethernet-connected display; a viewer on the
            // visitor Wi-Fi itself would of course have lost the page.
            $out[] = ['level' => $aph['state'] === 'down' ? 'critical' : 'warning', 'kind' => 'hardware', 'key' => 'ap_' . $aph['state'],
                      'title' => $aph['state'] === 'down' ? 'Visitor Wi-Fi down' : 'Visitor Wi-Fi problem', 'detail' => $aph['summary']];
        }
        if (($sys['cpu_temp_c'] ?? 0) >= 80) {
            $out[] = ['level' => 'warning', 'kind' => 'hardware', 'key' => 'hot', 'title' => 'Processor running hot',
                      'detail' => $sys['cpu_temp_c'] . ' °C'];
        }
        if ($p['meta']['emergency']) {
            $out[] = ['level' => 'critical', 'kind' => 'mode', 'key' => 'emergency_mode', 'title' => 'Emergency Mode',
                      'detail' => 'PirateBox has been switched to Emergency Mode'];
        }
        foreach ($p['alerts']['active'] as $a) {
            if (in_array($a['severity'], ['Extreme', 'Severe'], true)) {
                $out[] = ['level' => $a['severity'] === 'Extreme' ? 'critical' : 'warning', 'kind' => 'alert', 'key' => 'alert_' . $a['id'],
                          'title' => $a['event'] ?? 'Official alert', 'detail' => $a['area']];
            }
        }
        if (($p['fieldsync']['summary']['state'] ?? '') === 'syncing') {
            $out[] = ['level' => 'info', 'kind' => 'fieldsync', 'key' => 'syncing', 'title' => $p['fieldsync']['summary']['text'],
                      'detail' => 'Keep the Ethernet cable connected'];
        }
        return $out;
    }

    /** The whole payload. Pure-ish: reads local files only. */
    function piratebox_display_build(?int $now = null): array
    {
        $now = $now ?? time();
        $fs = piratebox_fs_load($now);
        $unit = piratebox_get_temp_unit();
        $helper = piratebox_get_helper_status();
        $loc = $fs['location'] ?? [];
        $p = [
            'schema' => 1,
            'generated_at' => $now,
            // Bumped when the payload gains fields the page relies on.
            'revision' => 2,
            'meta' => [
                'mode' => piratebox_get_mode(),
                'emergency' => piratebox_get_mode() === PIRATEBOX_MODE_EMERGENCY,
                'temp_unit' => $unit,
                'clock_trusted' => (bool) ($fs['clock']['trusted'] ?? false),
                'travel' => !empty($fs['travel']),   // Travel Mode: location fields below are all empty
                'location' => [
                    'label' => piratebox_display_str($loc['label'] ?? null, 40),
                    'city' => piratebox_display_str($loc['city'] ?? null, 60),
                    'county' => piratebox_display_str($loc['county'] ?? null, 60),
                    'region' => piratebox_display_str($loc['region'] ?? null, 60),
                    'subdivision' => piratebox_display_str($loc['subdivision_name'] ?? ($loc['subdivision'] ?? null), 60),
                    'country' => piratebox_display_str($loc['country_name'] ?? ($loc['country'] ?? null), 60),
                    'profile' => piratebox_display_str($loc['profile'] ?? null, 20),
                    'lat' => piratebox_display_num($loc['lat'] ?? null, 2),
                    'lon' => piratebox_display_num($loc['lon'] ?? null, 2),
                ],
            ],
            'clock' => piratebox_display_clock($fs, $now),
            'weather' => piratebox_display_weather($fs, $now),
            'alerts' => piratebox_display_alerts($fs),
            'world' => piratebox_display_world($fs, $now),
            'regional' => piratebox_display_regional($fs, $now),
            'news' => piratebox_display_news($fs),
            'fieldsync' => piratebox_display_fieldsync($fs),
            'environment' => piratebox_display_environment($unit),
            'gnss' => piratebox_gnss_display(),
            'trip' => piratebox_trip_display(),
            'system' => piratebox_display_system($helper, $now),
            'captain' => piratebox_display_captain(),
            'mesh' => piratebox_display_mesh(),
        ];
        $p['priority'] = piratebox_display_priority($p);
        return $p;
    }

    /** The atlas list: just enough to caption one map at a time. */
    function piratebox_display_maps(): array
    {
        $cat = piratebox_maplib_catalog();
        $maps = [];
        foreach ($cat['maps'] as $m) {
            $rel = (string) ($m['file'] ?? '');
            if (!piratebox_maplib_has($rel)) continue;    // never caption an image that isn't here
            $maps[] = [
                'id' => (string) $m['id'],
                't' => piratebox_display_str($m['title'] ?? null, 120),
                'g' => piratebox_display_str($m['group'] ?? null, 40),
                'p' => piratebox_display_str($m['place'] ?? null, 60),
                'k' => piratebox_display_str($m['kind'] ?? null, 20),
                'y' => piratebox_display_int($m['year'] ?? null),
                'u' => piratebox_maplib_url($rel),
                'w' => piratebox_display_int($m['width'] ?? null), 'h' => piratebox_display_int($m['height'] ?? null),
                'c' => piratebox_display_str($m['credit'] ?? ($m['collection'] ?? null), 120),
                'l' => piratebox_display_str($m['license'] ?? null, 40),
                'r' => piratebox_display_map_rank($m),
            ];
        }
        return ['schema' => 1, 'count' => count($maps), 'maps' => $maps];
    }

    /**
     * How often a map should come up in the *ambient* Atlas rotation
     * (0 = never automatically; every map stays in the library and in
     * /utility/maps/). Text pages and sheet indexes are poor from across a
     * room; relief, ocean, world and historical maps are the most
     * rewarding. Title-based because that is what the catalog carries.
     */
    function piratebox_display_map_rank(array $m): float
    {
        $t = strtolower((string) ($m['title'] ?? ''));
        if (preg_match('/\(text\)|index map|map key/', $t)) return 0.0;
        $r = 1.0;
        $kind = (string) ($m['kind'] ?? '');
        if ($kind === 'physical' || $kind === 'ocean' || preg_match('/relief|physiograph|topograph|ocean|world/', $t)) $r *= 2.0;
        if ($kind === 'administrative') $r *= 0.8;
        if (preg_match('/defense industr|forces \d{4}|order of battle|from "/', $t)) $r *= 0.4;
        $y = $m['year'] ?? null;
        if (is_int($y) && $y > 0 && $y <= 1960) $r *= 1.6;
        $w = (int) ($m['width'] ?? 0); $h = (int) ($m['height'] ?? 0);
        if ($w > 0 && $h > 0 && max($w, $h) < 900) $r *= 0.5;      // small scans read poorly on large screens
        return round($r, 2);
    }

    /**
     * Shared short-lived cache so several displays cost about one build.
     * Lives in the PHP worker's temp dir; any failure just builds fresh.
     */
    function piratebox_display_cached(string $name, int $ttl, callable $build): string
    {
        $path = rtrim(sys_get_temp_dir(), '/') . '/piratebox-display-' . $name . '.json';
        $st = @stat($path);
        if ($st && (time() - $st['mtime']) < $ttl) {
            $raw = @file_get_contents($path);
            if (is_string($raw) && $raw !== '') return $raw;
        }
        $json = json_encode($build(), JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
        if (!is_string($json)) {
            return '{"schema":1,"error":"encode"}';
        }
        $tmp = $path . '.' . getmypid();
        if (@file_put_contents($tmp, $json) !== false) {
            @rename($tmp, $path);
        }
        return $json;
    }
}
