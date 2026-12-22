<?php

declare(strict_types=1);

// FieldSync, web side (2026-12-04, docs/FIELDSYNC-DESIGN.md §6-7).
//
// Reads what piratebox_fieldsync.py (an unprivileged daemon) leaves behind:
//   /run/piratebox-fieldsync/status.json   live phase, uplink, progress (tmpfs)
//   /var/lib/piratebox-fieldsync/state.json durable provider metadata + stats
//   /var/lib/piratebox-fieldsync/data/*.json one cached result per provider
// and writes only two small operator files (admin page): the FieldSync config
// and a request file ("sync now", "trust this network"). It never fetches
// anything itself - the website works the same with no uplink at all.
//
// Honesty rules (operator, 2026-12-04), enforced here so every page gets them:
//   - Missing/never-downloaded/stale alert data is never presented as "no
//     emergencies".
//   - An expired alert is never shown as active; if the clock cannot be
//     trusted, expiry is shown as "cannot be confirmed" instead of guessed.
//   - Official information and general news are always labelled apart.

const PIRATEBOX_FS_STATUS = '/run/piratebox-fieldsync/status.json';
const PIRATEBOX_FS_STATE = '/var/lib/piratebox-fieldsync/state.json';
const PIRATEBOX_FS_DATA = '/var/lib/piratebox-fieldsync/data';
const PIRATEBOX_FS_CONFIG = __DIR__ . '/../data/fieldsync/config.json';
const PIRATEBOX_FS_REQUESTS = __DIR__ . '/../data/fieldsync/requests.json';
const PIRATEBOX_FS_STALE_S = 24 * 3600;      // older than this: "stale"
const PIRATEBOX_FS_DAEMON_FRESH_S = 90;      // status.json older than this: daemon not running

/** Sources that never depend on where the box is; everything else is hidden in Travel Mode. */
const PIRATEBOX_FS_TRAVEL_SAFE = ['usgs_quakes', 'nhc_storms', 'swpc', 'gdacs', 'bulk_assets'];
/** Item scopes that describe the home area. */
const PIRATEBOX_FS_HOME_SCOPES = ['local', 'regional', 'state'];

