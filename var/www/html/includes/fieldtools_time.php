<?php

declare(strict_types=1);

// Field Tools (Post-Stage-32) - time/date helpers.
//
// Two jobs: (1) a plain snapshot of "what time does this device think it
// is, in every format someone in the field might need," always in the
// PirateBox's configured zone, and (2) an honest report of WHY it thinks
// that (docs/TIMEKEEPING.md; includes/clock.php puts it into words).
// Nothing here claims accuracy the device doesn't actually have.

require_once __DIR__ . '/helpers.php'; // piratebox_fmt_duration()

if (!function_exists('piratebox_fieldtools_now_snapshot')) {
    /**
     * A full snapshot of one moment in every format Field Tools' Time page
     * shows. "Local" is the PirateBox's configured zone
     * (piratebox_get_device_timezone()), never PHP's own default: that is UTC
     * here and gave an ISO timestamp with the wrong offset until 2026-12-18.
     */
    function piratebox_fieldtools_now_snapshot(?int $ts = null, ?string $tz = null): array
    {
        $ts = $ts ?? time();
        $tz = $tz ?? piratebox_get_device_timezone()['name'];
        $local = (new DateTimeImmutable('@' . $ts))->setTimezone(new DateTimeZone($tz));
        return [
            'unix'          => $ts,
            'tz_name'       => $tz,
            'tz_abbr'       => $local->format('T'),
            'offset_str'    => 'UTC' . $local->format('P'),
            'local_24h'     => $local->format('Y-m-d H:i:s'),
            'local_12h'     => $local->format('Y-m-d g:i:s A'),
            'utc_24h'       => gmdate('Y-m-d H:i:s', $ts) . ' UTC',
            'iso8601_local' => $local->format(DATE_ATOM),
            'iso8601_utc'   => gmdate('Y-m-d\TH:i:s\Z', $ts),
            'weekday'       => $local->format('l'),
            'date_long'     => $local->format('F j, Y'),
            'day_of_year'   => (int) $local->format('z') + 1, // 'z' is 0-indexed
            'days_in_year'  => $local->format('L') === '1' ? 366 : 365,
            'week_of_year'  => (int) $local->format('W'),
        ];
    }
}

if (!function_exists('piratebox_elapsed_between')) {
    /**
     * Human-readable elapsed time between two unix timestamps, plus
     * whether $endTs is after, before, or equal to $startTs. Reuses
     * piratebox_fmt_duration() (already tested/used by the Stats page)
     * rather than a second duration formatter.
     *
     * @return array{seconds:int, direction:string, formatted:string}
     *   direction is 'after', 'before', or 'same'.
     */
    function piratebox_elapsed_between(int $startTs, int $endTs): array
    {
        $diff = $endTs - $startTs;
        $direction = $diff > 0 ? 'after' : ($diff < 0 ? 'before' : 'same');
        return [
            'seconds'   => $diff,
            'direction' => $direction,
            'formatted' => piratebox_fmt_duration((float) abs($diff)),
        ];
    }
}

