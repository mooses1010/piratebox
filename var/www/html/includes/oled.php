<?php

declare(strict_types=1);

// OLED Flair, web side (docs/OLED-FLAIR.md). PHP stores the operator's choices
// and passes questions to the OLED's drawing program over a local socket; it
// draws nothing itself and cannot reach the display, its bus or the progression.

require_once __DIR__ . '/lcd.php';          // piratebox_lcd_write()

if (!defined('PIRATEBOX_OLED_FILE')) {
    define('PIRATEBOX_OLED_FILE', __DIR__ . '/../data/oled.json');
}
if (!defined('PIRATEBOX_OLED_ASK')) {
    define('PIRATEBOX_OLED_ASK', __DIR__ . '/../data/oled-ask.json');       // one item of the gallery, now, on the real display
}
if (!defined('PIRATEBOX_OLED_SOCKET')) {
    define('PIRATEBOX_OLED_SOCKET', '/run/piratebox-oled-preview.sock');
}
// The same choices and defaults as piratebox_oled_flair.py; test_oled_web.php compares them.
const PIRATEBOX_OLED_CHOICES = [
    'level' => ['normal' => 'Normal: as it always was', 'flair' => 'Flair: more expressive, with occasional surprises', 'max' => 'Maximum Flair: something is always going on'],
    'often' => ['rare' => 'Rarely', 'sometimes' => 'Sometimes', 'often' => 'Often'],
    'speed' => ['slow' => 'Slow', 'normal' => 'Normal', 'fast' => 'Fast'],
    'light' => ['auto' => 'Automatic, by the light in the room', 'soft' => 'Soft: never bright', 'full' => 'Full'],
];
const PIRATEBOX_OLED_SWITCHES = [
    'acts' => 'Little activities of the character', 'scenes' => 'Full-screen scenes', 'events' => 'Reactions to what really happens: guests, charger, satellites, trips, achievements and others',
    'props' => 'Hats and other things to wear', 'pages' => 'Illustrated information pages', 'turns' => 'Animated page turns', 'duet' => 'Plays along with the LCD animations',
    'quiet' => 'The character also shows up between pages when Silly Mode is off', 'calm' => 'Sleeps at night when nobody is around', 'saver' => 'Fewer pictures per second on battery',
];
const PIRATEBOX_OLED_DEFAULTS = [
    'level' => 'normal', 'often' => 'sometimes', 'speed' => 'normal', 'light' => 'auto', 'acts' => true, 'scenes' => true, 'events' => true, 'props' => true,
    'pages' => true, 'turns' => true, 'duet' => true, 'quiet' => true, 'calm' => true, 'saver' => true, 'at' => '',
];

if (!function_exists('piratebox_oled_settings')) {
    /** Stored or posted values -> a complete, valid set. Anything odd becomes the default. */
    function piratebox_oled_clean(array $raw): array
    {
        $s = PIRATEBOX_OLED_DEFAULTS;
        foreach (PIRATEBOX_OLED_SWITCHES as $k => $_) {
            if (is_bool($raw[$k] ?? null)) $s[$k] = $raw[$k];
        }
        foreach (PIRATEBOX_OLED_CHOICES as $k => $allowed) {
            if (is_string($raw[$k] ?? null) && isset($allowed[$raw[$k]])) $s[$k] = $raw[$k];
        }
        if (is_string($raw['at'] ?? null) && preg_match('/^[0-9a-f]{0,32}$/D', $raw['at'])) $s['at'] = $raw['at'];
        return $s;
    }

    function piratebox_oled_settings(): array
    {
        $raw = json_decode((string) @file_get_contents(PIRATEBOX_OLED_FILE), true);
        return piratebox_oled_clean(is_array($raw) ? $raw : []);
    }

    /** The admin form -> settings. */
    function piratebox_oled_from_post(array $post): array
    {
        $raw = ['at' => bin2hex(random_bytes(8))];          // from now on this page counts, not an earlier choice on the keypad
        foreach (PIRATEBOX_OLED_SWITCHES as $k => $_) $raw[$k] = isset($post[$k]);
        foreach (PIRATEBOX_OLED_CHOICES as $k => $_) $raw[$k] = $post[$k] ?? null;
        return piratebox_oled_clean($raw);
    }

    function piratebox_oled_save(array $s): bool
    {
        return piratebox_lcd_write(PIRATEBOX_OLED_FILE, piratebox_oled_clean($s));
    }

    /** One item, now, on the real OLED. The OLED's program knows which exist and which are unlocked. */
    function piratebox_oled_ask_play($key): bool
    {
        return is_string($key) && preg_match('/^[a-z]{1,8}:[a-z0-9_-]{1,30}$/D', $key) && piratebox_lcd_write(PIRATEBOX_OLED_ASK, ['at' => microtime(true), 'play' => $key]);
    }

    /** Settings as they really are: a level chosen on the keypad since the last save goes first. */
    function piratebox_oled_effective(array $s, ?array $run): array
    {
        return ($run['onboard'] ?? null) === true ? piratebox_oled_clean(array_intersect_key($run, ['level' => 1, 'often' => 1]) + $s) : $s;
    }

    /** What the OLED reports about itself, as sentences. */
    function piratebox_oled_report(array $run): array
    {
        $names = ['normal' => 'Normal', 'flair' => 'Flair', 'max' => 'Maximum Flair'];
        $name = static fn(string $k): string => $names[is_string($run[$k] ?? null) ? $run[$k] : ''] ?? 'unknown';
        $num = static fn(string $k): ?float => is_numeric($run[$k] ?? null) ? (float) $run[$k] : null;
        $out = [($run['display'] ?? null) === false ? 'The display does not answer. PirateBox works without it and keeps trying.' : 'The display answers.'];
        $why = is_string($run['why'] ?? null) ? $run['why'] : '';
        $out[] = 'Mode: ' . $name('level') . ($why !== '' && $name('now') !== $name('level') ? ', at the moment ' . $name('now') . ' because: ' . $why : '') . '.';
        if (is_string($run['playing'] ?? null) && $run['playing'] !== '' && ($run['now'] ?? '') !== 'normal') $out[] = 'On the glass at the last report: ' . strtr($run['playing'], [':' => ', ', '-' => ' ', 'rest' => 'the character, at rest']) . '.';
        if (($run['asleep'] ?? null) === true) $out[] = 'The character is asleep.';
        if ($num('fps') !== null && ($run['now'] ?? '') !== 'normal') {
            $out[] = sprintf('%.1f pictures per second, %.1f kB per second to the display, its bus busy %.0f %% of the time, %.1f ms to draw one picture.', $num('fps'), ($num('bytes_s') ?? 0) / 1000, 100 * ($num('bus') ?? 0), $num('draw_ms') ?? 0);
        }
        $broken = array_filter(is_array($run['broken'] ?? null) ? $run['broken'] : [], 'is_string');
        if ($broken) $out[] = 'Left out because of a drawing fault (see the service log): ' . implode(', ', $broken) . '.';
        return $out;
    }

    /** One question to the OLED's drawing program (piratebox-oled-preview.socket), or null. */
    function piratebox_oled_ask(array $question): ?string
    {
        $s = @stream_socket_client('unix://' . PIRATEBOX_OLED_SOCKET, $e, $m, 2);
        if ($s === false) return null;
        stream_set_timeout($s, 14);
        fwrite($s, json_encode($question) . "\n");
        $got = stream_get_contents($s, 4_000_000);
        $late = stream_get_meta_data($s)['timed_out'];
        fclose($s);
        return $late || !is_string($got) || !is_array(json_decode($got, true)) ? null : $got;
    }
}
