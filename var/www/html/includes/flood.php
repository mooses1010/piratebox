<?php

declare(strict_types=1);

// Flood limits for the community boards
// (2026-12-21, docs/COMMUNITY-BOARDS.md "Flood protection").
//
// data/flood.json holds, per board, the recent posting times of each visitor
// device. Devices
// are recorded only as a salted hash of their address - never the address -
// and the salt is replaced every day, which also forgets every entry: the
// file cannot be used to follow a visitor across days. It is short-lived
// working state, not community content, and is not backed up.

require_once __DIR__ . '/config.php';

if (!function_exists('piratebox_flood_client')) {
    function piratebox_flood_path(): string
    {
        $dir = function_exists('piratebox_data_dir') ? piratebox_data_dir() : dirname(__DIR__) . '/data';
        return $dir . '/flood.json';
    }

    /** This request's device, as a plain address; hashed before it is stored. */
    function piratebox_flood_client(): string
    {
        return (string) ($_SERVER['REMOTE_ADDR'] ?? 'cli');
    }

    /**
     * Run $fn(&$state) on data/flood.json under its lock. Never throws, never
     * blocks a post because of its own trouble: if the file cannot be locked
     * or written the check is simply skipped (fails open, logged once).
     */
    function piratebox_flood_update(callable $fn, int $now)
    {
        $path = piratebox_flood_path();
        $lock = @fopen($path . '.lock', 'c');
        if ($lock === false || !flock($lock, LOCK_EX)) {
            error_log('PirateBox: flood limit unavailable (lock)');
            return null;
        }
        try {
            $raw = @file_get_contents($path);
            $s = $raw === false ? null : json_decode($raw, true);
            $day = gmdate('Y-m-d', $now);
            if (!is_array($s) || ($s['day'] ?? '') !== $day || !is_string($s['salt'] ?? null)) {
                $s = ['day' => $day, 'salt' => bin2hex(random_bytes(16)), 'hits' => []];
            }
            $before = $s;
            $out = $fn($s);
            if ($s !== $before) {
                $tmp = $path . '.tmp.' . getmypid() . '.' . bin2hex(random_bytes(4));
                if (@file_put_contents($tmp, json_encode($s)) === false || !@rename($tmp, $path)) {
                    @unlink($tmp);
                    error_log('PirateBox: flood limit state not saved');
                }
            }
            return $out;
        } finally {
            flock($lock, LOCK_UN);
            fclose($lock);
        }
    }

    /**
     * Record one post by $client on $board if every [count, seconds] limit
     * allows it. Returns 0 when allowed, otherwise the seconds to wait (and
     * nothing is recorded).
     */
    function piratebox_flood_hit(string $board, string $client, array $limits, int $now): int
    {
        if ($limits === []) {
            return 0;
        }
        $longest = max(array_map(static fn($l) => (int) $l[1], $limits));
        $r = piratebox_flood_update(static function (array &$s) use ($board, $client, $limits, $longest, $now) {
            $key = substr(hash_hmac('sha256', $client, $s['salt']), 0, 16);
            // Forget everything older than the longest window, for every device.
            foreach (($s['hits'][$board] ?? []) as $k => $times) {
                $times = array_values(array_filter((array) $times, static fn($t) => is_int($t) && $t > $now - $longest && $t <= $now + 60));
                if ($times === []) {
                    unset($s['hits'][$board][$k]);
                } else {
                    $s['hits'][$board][$k] = $times;
                }
            }
            $mine = $s['hits'][$board][$key] ?? [];
            $wait = 0;
            foreach ($limits as [$count, $secs]) {
                $inWindow = array_values(array_filter($mine, static fn($t) => $t > $now - $secs));
                if (count($inWindow) >= $count) {
                    // The oldest post that still counts must leave the window.
                    $wait = max($wait, $inWindow[count($inWindow) - $count] + $secs - $now);
                }
            }
            if ($wait > 0) {
                return max(1, $wait);
            }
            $mine[] = $now;
            $s['hits'][$board][$key] = $mine;
            return 0;
        }, $now);
        return is_int($r) ? $r : 0;
    }
}
