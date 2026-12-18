<?php
declare(strict_types=1);

// Navigation: the satellite receiver (2026-12-17, docs/GNSS-DESIGN.md).
// Public page. What it may show is decided by the operator's policy in
// piratebox_gnss_view(); by default receiver status only, nothing about
// where this PirateBox is.

require_once __DIR__ . '/../../../includes/gnss.php';
require_once __DIR__ . '/../../../includes/trip.php';

$policy = piratebox_gnss_policy();
if (($_GET['fetch'] ?? '') === 'trip') {
    piratebox_trip_send_json(piratebox_trip_view($policy));
    exit;
}
$view = piratebox_gnss_view($policy);
if (($_GET['fetch'] ?? '') === '1') {
    piratebox_gnss_send_json($view);
    exit;
}
header('Cache-Control: no-store');
$trip = $view['installed'] ? piratebox_trip_view($policy) : null;
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Navigation</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../../includes/navbar.php'; ?>

    <div class="radio-page">
        <h1>Navigation</h1>
        <p class="utility-breadcrumb"><a href="/utility/">&larr; Utility</a></p>

        <?php if (!$view['installed']): ?>
            <div class="help-note"><p><strong>No satellite receiver is installed on this PirateBox.</strong> This page shows real readings once one is connected.</p></div>
        <?php elseif (!$view['visible']): ?>
            <div class="help-note"><p><strong>Satellite receiver information is private on this PirateBox.</strong></p></div>
        <?php else: ?>
            <p>This PirateBox has its own receiver for GPS, GLONASS, Galileo and BeiDou satellites. It only listens: it sends nothing, and it works without the Internet.</p>
            <?php if (!isset($view['sky'])): ?>
            <p class="muted"><strong>Where this PirateBox is stays private.</strong> This page shows how well the receiver is working, not its position.</p>
            <?php endif; ?>
            <?php if ($trip !== null) piratebox_trip_render($trip, '/utility/navigation/?fetch=trip'); ?>
            <?php piratebox_gnss_render($view, '/utility/navigation/?fetch=1', $trip === null); ?>
        <?php endif; ?>
        <p class="muted">To convert or look up coordinates, use <a href="/utility/fieldtools/">Field Tools</a> and <a href="/utility/maps/">Maps</a>.</p>
    </div>

    <?php require_once __DIR__ . '/../../../includes/footer.php'; ?>
</body>

</html>
