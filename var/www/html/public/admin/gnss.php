<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Operator GNSS page (2026-12-17, docs/GNSS-DESIGN.md): the full view and
// the switches for what visitors may see. Behind the /admin/ login. The
// position itself follows the private mesh map's rule: not over the open
// visitor Wi-Fi unless the admin login is encrypted.

require_once __DIR__ . '/../../includes/mesh.php';
require_once __DIR__ . '/../../includes/gnss.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}
$netOk = piratebox_mesh_operator_net_ok(piratebox_mesh_policy());
$view = piratebox_gnss_view($netOk ? PIRATEBOX_GNSS_OPERATOR : ['position' => false, 'motion' => false] + PIRATEBOX_GNSS_OPERATOR);
if (($_GET['fetch'] ?? '') === '1') {
    piratebox_gnss_send_json($view);
    exit;
}
$result = null;
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (!is_string($_POST['csrf_token'] ?? null) || !hash_equals($_SESSION['csrf_token'], $_POST['csrf_token'])) {
        http_response_code(403);
        exit('Invalid CSRF token.');
    }
    $new = ['status' => isset($_POST['status']), 'motion' => isset($_POST['motion']), 'position' => isset($_POST['position'])];
    if ($new['position'] && !piratebox_gnss_policy()['position'] && empty($_POST['confirm'])) {
        $result = [false, 'Not changed: tick the confirmation to make the exact position public.'];
    } elseif (($new['motion'] || $new['position']) && !$new['status']) {
        $result = [false, 'Not changed: speed and position can only be public together with receiver status.'];
    } else {
        $result = piratebox_gnss_set_policy($new) ? [true, 'Saved.'] : [false, 'Could not be saved - nothing was changed.'];
    }
}
$policy = piratebox_gnss_policy();
$tick = static fn(string $k): string => $policy[$k] ? ' checked' : '';
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>GNSS - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="radio-page">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; GNSS</p>
        <h1>GNSS <span class="section-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <?php if ($result !== null): ?><p><strong class="<?= $result[0] ? 'status-ok' : 'status-bad' ?>"><?= htmlspecialchars($result[1]) ?></strong></p><?php endif; ?>

        <h2>What visitors can see</h2>
        <form method="post" class="admin-action-form gnss-policy">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <label><input type="checkbox" name="status" value="1"<?= $tick('status') ?>> <strong>Receiver status</strong>: fix or no fix, satellite counts, signal strength, satellite time. Says nothing about where PirateBox is.</label>
            <label><input type="checkbox" name="motion" value="1"<?= $tick('motion') ?>> <strong>Speed, course and altitude</strong>. Off by default: altitude and movement can hint at a place.</label>
            <label><input type="checkbox" name="position" value="1"<?= $tick('position') ?>> <strong>Exact position</strong>, last known position, map and sky plot. Off by default. Anyone on the Wi-Fi could read it.</label>
            <?php if (!$policy['position']): ?><label><input type="checkbox" name="confirm" value="1"> I want anyone who connects to see exactly where this PirateBox is.</label><?php endif; ?>
            <button type="submit">Save visibility</button>
        </form>
        <p class="muted">These apply to the public <a href="/utility/navigation/">Navigation page</a>. Live Display can show status and speed but never a position, and the OLED never shows coordinates. No track is recorded: only the current and the last valid position exist, in memory, until power-off. Nothing is sent over the mesh radio or the Internet. The Captain's Log receives distance travelled and metres climbed, never places.</p>

        <?php if (!$view['installed']): ?>
            <div class="help-note"><p><strong>No GNSS receiver has been seen on this PirateBox.</strong></p></div>
        <?php else: ?>
            <?php if (!$netOk): ?><p class="status-bad">The position is only shown over the management network or HTTPS admin, not over the open visitor Wi-Fi where this login is not encrypted.</p>
            <?php elseif (!$view['private_readable']): ?><p class="status-bad">The supervisor's position file cannot be read by the web server. If the supervisor has only just started, wait a moment. Otherwise run: sudo bash tools/allow_gnss_position_file.sh</p><?php endif; ?>
            <?php piratebox_gnss_render($view, '/admin/gnss.php?fetch=1'); ?>
        <?php endif; ?>
    </div>
</body>

</html>