if (!function_exists('piratebox_fs_location_hidden')) {
    // Travel Mode for FieldSync (2026-12-21, docs/TRAVEL-MODE-DESIGN.md
    // "FieldSync and the home location"). While Travel Mode is on, nothing a
    // visitor sees may reveal where the box normally lives: no home place
    // names or coordinates, nothing from sources chosen for that place
    // (local and state alerts, the forecast, state wildfires, regional
    // news), and no distances from it. Done here, where every page reads
    // FieldSync, so no page - present or future - can forget it. Admin pages
    // (behind the admin password) still see everything.

    function piratebox_fs_location_hidden(): bool
    {
        $test = getenv('PIRATEBOX_FS_TEST_TRAVEL');
        if ($test === '0' || $test === '1') {
            return $test === '1';
        }
        static $hidden = null;
        if ($hidden === null) {
            $script = (string) ($_SERVER['SCRIPT_NAME'] ?? '');
            if (PHP_SAPI !== 'cli' && str_starts_with($script, '/admin/')) {
                $hidden = false;                       // the operator, behind the admin password
            } else {
                require_once __DIR__ . '/travel_mode.php';
                $hidden = piratebox_get_travel_mode(); // fail-safe: unreadable state means on
            }
        }
        return $hidden;
    }

    /** May this source be shown while the home location is hidden? */
    function piratebox_fs_travel_safe(string $id, ?array $provider = null): bool
    {
        if (in_array($id, PIRATEBOX_FS_TRAVEL_SAFE, true)) {
            return true;
        }
        // News: only feeds explicitly marked national or global (a feed with
        // no scope, or a local one, says where home is by its very name).
        return str_starts_with($id, 'news_') && in_array($provider['scope'] ?? null, ['national', 'global'], true);
    }

    /** Remove everything that points at home from a piratebox_fs_load() result. */
    function piratebox_fs_redact_load(array $fs): array
    {
        $keep = static function (array $providers): array {
            $out = [];
            foreach ($providers as $id => $p) {
                if (is_array($p) && piratebox_fs_travel_safe((string) $id, $p)) {
                    $out[$id] = $p;
                }
            }
            return $out;
        };
        $fs['providers'] = $keep($fs['providers']);
        foreach (['status', 'state'] as $k) {
            unset($fs[$k]['location']);
            if (isset($fs[$k]['providers']) && is_array($fs[$k]['providers'])) {
                $fs[$k]['providers'] = $keep($fs[$k]['providers']);
            }
            foreach (['last_session', 'session'] as $sk) {
                if (isset($fs[$k][$sk]['results']) && is_array($fs[$k][$sk]['results'])) {
                    $fs[$k][$sk]['results'] = array_intersect_key($fs[$k][$sk]['results'], $fs['providers']);
                }
            }
            unset($fs[$k]['recent_sessions'], $fs[$k]['session']['current'], $fs[$k]['last_session']['current']);
        }
        // Only the timezone stays: every time on every page needs it, and the
        // box's own clock settings already show it.
        $tz = $fs['location']['timezone'] ?? null;
        $fs['location'] = ['hidden' => true] + (is_string($tz) && $tz !== '' ? ['timezone' => $tz] : []);
        $fs['travel'] = true;
        return $fs;
    }

    /** Remove everything that points at home from one source's cached data (null: not shown at all). */
    function piratebox_fs_redact_data(string $id, ?array $d, ?array $provider = null): ?array
    {
        if ($d === null || !piratebox_fs_travel_safe($id, $provider ?? ['scope' => $d['scope'] ?? null])) {
            return null;
        }
        unset($d['location']);
        if (isset($d['items']) && is_array($d['items'])) {
            $items = [];
            foreach ($d['items'] as $i) {
                if (!is_array($i) || in_array($i['scope'] ?? null, PIRATEBOX_FS_HOME_SCOPES, true)) {
                    continue;
                }
                if (array_key_exists('dist_km', $i)) $i['dist_km'] = null;
                $items[] = $i;
            }
            $d['items'] = $items;
        }
        return $d;
    }
}

