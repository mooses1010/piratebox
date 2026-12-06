<?php
declare(strict_types=1);

// Mesh Communications - the visitor-facing communications application
// (2026-12-04; rebuilt 2026-12-05, docs/MESH-DESIGN.md §15).
//
// Tabs: Overview, Messages, Channels, Nodes, Map, Telemetry, Activity,
// Radio - rendered on the viewing device by mesh.js from one sanitised feed
// (piratebox_mesh_feed(), built only from the daemon's policy-filtered
// public.json) and refreshed with ?fetch=feed&since=<seq>. Without
// JavaScript the page still shows the conversation and the forms.
//
// What visitors see: the STANDARD public channel conversation (verified
// from the radio's own configuration) unless the operator switched that
// off, plus any channel the operator approved; anonymous activity counts.
// Node lists, IDs, rounded positions, channel names, radio identity and
// settings only if the operator enables them. Direct messages, private
// channel messages and keys never - there is no code path from private.json
// to this page. Sending: only with an operator pass, within server-enforced
// limits, and only while website transmission is ON (it is OFF by default).

require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/mode.php';
require_once __DIR__ . '/../../includes/i18n.php';
require_once __DIR__ . '/../../includes/mesh.php';
require_once __DIR__ . '/../../includes/mesh_app.php';
require_once __DIR__ . '/../../includes/fieldsync.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';

if (($_GET['fetch'] ?? '') === 'feed') {
    // Live updates. Read-only, no session, no cookies; one file read.
    $feed = piratebox_mesh_feed(piratebox_mesh_status('public'), max(0, (int) ($_GET['since'] ?? 0)));
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    echo json_encode($feed, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PARTIAL_OUTPUT_ON_ERROR);
    exit;
}

piratebox_mesh_session_start();
$result = null;

if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'POST') {
    if (!piratebox_mesh_csrf_ok()) {
        $result = ['ok' => false, 'msg' => 'Form expired - reload the page and try again.'];
    } elseif (($_POST['action'] ?? '') === 'redeem') {
        $result = piratebox_mesh_redeem((string) ($_POST['code'] ?? ''));
    } elseif (($_POST['action'] ?? '') === 'leave') {
        unset($_SESSION['mesh_pass'], $_SESSION['mesh_pass_addr']);
        $result = ['ok' => true, 'msg' => 'You are browsing as a visitor again.'];
    } elseif (($_POST['action'] ?? '') === 'send') {
        $who = piratebox_mesh_principal();
        $result = piratebox_mesh_submit($who, (int) ($_POST['channel'] ?? -1), null, (string) ($_POST['text'] ?? ''), piratebox_mesh_status('private'));
        if ($result['ok'] ?? false) {
            $_SESSION['mesh_mine'] = array_slice(array_merge($_SESSION['mesh_mine'] ?? [], [$result['id']]), -20);
        }
    }
}

$st = piratebox_mesh_status('public');
$pol = piratebox_mesh_policy();
$who = piratebox_mesh_principal();
$mineIds = $_SESSION['mesh_mine'] ?? [];
$outbox = piratebox_mesh_read('outbox')['items'] ?? [];
$mine = array_reverse(array_values(array_filter($outbox, static fn($e) => in_array($e['id'] ?? '', $mineIds, true) || ($e['principal'] ?? '') === $who['id'])));
$now = time();
$fsLoc = piratebox_fs_load($now)['location'] ?? [];
// PirateBox's own configured location is already public (Live Display); rounded to ~1 km here.
$home = (is_numeric($fsLoc['lat'] ?? null) && is_numeric($fsLoc['lon'] ?? null))
    ? ['lat' => round((float) $fsLoc['lat'], 2), 'lon' => round((float) $fsLoc['lon'], 2), 'label' => mb_substr((string) ($fsLoc['label'] ?? $fsLoc['city'] ?? 'PirateBox'), 0, 40)]
    : null;
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Mesh Communications - PirateBox</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <?php piratebox_mesh_app_render(['feed' => piratebox_mesh_feed($st), 'home' => $home, 'tz' => piratebox_get_device_timezone()['name'] ?? 'UTC',
        'result' => $result, 'who' => $who, 'pol' => $pol, 'tok' => $_SESSION['mesh_csrf'], 'mine' => $mine, 'tx' => $st['tx'] ?? []]); ?>
    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
