<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Normal / Emergency Mode for the operator (2026-12-21, docs/EMERGENCY-MODE.md):
// what is in force, whether it is saved for the next start, recent changes,
// and a deliberate switch. Switching needs the secure admin site (HTTPS) or
// the SSH tunnel, the sign-in every admin page has, the page's CSRF token and
// the confirmation box. The page never writes the mode itself: it leaves a
// one-line request that a root service checks and applies with
// set_piratebox_mode.sh, the same program the operator uses over SSH.

require_once __DIR__ . '/../../includes/mode.php';
require_once __DIR__ . '/../../includes/forms.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
piratebox_form_session();
$h = static fn($v): string => htmlspecialchars((string) $v, ENT_QUOTES);
$channel = piratebox_admin_channel();
$secure = in_array($channel, ['encrypted', 'local'], true);

$result = $_SESSION['mode_result'] ?? null;
unset($_SESSION['mode_result']);

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $want = is_string($_POST['mode'] ?? null) ? $_POST['mode'] : '';
    if (!piratebox_form_csrf_ok()) {
        $r = [false, 'This page had been open a long time, so its security check had run out. Nothing was changed - please try again.'];
    } elseif (!$secure) {
        $r = [false, 'The mode can only be changed over the secure admin site (https://) or the SSH tunnel. Nothing was changed.'];
    } elseif (empty($_POST['confirm'])) {
        $r = [false, 'Not confirmed - nothing was changed.'];
    } elseif ($want === piratebox_get_mode()) {
        $r = [true, 'PirateBox is already in ' . ucfirst($want) . ' Mode - nothing to change.'];
    } else {
        $q = piratebox_mode_request($want);
        if (!$q['ok']) {
            $r = [false, $q['error'] === 'not_installed'
                ? 'The mode service is not installed on this PirateBox yet (tools/install_emergency_mode.sh). Over SSH: sudo set_piratebox_mode.sh ' . $want
                : 'The request could not be written - nothing was changed.'];
        } else {
            $state = piratebox_mode_wait($q['id']);
            $r = match ($state) {
                'applied' => [true, ucfirst($want) . ' Mode is now in force on the website, the OLED and the LCD' . (!empty(piratebox_mode_state()['saved']) ? ', and saved for the next start.' : '. WARNING: it could not be saved and will not survive a restart.')],
                'expired' => [false, 'The request arrived too late and was refused - nothing was changed. Please try again.'],
                default => [false, 'No answer from the mode service yet. Reload this page in a moment to see whether the change happened.'],
            };
        }
    }
    $_SESSION['mode_result'] = $r;
    header('Location: /admin/mode.php', true, 303);
    exit;
}

$mode = piratebox_get_mode();
$state = piratebox_mode_state();
$other = $mode === PIRATEBOX_MODE_EMERGENCY ? PIRATEBOX_MODE_NORMAL : PIRATEBOX_MODE_EMERGENCY;
$available = piratebox_mode_requests_available();
$SOURCES = ['operator' => 'the operator (SSH)', 'admin' => 'this admin page', 'switch' => 'the physical switch', 'install' => 'the installer (kept as it was)', 'unknown' => 'unknown'];

