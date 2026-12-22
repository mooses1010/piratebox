<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Private operator mesh map (2026-12-05, docs/MESH-DESIGN.md §16).
//
// Behind the /admin/ login. Shows the EXACT positions nodes broadcast,
// read from the daemon's private status, including the radio's stored
// (historical) positions and PirateBox's own bounded position history per
// node. Refused from the open visitor Wi-Fi unless the admin login is
// encrypted (HTTPS) - the same rule as the rest of radio administration.
// Visitors never reach this data: /mesh/ is built only from public.json,
// where positions are absent or already rounded by the daemon.

require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
require_once __DIR__ . '/../../includes/fieldsync.php';
require_once __DIR__ . '/../../includes/mesh.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$pol = piratebox_mesh_policy();
$netOk = piratebox_mesh_operator_net_ok($pol);

/** Operator view of every node with a position, exact, plus its history. */
function piratebox_mesh_admin_map_nodes(array $st): array
{
    // Several radios (2026-12-10): every radio's nodes, one marker per node
    // (protocol + node ID); "Heard by" names the radios, newest report wins.
    $list = is_array($st['radios'] ?? null) && count(array_filter($st['radios'], static fn($x) => is_array($x) && ($x['designation'] ?? '') !== 'archive')) > 1 ? $st['radios'] : null;
    if ($list === null) return piratebox_mesh_admin_map_nodes_one($st);
    $by = [];
    foreach ($list as $r) {
        if (!is_array($r)) continue;
        $label = is_string($r['label'] ?? null) ? mb_substr($r['label'], 0, 40) : 'Radio';
        $proto = is_string($r['protocol'] ?? null) ? $r['protocol'] : '';
        foreach (piratebox_mesh_admin_map_nodes_one($r) as $n) {
            $k = $proto . ':' . $n['key'];
            $src = array_merge($by[$k]['sources'] ?? [], [$label]);
            if (!isset($by[$k]) || ($n['last_heard'] ?? 0) > ($by[$k]['last_heard'] ?? 0)) {
                $old = $by[$k] ?? null;
                $by[$k] = $n;
                if ($n['position'] === null && $old && $old['position'] !== null) {   // keep a position the other radio heard
                    foreach (['position', 'pos_at', 'track'] as $f) $by[$k][$f] = $old[$f];
                }
            } elseif ($by[$k]['position'] === null && $n['position'] !== null) {
                foreach (['position', 'pos_at', 'track'] as $f) $by[$k][$f] = $n[$f];
            }
            $by[$k]['sources'] = $src;
            $by[$k]['key'] = $k;
        }
    }
    return array_values($by);
}

function piratebox_mesh_admin_map_nodes_one(array $st): array
{
    $out = [];
    $num = static fn($v) => (is_int($v) || is_float($v)) && is_finite((float) $v) ? $v : null;
    $str = static fn($v, int $n) => is_string($v) && $v !== '' ? mb_substr(preg_replace('/[\x00-\x1F\x7F]+/u', ' ', $v) ?? '', 0, $n) : null;
    foreach ($st['nodes'] ?? [] as $n) {
        if (!is_array($n)) continue;
        $p = is_array($n['position'] ?? null) ? $n['position'] : null;
        $lat = $num($p['lat'] ?? null);
        $lon = $num($p['lon'] ?? null);
        $hasPos = $lat !== null && $lon !== null && abs($lat) <= 90 && abs($lon) <= 180 && !($lat == 0 && $lon == 0);
        $track = [];
        foreach (is_array($n['track'] ?? null) ? $n['track'] : [] as $t) {
            if (is_array($t) && count($t) === 3 && $num($t[0]) !== null && $num($t[1]) !== null && $num($t[2]) !== null) $track[] = [(int) $t[0], (float) $t[1], (float) $t[2]];
        }
        $live = $num($n['heard_live'] ?? null);
        $radio = $num($n['last_heard'] ?? null);
        $out[] = [
            'key' => $str($n['node_id'] ?? null, 16) ?? $str($n['name'] ?? null, 40) ?? ('n' . count($out)),
            'name' => $str($n['name'] ?? null, 40), 'short' => $str($n['short'] ?? null, 8), 'node_id' => $str($n['node_id'] ?? null, 16),
            'position' => $hasPos ? ['lat' => (float) $lat, 'lon' => (float) $lon, 'precision' => 'exact'] : null,
            // pos_at is PirateBox's own clock; positions only in the radio's stored list have none
            'pos_at' => $hasPos && $num($n['pos_at'] ?? null) ? (int) $n['pos_at'] : null,
            'heard' => $live ? (int) $live : null, 'radio_heard' => $radio ? (int) $radio : null,
            'last_heard' => (int) max($live ?? 0, $radio ?? 0) ?: null,
            'snr' => $num($n['live_snr'] ?? $n['snr'] ?? null), 'rssi' => $num($n['live_rssi'] ?? null),
            'hops' => $num($n['live_hops'] ?? $n['hops'] ?? null), 'route' => $str($n['live_route'] ?? null, 8),
            'hw_model' => $str($n['hw_model'] ?? null, 40), 'role' => $str($n['role'] ?? null, 24),
            'track' => $track,
        ];
    }
    return $out;
}