if (!function_exists('piratebox_get_time_source_status')) {
    /**
     * What this device actually knows about where its clock comes from.
     *
     * NOT a direct filesystem read (an earlier version of this function
     * tried that - /sys/class/rtc, /run/systemd/timesync/synchronized,
     * /etc/fake-hwclock.data - and found live that PHP-FPM's own
     * open_basedir restriction, etc/php/8.4/fpm/php.ini, blocks every one
     * of those paths, producing a PHP warning and a silently-wrong
     * "false" that looked like a real negative result but wasn't). This
     * reads piratebox_status_helper.sh's periodic snapshot instead - the
     * established pattern this whole app already uses for exactly this
     * situation (see includes/metrics.php's own header: "PHP cannot
     * obtain [this] on its own... without exec()/shell_exec(), both
     * deliberately unavailable"). That script runs as root with no
     * open_basedir restriction and publishes a "time_source" block into
     * /run/piratebox/status.json (which IS inside open_basedir) - see
     * that script for what it actually checks and why:
     * - rtc_detected: true the moment ANY /sys/class/rtc/rtcN device
     *   exists - exactly what a DS3231 (or any I2C RTC wired per
     *   docs/HARDWARE-INTEGRATION-DESIGN.md) makes appear, no driver-
     *   specific code needed anywhere in this chain.
     * - ntp_synchronized: synchronized with a network time server now.
     *   False without an uplink, which is not a fault.
     * - fake_hwclock_installed: whether Stage 28's other candidate
     *   mitigation has since been installed.
     *
     * @return array{available:bool, stale:bool, rtc_detected:?bool,
     *   ntp_synchronized:?bool, fake_hwclock_installed:?bool}
     *   `available` is false if the status helper hasn't been updated to
     *   publish this block yet (an old copy of piratebox_status_helper.sh
     *   still running) or hasn't reported at all - the three data fields
     *   are then null, never a fabricated guess. `stale` mirrors
     *   piratebox_get_helper_status()'s own >300s staleness window.
     *
     * `clock` (2026-12-18) is piratebox_clock.py's fuller report - what
     * keeps the clock, its sources, the RTC's health and the last recorded
     * synchronizations - or null while the helper does not provide it.
     */
    function piratebox_get_time_source_status(): array
    {
        require_once __DIR__ . '/metrics.php'; // piratebox_get_helper_status()
        $helper = piratebox_get_helper_status();
        $timeSource = $helper['status']['time_source'] ?? null;
        $available = !$helper['stale'] && is_array($timeSource);
        return [
            'available'              => $available,
            'stale'                  => $helper['stale'],
            'rtc_detected'           => $available ? (bool) ($timeSource['rtc_detected'] ?? false) : null,
            'ntp_synchronized'       => $available ? (bool) ($timeSource['ntp_synchronized'] ?? false) : null,
            'fake_hwclock_installed' => $available ? (bool) ($timeSource['fake_hwclock_installed'] ?? false) : null,
            'clock'                  => $available ? piratebox_clean_clock_block($timeSource['clock'] ?? null) : null,
        ];
    }

    /** The helper's block with every field present and of the expected type, or null. */
    function piratebox_clean_clock_block($c): ?array
    {
        if (!is_array($c) || !in_array($c['source'] ?? null, ['network', 'satellite', 'holdover', 'rtc', 'unsynchronized'], true)) {
            return null;
        }
        $num = static fn($v) => is_int($v) || is_float($v) ? $v : null;
        $int = static fn($v) => is_int($v) ? $v : null;
        $sources = [];
        foreach (is_array($c['sources'] ?? null) ? array_slice($c['sources'], 0, 8) : [] as $s) {
            if (!is_array($s) || !in_array($s['kind'] ?? null, ['network', 'satellite'], true)) continue;
            $sources[] = ['kind' => $s['kind'], 'name' => substr((string) ($s['name'] ?? ''), 0, 60), 'use' => (string) ($s['use'] ?? 'unusable'), 'reachable' => ($s['reachable'] ?? false) === true,
                          'last_s' => $int($s['last_s'] ?? null), 'offset_ms' => $num($s['offset_ms'] ?? null), 'error_ms' => $num($s['error_ms'] ?? null)];
        }
        $r = is_array($c['rtc'] ?? null) ? $c['rtc'] : [];
        $out = ['source' => $c['source'], 'sources' => $sources, 'service' => is_string($c['service'] ?? null) ? $c['service'] : null,
                'conflict' => ($c['conflict'] ?? false) === true, 'leap' => is_string($c['leap'] ?? null) ? $c['leap'] : null,
                'last_sync' => ['network' => $int($c['last_sync']['network'] ?? null), 'satellite' => $int($c['last_sync']['satellite'] ?? null)],
                'rtc' => ['present' => ($r['present'] ?? false) === true, 'health' => is_string($r['health'] ?? null) ? $r['health'] : 'unknown',
                          'flag_this_boot' => is_bool($r['flag_this_boot'] ?? null) ? $r['flag_this_boot'] : null]];
        foreach (['since_verified_s', 'offset_ms', 'error_ms', 'freq_ppm'] as $k) $out[$k] = $num($c[$k] ?? null);
        foreach (['time', 'minus_system_ms', 'measured_s_ago', 'flagged_boots', 'boots', 'boot_error_s', 'worst_boot_error_s', 'boot_errors'] as $k) $out['rtc'][$k] = $num($r[$k] ?? null);
        return $out;
    }
}

