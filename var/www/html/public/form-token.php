<?php
declare(strict_types=1);
// A fresh CSRF token for the page's own script (2026-12-21,
// docs/COMMUNITY-BOARDS.md "Forms"): asked for just before a large upload, so
// a page left open past the 24-minute session lifetime does not send 100 MiB
// only to be refused. Another site cannot read this answer (no CORS), and the
// header check keeps it from being loaded as a plain script.
require_once __DIR__ . '/../includes/forms.php';

if (($_SERVER['HTTP_X_REQUESTED_WITH'] ?? '') !== 'fetch') {
    http_response_code(400);
    exit;
}
piratebox_form_json(200, ['csrf_token' => piratebox_form_session()]);
