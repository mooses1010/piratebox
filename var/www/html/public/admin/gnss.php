<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
piratebox_admin_session_start();

// Operator GNSS page (2026-12-17, docs/GNSS-DESIGN.md): the full view and
// the switches for what visitors may see. Behind the /admin/ login. The
// position itself follows the private mesh map's rule: not over the open
// visitor Wi-Fi unless the admin login is encrypted.

require_once __DIR__ . '/../../includes/mesh.php';
require_once __DIR__ . '/../../includes/gnss.php';
require_once __DIR__ . '/../../includes/trip.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}
$netOk = piratebox_mesh_operator_net_ok(piratebox_mesh_policy());
$access = $netOk ? PIRATEBOX_GNSS_OPERATOR : ['position' => false, 'motion' => false, 'trip' => false] + PIRATEBOX_GNSS_OPERATOR;
if (($_GET['fetch'] ?? '') === 'trip') {
    piratebox_trip_send_json(piratebox_trip_view($access, true));
    exit;
}
$view = piratebox_gnss_view($access);
if (($_GET['fetch'] ?? '') === '1') {
    piratebox_gnss_send_json($view);
    exit;
}
$result = $_SESSION['trip_result'] ?? null;
unset($_SESSION['trip_result']);
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (!is_string($_POST['csrf_token'] ?? null) || !hash_equals($_SESSION['csrf_token'], $_POST['csrf_token'])) {
        http_response_code(403);
        exit('Invalid CSRF token.');
    }
    if (isset($_POST['trip_action']) || isset($_POST['unit'])) {
        if (isset($_POST['unit'])) {
            $done = piratebox_set_travel_unit(is_string($_POST['unit']) ? $_POST['unit'] : '') ? [true, 'Saved.'] : [false, 'Could not be saved - nothing was changed.'];
        } else {
            $action = is_string($_POST['trip_action']) ? $_POST['trip_action'] : '';
            if (in_array($action, ['reset', 'clear'], true) && empty($_POST['sure'])) {
                $done = [false, 'Not changed: tick the box next to the button first.'];
            } elseif ($action === 'clear' && !$netOk) {
                $done = [false, 'Not changed: the history can only be deleted over the management network or HTTPS admin.'];
            } else {
                session_write_close();              // do not hold up the page's other requests
                $done = piratebox_trip_command($action);
                session_start();
            }
        }
        $_SESSION['trip_result'] = $done;           // and a reload must not repeat the command
        header('Location: /admin/gnss.php', true, 303);
        exit;
    }
    $new = ['status' => isset($_POST['status']), 'motion' => isset($_POST['motion']), 'trip' => isset($_POST['trip']), 'position' => isset($_POST['position'])];
    if ($new['position'] && !piratebox_gnss_policy()['position'] && empty($_POST['confirm'])) {
        $result = [false, 'Not changed: tick the confirmation to make the exact position public.'];
    } elseif (($new['motion'] || $new['trip'] || $new['position']) && !$new['status']) {
        $result = [false, 'Not changed: speed, trips and position can only be public together with receiver status.'];
    } else {
        $result = piratebox_gnss_set_policy($new) ? [true, 'Saved.'] : [false, 'Could not be saved - nothing was changed.'];
    }
}
$policy = piratebox_gnss_policy();
$trips = piratebox_gnss_private()['trips'] ?? null;   // missing or unreadable private file: no trips shown
$running = is_array($trips['trip'] ?? null) ? $trips['trip'] : null;
$trip = piratebox_trip_view($access, true);
$log = $netOk ? piratebox_trip_log(true, true) : null;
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
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/gnss.php'); ?>
        <h1>GNSS <span class="section-tag">operator only</span></h1>
        <?= piratebox_admin_channel_banner() ?>
        <?php if ($result !== null): ?><p><strong class="<?= $result[0] ? 'status-ok' : 'status-bad' ?>"><?= htmlspecialchars($result[1]) ?></strong></p><?php endif; ?>

        <?php if ($trips !== null): ?>
        <h2>Trip</h2>
        <form method="post" class="trip-controls">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <?php if ($running === null): ?>
            <button name="trip_action" value="start">Start a trip</button>
            <?php else: ?>
            <?php if (!empty($running['paused'])): ?><button name="trip_action" value="resume">Resume</button><?php else: ?><button name="trip_action" value="pause">Pause</button><?php endif; ?>
            <button name="trip_action" value="end">End and save</button>
            <button name="trip_action" value="reset">Back to zero</button>
            <label><input type="checkbox" name="sure" value="1"> yes, discard these figures</label>
            <?php endif; ?>
        </form>
        <p class="muted">A trip measures any drive or walk you like. It is separate from voyages, which begin and end by themselves and have their own figures. Trips earn no XP: the Captain's Log counts the distance once, whether a trip is running or not.</p>
        <?php if ($trip !== null) piratebox_trip_render($trip, '/admin/gnss.php?fetch=trip'); ?>
        <?php if ($log !== null && ($log['trips'] || $log['voyages'])): ?>
        <h2>Finished trips and voyages</h2>
        <?php
        $all = array_merge($log['trips'], $log['voyages']);
        usort($all, static fn($a, $b) => $b['started'] <=> $a['started']);
        foreach ($all as $m):
            $tt = piratebox_trip_text(['unit' => $trip['unit'], 'temp_unit' => $trip['temp_unit'], 'now' => null, 'meters' => [$m]]);
            $g = static fn(string $k): string => htmlspecialchars($tt[$m['kind'] . '.' . $k] ?? '—');
            ?>
        <details class="trip-log">
            <summary><strong><?= htmlspecialchars(piratebox_trip_name($m)) ?></strong> <?= htmlspecialchars(piratebox_local_date('Y-m-d H:i', $m['started'])) ?>: <?= $g('dist') ?> in <?= $g('elapsed') ?><?= $m['how'] === 'switched off' ? ' <span class="muted">(closed because PirateBox was off for over 12 hours)</span>' : '' ?></summary>
            <p>Moving <?= $g('moving') ?>, stopped <?= $g('stopped') ?>. Average <?= $g('avg_moving') ?> moving, <?= $g('avg') ?> with stops; top <?= $g('top') ?>.
                Climbed <?= $g('up') ?>, descended <?= $g('down') ?>, between <?= $g('lo') ?> and <?= $g('hi') ?>.
                Good fix <?= $g('coverage') ?> of the time. Battery energy <?= $g('energy') ?> (<?= $g('energy_per') ?>). Mesh stations heard: <?= $g('mesh') ?>.
                In the case: <?= $g('temp') ?>, <?= $g('humidity') ?> humidity, <?= $g('pressure') ?>.<?= $m['interruptions'] ? ' Switched off ' . $m['interruptions'] . ' time(s) on the way.' : '' ?></p>
        </details>
        <?php endforeach; ?>
        <?php endif; ?>
        <?php if ($log !== null && $trip !== null): ?>
        <h2>Lifetime and records</h2>
        <div class="stat-grid trip-more">
            <?php foreach (piratebox_trip_totals($log, $trip['unit']) as [$label, $value, $sub]): ?>
            <div class="stat-card"><span class="stat-label"><?= htmlspecialchars($label) ?></span><span class="stat-value"><?= htmlspecialchars($value) ?></span><span class="stat-sub"><?= htmlspecialchars($sub) ?></span></div>
            <?php endforeach; ?>
        </div>
        <h2>Measurement details</h2>
        <p class="muted">Movement filter: <?= $trip['filter']['moving'] ? 'moving' : 'standing still' ?>. Position jumps rejected since the service started: <?= $trip['filter']['jumps'] ?>.
            Altitude from <?= $trip['filter']['pressure'] ? 'satellites steadied by air pressure' : 'satellites alone' ?>. Saved <?= $trip['saved_at'] === null ? 'never yet' : htmlspecialchars(piratebox_gnss_ago(time() - $trip['saved_at'])) ?>.</p>
        <form method="post" class="trip-controls">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <button name="trip_action" value="clear" class="danger-button">Delete the trip history</button>
            <label><input type="checkbox" name="sure" value="1"> finished trips, lifetime totals and records, for good</label>
        </form>
        <p class="muted">This leaves the Captain's Log, its voyages and achievements untouched.</p>
        <?php endif; ?>
        <form method="post" class="trip-controls">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <label for="trip-unit">Travel units</label>
            <select name="unit" id="trip-unit">
                <?php foreach (['auto' => 'As the temperature (°F: miles, °C: kilometres)', 'metric' => 'Metric: km, km/h, m', 'imperial' => 'Imperial: mi, mph, ft', 'nautical' => 'Nautical: nmi, knots, ft'] as $k => $label): ?>
                <option value="<?= $k ?>"<?= piratebox_travel_unit_choice() === $k ? ' selected' : '' ?>><?= $label ?></option>
                <?php endforeach; ?>
            </select>
            <button type="submit">Save units</button>
        </form>
        <?php endif; ?>

        <h2>What visitors can see</h2>
        <form method="post" class="admin-action-form gnss-policy">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <label><input type="checkbox" name="status" value="1"<?= $tick('status') ?>> <strong>Receiver status</strong>: fix or no fix, satellite counts, signal strength, satellite time. Says nothing about where PirateBox is.</label>
            <label><input type="checkbox" name="motion" value="1"<?= $tick('motion') ?>> <strong>Speed, course and altitude</strong>. Off by default: altitude and movement can hint at a place.</label>
            <label><input type="checkbox" name="trip" value="1"<?= $tick('trip') ?>> <strong>Voyage Computer</strong>: distance and time of the trip or voyage in progress, and travel figures in the Captain's Log. Off by default. Speeds, altitude and the elevation profile appear only if the switch above is on too (an average speed can be worked out from distance and time). Finished manual trips are never public.</label>
            <label><input type="checkbox" name="position" value="1"<?= $tick('position') ?>> <strong>Exact position</strong>, last known position, map and sky plot. Off by default. Anyone on the Wi-Fi could read it.</label>
            <?php if (!$policy['position']): ?><label><input type="checkbox" name="confirm" value="1"> I want anyone who connects to see exactly where this PirateBox is.</label><?php endif; ?>
            <button type="submit">Save visibility</button>
        </form>
        <p class="muted">These apply to the public <a href="/utility/navigation/">Navigation page</a>, Live Display and the Captain's Log. Live Display never shows a position, and the OLED never shows coordinates. No track is recorded: trips keep distances and heights but no places, and only the current and the last valid position exist, in memory, until power-off. Nothing is sent over the mesh radio or the Internet. The Captain's Log receives distance travelled and metres climbed, never places.</p>

        <?php if (!$view['installed']): ?>
            <div class="help-note"><p><strong>No GNSS receiver has been seen on this PirateBox.</strong></p></div>
        <?php else: ?>
            <?php if (!$netOk): ?><p class="status-bad">The position is only shown over the management network or HTTPS admin, not over the open visitor Wi-Fi where this login is not encrypted.</p>
            <?php elseif (!$view['private_readable']): ?><p class="status-bad">The supervisor's position file cannot be read by the web server. If the supervisor has only just started, wait a moment. Otherwise run: sudo bash tools/allow_gnss_position_file.sh</p><?php endif; ?>
            <?php piratebox_gnss_render($view, '/admin/gnss.php?fetch=1', $trip === null); ?>
        <?php endif; ?>
    </div>
</body>

</html>
