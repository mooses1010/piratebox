<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Labels for the twelve-key touch keypad, at its real size, for the outside of
// the clear lid (docs/TOUCH-PANEL.md). Reads the settings; changes nothing.

require_once __DIR__ . '/../../includes/touch.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
$h = static fn($v): string => htmlspecialchars((string) $v);
$labels = piratebox_touch_labels(piratebox_touch_settings());
// Measures of the board design this keypad copies (SparkFun SEN-12017), in mm: its size, the middle of
// the top left key from the top left corner, and from key to key. To be compared with the real board.
$fields = ['w' => [48.3, 40, 70, 'Board width'], 'h' => [78.7, 60, 100, 'Board height'], 'x' => [8.9, 4, 20, 'First key from the left edge'], 'y' => [12.7, 4, 30, 'First key from the top edge'],
    'dx' => [15.24, 10, 22, 'From key to key, across'], 'dy' => [15.24, 10, 22, 'From key to key, down']];
$mm = [];
foreach ($fields as $k => [$default, $least, $most]) {
    $v = is_string($_GET[$k] ?? null) ? str_replace(',', '.', $_GET[$k]) : '';
    $mm[$k] = preg_match('/^\d{1,3}(\.\d{1,2})?$/D', $v) && $v >= $least && $v <= $most ? (float) $v : $default;
}
$dark = ($_GET['look'] ?? '') === 'dark';
[$ink, $ground] = $dark ? ['#ffffff', '#10202c'] : ['#10202c', '#ffffff'];
$small = [1 => 'one step', 3 => 'again: close', 5 => 'actions', 7 => 'keep page', 9 => 'picture'];
// Arrows are drawn, so no font decides how they look.
$arrow = [2 => 'M0 -3.4 L3.6 2.4 L-3.6 2.4 Z', 8 => 'M0 3.4 L3.6 -2.4 L-3.6 -2.4 Z', 4 => 'M-3.4 0 L2.4 -3.6 L2.4 3.6 Z', 6 => 'M3.4 0 L-2.4 -3.6 L-2.4 3.6 Z'];
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Keypad labels - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <link rel="stylesheet" href="/assets/lcd/labels.css">
    <script src="/assets/scripts.js"></script>
</head>

<body class="labels-page">
    <div class="labels-screen"><?php require_once __DIR__ . '/../../includes/navbar.php'; ?></div>
    <div class="radio-page">
        <div class="labels-screen">
            <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; <a href="/admin/panel.php">Touch panel</a> &rsaquo; Labels</p>
            <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/panel.php'); ?>
            <h1>Keypad labels <span class="section-tag">operator only</span></h1>
            <p>Print at 100 % ("actual size"), not "fit to page", and check the 50 mm line with a ruler. The label goes on the <strong>outside</strong> of the lid, over the keypad behind it. Paper or film there adds to what a finger has to be felt through, so measure the sensitivity again with it in place. No metallic film.</p>
            <form method="get" class="lcd-form">
                <?php foreach ($fields as $k => [$_, $least, $most, $label]): ?>
                <p><label for="l-<?= $k ?>"><?= $h($label) ?></label> <input type="number" id="l-<?= $k ?>" name="<?= $k ?>" min="<?= $least ?>" max="<?= $most ?>" step="0.01" value="<?= $mm[$k] ?>"> mm</p>
                <?php endforeach; ?>
                <p><label for="l-look">Look</label> <select id="l-look" name="look"><option value="light">Dark on light</option><option value="dark"<?= $dark ? ' selected' : '' ?>>Light on dark</option></select></p>
                <button type="submit">Draw again</button>
            </form>
            <p class="muted">The measures are those of the published design this keypad copies. Lay a first print over the board before cutting film.</p>
        </div>
        <svg class="labels-sheet" xmlns="http://www.w3.org/2000/svg" width="<?= $mm['w'] + 10 ?>mm" height="<?= $mm['h'] + 18 ?>mm" viewBox="-5 -5 <?= $mm['w'] + 10 ?> <?= $mm['h'] + 18 ?>" role="img" aria-label="Keypad labels: <?= $h(implode(', ', array_filter($labels))) ?>">
            <rect x="0" y="0" width="<?= $mm['w'] ?>" height="<?= $mm['h'] ?>" rx="2" fill="<?= $ground ?>" stroke="<?= $dark ? $ground : '#888888' ?>" stroke-width="0.2"/>
            <?php foreach ($labels as $n => $word):
                $x = $mm['x'] + (($n - 1) % 3) * $mm['dx'];
                $y = $mm['y'] + intdiv($n - 1, 3) * $mm['dy'];
                $r = min($mm['dx'], $mm['dy']) / 2 - 1.1; ?>
            <g transform="translate(<?= round($x, 2) ?> <?= round($y, 2) ?>)" fill="<?= $ink ?>" font-family="DejaVu Sans, Verdana, sans-serif" text-anchor="middle">
                <rect x="<?= -$r ?>" y="<?= -$r ?>" width="<?= 2 * $r ?>" height="<?= 2 * $r ?>" rx="2.2" fill="none" stroke="<?= $ink ?>" stroke-width="0.35"/>
                <?php if (isset($arrow[$n])): ?><path d="<?= $arrow[$n] ?>"/>
                <?php else: ?><text y="<?= isset($small[$n]) ? 0.6 : 1.1 ?>" font-size="<?= strlen($word) > 6 ? 2 : (strlen($word) > 4 ? 2.8 : 3.3) ?>" font-weight="bold"><?= $h($word) ?></text><?php endif; ?>
                <?php if (isset($small[$n]) && !isset($arrow[$n])): ?><text y="4.2" font-size="1.6"><?= $h($small[$n]) ?></text><?php endif; ?>
                <text x="<?= -$r + 1.5 ?>" y="<?= -$r + 2.2 ?>" font-size="1.5"><?= $n ?></text>
            </g>
            <?php endforeach; ?>
            <g stroke="#000000" stroke-width="0.2" font-family="sans-serif"><path d="M0 <?= $mm['h'] + 6 ?> h50 M0 <?= $mm['h'] + 4.5 ?> v3 M50 <?= $mm['h'] + 4.5 ?> v3" fill="none"/><text x="18" y="<?= $mm['h'] + 10 ?>" font-size="2.6" stroke="none">50 mm</text></g>
        </svg>
    </div>
</body>

</html>