// Recent changes, newest first, from the Stats log.
$changes = [];
$raw = @file_get_contents(dirname(__DIR__, 2) . '/data/mode-transitions.log');
foreach (array_reverse(explode("\n", is_string($raw) ? trim($raw) : '')) as $line) {
    if (preg_match('/^(\d+)\s+(normal|emergency)$/', trim($line), $m)) {
        $changes[] = [(int) $m[1], $m[2]];
    }
    if (count($changes) >= 8) {
        break;
    }
}
$csrf = piratebox_form_session();
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Normal / Emergency Mode - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="radio-page">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; Normal / Emergency Mode</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/mode.php'); ?>
        <h1>Normal / Emergency Mode <span class="section-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>

        <?php if ($result !== null): ?>
            <p class="form-notice form-notice-<?= $result[0] ? 'good' : 'bad' ?>" role="status"><?= $h($result[1]) ?></p>
        <?php endif; ?>

        <div class="stat-grid">
            <div class="stat-card">
                <span class="stat-label">In force now</span>
                <span class="stat-value <?= $mode === PIRATEBOX_MODE_EMERGENCY ? 'status-bad' : 'status-ok' ?>"><?= $mode === PIRATEBOX_MODE_EMERGENCY ? 'Emergency' : 'Normal' ?></span>
                <span class="stat-sub">website, OLED and LCD all read this one setting</span>
            </div>
            <div class="stat-card">
                <span class="stat-label">After a restart</span>
                <?php if ($state === null): ?>
                    <span class="stat-value status-bad">Normal</span>
                    <span class="stat-sub">the mode is not saved yet on this PirateBox (needs tools/install_emergency_mode.sh)</span>
                <?php elseif (empty($state['saved'])): ?>
                    <span class="stat-value status-bad">Not saved</span>
                    <span class="stat-sub">the last change could not be written to the SD card</span>
                <?php else: ?>
                    <span class="stat-value"><?= $state['mode'] === $mode ? ($mode === PIRATEBOX_MODE_EMERGENCY ? 'Emergency' : 'Normal') : 'Check' ?></span>
                    <span class="stat-sub">saved; chosen by <?= $h($SOURCES[$state['source'] ?? 'unknown'] ?? 'unknown') ?><?= !empty($state['changed_at']) ? ', ' . $h(piratebox_local_time_text((int) $state['changed_at'])) : '' ?></span>
                <?php endif; ?>
            </div>
            <div class="stat-card">
                <span class="stat-label">Physical switch</span>
                <span class="stat-value">Not wired</span>
                <span class="stat-sub">GPIO17 is not read; this page and SSH are the only ways to switch</span>
            </div>
        </div>

        <h2>Switch</h2>
        <?php if (!$secure): ?>
            <p class="form-notice form-notice-warn">To change the mode, open the admin pages over <strong>https://</strong> (or the SSH tunnel). Over plain HTTP this page only shows the state.</p>
        <?php elseif (!$available): ?>
            <p class="form-notice form-notice-warn">The mode service is not installed yet, so this page cannot switch. Over SSH: <code>sudo set_piratebox_mode.sh <?= $h($other) ?></code></p>
        <?php else: ?>
            <form method="post" class="admin-action-form">
                <input type="hidden" name="csrf_token" value="<?= $h($csrf) ?>">
                <input type="hidden" name="mode" value="<?= $h($other) ?>">
                <?php if ($other === PIRATEBOX_MODE_EMERGENCY): ?>
                    <p>Emergency Mode puts outage and disaster material first on every page, shows the Emergency banner to visitors, and changes the OLED and LCD. It stays on - also after a restart or power loss - until someone switches back.</p>
                    <label><input type="checkbox" name="confirm" value="1" required> Switch PirateBox to Emergency Mode now.</label>
                    <button type="submit" class="danger-button">Enter Emergency Mode</button>
                <?php else: ?>
                    <p>Normal Mode is everyday PirateBox: files, chat and the usual home page.</p>
                    <label><input type="checkbox" name="confirm" value="1" required> Switch PirateBox back to Normal Mode now.</label>
                    <button type="submit">Return to Normal Mode</button>
                <?php endif; ?>
            </form>
        <?php endif; ?>

        <h2>Recent changes</h2>
        <?php if ($changes === []): ?>
            <p class="empty-state">No changes recorded.</p>
        <?php else: ?>
            <ul>
                <?php foreach ($changes as [$t, $m]): ?>
                    <li><?= piratebox_local_time_html($t) ?> - <?= $m === PIRATEBOX_MODE_EMERGENCY ? 'Emergency' : 'Normal' ?></li>
                <?php endforeach; ?>
            </ul>
        <?php endif; ?>
        <p class="muted">Rules when inputs disagree: the most recent deliberate change wins (SSH, this page, or - once wired - a flip of the switch). At start-up the saved choice comes back; a wired switch would then win if its position differs. Details: docs/EMERGENCY-MODE.md.</p>
    </div>
</body>

</html>
