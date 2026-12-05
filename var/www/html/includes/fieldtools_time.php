<?php

declare(strict_types=1);

// Field Tools (Post-Stage-32) - time/date helpers.
//
// Two jobs: (1) a plain snapshot of "what time does this device think it
// is, in every format someone in the field might need," and (2) an
// honest report of WHY it thinks that - this Pi has no hardware RTC as
// of this writing (see docs/RTC-TIME-READINESS-DESIGN.md, Stage 28), so
// (2) matters as much as (1). Nothing here claims accuracy the device
// doesn't actually have.
//
// piratebox_get_time_source_status() is written to need zero code
// changes when a DS3231 (or any /sys/class/rtc-visible RTC) is later
// installed - it already reports whatever it finds there. See that
// function's own comment.

require_once __DIR__ . '/helpers.php'; // piratebox_fmt_duration()

if (!function_exists('piratebox_fieldtools_now_snapshot')) {
    /**
     * A full snapshot of the current time in every format Field Tools'
     * Time page shows. Takes an optional timestamp (for testing / for
     * rendering a non-"now" moment) - defaults to the real current time.
     */
    function piratebox_fieldtools_now_snapshot(?int $ts = null): array
    {
        $ts = $ts ?? time();
        $tz = date_default_timezone_get();

        return [
            'unix'          => $ts,
            'tz_name'       => $tz,
            'local_24h'     => date('Y-m-d H:i:s', $ts),
            'local_12h'     => date('Y-m-d g:i:s A', $ts),
            'utc_24h'       => gmdate('Y-m-d H:i:s', $ts) . ' UTC',
            'iso8601_local' => date(DATE_ATOM, $ts),
            'iso8601_utc'   => gmdate('Y-m-d\TH:i:s\Z', $ts),
            'weekday'       => date('l', $ts),
            'date_long'     => date('F j, Y', $ts),
            'day_of_year'   => (int) date('z', $ts) + 1, // date('z') is 0-indexed
            'days_in_year'  => ((int) date('L', $ts) === 1) ? 366 : 365,
            'week_of_year'  => (int) date('W', $ts),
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
     * - ntp_synchronized: systemd-timesyncd's own live verdict. Normally
     *   false on this device by design (isolated AP, no confirmed
     *   uplink), not a fault.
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
     * Deliberately does NOT report a "last successful NTP sync" instant -
     * no code anywhere on this device currently persists that moment (see
     * docs/OPERATIONAL-DECISIONS.md for why that's future work, not
     * fabricated here).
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
        ];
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
     * @return array{level:string, label:string, detail:string}
     *   level: 'synced' | 'rtc' | 'unverified' | 'unknown'
     */
    function piratebox_time_confidence(array $timeSource): array
    {
        if (empty($timeSource['available'])) {
            return ['level' => 'unknown', 'label' => 'Time source not reporting',
                'detail' => 'The status snapshot that reports the clock source is not available right now, so this time cannot be vouched for.'];
        }
        if (!empty($timeSource['ntp_synchronized'])) {
            return ['level' => 'synced', 'label' => 'Synchronized with network time',
                'detail' => 'The clock is currently synchronized with an Internet time server.'];
        }
        if (!empty($timeSource['rtc_detected'])) {
            return ['level' => 'rtc', 'label' => 'Kept by the hardware clock (RTC)',
                'detail' => 'No network time right now; the battery-backed hardware clock keeps time across power-offs. Usually within seconds, but not independently verified.'];
        }
        return ['level' => 'unverified', 'label' => 'Unverified - may be wrong',
            'detail' => 'No network time and no hardware clock detected: after a power cut this time may be badly wrong.'];
    }
}
