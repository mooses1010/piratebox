<?php

declare(strict_types=1);

// Optional 20x4 LCD, web side (docs/LCD-20X4.md). PHP stores the operator's
// choices and passes questions to the LCD program over a local socket; it
// never draws a page itself and cannot reach the hardware settings
// (/etc/piratebox/lcd.conf) or any I2C bus.

if (!defined('PIRATEBOX_LCD_FILE')) {
    define('PIRATEBOX_LCD_FILE', __DIR__ . '/../data/lcd.json');
}
if (!defined('PIRATEBOX_LCD_SOCKET')) {
    define('PIRATEBOX_LCD_SOCKET', '/run/piratebox-lcd-preview.sock');
}
if (!defined('PIRATEBOX_LCD_HEART')) {
    define('PIRATEBOX_LCD_HEART', __DIR__ . '/../data/lcd-heart.json');   // when the operator last asked for the heart
}
// The same pages, limits and defaults as piratebox_lcd.py; test_lcd_web.php compares them.
const PIRATEBOX_LCD_PAGES = [
    'overview' => 'System overview', 'time' => 'Time and date', 'power' => 'Power and endurance', 'environment' => 'Climate and light',
    'probes' => 'Temperature probes', 'navigation' => 'Navigation', 'voyage' => 'Voyage Computer', 'trip' => 'Manual trip', 'mesh' => 'Mesh',
    'network' => 'Network', 'health' => 'System health', 'captain' => "Captain's Log and orders", 'weather' => 'Weather and alerts',
];
const PIRATEBOX_LCD_CHOICES = [
    'mode' => ['auto' => 'Change pages automatically', 'fixed' => 'Stay on one page'],
    'heart' => ['rare' => 'Rarely: every 3 to 6 hours', 'sometimes' => 'Sometimes: every 45 to 100 minutes', 'often' => 'Often: every 15 to 30 minutes', 'off' => 'Only at milestones'],
    'backlight' => ['auto' => 'On, except in night hours', 'on' => 'On, also at night', 'off' => 'Always off'],
    'motion' => ['show' => 'Show, as on the OLED', 'visitors' => 'Only what website visitors may see (GNSS page)', 'hide' => 'Hide'],
    'flair' => ['normal' => 'Normal: calm text pages', 'flair' => 'Flair: big figures, moving instruments', 'max' => 'Maximum Flair: everything, often'],
    'fl_often' => ['rare' => 'Rarely', 'sometimes' => 'Sometimes', 'often' => 'Often'],
    'fl_speed' => ['slow' => 'Slow', 'normal' => 'Normal', 'fast' => 'Fast'],
];
// docs/LCD-FLAIR.md
const PIRATEBOX_LCD_FLAIR = [
    'fl_big' => 'Big figures and moving instruments', 'fl_turns' => 'Animated page turns', 'fl_shows' => 'Full-screen animations now and then',
    'fl_events' => 'Animations for events: charger, satellite fix, trips, achievements, sunrise and others', 'fl_startup' => 'Start-up sequence',
    'fl_oled' => 'The OLED plays along, also with Silly Mode off', 'fl_still' => 'Calm pictures: big figures without any movement',
];
const PIRATEBOX_LCD_SWITCHES = ['enabled', 'personality', 'saver', 'saver_5v', 'stealth', 'night', 'fl_turns', 'fl_big', 'fl_shows', 'fl_events', 'fl_oled', 'fl_startup', 'fl_still'];
const PIRATEBOX_LCD_HOLD_5V = [10, 1800];
const PIRATEBOX_LCD_DEFAULTS = [
    'enabled' => false, 'mode' => 'auto', 'page' => 'overview', 'seconds' => 8, 'durations' => [], 'personality' => true, 'heart' => 'sometimes',
    'backlight' => 'auto', 'saver' => true, 'saver_5v' => true, 'hold_5v' => 60, 'stealth' => false, 'night' => false, 'night_from' => '22:00', 'night_to' => '07:00', 'motion' => 'show',
    'flair' => 'normal', 'fl_turns' => true, 'fl_big' => true, 'fl_shows' => true, 'fl_events' => true, 'fl_oled' => true, 'fl_startup' => true, 'fl_still' => false,
    'fl_often' => 'sometimes', 'fl_speed' => 'normal', 'flair_at' => '',
];

