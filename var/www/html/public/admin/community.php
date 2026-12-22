<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Community moderation (2026-12-21, docs/COMMUNITY-BOARDS.md "Moderation"):
// one board at a time - Chat, Logbook, Bulletin, Lost & Found, shared files.
// Hide takes an entry off the public pages at once and can be undone;
// Restore brings it back exactly as it was; Delete for good is only offered
// for something already hidden, so nothing is lost to a single slip. Clearing
// a whole board stays on the admin home page (Destructive maintenance).

require_once __DIR__ . '/../../includes/board.php';
require_once __DIR__ . '/../../includes/forms.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
require_once __DIR__ . '/../../includes/helpers.php';
require_once __DIR__ . '/../../includes/uploads_moderation.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
piratebox_form_session();

$VIEWS = [
    'chat' => 'Chat',
    'logbook' => 'Logbook',
    'bulletin' => 'Bulletin board',
    'found' => 'Lost & Found',
    'files' => 'Shared files',
];
$view = is_string($_GET['board'] ?? null) && isset($VIEWS[$_GET['board']]) ? $_GET['board'] : 'chat';
$h = static fn($v): string => htmlspecialchars((string) $v, ENT_QUOTES);

// Result of the last action, shown once (post/redirect/get).
$result = $_SESSION['community_result'] ?? null;
unset($_SESSION['community_result']);

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $do = is_string($_POST['do'] ?? null) ? $_POST['do'] : '';
    $ref = $_POST['ref'] ?? '';
    $board = is_string($_POST['board'] ?? null) && isset($VIEWS[$_POST['board']]) ? $_POST['board'] : $view;
    $r = null;
    if (!piratebox_form_csrf_ok()) {
        // Admin page open past the session lifetime: say so, change nothing.
        $r = ['ok' => false, 'msg' => 'This page had been open a long time, so its security check had run out. Nothing was changed - press the button again.'];
    } elseif ($board === 'files') {
        $name = is_string($ref) ? $ref : '';
        if ($do === 'hide') {
            $got = piratebox_uploads_hide($name);
            $r = $got !== null
                ? ['ok' => true, 'msg' => "Hidden: $got. It can no longer be seen or downloaded.", 'undo' => ['restore', $got]]
                : ['ok' => false, 'msg' => 'That file could not be hidden (it may already be gone).'];
        } elseif ($do === 'restore') {
            $got = piratebox_uploads_restore($name);
            $r = $got !== null
                ? ['ok' => true, 'msg' => "Restored: $got is shared again" . ($got !== $name ? ' (renamed, because a file named ' . $name . ' had been shared meanwhile)' : '') . '.', 'undo' => ['hide', $got]]
                : ['ok' => false, 'msg' => 'That file could not be restored.'];
        } elseif ($do === 'delete' && !empty($_POST['confirm'])) {
            $r = piratebox_uploads_delete_hidden($name)
                ? ['ok' => true, 'msg' => "Deleted for good: $name."]
                : ['ok' => false, 'msg' => 'That file could not be deleted (only hidden files can be).'];
        }
    } else {
        $key = piratebox_board_def($board)['key'];
        $id = $key === 'id' ? (is_numeric($ref) ? (int) $ref : null) : (is_string($ref) ? $ref : null);
        $label = $key === 'id' ? "#$ref" : (string) $ref;
        if ($id === null) {
            $r = ['ok' => false, 'msg' => 'Unknown entry.'];
        } elseif ($do === 'hide') {
            $r = piratebox_board_set_hidden($board, $id, true)
                ? ['ok' => true, 'msg' => "Hidden: entry $label. Visitors no longer see it; open pages drop it within seconds.", 'undo' => ['restore', $id]]
                : ['ok' => false, 'msg' => "Entry $label was not changed (already hidden, or gone)."];
        } elseif ($do === 'restore') {
            $r = piratebox_board_set_hidden($board, $id, false)
                ? ['ok' => true, 'msg' => "Restored: entry $label is visible again.", 'undo' => ['hide', $id]]
                : ['ok' => false, 'msg' => "Entry $label was not changed (already visible, or gone)."];
        } elseif ($do === 'delete' && !empty($_POST['confirm'])) {
            $item = null;
            foreach (piratebox_board_read($board) as $it) {
                if (($it[$key] ?? null) === $id) {
                    $item = $it;
                }
            }
            $r = $item !== null && !empty($item['hidden']) && piratebox_board_delete($board, $id)
                ? ['ok' => true, 'msg' => "Deleted for good: entry $label."]
                : ['ok' => false, 'msg' => "Entry $label could not be deleted (only hidden entries can be)."];
        }
    }
    $_SESSION['community_result'] = ($r ?? ['ok' => false, 'msg' => 'Nothing was done.']) + ['board' => $board];
    header('Location: /admin/community.php?board=' . rawurlencode($board), true, 303);
    exit;
}

