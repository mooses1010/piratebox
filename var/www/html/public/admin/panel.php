<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Operator page for the five-button touch panel (docs/TOUCH-PANEL.md): state,
// lock, live diagnostics, preview and settings. The preview works without any
// hardware and changes nothing.

require_once __DIR__ . '/../../includes/mesh.php';
require_once __DIR__ . '/../../includes/touch.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}
$fetch = is_string($_GET['fetch'] ?? null) ? $_GET['fetch'] : '';
if ($fetch === 'state') {
    session_write_close();
    header('Content-Type: application/json');
    $d = json_decode(piratebox_lcd_ask(['what' => 'state']) ?? 'null', true);
    echo json_encode(['touch' => $d['touch'] ?? null, 'panel' => $d['daemon']['panel'] ?? null, 'lcd' => $d['daemon']['state'] ?? null, 'now' => microtime(true)]);
    exit;
}
$ok = static fn($t): bool => is_string($t) && hash_equals($_SESSION['csrf_token'], $t);
if ($fetch === 'preview') {
    if ($_SERVER['REQUEST_METHOD'] !== 'POST' || !$ok($_SERVER['HTTP_X_CSRF_TOKEN'] ?? null)) {
        http_response_code(403);
        exit('Invalid CSRF token.');
    }
    $in = json_decode((string) file_get_contents('php://input', false, null, 0, 60000), true);
    $q = piratebox_touch_question(is_array($in) ? $in : [], piratebox_lcd_settings(), piratebox_touch_settings(), piratebox_mesh_operator_net_ok(piratebox_mesh_policy()));
    session_write_close();
    header('Content-Type: application/json');
    echo piratebox_lcd_ask($q) ?? '{"ok":false,"error":"the preview service is not installed or did not answer"}';
    exit;
}
$result = $_SESSION['touch_result'] ?? null;
unset($_SESSION['touch_result']);
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (!$ok($_POST['csrf_token'] ?? null)) {
        http_response_code(403);
        exit('Invalid CSRF token.');
    }
    if (isset($_POST['lock'])) {
        $want = $_POST['lock'] === 'lock';
        $_SESSION['touch_result'] = piratebox_touch_ask_lock($want) ? [true, $want ? 'Asked: the buttons lock within a few seconds.' : 'Asked: the buttons open within a few seconds.'] : [false, 'Could not be saved - nothing was changed.'];
    } else {
        [$new, $wrong] = piratebox_touch_from_post($_POST);
        $_SESSION['touch_result'] = $new === null ? [false, $wrong] : (piratebox_touch_save($new) ? [true, 'Saved.'] : [false, 'Could not be saved - nothing was changed.']);
    }
    header('Location: /admin/panel.php', true, 303);
    exit;
}
$s = piratebox_touch_settings();
$state = json_decode(piratebox_lcd_ask(['what' => 'state']) ?? 'null', true);
$touch = $state['touch'] ?? null;
$panel = $state['daemon']['panel'] ?? null;
$h = static fn($v): string => htmlspecialchars((string) $v);
$switch = static function (string $k, string $label, string $note = '') use ($s, $h): void {
    echo '<p><label><input type="checkbox" name="' . $k . '" value="1"' . ($s[$k] ? ' checked' : '') . '> ' . $h($label) . '</label>' . ($note === '' ? '' : ' <span class="muted">' . $h($note) . '</span>') . '</p>';
};
$number = static function (string $k, string $label, string $unit) use ($s, $h): void {
    [$_, $least, $most] = PIRATEBOX_TOUCH_NUMBERS[$k];
    echo '<p><label for="t-' . $k . '">' . $h($label) . '</label> <input type="number" id="t-' . $k . '" name="' . $k . '" min="' . $least . '" max="' . $most . '" value="' . $s[$k] . '" required> ' . $h($unit) . '</p>';
};
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Touch panel - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <link rel="stylesheet" href="/assets/lcd/lcd.css">
    <link rel="stylesheet" href="/assets/lcd/panel.css">
    <script src="/assets/scripts.js"></script>
    <script src="/assets/lcd/lcd.js" defer></script>
    <script src="/assets/lcd/panel.js" defer></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="radio-page">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; <a href="/admin/lcd.php">LCD</a> &rsaquo; Touch panel</p>
        <h1>Touch panel <span class="section-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <?php if ($result !== null): ?><p><strong class="<?= $result[0] ? 'status-ok' : 'status-bad' ?>"><?= $h($result[1]) ?></strong></p><?php endif; ?>

        <h2>State</h2>
        <p><strong><?php
            if ($state === null) echo 'The display software is not installed.';
            elseif (isset($touch['error'])) echo 'The hardware file has an error: ' . $h($touch['error']);
            elseif (!($touch['approved'] ?? false)) echo 'No panel is approved on this PirateBox. The five inputs are not read, whatever is chosen below.';
            elseif (($touch['state'] ?? null) === null) echo 'A panel is approved, but its service is not running.';
            elseif (!$s['enabled']) echo 'The panel is connected; its buttons are switched off below.';
            else echo 'The panel is in use.';
        ?></strong></p>
        <?php if ($panel !== null): ?>
        <p>The controls are <strong><?= $panel['locked'] ? 'locked' : 'open' ?></strong><?= $panel['locked'] && $panel['by'] ? ' (' . $h($panel['by']) . ($panel['since'] ? ', ' . $h(date('Y-m-d H:i', (int) $panel['since'])) : '') . ')' : '' ?>.</p>
        <form method="post">
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <button type="submit" name="lock" value="<?= $panel['locked'] ? 'open' : 'lock' ?>"><?= $panel['locked'] ? 'Open the controls' : 'Lock the controls' ?></button>
            <span class="muted">Works also when the buttons themselves do not.</span>
        </form>
        <?php endif; ?>

        <h2>Try it <span class="section-tag">changes nothing</span></h2>
        <p class="muted">The real menu program with example data. A trip started here does not exist.</p>
        <div id="panel-preview" data-fetch="/admin/panel.php?fetch=preview" data-token="<?= $h($_SESSION['csrf_token']) ?>"></div>
        <noscript><p>The preview needs JavaScript.</p></noscript>

        <h2>Live buttons <span class="section-tag">read-only</span></h2>
        <p class="muted">What the five inputs do now. To watch without any effect on the display, switch the buttons off below first.</p>
        <div id="panel-live" data-fetch="/admin/panel.php?fetch=state"></div>

        <h2>Settings</h2>
        <form method="post" class="lcd-form">
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <fieldset>
                <legend>Use</legend>
                <?php
                $switch('enabled', 'Use the buttons', '(only has an effect once the panel is approved)');
                $switch('trips', 'Start, pause, resume and end trips at the panel', '(always with a question first)');
                $switch('hints', 'Show the key to the buttons for a moment on the first touch');
                $number('timeout', 'Without a touch, pages turn by themselves again after', 'seconds');
                ?>
            </fieldset>
            <fieldset>
                <legend>Lock</legend>
                <?php $number('lock_after', 'Lock by itself after', 'minutes without a touch (0 = never)'); ?>
                <p><label for="t-unlock">Taps that open it</label> <input type="text" id="t-unlock" name="unlock" value="<?= $h($s['unlock']) ?>" inputmode="numeric" maxlength="24" size="10" required></p>
                <p class="muted">4 to 8 taps on at least three buttons, never the same or a neighbouring button twice in a row: rain, a wiping cloth or a sleeve cannot produce that. The display shows the sequence, so this is no secret and no protection against people.</p>
            </fieldset>
            <fieldset>
                <legend>Character and displays</legend>
                <?php
                $switch('play', 'Talk to me: hello, heart, parrot and the like in the menu');
                $switch('reply', 'The OLED answers the buttons with faces');
                $switch('night_wake', 'A touch switches the LCD light on during night hours', '(never against stealth, a low battery or a weak 5 V supply)');
                ?>
            </fieldset>
            <fieldset>
                <legend>Touch filter</legend>
                <?php
                $number('min_ms', 'Shortest tap', 'ms');
                $number('max_ms', 'Longest tap', 'ms');
                $number('gap_ms', 'Silence between two taps', 'ms');
                ?>
                <p class="muted">Change these only if the guided test finds a reason (<code>piratebox_touch.py test --wired</code>, docs/TOUCH-PANEL.md).</p>
            </fieldset>
            <button type="submit">Save</button>
        </form>

        <h2>Wiring and labels</h2>
        <div class="panel-table"><table>
            <tr><th>Button</th><th>Label</th><th>Signal</th><th>Pin</th></tr>
            <?php foreach (PIRATEBOX_TOUCH_PINS as $n => [$gpio, $pin, $label]): ?>
            <tr><td><?= $n ?><?= $n === 1 ? ' (top)' : ($n === 5 ? ' (bottom)' : '') ?></td><td><?= $h($label) ?></td><td><?= $gpio ?></td><td><?= $pin ?></td></tr>
            <?php endforeach; ?>
        </table></div>
        <p>Power: 3.3 V and ground. <strong>Never 5 V:</strong> the outputs would then put 5 V on the Pi's pins. Guide: docs/TOUCH-PANEL.md.</p>
    </div>
</body>

</html>
