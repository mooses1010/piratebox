<?php

declare(strict_types=1);

// Five-button touch panel, web side (docs/TOUCH-PANEL.md). PHP stores the
// operator's choices, passes on "lock" or "open", and asks the LCD program for
// the preview and the live state. It cannot reach a GPIO pin or
// /etc/piratebox/touch.conf.

require_once __DIR__ . '/lcd.php';

if (!defined('PIRATEBOX_TOUCH_FILE')) {
    define('PIRATEBOX_TOUCH_FILE', __DIR__ . '/../data/touch.json');
}
if (!defined('PIRATEBOX_TOUCH_LOCK')) {
    define('PIRATEBOX_TOUCH_LOCK', __DIR__ . '/../data/touch-lock.json');   // the last "lock" or "open" asked for here
}
// The same names, limits and defaults as piratebox_touch.py; test_touch_web.php compares them.
const PIRATEBOX_TOUCH_NUMBERS = [
    'timeout' => [30, 10, 600], 'min_ms' => [40, 20, 200], 'max_ms' => [1200, 400, 3000], 'gap_ms' => [120, 50, 500], 'lock_after' => [0, 0, 240],
];
const PIRATEBOX_TOUCH_SWITCHES = ['enabled' => false, 'reply' => true, 'play' => true, 'trips' => true, 'night_wake' => true, 'hints' => true];
const PIRATEBOX_TOUCH_UNLOCK = '514253';
const PIRATEBOX_TOUCH_PINS = [1 => ['GPIO13', 33, 'Up'], 2 => ['GPIO19', 35, 'Select'], 3 => ['GPIO26', 37, 'Down'], 4 => ['GPIO16', 36, 'Back'], 5 => ['GPIO20', 38, 'Menu']];

if (!function_exists('piratebox_touch_settings')) {
    /** 4-8 taps, three different buttons, never the same or a neighbouring one twice in a row. */
    function piratebox_touch_good_unlock(mixed $code): bool
    {
        if (!is_string($code) || !preg_match('/^[1-5]{4,8}$/D', $code) || count(array_unique(str_split($code))) < 3) return false;
        for ($i = 1; $i < strlen($code); $i++) {
            if (abs((int) $code[$i] - (int) $code[$i - 1]) < 2) return false;
        }
        return true;
    }

    function piratebox_touch_clean(array $raw): array
    {
        $s = [];
        foreach (PIRATEBOX_TOUCH_SWITCHES as $k => $default) $s[$k] = is_bool($raw[$k] ?? null) ? $raw[$k] : $default;
        foreach (PIRATEBOX_TOUCH_NUMBERS as $k => [$default, $least, $most]) {
            $v = $raw[$k] ?? null;
            $s[$k] = is_int($v) && $v >= $least && $v <= $most ? $v : $default;
        }
        $s['unlock'] = piratebox_touch_good_unlock($raw['unlock'] ?? null) ? $raw['unlock'] : PIRATEBOX_TOUCH_UNLOCK;
        return $s;
    }

    function piratebox_touch_settings(): array
    {
        $raw = json_decode((string) @file_get_contents(PIRATEBOX_TOUCH_FILE), true);
        return piratebox_touch_clean(is_array($raw) ? $raw : []);
    }

    /** The admin form -> [settings, ''] or [null, what is wrong]. */
    function piratebox_touch_from_post(array $post): array
    {
        $raw = [];
        foreach (PIRATEBOX_TOUCH_SWITCHES as $k => $_) $raw[$k] = isset($post[$k]);
        foreach (PIRATEBOX_TOUCH_NUMBERS as $k => [$_, $least, $most]) {
            $v = $post[$k] ?? null;
            if (!is_string($v) || !preg_match('/^\d{1,4}$/D', $v) || (int) $v < $least || (int) $v > $most) {
                return [null, "A number is outside its limits ($least to $most). Nothing was changed."];
            }
            $raw[$k] = (int) $v;
        }
        $raw['unlock'] = is_string($post['unlock'] ?? null) ? preg_replace('/[\s,-]+/', '', $post['unlock']) : null;
        if (!piratebox_touch_good_unlock($raw['unlock'])) {
            return [null, 'That unlock sequence is too easy to touch by accident: use 4 to 8 taps on at least three different buttons, never the same or a neighbouring button twice in a row. Nothing was changed.'];
        }
        return [piratebox_touch_clean($raw), ''];
    }

    function piratebox_touch_save(array $s): bool
    {
        return piratebox_lcd_write(PIRATEBOX_TOUCH_FILE, piratebox_touch_clean($s));
    }

    /** Lock or open the buttons from here; the LCD program carries each request out once. */
    function piratebox_touch_ask_lock(bool $locked): bool
    {
        return piratebox_lcd_write(PIRATEBOX_TOUCH_LOCK, ['id' => bin2hex(random_bytes(8)), 'at' => microtime(true), 'locked' => $locked]);
    }

    /** The preview's question, every value checked. */
    function piratebox_touch_question(array $in, array $lcd, array $touch, bool $motion): array
    {
        $edges = [];
        foreach (array_slice(is_array($in['edges'] ?? null) ? $in['edges'] : [], 0, 600) as $e) {
            if (is_array($e) && array_is_list($e) && count($e) === 3 && is_int($e[0]) && is_int($e[1]) && is_int($e[2])) $edges[] = $e;
        }
        $data = $in['data'] ?? null;
        return ['what' => 'panel', 'data' => in_array($data, ['live', 'home', 'voyage', 'emergency', 'bare'], true) ? $data : 'home',
            'edges' => $edges, 'until' => is_int($in['until'] ?? null) ? $in['until'] : 0, 'locked' => ($in['locked'] ?? null) === true, 'silly' => ($in['silly'] ?? null) === true,
            'settings' => ['durations' => (object) $lcd['durations']] + $lcd, 'panel' => $touch, 'motion_allowed' => $motion, 'level' => in_array($in['level'] ?? null, ['normal', 'flair', 'max'], true) ? $in['level'] : ''];
    }
}