if (!function_exists('piratebox_fs_read_json')) {
    function piratebox_fs_read_json(string $path, int $maxBytes = 4_000_000): ?array
    {
        if (!is_file($path) || !is_readable($path)) {
            return null;
        }
        $size = @filesize($path);
        if ($size === false || $size > $maxBytes) {
            return null;
        }
        $d = json_decode((string) @file_get_contents($path), true);
        return is_array($d) ? $d : null;
    }

    /** Paths can be overridden for tests (PIRATEBOX_FS_ROOT env) without touching the constants. */
    function piratebox_fs_path(string $which): string
    {
        $root = getenv('PIRATEBOX_FS_TEST_ROOT');
        if ($root) {
            return match ($which) {
                'status' => "$root/run/status.json",
                'state' => "$root/state/state.json",
                'data' => "$root/state/data",
                'config' => "$root/config.json",
                'requests' => "$root/requests.json",
                'sys' => "$root/sys-status.json",
            };
        }
        return match ($which) {
            'status' => PIRATEBOX_FS_STATUS,
            'state' => PIRATEBOX_FS_STATE,
            'data' => PIRATEBOX_FS_DATA,
            'config' => PIRATEBOX_FS_CONFIG,
            'requests' => PIRATEBOX_FS_REQUESTS,
            'sys' => '/run/piratebox/status.json',
        };
    }

    /**
     * Everything a page needs about FieldSync, read once. Works with the
     * daemon stopped or never installed (falls back to state.json, then to
     * "not installed").
     */
    function piratebox_fs_load(?int $now = null): array
    {
        $now = $now ?? time();
        $status = piratebox_fs_read_json(piratebox_fs_path('status'));
        $state = piratebox_fs_read_json(piratebox_fs_path('state'));
        $running = $status !== null && ($now - (int) ($status['updated_at'] ?? 0)) <= PIRATEBOX_FS_DAEMON_FRESH_S
            && ($status['phase'] ?? '') !== 'stopped';
        $providers = $status['providers'] ?? [];
        if (!$providers && $state) {
            foreach (($state['providers'] ?? []) as $id => $m) {
                $providers[$id] = $m + ['id' => $id, 'name' => $id, 'enabled' => true];
            }
        }
        $fs = [
            'now' => $now,
            'travel' => false,
            'installed' => $status !== null || $state !== null,
            'running' => $running,
            'status' => $status ?? [],
            'state' => $state ?? [],
            'providers' => $providers,
            'stats' => $status['stats'] ?? ($state['stats'] ?? []),
            'clock' => piratebox_fs_clock($status['clock'] ?? ($state['clock'] ?? []), $now),
            'location' => $status['location'] ?? piratebox_fs_active_location(piratebox_fs_config()),
        ];
        return piratebox_fs_location_hidden() ? piratebox_fs_redact_load($fs) : $fs;
    }

    function piratebox_fs_data(string $id): ?array
    {
        if (!preg_match('/^[a-z0-9_]{1,40}$/', $id)) {
            return null;
        }
        $d = piratebox_fs_read_json(piratebox_fs_path('data') . "/$id.json");
        if (!piratebox_fs_location_hidden()) {
            return $d;
        }
        // The feed's own scope (news) comes from the provider list.
        $p = null;
        if (str_starts_with($id, 'news_')) {
            $p = (piratebox_fs_read_json(piratebox_fs_path('status')) ?? [])['providers'][$id] ?? null;
            $p = is_array($p) ? $p : ['scope' => null];
        }
        return piratebox_fs_redact_data($id, $d, $p);
    }

    /**
     * Can this box's clock be trusted for "is this alert still active"?
     * Uses the existing time-source report (status helper: NTP/RTC) plus
     * FieldSync's own comparison with a verified HTTPS Date header.
     */
    function piratebox_fs_clock(array $fsClock, int $now): array
    {
        $sys = piratebox_fs_read_json(piratebox_fs_path('sys'), 200_000) ?? [];
        $ts = $sys['time_source'] ?? [];
        $ntp = !empty($ts['ntp_synchronized']);
        $rtc = !empty($ts['rtc_detected']);
        $kept = $ts['clock']['source'] ?? null;          // docs/TIMEKEEPING.md; absent from an older helper
        $sat = $kept === 'satellite' || $kept === 'holdover';
        if ($kept === 'unsynchronized') $rtc = false;    // an RTC is there, but had no usable time
        $skew = isset($fsClock['skew_s']) ? (int) $fsClock['skew_s'] : null;
        $trusted = ($ntp || $sat || $rtc) && ($skew === null || abs($skew) <= 300);
        $note = null;
        if ($skew !== null && abs($skew) > 300) {
            $note = sprintf('This PirateBox\'s clock differed from internet time by about %s at the last sync.', piratebox_fs_duration(abs($skew)));
        } elseif (!$ntp && !$sat && !$rtc) {
            $note = 'This PirateBox has no confirmed time source right now (no network or satellite time, no RTC).';
        }
        $year = (int) gmdate('Y', $now);
        if ($year < 2025) {
            $trusted = false;
            $note = 'This PirateBox\'s clock is clearly wrong (year ' . $year . ').';
        }
        return ['trusted' => $trusted, 'skew_s' => $skew, 'ntp' => $ntp, 'rtc' => $rtc, 'note' => $note];
    }

    function piratebox_fs_duration(int $s): string
    {
        if ($s < 90) return $s . ' s';
        if ($s < 5400) return (int) round($s / 60) . ' min';
        if ($s < 172800) return (int) round($s / 3600) . ' h';
        return (int) round($s / 86400) . ' days';
    }

    function piratebox_fs_ago(?int $ts, int $now): string
    {
        if (!$ts) return 'never';
        $d = $now - $ts;
        if ($d < -300) return 'in the future (clock?)';
        if ($d < 60) return 'just now';
        return piratebox_fs_duration($d) . ' ago';
    }

    /**
     * Freshness of one provider's information:
     *   never        - nothing has ever been downloaded
     *   fresh        - refreshed within ~2 intervals
     *   cached       - older, but under a day
     *   stale        - over a day old
     * plus 'failing' => true when the latest attempt failed after the last success.
     */
    function piratebox_fs_freshness(array $p, int $now): array
    {
        $last = (int) ($p['last_success'] ?? 0);
        $attempt = (int) ($p['last_attempt'] ?? 0);
        $interval = max(5, (int) ($p['interval_min'] ?? 60)) * 60;
        if ($last <= 0) {
            $class = 'never';
        } elseif ($now - $last <= 2 * $interval) {
            $class = 'fresh';
        } elseif ($now - $last <= PIRATEBOX_FS_STALE_S) {
            $class = 'cached';
        } else {
            $class = 'stale';
        }
        return ['class' => $class, 'age_s' => $last ? $now - $last : null,
                'failing' => !empty($p['last_error']) && $attempt > $last];
    }

    function piratebox_fs_freshness_label(string $class): string
    {
        return ['never' => 'Never downloaded', 'fresh' => 'Recently synchronized', 'cached' => 'Cached',
                'stale' => 'Stale'][$class] ?? $class;
    }

    /** active | expired | unknown (clock untrusted) - never "active" past its end. */
    function piratebox_fs_alert_status(array $a, array $clock, int $now): string
    {
        $end = (int) ($a['ends'] ?? 0) ?: (int) ($a['expires'] ?? 0);
        if (($a['msg_type'] ?? '') === 'Cancel') {
            return 'expired';
        }
        if (!$end) {
            return $clock['trusted'] ? 'active' : 'unknown';
        }
        if (!$clock['trusted']) {
            return 'unknown';
        }
        return $end > $now ? 'active' : 'expired';
    }

    function piratebox_fs_severity_rank(?string $s): int
    {
        return ['Extreme' => 0, 'Severe' => 1, 'Moderate' => 2, 'Minor' => 3][$s ?? ''] ?? 4;
    }

    /**
     * Official alerts from both NWS providers, de-duplicated, split into
     * active / expired / unknown, plus an honest description of coverage.
     */
    function piratebox_fs_alerts(array $fs): array
    {
        $now = $fs['now'];
        $out = ['active' => [], 'expired' => [], 'unknown' => [], 'coverage' => [], 'any_data' => false];
        $all = [];
        foreach (['nws_alerts_local', 'nws_alerts_state'] as $pid) {
            $p = $fs['providers'][$pid] ?? null;
            $d = piratebox_fs_data($pid);
            $out['coverage'][$pid] = ['name' => $p['name'] ?? $pid, 'freshness' => piratebox_fs_freshness($p ?? [], $now),
                                      'checked' => $p['last_success'] ?? null, 'enabled' => $p['enabled'] ?? true,
                                      'unavailable' => $p['unavailable'] ?? null];
            if (!$d) {
                continue;
            }
            $out['any_data'] = true;
            foreach (($d['items'] ?? []) as $a) {
                $key = (string) ($a['id'] ?? '');
                if ($key === '') {
                    continue;
                }
                if (isset($all[$key])) {
                    // The same alert from the point query and the state query: keep one, local wins.
                    if (($a['scope'] ?? '') === 'local') $all[$key]['scope'] = 'local';
                    continue;
                }
                $a['provider'] = $pid;
                $all[$key] = $a;
            }
        }
        foreach ($all as $a) {
            $a['status'] = piratebox_fs_alert_status($a, $fs['clock'], $now);
            $out[$a['status']][] = $a;
        }
        foreach (['active', 'expired', 'unknown'] as $k) {
            usort($out[$k], static fn($x, $y) => [piratebox_fs_severity_rank($x['severity'] ?? null), -($x['published'] ?? 0)]
                <=> [piratebox_fs_severity_rank($y['severity'] ?? null), -($y['published'] ?? 0)]);
        }
        return $out;
    }

    /**
     * Compact homepage state (one of the operator's listed states) for the
     * status-line chip and the OLED-style summary.
     */
    function piratebox_fs_summary(array $fs): array
    {
        $st = $fs['status'];
        $now = $fs['now'];
        $last = (int) ($fs['stats']['last_success_at'] ?? 0);
        $sess = $st['session'] ?? null;
        $phase = $st['phase'] ?? null;
        $up = $st['uplink']['state'] ?? null;
        if (!$fs['installed']) {
            return ['state' => 'not_installed', 'tone' => 'muted', 'text' => 'Situation Room', 'detail' => 'FieldSync is not set up on this PirateBox yet'];
        }
        if ($fs['running'] && $sess && ($sess['prominent'] ?? true) === false) {
            // Routine background refresh (2026-12-05 scheduler): no "keep the
            // cable connected" - unplugging just keeps the previous copies.
            return ['state' => 'updating', 'tone' => 'ok',
                    'text' => 'Updating in the background',
                    'detail' => sprintf('Routine refresh (%d/%d) - safe to unplug at any time; previous copies are kept', (int) $sess['done'], max(1, (int) $sess['total']))];
        }
        if ($fs['running'] && $sess) {
            return ['state' => 'syncing', 'tone' => 'active',
                    'text' => sprintf('Synchronizing %d/%d', (int) $sess['done'], max(1, (int) $sess['total'])),
                    'detail' => 'Downloading updated information - keep the cable connected'];
        }
        if ($last === 0) {
            $base = ['state' => 'never', 'tone' => 'muted', 'text' => 'No information downloaded yet',
                     'detail' => 'Connect Ethernet with internet access to download weather, alerts and news'];
            if ($fs['running'] && $up === 'internet') {
                $base['text'] = 'Internet available';
            }
            return $base;
        }
        $age = $now - $last;
        $outdated = $age > PIRATEBOX_FS_STALE_S;
        if ($fs['running'] && $up === 'internet') {
            $ls = $st['last_session']['result'] ?? null;
            if ($phase === 'partial' || $ls === 'partial' || $ls === 'aborted') {
                return ['state' => 'partial', 'tone' => 'warn', 'text' => 'Partial synchronization',
                        'detail' => 'Some sources could not be updated - see the Situation Room'];
            }
            return ['state' => 'complete', 'tone' => 'ok', 'text' => 'Synchronized ' . piratebox_fs_ago($last, $now),
                    'detail' => 'Internet available - information is current' . (($st['schedule']['profile'] ?? 'manual') !== 'manual' && !empty($st['schedule']['automatic']) ? ' and refreshes automatically' : '') . '. Safe to disconnect.'];
        }
        if ($fs['running'] && $up === 'captive') {
            return ['state' => 'captive', 'tone' => 'warn', 'text' => 'Ethernet: login page / restricted',
                    'detail' => 'This network needs a sign-in or blocks access; information stays cached'];
        }
        if ($fs['running'] && in_array($up, ['no_address', 'no_gateway', 'local_only'], true)) {
            return ['state' => 'uplink', 'tone' => 'muted', 'text' => 'Ethernet connected - no internet',
                    'detail' => 'Cached information from ' . piratebox_fs_ago($last, $now)];
        }
        if ($outdated) {
            return ['state' => 'outdated', 'tone' => 'warn', 'text' => 'Information outdated (' . piratebox_fs_ago($last, $now) . ')',
                    'detail' => 'Offline - showing information cached ' . piratebox_fs_ago($last, $now)];
        }
        return ['state' => 'offline', 'tone' => 'muted', 'text' => 'Offline - updated ' . piratebox_fs_ago($last, $now),
                'detail' => 'Showing cached information'];
    }

    // ---------------------------------------------------------- config (admin)
    function piratebox_fs_config(): array
    {
        return piratebox_fs_read_json(piratebox_fs_path('config'), 200_000) ?? [];
    }

    function piratebox_fs_active_location(array $cfg): array
    {
        $loc = $cfg['location'] ?? [];
        $active = ($loc['active'] ?? 'home') === 'operating' && !empty($loc['operating']) ? 'operating' : 'home';
        return ($loc[$active] ?? []) + ['profile' => $active];
    }

    /** @return array{ok:bool,msg:string} */
    function piratebox_fs_write_json_locked(string $path, array $data): array
    {
        $dir = dirname($path);
        if (!is_dir($dir) && !@mkdir($dir, 0775, true)) {
            return ['ok' => false, 'msg' => 'Could not create ' . basename($dir) . '/'];
        }
        $lock = @fopen($path . '.lock', 'c');
        if (!$lock || !flock($lock, LOCK_EX)) {
            return ['ok' => false, 'msg' => 'Could not lock the settings file.'];
        }
        $tmp = $path . '.tmp' . getmypid();
        $ok = @file_put_contents($tmp, json_encode($data, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE) . "\n") !== false
            && @chmod($tmp, 0644) && @rename($tmp, $path);
        flock($lock, LOCK_UN);
        fclose($lock);
        return $ok ? ['ok' => true, 'msg' => 'Saved.'] : ['ok' => false, 'msg' => 'Could not write the settings file.'];
    }

    /** Validate one location form block; returns [clean array, error|null]. */
    function piratebox_fs_clean_location(array $in): array
    {
        $out = [];
        foreach (['label', 'country_name', 'subdivision_name', 'county', 'region', 'city', 'timezone'] as $k) {
            $v = trim((string) ($in[$k] ?? ''));
            if ($v !== '') $out[$k] = mb_substr(strip_tags($v), 0, 80);
        }
        $c = strtoupper(trim((string) ($in['country'] ?? '')));
        if ($c !== '') {
            if (!preg_match('/^[A-Z]{2}$/', $c)) return [[], 'Country must be a two-letter code (e.g. US).'];
            $out['country'] = $c;
        }
        $s = strtoupper(trim((string) ($in['subdivision'] ?? '')));
        if ($s !== '') {
            if (!preg_match('/^[A-Z0-9]{1,6}$/', $s)) return [[], 'State/province code must be letters/digits (e.g. OR).'];
            $out['subdivision'] = $s;
        }
        foreach (['lat' => 90, 'lon' => 180] as $k => $lim) {
            $v = trim((string) ($in[$k] ?? ''));
            if ($v === '') continue;
            if (!is_numeric($v) || abs((float) $v) > $lim) return [[], ucfirst($k === 'lat' ? 'latitude' : 'longitude') . " must be a number between -$lim and $lim."];
            $out[$k] = round((float) $v, 4);
        }
        if (isset($out['lat']) xor isset($out['lon'])) return [[], 'Give both latitude and longitude, or neither.'];
        if (!empty($out['timezone']) && !in_array($out['timezone'], timezone_identifiers_list(), true)) {
            return [[], 'Unknown timezone "' . $out['timezone'] . '" - use an IANA name such as America/Los_Angeles.'];
        }
        return [$out, null];
    }

    function piratebox_fs_request(string $kind, array $extra = []): array
    {
        if (!in_array($kind, ['sync_now', 'trust_current', 'forget_trust'], true)) {
            return ['ok' => false, 'msg' => 'Unknown request.'];
        }
        $req = piratebox_fs_read_json(piratebox_fs_path('requests'), 50_000) ?? [];
        $req[$kind] = ['at' => time()] + $extra;
        return piratebox_fs_write_json_locked(piratebox_fs_path('requests'), $req);
    }

    // ---------------------------------------------------------- formatting
    function piratebox_fs_time(?int $ts, ?string $tz = null): string
    {
        if (!$ts) return '-';
        try {
            $zone = new DateTimeZone($tz ?: date_default_timezone_get());
        } catch (Exception $e) {
            $zone = new DateTimeZone('UTC');
        }
        $d = (new DateTimeImmutable('@' . $ts))->setTimezone($zone);
        return $d->format('D M j, g:i A T');
    }

    /** NWS text is hard-wrapped at ~70 columns: rejoin lines, keep paragraphs and "* " bullets. */
    function piratebox_fs_unwrap(string $t): string
    {
        return (string) preg_replace('/(?<!\n)\n(?!\n|\* |- )/', ' ', str_replace("\r", '', $t));
    }

    function piratebox_fs_c_to_f(?float $c): ?int
    {
        return $c === null ? null : (int) round($c * 9 / 5 + 32);
    }
}
