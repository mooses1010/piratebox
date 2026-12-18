<?php

declare(strict_types=1);

// Homepage clock (2026-12-04, docs/OPERATIONAL-DECISIONS.md "Homepage
// clock"). A compact, expandable time/date readout in the homepage
// status line. Everything comes from the existing time helpers in
// includes/fieldtools_time.php - no new time source. The browser only
// advances the server's reading with its own timer (elapsed seconds),
// exactly like Field Tools' live display, so a visitor's wrong phone
// clock can never change the time shown.

require_once __DIR__ . '/fieldtools_time.php';
require_once __DIR__ . '/clock.php';

if (!function_exists('piratebox_get_home_clock_view')) {
    function piratebox_get_home_clock_view(?int $ts = null, ?array $timeSource = null, ?array $tz = null, ?array $export = null): array
    {
        $ts = $ts ?? time();
        $tz = $tz ?? piratebox_get_device_timezone();
        $timeSource = $timeSource ?? piratebox_get_time_source_status();
        try {
            $zone = new DateTimeZone($tz['name']);
        } catch (Exception $e) {
            $zone = new DateTimeZone('UTC');
            $tz = ['name' => 'UTC', 'source' => 'default'];
        }
        $local = (new DateTimeImmutable('@' . $ts))->setTimezone($zone);
        $utc = (new DateTimeImmutable('@' . $ts))->setTimezone(new DateTimeZone('UTC'));
        $offset = $local->getOffset();
        $isUtc = $offset === 0 && in_array($tz['name'], ['UTC', 'Etc/UTC', 'Etc/UCT', 'UCT', 'Zulu'], true);
        return [
            'unix'       => $ts,
            'tz_name'    => $tz['name'],
            'tz_source'  => $tz['source'],
            'tz_abbr'    => $local->format('T'),
            'offset'     => $offset,
            'offset_str' => 'UTC' . $local->format('P'),
            'is_utc'     => $isUtc,
            'time'       => $local->format('H:i'),
            'time_full'  => $local->format('H:i:s'),
            'date_short' => $local->format('D j M'),
            'date_long'  => $local->format('l, j F Y'),
            'iso_date'   => $local->format('Y-m-d'),
            'utc_time'   => $utc->format('H:i:s'),
            'utc_date'   => $utc->format('D j M Y'),
            'source'     => $timeSource,
            'confidence' => piratebox_time_confidence($timeSource, piratebox_gnss_policy()['status']),
            // Sources in words; absent while the helper does not report them.
            'clock'      => is_array($timeSource['clock'] ?? null) ? piratebox_clock_view(false, $timeSource, $export, $ts) : null,
        ];
    }
}

if (!function_exists('piratebox_render_home_clock')) {
    /**
     * <details>/<summary> gives a native, keyboard- and touch-operable
     * disclosure with no JavaScript at all; scripts.js only ticks the
     * numbers and closes it on outside tap / Escape.
     */
    function piratebox_render_home_clock(array $v): string
    {
        $h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
        $level = $v['confidence']['level'];
        $flag = in_array($level, ['unverified', 'unknown'], true)
            ? '<span class="home-clock-flag" title="' . $h($v['confidence']['label']) . '">?</span>' : '';
        $yesNo = static fn($b) => $b === null ? 'unknown' : ($b ? 'yes' : 'no');
        $src = $v['source'];
        $tzNote = $v['tz_source'] === 'default'
            ? ' <span class="muted">(no timezone configured - showing UTC)</span>' : '';

        $o = '<details class="home-clock home-clock-' . $h($level) . '" id="home-clock"'
            . ' data-unix="' . (int) $v['unix'] . '" data-tz="' . $h($v['tz_name']) . '" data-offset="' . (int) $v['offset'] . '"'
            . ' data-utc-same="' . ($v['is_utc'] ? '1' : '0') . '">';
        $o .= '<summary aria-label="PirateBox time ' . $h($v['time']) . ' ' . $h($v['tz_abbr']) . ', ' . $h($v['date_long']) . '. Show time details.">'
            . '<svg class="home-clock-icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.6" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M8 4.2V8l2.6 1.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>'
            . '<span class="home-clock-time" data-clock="time">' . $h($v['time']) . '</span>'
            . '<span class="home-clock-zone">' . $h($v['tz_abbr']) . '</span>'
            . '<span class="home-clock-date" data-clock="date_short">' . $h($v['date_short']) . '</span>'
            . $flag . '</summary>';
        $o .= '<div class="home-clock-panel">';
        $o .= '<dl>';
        $o .= '<dt>Local</dt><dd><span data-clock="time_full">' . $h($v['time_full']) . '</span> ' . $h($v['tz_abbr']) . '</dd>';
        if (!$v['is_utc']) {
            $o .= '<dt>UTC</dt><dd><span data-clock="utc_time">' . $h($v['utc_time']) . '</span> <span class="muted" data-clock="utc_date">' . $h($v['utc_date']) . '</span></dd>';
        }
        $off = $v['clock']['sat_offset_ms'] ?? null;
        if ($off !== null) {
            $satDate = gmdate('D j M Y', (int) floor($v['unix'] + $off / 1000));
            $o .= '<dt>Satellite</dt><dd><span data-clock="sat_time" data-offset-ms="' . round($off) . '">' . $h(gmdate('H:i:s', (int) floor($v['unix'] + $off / 1000))) . '</span> UTC'
                . ($satDate === $v['utc_date'] ? '' : ' <span class="muted">' . $h($satDate) . '</span>') . '</dd>';
        }
        $o .= '<dt>Date</dt><dd data-clock="date_long">' . $h($v['date_long']) . '</dd>';
        $o .= '<dt>Timezone</dt><dd>' . $h($v['tz_name']) . ' <span class="muted">(' . $h($v['offset_str']) . ')</span>' . $tzNote . '</dd>';
        $o .= '<dt>Clock</dt><dd class="home-clock-conf">' . $h($v['confidence']['label']) . '</dd>';
        if (is_array($v['clock'] ?? null)) {
            foreach (['network' => 'Network', 'satellite' => 'Satellites', 'pulse' => 'Time pulse', 'rtc' => 'RTC'] as $k => $label) {
                if (!isset($v['clock']['cards'][$k])) continue;
                [, $value, $sub, $tone] = $v['clock']['cards'][$k];
                $sub = $k === 'pulse' ? '' : str_replace(['normal without Internet; ', 'not steering the clock; '], '', $sub);       // keep it compact
                $o .= '<dt>' . $label . '</dt><dd' . ($tone !== '' ? ' class="home-clock-' . $tone . '"' : '') . '>' . $h($value) . ($sub !== '' ? ' <span class="muted">' . $h($sub) . '</span>' : '') . '</dd>';
            }
        } else {
            $o .= '<dt>Hardware RTC</dt><dd>' . $h($yesNo($src['rtc_detected'] ?? null)) . '</dd>';
            $o .= '<dt>Network sync</dt><dd>' . $h($yesNo($src['ntp_synchronized'] ?? null)) . '</dd>';
        }
        $o .= '</dl>';
        $o .= '<p class="muted home-clock-note">' . $h($v['confidence']['detail']) . ' Shown as this PirateBox reads it, not your device\'s clock.</p>';
        $o .= '<p class="home-clock-more"><a href="/utility/fieldtools/time/">Time &amp; date tools &rarr;</a></p>';
        $o .= '</div></details>';
        return $o;
    }
}
