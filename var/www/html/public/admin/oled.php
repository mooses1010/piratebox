<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Operator page for the OLED's presentation (docs/OLED-FLAIR.md): settings,
// preview, gallery and read-only diagnostics. The preview works without a display.

require_once __DIR__ . '/../../includes/oled.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}
$s = piratebox_oled_settings();
if (($_GET['fetch'] ?? '') === 'preview') {
    $text = static fn(string $k): string => is_string($_GET[$k] ?? null) ? substr($_GET[$k], 0, 41) : '';
    $try = array_filter(['level' => $text('level'), 'speed' => $text('speed')], static fn($v) => $v !== '');
    session_write_close();
    header('Content-Type: application/json');
    echo piratebox_oled_ask(['what' => $text('what'), 'settings' => piratebox_oled_clean($try + $s)]) ?? '{"ok":false,"error":"the preview service is not installed or did not answer"}';
    exit;
}
$result = $_SESSION['oled_result'] ?? null;
unset($_SESSION['oled_result']);
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (!is_string($_POST['csrf_token'] ?? null) || !hash_equals($_SESSION['csrf_token'], $_POST['csrf_token'])) {
        http_response_code(403);
        exit('Invalid CSRF token.');
    }
    if (isset($_POST['play_now'])) {
        $_SESSION['oled_result'] = piratebox_oled_ask_play($_POST['play_now']) ? [true, 'It plays on the OLED within a few seconds, unless a warning is on it.'] : [false, 'Could not ask for it.'];
    } else {
        $_SESSION['oled_result'] = piratebox_oled_save(piratebox_oled_from_post($_POST)) ? [true, 'Saved. The OLED follows within a few seconds.'] : [false, 'Could not be saved - nothing was changed.'];
    }
    header('Location: /admin/oled.php', true, 303);
    exit;
}
$state = json_decode(piratebox_oled_ask(['what' => 'state']) ?? 'null', true);
$run = is_array($state['daemon'] ?? null) ? $state['daemon'] : null;
$s = piratebox_oled_effective($s, $run);
$h = static fn($v): string => htmlspecialchars((string) $v);
$options = static function (string $name) use ($s, $h): void {
    echo '<select name="' . $name . '" id="oled-' . $name . '">';
    foreach (PIRATEBOX_OLED_CHOICES[$name] as $k => $label) echo '<option value="' . $h($k) . '"' . ($s[$name] === $k ? ' selected' : '') . '>' . $h($label) . '</option>';
    echo '</select>';
};
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>OLED - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <link rel="stylesheet" href="/assets/oled/oled.css">
    <script src="/assets/scripts.js"></script>
    <script src="/assets/oled/oled.js" defer></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="radio-page">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; OLED</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/oled.php'); ?>
        <h1>OLED <span class="section-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <?php if ($result !== null): ?><p><strong class="<?= $result[0] ? 'status-ok' : 'status-bad' ?>"><?= $h($result[1]) ?></strong></p><?php endif; ?>

        <h2>Now <span class="section-tag">read-only</span></h2>
        <?php if ($state === null): ?>
        <p>The software for OLED Flair is not installed, so there is no preview. See docs/OLED-FLAIR.md. The display itself works as before.</p>
        <?php elseif ($run === null): ?>
        <p>The OLED service has not reported in the last half minute.</p>
        <?php else: ?>
        <ul><?php foreach (piratebox_oled_report($run) as $line): ?><li><?= $h($line) ?></li><?php endforeach; ?></ul>
        <?php endif; ?>

        <?php if ($state !== null): ?>
        <h2>Preview</h2>
        <p class="muted">Dot for dot what the display gets, 128 by 64. Nothing here changes the real display unless you press "Play on the real OLED".</p>
        <div id="oled-preview" data-fetch="/admin/oled.php?fetch=preview" data-level="<?= $h($s['level']) ?>" data-speed="<?= $h($s['speed']) ?>"></div>
        <?php if ($run !== null): ?>
        <form method="post" id="oled-live" hidden>
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <button type="submit" name="play_now" value="">Play on the real OLED</button>
        </form>
        <?php endif; ?>
        <h2>Gallery</h2>
        <div id="oled-gallery"></div>
        <noscript><p>Preview and gallery need JavaScript.</p></noscript>
        <?php endif; ?>

        <h2>Settings</h2>
        <form method="post" class="oled-form">
            <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
            <fieldset>
                <legend>Presentation</legend>
                <p><label for="oled-level">Mode</label> <?php $options('level'); ?></p>
                <?php if (($run['onboard'] ?? null) === true): ?><p class="muted">Changed on the keypad since this page was last saved; shown as it is now.</p><?php endif; ?>
                <p><label for="oled-often">How often something happens</label> <?php $options('often'); ?></p>
                <p><label for="oled-speed">Speed</label> <?php $options('speed'); ?></p>
                <p class="muted">Separate from the <a href="/admin/lcd.php">LCD's Flair</a> and from Silly Mode. Silly Mode decides whether the character may joke and find things.</p>
            </fieldset>
            <fieldset>
                <legend>What may appear in Flair and Maximum Flair</legend>
                <?php foreach (PIRATEBOX_OLED_SWITCHES as $k => $label): ?>
                <p><label><input type="checkbox" name="<?= $k ?>" value="1"<?= $s[$k] ? ' checked' : '' ?>> <?= $h($label) ?></label></p>
                <?php endforeach; ?>
            </fieldset>
            <fieldset>
                <legend>Brightness</legend>
                <p><label for="oled-light">Brightness</label> <?php $options('light'); ?></p>
                <p class="muted">Counts in every mode. While a warning is up the automatic brightness is used. Soft also saves the display.</p>
            </fieldset>
            <p class="muted">Emergency Mode, faults and a low battery always get the plain pages at once. No animation earns XP.</p>
            <button type="submit">Save</button>
        </form>
    </div>
</body>

</html>