if (!function_exists('piratebox_get_device_timezone')) {
    /**
     * The timezone this PirateBox is configured for (2026-12-04, homepage
     * clock). PHP on this device has no date.timezone set, so PHP's own
     * default is UTC - but the Pi itself is configured with a real zone
     * (timedatectl / /etc/localtime). Order: an explicit php.ini
     * date.timezone, then the /etc/localtime symlink target, then
     * /etc/timezone, then the timezone of the active FieldSync location
     * (Settings -> FieldSync), then UTC. Read-only; never changes any
     * setting.
     *
     * Why the location step (2026-12-04): php-fpm's open_basedir does not
     * include /etc, so under the web server the two system files cannot be
     * read and every page fell back to UTC. The operator-configured
     * location zone is readable (it lives under the web root) and is the
     * zone the operator asked for; it handles daylight saving through the
     * normal IANA rules.
     *
     * @return array{name:string, source:string}
     *   source is 'php', 'system', 'location' or 'default'.
     */
    function piratebox_get_device_timezone(?string $localtimePath = null, ?string $timezoneFile = null, ?string $locationConfig = null): array
    {
        $valid = static function (string $name): bool {
            return $name !== '' && ($name === 'UTC' || in_array($name, DateTimeZone::listIdentifiers(), true));
        };
        // get_cfg_var() reads only what php.ini actually sets; ini_get()
        // reports PHP 8.4's built-in "UTC" default even when nothing is
        // configured, which would hide the system zone.
        $ini = trim((string) get_cfg_var('date.timezone'));
        if ($ini !== '' && $valid($ini)) {
            return ['name' => $ini, 'source' => 'php'];
        }
        $localtimePath = $localtimePath ?? '/etc/localtime';
        $link = @readlink($localtimePath);
        if (is_string($link) && preg_match('#zoneinfo/(.+)$#', $link, $m) && $valid($m[1])) {
            return ['name' => $m[1], 'source' => 'system'];
        }
        $timezoneFile = $timezoneFile ?? '/etc/timezone';
        $file = trim((string) @file_get_contents($timezoneFile));
        if ($file !== '' && $valid($file)) {
            return ['name' => $file, 'source' => 'system'];
        }
        $locationConfig = $locationConfig ?? __DIR__ . '/../data/fieldsync/config.json';
        $raw = @file_get_contents($locationConfig, false, null, 0, 200000);
        $cfg = is_string($raw) ? json_decode($raw, true) : null;
        if (is_array($cfg) && is_array($cfg['location'] ?? null)) {
            $l = $cfg['location'];
            // Same rule as piratebox_fs_active_location().
            $active = ($l['active'] ?? 'home') === 'operating' && !empty($l['operating']) ? 'operating' : 'home';
            $name = is_string($l[$active]['timezone'] ?? null) ? trim($l[$active]['timezone']) : '';
            if ($valid($name)) {
                return ['name' => $name, 'source' => 'location'];
            }
        }
        return ['name' => 'UTC', 'source' => 'default'];
    }
}

