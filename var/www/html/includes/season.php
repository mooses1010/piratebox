<?php
declare(strict_types=1);
// Seasonal default theme (2026-12-05, docs/THEME-SYSTEM-DESIGN.md
// "Seasonal default"). Christmas Harbor is the DEFAULT theme from
// December 1 00:00 to January 1 00:00, local time, every year.
//
// "Default" only: a visitor who has picked a theme (including picking
// "PirateBox / Default" explicitly) keeps it - assets/scripts.js applies
// the seasonal theme only when nothing is saved in this browser.
//
// The date comes from PirateBox's own clock (RTC / NTP), never the
// visitor's device, in the configured local zone
// (piratebox_get_device_timezone(), DST via IANA rules). If the clock is
// implausible (before 2026 - e.g. an RTC reset to 1970) there is no
// seasonal default at all: the normal default applies.
//
// Delivered as an attribute on <html> (data-season-theme="christmas"),
// so the pre-paint theme script can apply it without a flash. Every page
// prints piratebox_season_html_attr() inside its <html> tag
// (tools/test_theme_system.php checks that none is missed).

require_once __DIR__ . '/fieldtools_time.php';

// Seasons as [theme, start "MM-DD", end "MM-DD"]: active from start 00:00
// local up to (not including) end 00:00 local. end <= start means the
// season wraps over New Year (e.g. ['x', '12-20', '01-07']). First match
// wins, so put a short special season above a long one. Adding a season =
// one line here + the theme itself.
const PIRATEBOX_SEASONAL_THEMES = [
    ['christmas', '12-01', '01-01'],   // Christmas Harbor: all of December
];
const PIRATEBOX_SEASON_MIN_YEAR = 2026;

if (!function_exists('piratebox_season_pick')) {
    /** Theme for a local "MM-DD" date, or null. */
    function piratebox_season_pick(string $md, array $seasons = PIRATEBOX_SEASONAL_THEMES): ?string
    {
        foreach ($seasons as [$theme, $start, $end]) {
            $in = $start < $end ? ($md >= $start && $md < $end) : ($md >= $start || $md < $end);
            if ($in) {
                return $theme;
            }
        }
        return null;
    }
}

if (!function_exists('piratebox_seasonal_default_theme')) {
    function piratebox_seasonal_default_theme(?int $now = null, ?string $tz = null): ?string
    {
        $now = $now ?? time();
        try {
            $zone = new DateTimeZone($tz ?? piratebox_get_device_timezone()['name']);
        } catch (Exception $e) {
            $zone = new DateTimeZone('UTC');
        }
        $d = (new DateTimeImmutable('@' . $now))->setTimezone($zone);
        if ((int) $d->format('Y') < PIRATEBOX_SEASON_MIN_YEAR) {
            return null;   // clock not plausible: no seasonal guess
        }
        return piratebox_season_pick($d->format('m-d'));
    }
}

if (!function_exists('piratebox_season_html_attr')) {
    /** ' data-season-theme="christmas"' or '' - for inside the <html> tag. */
    function piratebox_season_html_attr(?int $now = null, ?string $tz = null): string
    {
        static $cache = null;
        if ($now === null && $tz === null && $cache !== null) {
            return $cache;
        }
        $t = piratebox_seasonal_default_theme($now, $tz);
        $out = $t === null ? '' : ' data-season-theme="' . htmlspecialchars($t, ENT_QUOTES) . '"';
        if ($now === null && $tz === null) {
            $cache = $out;
        }
        return $out;
    }
}