if (!function_exists('piratebox_lcd_settings')) {
    /** Stored or posted values -> a complete, valid set. Anything odd becomes the default. */
    function piratebox_lcd_clean(array $raw): array
    {
        $s = PIRATEBOX_LCD_DEFAULTS + ['pages' => array_keys(PIRATEBOX_LCD_PAGES)];
        foreach (PIRATEBOX_LCD_SWITCHES as $k) {
            if (is_bool($raw[$k] ?? null)) $s[$k] = $raw[$k];
        }
        foreach (PIRATEBOX_LCD_CHOICES + ['page' => PIRATEBOX_LCD_PAGES] as $k => $allowed) {
            if (is_string($raw[$k] ?? null) && isset($allowed[$raw[$k]])) $s[$k] = $raw[$k];
        }
        foreach (['night_from', 'night_to'] as $k) {
            if (is_string($raw[$k] ?? null) && preg_match('/^([01]\d|2[0-3]):[0-5]\d$/D', $raw[$k])) $s[$k] = $raw[$k];
        }
        if (is_string($raw['flair_at'] ?? null) && preg_match('/^[0-9a-f]{0,32}$/D', $raw['flair_at'])) $s['flair_at'] = $raw['flair_at'];
        $sec = static fn($v): bool => is_int($v) && $v >= 4 && $v <= 120;
        if ($sec($raw['seconds'] ?? null)) $s['seconds'] = $raw['seconds'];
        $v = $raw['hold_5v'] ?? null;
        if (is_int($v) && $v >= PIRATEBOX_LCD_HOLD_5V[0] && $v <= PIRATEBOX_LCD_HOLD_5V[1]) $s['hold_5v'] = $v;
        foreach (is_array($raw['durations'] ?? null) ? $raw['durations'] : [] as $k => $v) {
            if (isset(PIRATEBOX_LCD_PAGES[$k]) && $sec($v)) $s['durations'][$k] = $v;
        }
        if (is_array($raw['pages'] ?? null)) {
            $s['pages'] = array_values(array_unique(array_filter($raw['pages'], static fn($p): bool => is_string($p) && isset(PIRATEBOX_LCD_PAGES[$p])))) ?: ['overview'];
        }
        return $s;
    }

    function piratebox_lcd_settings(): array
    {
        $raw = json_decode((string) @file_get_contents(PIRATEBOX_LCD_FILE), true);
        return piratebox_lcd_clean(is_array($raw) ? $raw : []);
    }

    /** The admin form -> settings. */
    function piratebox_lcd_from_post(array $post): array
    {
        $raw = ['durations' => [], 'pages' => []];
        foreach (PIRATEBOX_LCD_SWITCHES as $k) $raw[$k] = isset($post[$k]);
        foreach (['mode', 'heart', 'backlight', 'motion', 'page', 'night_from', 'night_to', 'flair', 'fl_often', 'fl_speed'] as $k) $raw[$k] = $post[$k] ?? null;
        $raw['flair_at'] = bin2hex(random_bytes(8));      // from now on this page counts, not an earlier choice in the onboard menu
        $int = static fn($v): ?int => is_string($v) && preg_match('/^\d{1,4}$/D', $v) ? (int) $v : null;
        $raw['seconds'] = $int($post['seconds'] ?? null);
        $raw['hold_5v'] = $int($post['hold_5v'] ?? null);
        $order = [];
        foreach (array_keys(PIRATEBOX_LCD_PAGES) as $i => $p) {
            $row = is_array($post['p'][$p] ?? null) ? $post['p'][$p] : [];
            if (isset($row['on'])) $order[$p] = [$int($row['order'] ?? null) ?? 99, $i];
            if (($v = $int($row['seconds'] ?? null)) !== null) $raw['durations'][$p] = $v;
        }
        asort($order);
        $raw['pages'] = array_keys($order);
        return piratebox_lcd_clean($raw);
    }

    function piratebox_lcd_save(array $s): bool
    {
        $s = piratebox_lcd_clean($s);
        $s['durations'] = (object) $s['durations'];
        return piratebox_lcd_write(PIRATEBOX_LCD_FILE, $s);
    }

    /** The heart, now, on the real LCD: its service looks at this file every second. */
    function piratebox_lcd_ask_heart(): bool
    {
        return piratebox_lcd_write(PIRATEBOX_LCD_HEART, ['at' => microtime(true)]);
    }

    /** One animation, now, on the real LCD. The LCD program knows which names exist. */
    function piratebox_lcd_ask_show($name): bool
    {
        return is_string($name) && preg_match('/^[a-z-]{1,24}$/D', $name) && piratebox_lcd_write(PIRATEBOX_LCD_HEART, ['at' => microtime(true), 'show' => $name]);
    }

    /** Settings as they really are: a level chosen in the onboard menu since the last save goes first. */
    function piratebox_lcd_effective(array $s, ?array $run): array
    {
        $f = is_array($run['flair'] ?? null) ? $run['flair'] : [];
        return ($f['onboard'] ?? null) === true ? piratebox_lcd_clean(array_intersect_key($f, ['flair' => 1, 'fl_often' => 1, 'fl_still' => 1]) + $s) : $s;
    }

    function piratebox_lcd_write(string $file, array $data): bool
    {
        $tmp = $file . '.tmp.' . getmypid();
        if (@file_put_contents($tmp, json_encode($data, JSON_PRETTY_PRINT)) === false || !@rename($tmp, $file)) {
            @unlink($tmp);
            return false;
        }
        return true;
    }

    /** Why the light is off, in words, from the service's own report; '' = it is on. */
    function piratebox_lcd_dark(array $run, float $now): string
    {
        $why = is_string($run['dark_because'] ?? null) ? $run['dark_because'] : '';
        if ($why === '') return '';
        $left = is_numeric($run['light_at'] ?? null) ? max(0, (int) ceil($run['light_at'] - $now)) : null;
        return 'Backlight off: ' . $why . ($left === null ? '' : ($left > 0 ? ". On again in about $left s if the supply stays healthy" : '. On again in a moment')) . '.';
    }

    /** One question to the LCD program (piratebox-lcd-preview.socket), or null. */
    function piratebox_lcd_ask(array $question): ?string
    {
        $s = @stream_socket_client('unix://' . PIRATEBOX_LCD_SOCKET, $e, $m, 2);
        if ($s === false) return null;
        stream_set_timeout($s, 12);
        fwrite($s, json_encode($question) . "\n");
        $got = stream_get_contents($s, 4_000_000);
        $late = stream_get_meta_data($s)['timed_out'];
        fclose($s);
        return $late || !is_string($got) || !is_array(json_decode($got, true)) ? null : $got;
    }
}
