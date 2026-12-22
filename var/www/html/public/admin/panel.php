<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
piratebox_admin_session_start();

// Operator page for the touch panel, keypad or five buttons (docs/TOUCH-PANEL.md): state,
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
$five = ($touch['panel'] ?? 'mpr121') === 'ttp223';
$labels = piratebox_touch_labels($s);
$places = isset($touch['electrodes'][11]) ? array_combine(range(1, 12), $touch['electrodes']) : array_map(static fn($k) => $k[2], PIRATEBOX_TOUCH_KEYS);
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
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/panel.php'); ?>
        <h1>Touch panel <span class="section-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <?php if ($result !== null): ?><p><strong class="<?= $result[0] ? 'status-ok' : 'status-bad' ?>"><?= $h($result[1]) ?></strong></p><?php endif; ?>

        <h2>State</h2>
        <p><strong><?php
            if ($state === null) echo 'The display software is not installed.';
            elseif (isset($touch['error'])) echo 'The hardware file has an error: ' . $h($touch['error']);
            elseif (!($touch['approved'] ?? false)) echo 'No panel is approved on this PirateBox. It is not read, whatever is chosen below.';
            elseif (($touch['state'] ?? null) === null) echo 'A panel is approved, but its service is not running.';
            elseif (!$s['enabled']) echo 'The panel is connected; its buttons are switched off below.';
            else echo 'The panel is in use.';
        ?></strong></p>
        <?php if (isset($touch['panel'])): ?><p>Set up for: <?= $five ? 'five single buttons on GPIO inputs' : 'the twelve-key keypad (MPR121), I2C bus ' . $h($touch['bus']) . ', address ' . $h($touch['address']) ?><?= ($touch['order'] ?? '') === 'reversed' ? ', mounted upside down' : '' ?>. <span class="muted">Only the file /etc/piratebox/touch.conf can change this.</span></p><?php endif; ?>
        <?php if ($panel !== null): ?>
        <p>The controls are <strong><?= $panel['locked'] ? 'locked' : 'open' ?></strong><?= $panel['locked'] && $panel['by'] ? ' (' . $h($panel['by']) . ($panel['since'] ? ', ' . $h(piratebox_local_date('Y-m-d H:i', (int) $panel['since'])) : '') . ')' : '' ?>.</p>
        <form method="post">
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <button type="submit" name="lock" value="<?= $panel['locked'] ? 'open' : 'lock' ?>"><?= $panel['locked'] ? 'Open the controls' : 'Lock the controls' ?></button>
            <span class="muted">Works also when the buttons themselves do not.</span>
        </form>
        <?php endif; ?>

        <h2>Try it <span class="section-tag">changes nothing</span></h2>
        <p class="muted">The real menu program with example data. A trip started here does not exist.</p>
        <div id="panel-preview" data-pad="<?= $five ? 5 : 12 ?>" data-labels="<?= $h(json_encode(array_values($labels))) ?>" data-fetch="/admin/panel.php?fetch=preview" data-token="<?= $h($_SESSION['csrf_token']) ?>"></div>
        <noscript><p>The preview needs JavaScript.</p></noscript>

        <h2>Live keys and sensitivity <span class="section-tag">read-only</span></h2>
        <p class="muted">What the panel does now, once a second. To watch without any effect on the display, switch its use off below first.</p>
        <div id="panel-live" data-fetch="/admin/panel.php?fetch=state" data-labels="<?= $h(json_encode(array_values($labels))) ?>"></div>
        <details>
            <summary>Measuring the keypad's sensitivity</summary>
            <ol>
                <li>With the board where it will be mounted, against the inside of the lid and without an air gap, switch "Use the panel" off below.</li>
                <li>Hands away for ten seconds. Then tap every key five times, as you normally would, one at a time.</li>
                <li>The table shows each key's weakest tap and what its neighbours made it feel. When all twelve are known, a suggestion appears with a button that fills it in below. Save it.</li>
            </ol>
            <p class="muted">A key does not react at all? Set all thresholds to 5 for the measurement. The same with step-by-step questions, and before the panel is approved: <code>piratebox_touch.py test --wired</code>.</p>
        </details>

        <h2>Settings</h2>
        <form method="post" class="lcd-form">
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <fieldset>
                <legend>Use</legend>
                <?php
                $switch('enabled', 'Use the panel', '(only has an effect once the panel is approved)');
                $switch('trips', 'Start, pause, resume and end trips at the panel', '(always with a question first)');
                $switch('off', 'Power menu: shut down safely', '(two questions and a countdown that any touch stops; the preview above cannot do it)');
                $switch('hints', 'Show what the keys do for a moment on the first touch');
                $number('timeout', 'Without a touch, pages turn by themselves again after', 'seconds');
                ?>
            </fieldset>
            <fieldset>
                <legend>Lock</legend>
                <?php $number('lock_after', 'Lock by itself after', 'minutes without a touch (0 = never)'); ?>
                <p><label for="t-unlock12">Keypad: keys that open it</label> <input type="text" id="t-unlock12" name="unlock12" value="<?= $h($s['unlock12']) ?>" inputmode="numeric" maxlength="40" size="18" required>
                    <span class="muted"><?= $h(implode(', ', array_map(static fn($k) => $labels[(int) $k] ?: "key $k", explode(' ', $s['unlock12'])))) ?></span></p>
                <p class="muted">5 to 8 keys by number, 1 at the top left to 12 at the bottom right, like a telephone; at least four different ones, each at least two rows or two columns from the one before. The display shows where to tap next.</p>
                <p><label for="t-unlock">Five buttons: taps that open it</label> <input type="text" id="t-unlock" name="unlock" value="<?= $h($s['unlock']) ?>" inputmode="numeric" maxlength="24" size="10" required></p>
                <p class="muted">4 to 8 taps on at least three buttons, never the same or a neighbouring button twice in a row. Rain, a wiping cloth or a sleeve can hardly produce either sequence. The display shows it, so this is no secret and no protection against people.</p>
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
                <legend>Keypad</legend>
                <?php foreach (['key10' => 'Bottom left key', 'key11' => 'Bottom middle key', 'key12' => 'Bottom right key'] as $k => $label): ?>
                <p><label for="t-<?= $k ?>"><?= $label ?></label> <select id="t-<?= $k ?>" name="<?= $k ?>">
                    <?php foreach (PIRATEBOX_TOUCH_CHOICES as $c => $word): ?><option value="<?= $c ?>"<?= $s[$k] === $c ? ' selected' : '' ?>><?= $h($word === '' ? 'Nothing' : ucfirst(strtolower($word))) ?></option><?php endforeach; ?>
                </select></p>
                <?php endforeach; ?>
                <p class="muted">Everything stays in the menu too, the lock included. The other nine keys are fixed. Print the labels again after a change.</p>
                <p><label for="t-thresholds">Thresholds</label> <input type="text" id="t-thresholds" name="thresholds" value="<?= $h($s['thresholds']) ?>" inputmode="numeric" maxlength="60" size="38" placeholder="8"></p>
                <p class="muted">How far a reading must fall to count as a touch, 3 (sensitive) to 60: one number for all, or twelve for electrodes 0 to 11 in this order. Empty: 8, until it was measured. Letting go counts at 60 % of it.</p>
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

        <h2>Labels and wiring</h2>
        <p><a href="/admin/panel-labels.php">Labels for the lid</a>, to print at the keypad's real size.</p>
        <h3>Keypad (MPR121)</h3>
        <div class="panel-table"><table class="panel-map" role="presentation">
            <?php foreach (array_chunk($labels, 3, true) as $row): ?><tr><?php foreach ($row as $n => $word): ?><td><b><?= $n ?></b> <?= $h($word ?: 'unused') ?><br><span class="muted">electrode <?= (int) $places[$n] ?></span></td><?php endforeach; ?></tr><?php endforeach; ?>
        </table></div>
        <div class="panel-table"><table>
            <tr><th>Contact</th><th>Wire</th><th>Goes to</th></tr>
            <tr><td>VCC</td><td>white</td><td>3.3 V, spare contact of the breadboard that feeds OLED and clock</td></tr>
            <tr><td>GND</td><td>black</td><td>ground of the same breadboard</td></tr>
            <tr><td>SDA</td><td>purple</td><td>the LCD's data wire, GPIO5, pin 29 (bus 7)</td></tr>
            <tr><td>SCL</td><td>grey</td><td>the LCD's clock wire, GPIO6, pin 31 (bus 7)</td></tr>
            <tr><td>ADD</td><td></td><td>ground, if the board does not do that itself: address 0x5a</td></tr>
            <tr><td>IRQ</td><td></td><td>nothing</td></tr>
        </table></div>
        <p><strong>Only 3.3 V, never 5 V:</strong> the chip tolerates 3.6 V at most. The breadboard's own data contacts (bus 1) work too, with the drawbacks in docs/TOUCH-PANEL.md section 4, and need <code>bus=1</code> in /etc/piratebox/touch.conf.</p>
        <h3>Five single buttons (TTP223)</h3>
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