// What to list. Hidden entries are listed too, marked, newest first.
$rows = [];
$hiddenCount = 0;
if ($view === 'files') {
    foreach (piratebox_uploads_list(piratebox_uploads_dir()) as $f) {
        $rows[] = ['ref' => $f['name'], 'hidden' => false, 'title' => $f['name'], 'text' => piratebox_fmt_bytes((int) $f['size']), 'ts' => $f['uploaded']];
    }
    foreach (piratebox_uploads_list(piratebox_uploads_hidden_dir()) as $f) {
        $rows[] = ['ref' => $f['name'], 'hidden' => true, 'title' => $f['name'], 'text' => piratebox_fmt_bytes((int) $f['size']), 'ts' => $f['uploaded']];
        $hiddenCount++;
    }
    usort($rows, static fn($a, $b) => $b['ts'] <=> $a['ts']);
} else {
    $def = piratebox_board_def($view);
    $items = piratebox_board_read($view);
    if ($def['order'] === 'asc') {
        $items = array_reverse($items);
    }
    foreach ($items as $it) {
        $hidden = !empty($it['hidden']);
        $hiddenCount += $hidden ? 1 : 0;
        if ($view === 'found') {
            $title = ($it['code'] ?? '?') . (($it['status'] ?? 'new') === 'replied' ? ' (replied)' : ' (new)');
            $text = (string) ($it['message'] ?? '') . (!empty($it['contact']) ? "\nContact: " . $it['contact'] : '');
            $ts = (int) ($it['submitted_at_unix'] ?? $it['timestamp'] ?? 0);
            $ref = (string) ($it['code'] ?? '');
        } else {
            $title = (string) ($it['name'] ?? '') . ($view === 'bulletin' ? ' - ' . ($it['category'] ?? 'info') : '') . ' #' . (int) ($it['id'] ?? 0);
            $text = (string) ($it['message'] ?? '');
            $ts = (int) ($it['timestamp'] ?? 0);
            $ref = (string) (int) ($it['id'] ?? -1);
        }
        $rows[] = ['ref' => $ref, 'hidden' => $hidden, 'title' => $title, 'text' => $text, 'ts' => $ts];
    }
}
$csrf = piratebox_form_session();
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Community moderation - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="radio-page">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; Community moderation</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/community.php'); ?>
        <h1>Community moderation <span class="section-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <p class="muted">Hide takes an entry off the public pages at once and can be undone. Restore brings it back exactly as it was. Only hidden entries can be deleted for good. Clearing a whole board is on the <a href="/admin/#maintenance">admin home page</a>.</p>

        <nav class="community-tabs" aria-label="Boards">
            <?php foreach ($VIEWS as $k => $label): ?>
                <a href="/admin/community.php?board=<?= $h($k) ?>"<?= $k === $view ? ' aria-current="page" class="active"' : '' ?>><?= $h($label) ?></a>
            <?php endforeach; ?>
        </nav>

        <?php if ($result !== null): ?>
            <div class="form-notice form-notice-<?= $result['ok'] ? 'good' : 'bad' ?>" role="status">
                <?= $h($result['msg']) ?>
                <?php if (!empty($result['undo']) && ($result['board'] ?? '') === $view): ?>
                    <form method="post" class="inline-form">
                        <input type="hidden" name="csrf_token" value="<?= $h($csrf) ?>">
                        <input type="hidden" name="board" value="<?= $h($view) ?>">
                        <input type="hidden" name="do" value="<?= $h($result['undo'][0]) ?>">
                        <input type="hidden" name="ref" value="<?= $h($result['undo'][1]) ?>">
                        <button type="submit">Undo</button>
                    </form>
                <?php endif; ?>
            </div>
        <?php endif; ?>

        <h2><?= $h($VIEWS[$view]) ?> <span class="section-tag"><?= count($rows) ?> total, <?= $hiddenCount ?> hidden</span></h2>
        <?php if ($rows === []): ?>
            <p class="empty-state">Nothing here.</p>
        <?php else: ?>
            <div class="message-container">
                <?php foreach ($rows as $row): ?>
                    <div class="message-card<?= $row['hidden'] ? ' moderation-hidden' : '' ?>">
                        <div class="message-header">
                            <span class="message-name"><?= $h($row['title']) ?><?= $row['hidden'] ? ' <span class="section-tag">hidden</span>' : '' ?></span>
                            <?= $row['ts'] > 0 ? piratebox_local_time_html($row['ts'], 'message-time') : '' ?>
                        </div>
                        <?php if ($row['text'] !== ''): ?><div class="message-body"><?= $h($row['text']) ?></div><?php endif; ?>
                        <div class="moderation-actions">
                            <form method="post" class="inline-form">
                                <input type="hidden" name="csrf_token" value="<?= $h($csrf) ?>">
                                <input type="hidden" name="board" value="<?= $h($view) ?>">
                                <input type="hidden" name="ref" value="<?= $h($row['ref']) ?>">
                                <input type="hidden" name="do" value="<?= $row['hidden'] ? 'restore' : 'hide' ?>">
                                <button type="submit"><?= $row['hidden'] ? 'Restore' : 'Hide' ?></button>
                            </form>
                            <?php if ($row['hidden']): ?>
                                <form method="post" class="inline-form">
                                    <input type="hidden" name="csrf_token" value="<?= $h($csrf) ?>">
                                    <input type="hidden" name="board" value="<?= $h($view) ?>">
                                    <input type="hidden" name="ref" value="<?= $h($row['ref']) ?>">
                                    <input type="hidden" name="do" value="delete">
                                    <label><input type="checkbox" name="confirm" value="1" required> delete for good</label>
                                    <button type="submit" class="danger-button">Delete</button>
                                </form>
                            <?php endif; ?>
                        </div>
                    </div>
                <?php endforeach; ?>
            </div>
        <?php endif; ?>
    </div>
</body>

</html>
