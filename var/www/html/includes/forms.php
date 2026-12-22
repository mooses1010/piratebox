<?php

declare(strict_types=1);

// Visitor forms: CSRF, one-time submission tokens and what happens when a
// session has expired (2026-12-21, docs/COMMUNITY-BOARDS.md "Forms").
//
// A visitor's session cookie outlives the server-side session (PHP forgets
// it after 24 idle minutes), so a page left open over lunch used to answer
// "Invalid CSRF token." and lose the message. Now:
//   - plain forms are shown again with the visitor's text still in them, a
//     fresh token and a sentence saying "press the button again";
//   - script requests (chat) get JSON {error: "expired", csrf_token: ...}
//     and the page retries once on its own.
// Every form also carries a one-time "nonce": sending the same form twice
// (double tap, reload, the retry above after an answer was lost) creates the
// entry only once (includes/board.php).

if (!function_exists('piratebox_form_session')) {
    /** Start the session (if not yet) and make sure it has a CSRF token. */
    function piratebox_form_session(): string
    {
        if (session_status() === PHP_SESSION_NONE && PHP_SAPI !== 'cli') {
            session_start();
        }
        if (empty($_SESSION['csrf_token']) || !is_string($_SESSION['csrf_token'])) {
            $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
        }
        return $_SESSION['csrf_token'];
    }

    function piratebox_form_csrf_ok(): bool
    {
        $sent = $_POST['csrf_token'] ?? '';
        return is_string($sent) && $sent !== '' && hash_equals((string) ($_SESSION['csrf_token'] ?? ''), $sent);
    }

    /** The submission token for the form about to be shown: the posted one when the form is shown again. */
    function piratebox_form_nonce(): string
    {
        $sent = $_POST['nonce'] ?? '';
        if (is_string($sent) && preg_match('/^[A-Za-z0-9_-]{8,64}$/', $sent)) {
            return $sent;
        }
        return piratebox_form_nonce_new();
    }

    /** A new submission token, ignoring any posted one (a second form on the same page). */
    function piratebox_form_nonce_new(): string
    {
        return rtrim(strtr(base64_encode(random_bytes(12)), '+/', '-_'), '=');
    }

    function piratebox_form_hidden(string $nonce): string
    {
        return '<input type="hidden" name="csrf_token" value="' . htmlspecialchars(piratebox_form_session(), ENT_QUOTES) . '">'
            . '<input type="hidden" name="nonce" value="' . htmlspecialchars($nonce, ENT_QUOTES) . '">';
    }

    /** The posted value of a field, for showing a form again after a problem. */
    function piratebox_form_old(string $field): string
    {
        $v = $_POST[$field] ?? '';
        return is_string($v) ? $v : '';
    }

    function piratebox_form_expired_message(): string
    {
        return 'This page was open for a long time, so its security check had run out and nothing was saved yet. '
            . 'Your text is still here - check it and press the button again.';
    }

    /** Visitor wording for a board's refusal from piratebox_board_post(). */
    function piratebox_form_error_message(array $r, string $what = 'message'): string
    {
        switch ($r['error'] ?? '') {
            case 'storage':
                return "There is not enough free storage space to save this $what right now. Your text is still here; please try again later, or let the PirateBox operator know storage is running low.";
            case 'full':
                return "The message box is full right now, so this $what could not be saved. Your text is still here; please try again later.";
            case 'flood':
                $s = max(1, (int) ($r['retry_after'] ?? 1));
                $wait = $s < 90 ? "$s seconds" : (string) ceil($s / 60) . ' minutes';
                return "That is a lot of posts in a short time. Your text is still here - please wait about $wait and press the button again.";
            default:
                return "Your $what could not be saved just now. Your text is still here; please try again.";
        }
    }

    /** True for requests made by the page's own script (fetch/XHR), which want JSON back. */
    function piratebox_form_wants_json(): bool
    {
        return ($_SERVER['HTTP_X_REQUESTED_WITH'] ?? '') === 'fetch'
            || str_contains((string) ($_SERVER['HTTP_ACCEPT'] ?? ''), 'application/json');
    }

    function piratebox_form_json(int $status, array $body): void
    {
        http_response_code($status);
        header('Content-Type: application/json');
        header('Cache-Control: no-store');
        echo json_encode($body);
    }
}
