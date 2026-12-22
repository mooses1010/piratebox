<?php

declare(strict_types=1);

// Community boards: one implementation for Chat, Logbook, Bulletin and the
// storage side of Lost & Found (2026-12-21, docs/COMMUNITY-BOARDS.md).
//
// The data files keep exactly the format they always had - a plain JSON
// array, chat oldest first, logbook and bulletin newest first, Lost & Found
// oldest first - so backups, restores, the admin page and an older version
// of the site (rollback) all still read them. What is new lives beside them:
//
//   data/<file>.meta.json   {"next_id": N}  - the ID counter. IDs only ever
//                           go up, also across "clear": a page or badge that
//                           remembers "last seen 57" keeps working.
//   item "hidden": <time>   hidden by the operator; never shown or counted
//                           publicly, restorable until it ages out.
//
// Every change goes through piratebox_board_mutate(): one exclusive lock,
// re-read under the lock, atomic write (temp file + rename). A file that no
// longer decodes is moved aside (kept, never overwritten) before writing.
//
// Text is never passed through strip_tags(): every page escapes on output,
// so strip_tags added no safety and silently cut "I <3 you" to "I".

require_once __DIR__ . '/config.php';
require_once __DIR__ . '/storage_guard.php';
require_once __DIR__ . '/flood.php';

if (!function_exists('piratebox_data_dir')) {
    /** The site's data folder; tests point it elsewhere (command line and PHP's test server only, never php-fpm). */
    function piratebox_data_dir(): string
    {
        $test = in_array(PHP_SAPI, ['cli', 'cli-server'], true) ? getenv('PIRATEBOX_TEST_DATA_DIR') : false;
        return is_string($test) && $test !== '' ? rtrim($test, '/') : dirname(__DIR__) . '/data';
    }
}

