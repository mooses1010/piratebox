<?php
declare(strict_types=1);
// Chat (data/chat.json, oldest first). Storage, IDs, flood limits and
// moderation: includes/board.php; forms and expired sessions:
// includes/forms.php; the live page: assets/community.js.
require_once __DIR__ . '/../includes/board.php';
require_once __DIR__ . '/../includes/forms.php';
require_once __DIR__ . '/../includes/fieldtools_time.php';

function piratebox_chat_view(array $m): array
{
    return $m + ['time' => piratebox_local_time_text((int) ($m['timestamp'] ?? 0))];
}

// Polled by the open chat page every second or two (no session needed). The
// ETag lets an unchanged chat answer "304 Not Modified" with no body.
if (isset($_GET['fetch'])) {
    $body = json_encode(array_map('piratebox_chat_view', piratebox_board_public(piratebox_board_read('chat'))));
    $etag = '"' . substr(md5($body), 0, 16) . '"';
    header('Content-Type: application/json');
    header('Cache-Control: no-cache');
    header('ETag: ' . $etag);
    if (trim((string) ($_SERVER['HTTP_IF_NONE_MATCH'] ?? '')) === $etag) {
        http_response_code(304);
        exit;
    }
    echo $body;
    exit;
}

piratebox_form_session();
$postError = null;
$wantsJson = piratebox_form_wants_json();

if ($_SERVER['REQUEST_METHOD'] === 'POST' && isset($_POST['message'], $_POST['name'])) {
    // Same caps as the form's maxlength (32 / 2000). Text is stored as typed
    // and escaped wherever it is shown.
    $name = piratebox_board_text($_POST['name'], 32);
    $message = piratebox_board_text($_POST['message'], 2000);

    if (!piratebox_form_csrf_ok()) {
        if ($wantsJson) {
            // The page retries once with this token and the same nonce.
            piratebox_form_json(403, ['ok' => false, 'error' => 'expired', 'csrf_token' => piratebox_form_session(),
                'message' => 'Your session had expired. Reconnecting...']);
            exit;
        }
        http_response_code(403);
        $postError = piratebox_form_expired_message();
    } elseif ($message !== '') {
        $r = piratebox_board_post('chat', ['name' => $name === '' ? 'Anonymous' : $name, 'message' => $message],
            ['nonce' => $_POST['nonce'] ?? null]);
        $status = $r['ok'] ? 200 : ($r['error'] === 'flood' ? 429 : ($r['error'] === 'storage' ? 507 : 500));
        if (!$r['ok'] && $r['error'] === 'flood') {
            header('Retry-After: ' . (int) $r['retry_after']);
        }
        if ($wantsJson) {
            piratebox_form_json($status, $r['ok']
                ? ['ok' => true, 'duplicate' => $r['duplicate'], 'item' => piratebox_chat_view(piratebox_board_public([$r['item']])[0] ?? $r['item'])]
                : ['ok' => false, 'error' => $r['error'], 'retry_after' => $r['retry_after'] ?? null,
                   'message' => piratebox_form_error_message($r, 'message')]);
            exit;
        }
        if ($r['ok']) {
            header('Location: chat.php');
            exit;
        }
        http_response_code($status);
        $postError = piratebox_form_error_message($r, 'message');
    } elseif ($wantsJson) {
        piratebox_form_json(400, ['ok' => false, 'error' => 'empty', 'message' => 'Type a message first.']);
        exit;
    }
}
$chat = piratebox_board_public(piratebox_board_read('chat'));
$nonce = piratebox_form_nonce();
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Live Chat</title>
    <link rel="stylesheet" href="assets/styles.css">
    <script src="assets/scripts.js"></script>
</head>

<body class="chat-page">
    <?php require_once __DIR__ . '/../includes/navbar.php'; ?>
    <h1>Chat</h1>
    <?php if ($postError !== null): ?>
        <p class="form-notice form-notice-bad" role="alert"><?= htmlspecialchars($postError) ?></p>
    <?php endif; ?>
    <p id="chat-post-error" class="form-notice form-notice-bad" role="alert" hidden></p>
    <ul id="chat" aria-live="polite" data-last-message-id="<?= (int) piratebox_board_max_id($chat) ?>">
        <?php if (empty($chat)): ?>
            <li class="muted empty-state" style="text-align:center;">No messages yet - say hello!</li>
        <?php endif; ?>
        <?php foreach ($chat as $msg): ?>
            <li data-id="<?= (int) ($msg['id'] ?? -1) ?>">
                <small>
                    <span class="chat-name"><?= htmlspecialchars((string) ($msg['name'] ?? '')) ?></span> (<?= piratebox_local_time_html((int) ($msg['timestamp'] ?? 0), 'chat-timestamp') ?>):
                </small>
                <span class="chat-text"><?= htmlspecialchars((string) ($msg['message'] ?? '')) ?></span>
            </li>
        <?php endforeach; ?>
    </ul>

    <form id="chat-form" method="post" action="chat.php" data-submit-once>
        <?= piratebox_form_hidden($nonce) ?>
        <div class="input-group">
            <label class="visually-hidden" for="chat-name">Your name (optional)</label>
            <input type="text" id="chat-name" name="name" autocomplete="nickname" placeholder="Anonymous" maxlength="32" value="<?= $postError !== null ? htmlspecialchars(piratebox_form_old('name')) : '' ?>">
            <label class="visually-hidden" for="chat-message">Message</label>
            <input type="text" id="chat-message" name="message" enterkeyhint="send" placeholder="Message" maxlength="2000" autofocus value="<?= $postError !== null ? htmlspecialchars(piratebox_form_old('message')) : '' ?>">
            <button type="submit">Send</button>
        </div>
        <div class="char-counter">
            <span id="char-count">0 / 2000</span>
        </div>
    </form>

</body>

</html>