$st = $netOk ? piratebox_mesh_status('private') : [];
$nodes = $netOk ? piratebox_mesh_admin_map_nodes($st) : [];
if ($netOk && ($_GET['fetch'] ?? '') === 'nodes') {
    header('Content-Type: application/json');
    echo json_encode(['now' => time(), 'nodes' => $nodes], JSON_UNESCAPED_UNICODE | JSON_PARTIAL_OUTPUT_ON_ERROR);
    exit;
}
$fsLoc = piratebox_fs_load(time())['location'] ?? [];
$home = (is_numeric($fsLoc['lat'] ?? null) && is_numeric($fsLoc['lon'] ?? null))
    ? ['lat' => (float) $fsLoc['lat'], 'lon' => (float) $fsLoc['lon'], 'label' => mb_substr((string) ($fsLoc['label'] ?? $fsLoc['city'] ?? 'PirateBox'), 0, 40)] : null;
$withPos = count(array_filter($nodes, static fn($n) => $n['position'] !== null));
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Mesh map (private) - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="sit-page mesh-page mesh-app">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; <a href="/admin/mesh.php">Mesh Communications</a> &rsaquo; Private map</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/mesh.php'); ?>
        <h1>Mesh map <span class="mesh-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <?php if (!$netOk): ?>
            <p class="sit-warning">Exact node positions are only shown over the management network or HTTPS admin, not the open visitor Wi-Fi where this login is not encrypted.</p>
        <?php else: ?>
            <p class="muted">Exact positions as each node broadcast them - <?= $withPos ?> of <?= count($nodes) ?> known nodes reported one. Solid markers: position heard by PirateBox in the last 24 h. Dashed: older, or only in the radio's stored list. The dashed orange line is one node's own reported positions over time (up to 24 points, 7 days, recorded by PirateBox). Nothing is estimated from signal strength, and no lines are drawn between different nodes. Visitors see positions only if you enable them, rounded on PirateBox (<a href="/admin/mesh.php#visibility">visibility settings</a>).</p>
            <section class="sit-card mesh-card"><div id="mesh-admin-map"></div></section>
            <script type="application/json" id="mesh-admin-boot"><?= json_encode(['nodes' => $nodes, 'home' => $home, 'now' => time(), 'tz' => piratebox_get_device_timezone()['name'] ?? 'UTC'], JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE | JSON_PARTIAL_OUTPUT_ON_ERROR) ?></script>
            <script src="/assets/pb-geo.js"></script>
            <script src="/assets/mesh-map.js"></script>
            <script>
            (function () {
                var b = JSON.parse(document.getElementById('mesh-admin-boot').textContent), skew = b.now - Date.now() / 1000;
                function now() { return Date.now() / 1000 + skew; }
                function ago(t) { if (!t) return 'never'; var d = Math.max(0, now() - t); return d < 45 ? 'just now' : d < 3600 ? Math.round(d / 60) + ' min ago' : d < 86400 ? Math.round(d / 3600) + ' h ago' : Math.round(d / 86400) + ' d ago'; }
                function fmt(t) { try { return new Intl.DateTimeFormat(undefined, { timeZone: b.tz, month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(t * 1000)); } catch (e) { return new Date(t * 1000).toLocaleString(); } }
                if (!window.PBMeshMap) {
                    document.getElementById('mesh-admin-map').textContent = 'The map component could not be loaded (/assets/mesh-map.js). Reload the page; if it persists, check that the latest PirateBox deploy completed.';
                    return;
                }
                var api;
                try {
                    api = window.PBMeshMap.mount(document.getElementById('mesh-admin-map'), { nodes: b.nodes, home: b.home, exact: true, tracks: true, now: now, ago: ago, fmt: fmt });
                } catch (e) {
                    document.getElementById('mesh-admin-map').textContent = 'The map could not be drawn (' + (e && e.message ? e.message : 'error') + '). Reload the page; the node list on the Mesh admin page still works.';
                    return;
                }
                setInterval(function () {
                    if (document.hidden) return;
                    fetch('?fetch=nodes', { cache: 'no-store', credentials: 'same-origin' }).then(function (r) { return r.ok ? r.json() : null; })
                        .then(function (j) { if (j) { skew = j.now - Date.now() / 1000; api.update(j.nodes); } }).catch(function () { });
                }, 60000);
            }());
            </script>
        <?php endif; ?>
    </div>
    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