if (!function_exists('piratebox_board_def')) {
    function piratebox_board_def(string $board): array
    {
        $d = PIRATEBOX_BOARDS[$board] ?? null;
        if ($d === null) {
            throw new InvalidArgumentException("unknown board $board");
        }
        $d['name'] = $board;
        $d['key'] = $d['key'] ?? 'id';
        $d['when_full'] = $d['when_full'] ?? 'drop_oldest';
        $d['path'] = piratebox_data_dir() . '/' . $d['file'];
        $d['meta'] = $d['path'] . '.meta.json';
        return $d;
    }

    /** Clean visitor text: valid UTF-8, no control or direction-override characters, length cap. */
    function piratebox_board_text($value, int $max, bool $multiline = false): string
    {
        if (!is_string($value)) {
            return '';
        }
        $v = mb_scrub($value, 'UTF-8');
        $v = str_replace(["\r\n", "\r"], "\n", $v);
        // C0 controls except tab/newline, DEL, C1 controls, and the Unicode
        // bidirectional overrides that can make text display reversed.
        $v = (string) preg_replace('/[\x{0000}-\x{0008}\x{000B}\x{000C}\x{000E}-\x{001F}\x{007F}-\x{009F}\x{202A}-\x{202E}\x{2066}-\x{2069}]/u', '', $v);
        $v = $multiline ? (string) preg_replace("/\n{4,}/", "\n\n\n", $v) : (string) preg_replace('/\s*\n\s*/u', ' ', $v);
        return mb_substr(trim($v), 0, $max);
    }

    function piratebox_board_read_file(string $path): array
    {
        $raw = @file_get_contents($path);
        if ($raw === false || trim($raw) === '') {
            return [];
        }
        $d = json_decode($raw, true);
        return is_array($d) ? array_values(array_filter($d, 'is_array')) : [];
    }

    /** All items as stored (hidden ones included), without taking the lock. */
    function piratebox_board_read(string $board): array
    {
        return piratebox_board_read_file(piratebox_board_def($board)['path']);
    }

    /** What visitors may see: hidden items removed, internal fields stripped. */
    function piratebox_board_public(array $items): array
    {
        $out = [];
        foreach ($items as $it) {
            if (!empty($it['hidden'])) {
                continue;
            }
            unset($it['hidden'], $it['nonce']);
            $out[] = $it;
        }
        return $out;
    }

    function piratebox_board_max_id(array $items): int
    {
        $max = -1;
        foreach ($items as $it) {
            if (isset($it['id']) && is_int($it['id']) && $it['id'] > $max) {
                $max = $it['id'];
            }
        }
        return $max;
    }

    /** The ID most recently given out (-1 if none ever), never lower than any stored ID. */
    function piratebox_board_last_id(string $board, ?array $items = null): int
    {
        $d = piratebox_board_def($board);
        $meta = piratebox_board_read_file_assoc($d['meta']);
        $items = $items ?? piratebox_board_read_file($d['path']);
        return max(((int) ($meta['next_id'] ?? 0)) - 1, piratebox_board_max_id($items));
    }

    function piratebox_board_read_file_assoc(string $path): array
    {
        $raw = @file_get_contents($path);
        $d = $raw === false ? null : json_decode($raw, true);
        return is_array($d) ? $d : [];
    }

    function piratebox_board_write_atomic(string $path, string $data): bool
    {
        $tmp = $path . '.tmp.' . getmypid() . '.' . bin2hex(random_bytes(4));
        if (@file_put_contents($tmp, $data) === false) {
            @unlink($tmp);
            return false;
        }
        if (!@rename($tmp, $path)) {
            @unlink($tmp);
            return false;
        }
        return true;
    }

    /**
     * Run $fn(&$items, &$meta) under the board's exclusive lock and write the
     * result. $fn returns an array; ['write' => false] in it skips the write.
     * Returns $fn's array plus 'saved' => bool.
     */
    function piratebox_board_mutate(string $board, callable $fn): array
    {
        $d = piratebox_board_def($board);
        $lock = @fopen($d['path'] . '.lock', 'c');
        if ($lock === false || !flock($lock, LOCK_EX)) {
            return ['saved' => false, 'error' => 'lock'];
        }
        try {
            $raw = @file_get_contents($d['path']);
            $items = [];
            if ($raw !== false && trim($raw) !== '') {
                $decoded = json_decode($raw, true);
                if (is_array($decoded)) {
                    $items = array_values(array_filter($decoded, 'is_array'));
                } else {
                    // Keep the damaged file for the operator; start the board afresh.
                    $aside = $d['path'] . '.corrupt-' . date('Ymd-His');
                    @rename($d['path'], $aside);
                    error_log("PirateBox: {$d['file']} did not decode (" . json_last_error_msg() . "); kept as " . basename($aside));
                }
            }
            $meta = piratebox_board_read_file_assoc($d['meta']);
            $meta['next_id'] = max((int) ($meta['next_id'] ?? 0), piratebox_board_max_id($items) + 1);
            $metaBefore = $meta;

            $result = $fn($items, $meta);
            $result = is_array($result) ? $result : [];
            if (($result['write'] ?? true) === false) {
                return $result + ['saved' => true];
            }
            // Counter first: if power fails between the two writes, an ID is
            // skipped, never reused.
            $ok = true;
            if ($meta !== $metaBefore || !is_file($d['meta'])) {
                $ok = piratebox_board_write_atomic($d['meta'], json_encode($meta, JSON_PRETTY_PRINT));
            }
            $ok = $ok && piratebox_board_write_atomic($d['path'], json_encode(array_values($items), JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE));
            foreach (glob($d['path'] . '.tmp.*') ?: [] as $stale) {
                if (is_file($stale) && time() - (int) filemtime($stale) > 300) {
                    @unlink($stale);
                }
            }
            if (!$ok) {
                error_log("PirateBox: could not save {$d['file']}");
            }
            return $result + ['saved' => $ok];
        } finally {
            flock($lock, LOCK_UN);
            fclose($lock);
        }
    }

    /**
     * Add one item. $fields are already cleaned. $ctx: 'client' (who, for the
     * flood limit), 'nonce' (the form's one-time submission token, kept on
     * the item - never shown - so a resubmission is recognised), 'now',
     * 'build' (fn(array $items): array - more fields, made under the lock,
     * e.g. a code that must be unique).
     * Returns ['ok' => bool, 'error' => null|storage|flood|save, 'retry_after' => s,
     *          'item' => array, 'duplicate' => bool].
     */
    function piratebox_board_post(string $board, array $fields, array $ctx = []): array
    {
        $d = piratebox_board_def($board);
        $now = (int) ($ctx['now'] ?? time());
        $nonce = is_string($ctx['nonce'] ?? null) && preg_match('/^[A-Za-z0-9_-]{8,64}$/', $ctx['nonce']) ? $ctx['nonce'] : null;
        $client = (string) ($ctx['client'] ?? piratebox_flood_client());

        // A resubmitted form (double tap, reload, retry after a lost answer)
        // is answered with the item it already created. Checked again under
        // the lock below, so two copies arriving together still make one.
        $find = static function (array $items) use ($nonce): ?array {
            if ($nonce === null) {
                return null;
            }
            foreach ($items as $it) {
                if (($it['nonce'] ?? null) === $nonce) {
                    return $it;
                }
            }
            return null;
        };
        if (($dup = $find(piratebox_board_read($board))) !== null) {
            return ['ok' => true, 'error' => null, 'duplicate' => true, 'item' => $dup];
        }
        if (piratebox_low_storage(dirname($d['path']))) {
            return ['ok' => false, 'error' => 'storage'];
        }
        $wait = piratebox_flood_hit($board, $client, $d['flood'], $now);
        if ($wait > 0) {
            return ['ok' => false, 'error' => 'flood', 'retry_after' => $wait];
        }
        $r = piratebox_board_mutate($board, static function (array &$items, array &$meta) use ($fields, $now, $d, $nonce, $find, $ctx) {
            if (($dup = $find($items)) !== null) {
                return ['write' => false, 'item' => $dup, 'duplicate' => true];
            }
            if ($d['when_full'] === 'refuse' && count($items) >= $d['cap']) {
                return ['write' => false, 'full' => true];
            }
            if (isset($ctx['build'])) {
                $fields = $fields + ($ctx['build'])($items);
            }
            $item = ['id' => (int) $meta['next_id']] + $fields + ['timestamp' => $now];
            if ($nonce !== null) {
                $item['nonce'] = $nonce;
            }
            $meta['next_id'] = $item['id'] + 1;
            if ($d['order'] === 'asc') {
                $items[] = $item;
                if (count($items) > $d['cap']) {
                    $items = array_slice($items, -$d['cap']);
                }
            } else {
                array_unshift($items, $item);
                if (count($items) > $d['cap']) {
                    $items = array_slice($items, 0, $d['cap']);
                }
            }
            return ['item' => $item];
        });
        if (!empty($r['full'])) {
            return ['ok' => false, 'error' => 'full'];
        }
        if (empty($r['saved'])) {
            return ['ok' => false, 'error' => 'save'];
        }
        return ['ok' => true, 'error' => null, 'duplicate' => !empty($r['duplicate']), 'item' => $r['item']];
    }

    /** Hide (true) or restore (false) one item by its ID (Lost & Found: its code). Returns true if it changed. */
    function piratebox_board_set_hidden(string $board, $id, bool $hidden, ?int $now = null): bool
    {
        $key = piratebox_board_def($board)['key'];
        $r = piratebox_board_mutate($board, static function (array &$items) use ($id, $hidden, $now, $key) {
            foreach ($items as &$it) {
                if (($it[$key] ?? null) === $id) {
                    if ($hidden === !empty($it['hidden'])) {
                        return ['write' => false, 'changed' => false];
                    }
                    if ($hidden) {
                        $it['hidden'] = $now ?? time();
                    } else {
                        unset($it['hidden']);
                    }
                    return ['changed' => true];
                }
            }
            unset($it);
            return ['write' => false, 'changed' => false];
        });
        return !empty($r['changed']) && !empty($r['saved']);
    }

    /** Delete one item for good, by its ID (Lost & Found: its code). Returns true if it was there. */
    function piratebox_board_delete(string $board, $id): bool
    {
        $key = piratebox_board_def($board)['key'];
        $r = piratebox_board_mutate($board, static function (array &$items) use ($id, $key) {
            $before = count($items);
            $items = array_values(array_filter($items, static fn($it) => ($it[$key] ?? null) !== $id));
            return count($items) < $before ? ['changed' => true] : ['write' => false, 'changed' => false];
        });
        return !empty($r['changed']) && !empty($r['saved']);
    }

    /** Change one item with $fn(array &$item) under the lock. Returns true if it was found and saved. */
    function piratebox_board_update(string $board, $id, callable $fn): bool
    {
        $key = piratebox_board_def($board)['key'];
        $r = piratebox_board_mutate($board, static function (array &$items) use ($id, $key, $fn) {
            foreach ($items as &$it) {
                if (($it[$key] ?? null) === $id) {
                    $fn($it);
                    return ['changed' => true];
                }
            }
            unset($it);
            return ['write' => false, 'changed' => false];
        });
        return !empty($r['changed']) && !empty($r['saved']);
    }

    /** Empty the board. The ID counter is kept, so open pages and badges keep working. */
    function piratebox_board_clear(string $board): bool
    {
        $r = piratebox_board_mutate($board, static function (array &$items) {
            $items = [];
            return [];
        });
        return !empty($r['saved']);
    }

    /** For badges: per board, the last ID given out and the IDs visitors can see. */
    function piratebox_board_counts(array $boards = ['chat', 'logbook', 'bulletin']): array
    {
        $out = [];
        foreach ($boards as $b) {
            $items = piratebox_board_read($b);
            $out[$b] = ['last' => piratebox_board_last_id($b, $items),
                        'ids' => array_map(static fn($it) => (int) $it['id'], array_filter(piratebox_board_public($items), static fn($it) => isset($it['id'])))];
            $out[$b]['ids'] = array_values($out[$b]['ids']);
        }
        return $out;
    }
}