if (!function_exists('piratebox_time_confidence')) {
    /**
     * One plain verdict on how far to trust this device's clock, from
     * piratebox_get_time_source_status(). Never claims more than the
     * status actually shows.
     *
     * @param bool $satellites may satellites be named? (GNSS "status" switch)
     * @return array{level:string, label:string, short:string, detail:string}
     *   level: 'synced' | 'holdover' | 'rtc' | 'unverified' | 'unknown'
     */
    function piratebox_time_confidence(array $timeSource, bool $satellites = true): array
    {
        $c = $timeSource['clock'] ?? null;
        $source = !empty($timeSource['available']) && is_array($c) ? $c['source'] : null;
        if ($source === 'satellite') {
            return ['level' => 'synced', 'label' => $satellites ? 'Synchronized with satellite time' : 'Synchronized without the Internet', 'short' => 'synchronized without the Internet',
                'detail' => 'The clock is being kept right ' . ($satellites ? 'by the satellite receiver' : 'by PirateBox\'s own reference') . '. No Internet is needed. Good to a few tens of milliseconds.'];
        }
        if ($source === 'holdover') {
            $error = $c['error_ms'];
            $since = $c['since_verified_s'] === null ? '' : ', last confirmed ' . piratebox_fmt_duration((float) $c['since_verified_s']) . ' ago';
            return ['level' => $error !== null && $error > 2000 ? 'unverified' : 'holdover', 'label' => 'Running on its own (holdover)' . $since, 'short' => 'no source right now' . $since,
                'detail' => 'No time source can be reached at the moment. The clock was synchronized since PirateBox was switched on and keeps running with its learned correction'
                    . ($error === null ? '.' : '; it should still be right to about ' . ($error < 1000 ? max(1, round($error)) . ' ms.' : round($error / 1000, 1) . ' s.'))];
        }
        if ($source === 'unsynchronized') {
            return ['level' => 'unverified', 'label' => 'Unverified - may be wrong', 'short' => 'the time may be wrong',
                'detail' => 'No network time, no satellite time, and the hardware clock had no usable time at power-on.'];
        }
        if (empty($timeSource['available'])) {
            return ['level' => 'unknown', 'label' => 'Time source not reporting', 'short' => 'no report',
                'detail' => 'The status snapshot that reports the clock source is not available right now, so this time cannot be vouched for.'];
        }
        if (!empty($timeSource['ntp_synchronized'])) {
            return ['level' => 'synced', 'label' => 'Synchronized with network time', 'short' => 'synchronized over the Internet',
                'detail' => 'The clock is currently synchronized with an Internet time server.'];
        }
        if (!empty($timeSource['rtc_detected'])) {
            return ['level' => 'rtc', 'label' => 'Kept by the hardware clock (RTC)', 'short' => 'set at power-on, not confirmed since',
                'detail' => 'No network time right now; the battery-backed hardware clock keeps time across power-offs. Usually within seconds, but not independently verified.'];
        }
        return ['level' => 'unverified', 'label' => 'Unverified - may be wrong', 'short' => 'the time may be wrong',
            'detail' => 'No network time and no hardware clock detected: after a power cut this time may be badly wrong.'];
    }
}

if (!function_exists('piratebox_local_date')) {
    /**
     * date() in PirateBox's own zone (2026-12-21). PHP's default zone on this
     * box is UTC, so plain date() showed visitors times hours off. Stored
     * times stay Unix timestamps; only the display changes, and DST comes
     * from the IANA rules for each instant, so old entries keep the offset
     * that was in force when they were written.
     */
    function piratebox_local_date(string $format, int $ts, ?string $tz = null): string
    {
        static $device = null;
        $tz = $tz ?? ($device ??= piratebox_get_device_timezone()['name']);
        return (new DateTimeImmutable('@' . $ts))->setTimezone(new DateTimeZone($tz))->format($format);
    }

    /** The one way the community pages show a moment: "Dec 21, 2026, 3:04 PM", zone in the tooltip. */
    function piratebox_local_time_text(int $ts, ?string $tz = null): string
    {
        return piratebox_local_date('M j, Y, g:i A', $ts, $tz);
    }

    function piratebox_local_time_html(int $ts, string $class = '', ?string $tz = null): string
    {
        return '<time' . ($class !== '' ? ' class="' . htmlspecialchars($class, ENT_QUOTES) . '"' : '')
            . ' datetime="' . htmlspecialchars(gmdate('Y-m-d\TH:i:s\Z', $ts), ENT_QUOTES) . '"'
            . ' title="' . htmlspecialchars(piratebox_local_date('T (\U\T\C P)', $ts, $tz), ENT_QUOTES) . '">'
            . htmlspecialchars(piratebox_local_time_text($ts, $tz)) . '</time>';
    }
}
