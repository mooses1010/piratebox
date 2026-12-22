<?php
declare(strict_types=1);
require_once __DIR__ . '/../includes/board.php';
require_once __DIR__ . '/../includes/forms.php';
require_once __DIR__ . '/../includes/fieldtools_time.php';

// Community Bulletin Board (Stage 22).
//
// Deliberately modeled on messages.php's Logbook - same JSON flat-file
// store, same flock()-based atomic write, same CSRF token, same
// server-side length caps, same stale-tmp cleanup, same "newest first,
// capped list" retention. The only real difference is one extra field
// (category) and a slightly larger cap (200 vs the Logbook's 100),
// since this is meant to carry more operationally useful traffic during
// an actual emergency - road closures, "meeting point is X", "need
// water at address Y" - not just casual messages.
//
// This is a COMMUNITY board, not a pre-moderated one: anyone on the
// network can post, same as Chat/Logbook. Since 2026-12-21 the operator
// can hide, restore or delete single posts (admin/community.php) as well
// as clear the board; storage is the shared includes/board.php. Categories are a
// plain client-supplied string validated against a fixed allowlist
// server-side (never trusted freeform), used only to color/group the
// post - they carry no other behavior (no routing, no notification, no
// priority queue).

$CATEGORIES = [
    'announcement' => 'Announcement',
    'info'         => 'Info / Update',
    'need-help'    => 'Need Help',
    'offering-help' => 'Offering Help',
];

// Used by javascript to fetch json data using ?fetch=1 (no session needed).
if (isset($_GET['fetch'])) {
    header('Content-Type: application/json');
    header('Cache-Control: no-store');
    $out = [];
    foreach (piratebox_board_public(piratebox_board_read('bulletin')) as $p) {
        $out[] = $p + ['time' => piratebox_local_time_text((int) ($p['timestamp'] ?? 0))];
    }
    echo json_encode($out);
    exit;
}

piratebox_form_session();
$postError = null;

if ($_SERVER['REQUEST_METHOD'] === 'POST' && isset($_POST['message'], $_POST['name'])) {
    $name = piratebox_board_text($_POST['name'], 32);
    $content = piratebox_board_text($_POST['message'], 2000, true);
    $category = is_string($_POST['category'] ?? null) && isset($CATEGORIES[$_POST['category']]) ? $_POST['category'] : 'info';

    if (!piratebox_form_csrf_ok()) {
        http_response_code(403);
        $postError = piratebox_form_expired_message();
    } elseif ($content !== '') {
        $r = piratebox_board_post('bulletin', ['name' => $name === '' ? 'Anonymous' : $name, 'category' => $category, 'message' => $content],
            ['nonce' => $_POST['nonce'] ?? null]);
        if ($r['ok']) {
            header('Location: bulletin.php');
            exit;
        }
        http_response_code($r['error'] === 'flood' ? 429 : ($r['error'] === 'storage' ? 507 : 500));
        if ($r['error'] === 'flood') {
            header('Retry-After: ' . (int) $r['retry_after']);
        }
        $postError = piratebox_form_error_message($r, 'post');
    }
}
$posts = piratebox_board_public(piratebox_board_read('bulletin'));
$nonce = piratebox_form_nonce();
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Bulletin Board</title>
    <link rel="stylesheet" href="assets/styles.css">
    <script src="assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../includes/navbar.php'; ?>
    <h1>Community Bulletin Board</h1>
    <p class="muted" style="text-align:center;">Announcements, local info, and requests/offers of help - visible to anyone connected to this PirateBox. Posts aren't private. The operator can hide or remove posts.</p>

    <?php if ($postError !== null): ?>
        <p class="form-notice form-notice-bad" role="alert"><?= htmlspecialchars($postError) ?></p>
    <?php endif; ?>

    <form id="bulletin-form" action="bulletin.php" method="post" data-submit-once>
        <?= piratebox_form_hidden($nonce) ?>
        <label>Name:
            <input type="text" name="name" placeholder="Anonymous" maxlength="32" value="<?= $postError !== null ? htmlspecialchars(piratebox_form_old('name')) : '' ?>">
        </label>
        <label>Category:
            <select name="category">
                <?php $selectedCat = $postError !== null ? piratebox_form_old('category') : 'info'; ?>
                <?php foreach ($CATEGORIES as $key => $label): ?>
                    <option value="<?= htmlspecialchars($key) ?>"<?= $key === $selectedCat ? ' selected' : '' ?>><?= htmlspecialchars($label) ?></option>
                <?php endforeach; ?>
            </select>
        </label>
        <label>Message:
            <textarea name="message" required rows="3" placeholder="What do you want the network to know?" maxlength="2000"><?= $postError !== null ? htmlspecialchars(piratebox_form_old('message')) : '' ?></textarea>
        </label>
        <button type="submit">Post to Bulletin Board</button>
        <div class="char-counter">
            <span id="char-count">0 / 2000</span>
        </div>
    </form>

    <div class="message-container">
        <?php if (empty($posts)): ?>
            <p class="empty-state">No bulletin posts yet. Be the first!</p>
        <?php else: ?>
            <?php foreach ($posts as $post): ?>
                <?php $catKey = isset($CATEGORIES[$post['category'] ?? '']) ? $post['category'] : 'info'; $cat = $CATEGORIES[$catKey]; ?>
                <div class="message-card">
                    <div class="message-header">
                        <span class="message-name">
                            <?= htmlspecialchars((string) ($post['name'] ?? '')) ?>
                            <span class="bulletin-category bulletin-category-<?= htmlspecialchars($catKey) ?>"><?= htmlspecialchars($cat) ?></span>
                        </span>
                        <?= piratebox_local_time_html((int) ($post['timestamp'] ?? 0), 'message-time') ?>
                    </div>
                    <div class="message-body"><?= htmlspecialchars((string) ($post['message'] ?? '')) ?></div>
                </div>
            <?php endforeach; ?>
        <?php endif; ?>
    </div>

    <?php require_once __DIR__ . '/../includes/footer.php'; ?>
</body>

</html>
