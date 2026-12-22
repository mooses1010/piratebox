<?php
declare(strict_types=1);
// Logbook (data/messages.json, newest first). Storage, IDs, flood limits and
// moderation: includes/board.php; forms and expired sessions: includes/forms.php.
require_once __DIR__ . '/../includes/board.php';
require_once __DIR__ . '/../includes/forms.php';
require_once __DIR__ . '/../includes/fieldtools_time.php';

// Used by javascript to fetch json data using ?fetch=1 (no session needed).
if (isset($_GET['fetch'])) {
    header('Content-Type: application/json');
    header('Cache-Control: no-store');
    $out = [];
    foreach (piratebox_board_public(piratebox_board_read('logbook')) as $m) {
        $out[] = $m + ['time' => piratebox_local_time_text((int) ($m['timestamp'] ?? 0))];
    }
    echo json_encode($out);
    exit;
}

piratebox_form_session();
$postError = null;

if ($_SERVER['REQUEST_METHOD'] === 'POST' && isset($_POST['message'], $_POST['name'])) {
    // Same caps as the form's maxlength (32 / 2000), which any raw POST can
    // ignore. Text is stored as typed ("I <3 you" stays whole) and escaped
    // wherever it is shown.
    $name = piratebox_board_text($_POST['name'], 32);
    $content = piratebox_board_text($_POST['message'], 2000, true);
    // A blank submission (nothing in either field) makes no entry, as before;
    // check that before the empty name becomes "Anonymous".
    $hasEntry = ($name !== '' || $content !== '');

    if (!piratebox_form_csrf_ok()) {
        http_response_code(403);
        $postError = piratebox_form_expired_message();
    } elseif ($hasEntry) {
        $r = piratebox_board_post('logbook', ['name' => $name === '' ? 'Anonymous' : $name, 'message' => $content],
            ['nonce' => $_POST['nonce'] ?? null]);
        if ($r['ok']) {
            // Redirect to avoid resubmission
            header('Location: messages.php');
            exit;
        }
        http_response_code($r['error'] === 'flood' ? 429 : ($r['error'] === 'storage' ? 507 : 500));
        if ($r['error'] === 'flood') {
            header('Retry-After: ' . (int) $r['retry_after']);
        }
        $postError = piratebox_form_error_message($r, 'entry');
    }
}
$messages = piratebox_board_public(piratebox_board_read('logbook'));
$nonce = piratebox_form_nonce();
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Logbook</title>
    <link rel="stylesheet" href="assets/styles.css">
    <script src="assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../includes/navbar.php'; ?>
    <h1>Logbook</h1>
    <p class="muted" style="text-align:center;">Sign the PirateBox logbook - leave your name or handle, a short note, or simply mark that you were here.</p>

    <?php if ($postError !== null): ?>
        <p class="form-notice form-notice-bad" role="alert"><?= htmlspecialchars($postError) ?></p>
    <?php endif; ?>

    <form id="message-form" action="messages.php" method="post" data-submit-once>
        <?= piratebox_form_hidden($nonce) ?>
        <label>Name / handle / callsign:
            <input type="text" name="name" placeholder="Anonymous" maxlength="32" value="<?= $postError !== null ? htmlspecialchars(piratebox_form_old('name')) : '' ?>">
        </label>
        <label>Message (optional):
            <textarea name="message" rows="3" placeholder="Optional - add a note, or leave blank to just sign in" maxlength="2000"><?= $postError !== null ? htmlspecialchars(piratebox_form_old('message')) : '' ?></textarea>
        </label>
        <button type="submit">Sign Logbook</button>
        <div class="char-counter">
            <span id="char-count">0 / 2000</span>
        </div>
    </form>

    <div class="message-container">
        <?php if (empty($messages)): ?>
            <p class="empty-state">No entries yet. Be the first to sign in!</p>
        <?php else: ?>
            <?php foreach ($messages as $msg): ?>
                <div class="message-card">
                    <div class="message-header">
                        <span class="message-name"><?= htmlspecialchars((string) ($msg['name'] ?? '')) ?></span>
                        <?= piratebox_local_time_html((int) ($msg['timestamp'] ?? 0), 'message-time') ?>
                    </div>
                    <?php if (($msg['message'] ?? '') !== ''): ?>
                        <div class="message-body"><?= htmlspecialchars((string) $msg['message']) ?></div>
                    <?php endif; ?>
                </div>
            <?php endforeach; ?>
        <?php endif; ?>
    </div>

    <?php require_once __DIR__ . '/../includes/footer.php'; ?>
</body>

</html>