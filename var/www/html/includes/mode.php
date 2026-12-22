<?php

declare(strict_types=1);

// PirateBox Normal/Emergency presentation mode - centralized state read.
//
// This is the ONLY place in the app that knows where mode state lives or
// how to interpret it. Every page that needs to know the current mode calls
// piratebox_get_mode() rather than touching PIRATEBOX_MODE_STATE_FILE
// directly, so the storage mechanism can change later (e.g. once a real
// GPIO daemon exists) without touching page code.
//
// Design (see docs/OPERATIONAL-DECISIONS.md, "Emergency Mode software
// foundation" for the full rationale):
//   - State lives in ONE plain-text file containing exactly the word
//     "normal" or "emergency" - nothing else, no JSON, no database.
//   - The file lives on tmpfs (/tmp/piratebox/mode). Since 2026-12-21
//     (docs/EMERGENCY-MODE.md) set_piratebox_mode.sh also saves the choice
//     on the SD card and piratebox-mode-restore.service puts it back at
//     every start, so the mode survives restarts and power loss. Until that
//     is installed, a fresh boot starts with no file, i.e. Normal.
//   - /tmp is already inside php.ini's open_basedir on this system, so
//     reading this file requires zero PHP security-restriction change.
//   - PHP/the web tier NEVER writes this file - only set_piratebox_mode.sh
//     does (root: the operator over SSH, the boot restore, later the switch
//     daemon). The admin page (HTTPS or the SSH tunnel only, signed in) may
//     leave a one-line REQUEST in data/mode-request/; a root service checks
//     it strictly and applies it with that same script
//     (piratebox_mode_request() below). Visitors have no way to it.
//   - ANY failure mode - missing file, empty file, unreadable file,
//     unexpected content - resolves to 'normal'. This function must never
//     throw and must never return anything other than the two literal
//     strings 'normal' or 'emergency'.

// Tests (command line and PHP's test server only, never php-fpm) move these
// under PIRATEBOX_MODE_TEST_ROOT, the same variable set_piratebox_mode.sh honours.
define('PIRATEBOX_MODE_ROOT', in_array(PHP_SAPI, ['cli', 'cli-server'], true) && is_string(getenv('PIRATEBOX_MODE_TEST_ROOT')) ? rtrim((string) getenv('PIRATEBOX_MODE_TEST_ROOT'), '/') : '');
define('PIRATEBOX_MODE_STATE_FILE', PIRATEBOX_MODE_ROOT . '/tmp/piratebox/mode');
define('PIRATEBOX_MODE_STATE_JSON', PIRATEBOX_MODE_ROOT . '/tmp/piratebox/mode-state.json');
define('PIRATEBOX_MODE_INBOX', PIRATEBOX_MODE_ROOT !== '' ? PIRATEBOX_MODE_ROOT . '/var/www/html/data/mode-request' : dirname(__DIR__) . '/data/mode-request');
define('PIRATEBOX_MODE_NORMAL', 'normal');
define('PIRATEBOX_MODE_EMERGENCY', 'emergency');

if (!function_exists('piratebox_get_mode')) {
    function piratebox_get_mode(): string
    {
        $raw = @file_get_contents(PIRATEBOX_MODE_STATE_FILE);
        if ($raw === false) {
            return PIRATEBOX_MODE_NORMAL;
        }

        $value = strtolower(trim($raw));
        if ($value === PIRATEBOX_MODE_EMERGENCY) {
            return PIRATEBOX_MODE_EMERGENCY;
        }

        // Anything else - 'normal' itself, empty, garbage, a stray newline
        // soup, whatever - is treated as Normal. Normal is the only safe
        // default; there is no third "unknown" mode exposed to pages.
        return PIRATEBOX_MODE_NORMAL;
    }
}

if (!function_exists('piratebox_mode_state')) {
    /**
     * What set_piratebox_mode.sh last reported: ['mode', 'source', 'changed_at',
     * 'saved', 'request' => ['id', 'result', 'at']]. null when the saving
     * version is not installed (then the mode does not survive a restart).
     */
    function piratebox_mode_state(): ?array
    {
        $raw = @file_get_contents(PIRATEBOX_MODE_STATE_JSON, false, null, 0, 4096);
        $d = is_string($raw) ? json_decode($raw, true) : null;
        return is_array($d) && in_array($d['mode'] ?? null, [PIRATEBOX_MODE_NORMAL, PIRATEBOX_MODE_EMERGENCY], true) ? $d : null;
    }

    /** True when the admin request route is installed (the inbox exists). */
    function piratebox_mode_requests_available(): bool
    {
        return @is_dir(PIRATEBOX_MODE_INBOX) && @is_writable(PIRATEBOX_MODE_INBOX);
    }

    /**
     * Ask for a mode change. Only the admin page calls this, after checking
     * sign-in, the secure channel, CSRF and the confirmation box.
     * Returns ['ok' => bool, 'id' => ?string, 'error' => ?string].
     */
    function piratebox_mode_request(string $mode, ?int $now = null): array
    {
        if (!in_array($mode, [PIRATEBOX_MODE_NORMAL, PIRATEBOX_MODE_EMERGENCY], true)) {
            return ['ok' => false, 'id' => null, 'error' => 'invalid'];
        }
        if (!piratebox_mode_requests_available()) {
            return ['ok' => false, 'id' => null, 'error' => 'not_installed'];
        }
        $id = bin2hex(random_bytes(8));
        $line = $mode . ' ' . ($now ?? time()) . ' ' . $id . "\n";
        $tmp = PIRATEBOX_MODE_INBOX . "/.$id.tmp";
        // Hidden temp name first, then rename: the root service never sees half a request.
        $ok = @file_put_contents($tmp, $line) === strlen($line) && @rename($tmp, PIRATEBOX_MODE_INBOX . "/$id");
        if (!$ok) {
            @unlink($tmp);
            return ['ok' => false, 'id' => null, 'error' => 'write'];
        }
        return ['ok' => true, 'id' => $id, 'error' => null];
    }

    /**
     * Wait (briefly) for request $id: 'applied', 'expired', or 'pending'
     * (the service did not answer in time - it is probably not running).
     */
    function piratebox_mode_wait(string $id, float $timeout = 4.0): string
    {
        $end = microtime(true) + $timeout;
        do {
            $st = piratebox_mode_state();
            if (($st['request']['id'] ?? null) === $id) {
                return ($st['request']['result'] ?? '') === 'applied' ? 'applied' : 'expired';
            }
            usleep(150000);
        } while (microtime(true) < $end);
        return 'pending';
    }
}
