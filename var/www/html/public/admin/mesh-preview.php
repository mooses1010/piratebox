<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Operator-only layout preview of /mesh/ with SAMPLE data (2026-12-05,
// docs/MESH-DESIGN.md §16). Lets the operator see a busy conversation, node
// list, map and charts without changing real privacy settings and without
// putting fictional messages anywhere visitors could see them. The sample
// status is built in memory on every request and never stored.

require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
require_once __DIR__ . '/../../includes/fieldsync.php';
require_once __DIR__ . '/../../includes/mesh_app.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
$now = time();
$fsLoc = piratebox_fs_load($now)['location'] ?? [];
$home = (is_numeric($fsLoc['lat'] ?? null) && is_numeric($fsLoc['lon'] ?? null))
    ? ['lat' => round((float) $fsLoc['lat'], 2), 'lon' => round((float) $fsLoc['lon'], 2), 'label' => 'PirateBox'] : null;
$scenario = (string) ($_GET['scenario'] ?? 'active');
if (!isset(PIRATEBOX_MESH_PREVIEW_SCENARIOS[$scenario])) $scenario = 'active';
$feed = piratebox_mesh_feed(piratebox_mesh_preview_status($now, $home, $scenario), 0, $now);
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Mesh preview (sample data) - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <p class="utility-breadcrumb sit-page"><a href="/admin/">Admin</a> &rsaquo; <a href="/admin/mesh.php">Mesh Communications</a> &rsaquo; Layout preview</p>
    <div class="sit-page"><?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/mesh.php'); ?></div>
    <nav class="sit-page mesh-preview-switch" aria-label="Sample scenario">
        <span class="muted sit-small">Sample scenario:</span>
        <?php foreach (PIRATEBOX_MESH_PREVIEW_SCENARIOS as $k => $label): ?>
            <a href="?scenario=<?= htmlspecialchars($k) ?>" class="mesh-pill<?= $k === $scenario ? ' mesh-tone-ok' : '' ?>"<?= $k === $scenario ? ' aria-current="page"' : '' ?>><?= htmlspecialchars($label) ?></a>
        <?php endforeach; ?>
    </nav>
    <?php piratebox_mesh_app_render(['feed' => $feed, 'home' => $home, 'tz' => piratebox_get_device_timezone()['name'] ?? 'UTC', 'preview' => true,
        'who' => ['kind' => 'visitor', 'id' => ''], 'pol' => piratebox_mesh_policy(), 'tok' => '', 'mine' => [], 'tx' => []]); ?>
    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
