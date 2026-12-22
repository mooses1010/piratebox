<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Operator page for the optional 20x4 LCD (docs/LCD-20X4.md): settings,
// preview and read-only diagnostics. The preview works without an LCD.

require_once __DIR__ . '/../../includes/mesh.php';
require_once __DIR__ . '/../../includes/touch.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}
$s = piratebox_lcd_settings();
if (($_GET['fetch'] ?? '') === 'preview') {
    $text = static fn(string $k): string => is_string($_GET[$k] ?? null) ? substr($_GET[$k], 0, 40) : '';
    // Speed and trips follow the GNSS page's rule: not over the open visitor Wi-Fi.
    $q = ['what' => $text('what'), 'data' => $text('data'), 'settings' => ['durations' => (object) $s['durations']] + $s,
          'motion_allowed' => piratebox_mesh_operator_net_ok(piratebox_mesh_policy()), 'level' => $text('level')];
    session_write_close();
    header('Content-Type: application/json');
    echo piratebox_lcd_ask($q) ?? '{"ok":false,"error":"the preview service is not installed or did not answer"}';
    exit;
}
$result = $_SESSION['lcd_result'] ?? null;
unset($_SESSION['lcd_result']);
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (!is_string($_POST['csrf_token'] ?? null) || !hash_equals($_SESSION['csrf_token'], $_POST['csrf_token'])) {
        http_response_code(403);
        exit('Invalid CSRF token.');
    }
    if (isset($_POST['heart_now'])) {
        $_SESSION['lcd_result'] = piratebox_lcd_ask_heart() ? [true, 'The heart beats on the LCD now, for about ten seconds.'] : [false, 'Could not ask for the heart.'];
        header('Location: /admin/lcd.php', true, 303);
        exit;
    }
    if (isset($_POST['show_now'])) {
        $_SESSION['lcd_result'] = piratebox_lcd_ask_show($_POST['show_now']) ? [true, 'The animation plays on the LCD now, unless a warning is on it.'] : [false, 'Could not ask for the animation.'];
        header('Location: /admin/lcd.php', true, 303);
        exit;
    }
    $_SESSION['lcd_result'] = piratebox_lcd_save(piratebox_lcd_from_post($_POST)) ? [true, 'Saved.'] : [false, 'Could not be saved - nothing was changed.'];
    header('Location: /admin/lcd.php', true, 303);
    exit;
}
$state = json_decode(piratebox_lcd_ask(['what' => 'state']) ?? 'null', true);
$hw = $state['hardware'] ?? null;
$run = $state['daemon'] ?? null;
$s = piratebox_lcd_effective($s, $run);
$h = static fn($v): string => htmlspecialchars((string) $v);
$tick = static fn(string $k): string => $s[$k] ? ' checked' : '';
$options = static function (string $name, array $all) use ($s, $h): void {
    echo '<select name="' . $name . '" id="lcd-' . $name . '">';
    foreach ($all as $k => $label) echo '<option value="' . $h($k) . '"' . ($s[$name] === $k ? ' selected' : '') . '>' . $h($label) . '</option>';
    echo '</select>';
};
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>LCD - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <link rel="stylesheet" href="/assets/lcd/lcd.css">
    <script src="/assets/scripts.js"></script>
    <link rel="stylesheet" href="/assets/lcd/panel.css">
    <script src="/assets/lcd/lcd.js" defer></script>
    <script src="/assets/lcd/panel.js" defer></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="radio-page">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; LCD</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/lcd.php'); ?>
        <h1>20x4 LCD <span class="section-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <?php if ($result !== null): ?><p><strong class="<?= $result[0] ? 'status-ok' : 'status-bad' ?>"><?= $h($result[1]) ?></strong></p><?php endif; ?>

        <h2>Connection <span class="section-tag">read-only</span></h2>
        <?php if ($state === null): ?>
        <p>The LCD software is not installed, so there is no preview either. See docs/LCD-20X4.md.</p>
        <?php else: ?>
        <p><strong><?php
            if (isset($hw['error'])) echo 'The hardware file has an error: ' . $h($hw['error']);
            elseif (!$hw['approved']) echo 'No LCD is approved on this PirateBox. The display stays off, whatever is chosen below.';
            elseif ($run === null) echo 'An LCD is approved, but its service is not running.';
            else echo $h(['off' => 'Ready, switched off below.', 'showing' => 'Connected and showing.', 'not connected' => 'The LCD does not answer. PirateBox works without it and keeps trying.'][$run['state']] ?? $run['state']);
        ?></strong></p>
        <?php if ($run !== null): ?>
        <ul>
            <li>Showing: <?= $h($run['page'] ?? 'nothing yet') ?></li>
            <?php if (($dark = piratebox_lcd_dark($run, microtime(true))) !== ''): ?><li><strong><?= $h($dark) ?></strong> <span class="muted">The text is still updated. Reload for the current state.</span></li><?php endif; ?>
            <?php if ($supply = piratebox_lcd_supply($run)): ?><li>5 V supply
                <ul><?php foreach ($supply as $line): ?><li><?= $h($line) ?></li><?php endforeach; ?></ul></li><?php endif; ?>
            <li>Address <?= $h($hw['address']) ?> on its own bus <?= $h($hw['bus']) ?>, wiring pattern <?= $h($hw['pinmap']) ?></li>
            <li>Connected <?= (int) $run['connects'] ?> time(s), <?= (int) $run['errors'] ?> error(s)<?= !empty($run['error']) ? ', last: ' . $h($run['error']) : '' ?><?= isset($run['retry_in_s']) ? ', next try in ' . (int) $run['retry_in_s'] . ' s' : '' ?></li>
        </ul>
        <?php if ($run['state'] === 'showing'): ?>
        <form method="post">
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <button type="submit" name="heart_now" value="1">Show the heart on the LCD now</button>
            <span class="muted">A warning on the LCD goes first.</span>
        </form>
        <?php endif; ?>
        <?php endif; ?>
        <?php endif; ?>

        <h2>Preview</h2>
        <p class="muted">Drawn from the same bytes a real LCD would get. No LCD needed. Below it is the gallery: every animation and page turn, one by one.</p>
        <div id="lcd-preview" data-fetch="/admin/lcd.php?fetch=preview" data-level="<?= $h($s['flair']) ?>"></div>
        <?php if (($run['state'] ?? '') === 'showing'): ?>
        <form method="post" id="lcd-live" hidden>
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <button type="submit" name="show_now" value="">Play this one on the real LCD</button>
        </form>
        <?php endif; ?>
        <noscript><p>The preview needs JavaScript.</p></noscript>

        <h2>With the five buttons <span class="section-tag">changes nothing</span></h2>
        <p class="muted">The menus as they work with the <a href="/admin/panel.php">touch panel</a>, with example data.</p>
        <div id="panel-preview" data-pad="12" data-labels="<?= $h(json_encode(array_values(piratebox_touch_labels(piratebox_touch_settings())))) ?>" data-fetch="/admin/panel.php?fetch=preview" data-token="<?= $h($_SESSION['csrf_token']) ?>"></div>

        <h2>Settings</h2>
        <form method="post" class="lcd-form">
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <fieldset>
                <legend>Display</legend>
                <p><label><input type="checkbox" name="enabled" value="1"<?= $tick('enabled') ?>> Use the LCD</label> <span class="muted">(only has an effect once the hardware is approved)</span></p>
                <p><label for="lcd-mode">Pages</label> <?php $options('mode', PIRATEBOX_LCD_CHOICES['mode']); ?></p>
                <p><label for="lcd-page">The one page</label> <?php $options('page', PIRATEBOX_LCD_PAGES); ?></p>
                <p><label for="lcd-seconds">Seconds per page</label> <input type="number" id="lcd-seconds" name="seconds" min="4" max="120" value="<?= (int) $s['seconds'] ?>"></p>
            </fieldset>
            <fieldset>
                <legend>Pages in the rotation</legend>
                <p class="muted">A page with nothing to report is skipped. Climate, health, time and power come up more often while PirateBox stands still; voyage, trip and navigation while it moves.</p>
                <div class="lcd-pages">
                    <div aria-hidden="true"><span>Page</span><span>Place</span><span>Seconds</span></div>
                    <?php
                    $place = array_flip($s['pages']);
                    $all = array_merge($s['pages'], array_values(array_diff(array_keys(PIRATEBOX_LCD_PAGES), $s['pages'])));
                    foreach ($all as $i => $p): ?>
                    <div>
                        <label><input type="checkbox" name="p[<?= $p ?>][on]" value="1"<?= isset($place[$p]) ? ' checked' : '' ?>> <?= $h(PIRATEBOX_LCD_PAGES[$p]) ?></label>
                        <input type="number" name="p[<?= $p ?>][order]" min="1" max="99" value="<?= $i + 1 ?>" aria-label="<?= $h(PIRATEBOX_LCD_PAGES[$p]) ?>: place">
                        <input type="number" name="p[<?= $p ?>][seconds]" min="4" max="120" value="<?= $h($s['durations'][$p] ?? '') ?>" placeholder="same" aria-label="<?= $h(PIRATEBOX_LCD_PAGES[$p]) ?>: seconds">
                    </div>
                    <?php endforeach; ?>
                </div>
            </fieldset>
            <fieldset>
                <legend>Personality</legend>
                <p><label><input type="checkbox" name="personality" value="1"<?= $tick('personality') ?>> Heart, greetings and short messages</label></p>
                <p><label for="lcd-heart">The heart</label> <?php $options('heart', PIRATEBOX_LCD_CHOICES['heart']); ?></p>
                <p class="muted">Warnings and emergencies always cut these short.</p>
            </fieldset>
            <fieldset>
                <legend>Flair</legend>
                <p><label for="lcd-flair">Presentation</label> <?php $options('flair', PIRATEBOX_LCD_CHOICES['flair']); ?></p>
                <?php if (($run['flair']['onboard'] ?? null) === true): ?><p class="muted">Changed in the onboard menu since this page was last saved; shown as it is now.</p><?php endif; ?>
                <?php foreach (PIRATEBOX_LCD_FLAIR as $k => $label): ?>
                <p><label><input type="checkbox" name="<?= $k ?>" value="1"<?= $tick($k) ?>> <?= $h($label) ?></label></p>
                <?php endforeach; ?>
                <p><label for="lcd-fl_often">How often animations come</label> <?php $options('fl_often', PIRATEBOX_LCD_CHOICES['fl_often']); ?></p>
                <p><label for="lcd-fl_speed">Speed</label> <?php $options('fl_speed', PIRATEBOX_LCD_CHOICES['fl_speed']); ?></p>
                <p class="muted">With Normal the switches have no effect. Each moving picture is followed by the plain page with every figure. Warnings, low battery, the 5 V protection when it steps in, and Emergency Mode always go first and end any animation at once; the light is never made to flash. Silly Mode is separate and concerns the OLED.</p>
            </fieldset>
            <fieldset>
                <legend>Light</legend>
                <p><label for="lcd-backlight">Backlight</label> <?php $options('backlight', PIRATEBOX_LCD_CHOICES['backlight']); ?></p>
                <p><label><input type="checkbox" name="night" value="1"<?= $tick('night') ?>> Night hours</label>
                    from <input type="time" name="night_from" value="<?= $h($s['night_from']) ?>" aria-label="Night hours from"> to <input type="time" name="night_to" value="<?= $h($s['night_to']) ?>" aria-label="Night hours to"></p>
                <p><label><input type="checkbox" name="saver" value="1"<?= $tick('saver') ?>> Light off while the battery is low</label></p>
                <p><label><input type="checkbox" name="stealth" value="1"<?= $tick('stealth') ?>> Stealth: no light at all, not even for warnings</label></p>
                <p class="muted">The usual backpack can only switch the light on and off, not dim it.</p>
            </fieldset>
            <fieldset>
                <legend>Weak 5 V supply</legend>
                <p><label for="lcd-uv_mode">When the Pi reports low supply, switch the light off</label> <?php $options('uv_mode', PIRATEBOX_LCD_CHOICES['uv_mode']); ?></p>
                <ul>
                    <li><strong>Adaptive</strong> lets short dips pass, also repeated ones; light and animations go on. It steps in when the supply stays low for the time below, was low for 40 of the last 60 seconds, or when the LCD or a USB device loses its connection at the same moment and comes back by itself.</li>
                    <li><strong>Strict</strong> is how it was before: the light goes off and animations stop as soon as a half-minute report says low. If that happens again within two minutes of the light coming back, the wait doubles, up to five minutes.</li>
                    <li><strong>Disabled</strong> never touches the LCD for this. Dips are still counted here, and logged and shown everywhere else as before.</li>
                </ul>
                <p><label for="lcd-sustain_5v">Adaptive: step in after</label> <input type="number" id="lcd-sustain_5v" name="sustain_5v" min="<?= PIRATEBOX_LCD_SUSTAIN_5V[0] ?>" max="<?= PIRATEBOX_LCD_SUSTAIN_5V[1] ?>" value="<?= (int) $s['sustain_5v'] ?>"> seconds of low supply</p>
                <p><label for="lcd-hold_5v">Adaptive and Strict: light on again after</label> <input type="number" id="lcd-hold_5v" name="hold_5v" min="<?= PIRATEBOX_LCD_HOLD_5V[0] ?>" max="<?= PIRATEBOX_LCD_HOLD_5V[1] ?>" value="<?= (int) $s['hold_5v'] ?>"> healthy seconds</p>
                <p class="muted">The Pi only says "low" or "not low", never how low, and its report outlasts a dip by two to four seconds. The automatic low-battery shutdown is separate and not affected by any of this.</p>
            </fieldset>
            <fieldset>
                <legend>Privacy</legend>
                <p><label for="lcd-motion">Speed, course, height and trips</label> <?php $options('motion', PIRATEBOX_LCD_CHOICES['motion']); ?></p>
                <p class="muted">Anyone near the display can read it. Coordinates, messages and names of other stations are never shown.</p>
            </fieldset>
            <button type="submit">Save</button>
        </form>
    </div>
</body>

</html>
