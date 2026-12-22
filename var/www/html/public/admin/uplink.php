<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Wi-Fi uplink admin (2026-12-05, docs/WIRELESS-UPLINK-DESIGN.md). Lets the
// operator use the Pi's ONBOARD Wi-Fi to reach the internet for FieldSync
// (e.g. a hotel network). The visitor access point (the ALFA adapter) is
// never touched. Off until the operator enables it in a supervised step;
// until then this page only explains what is missing.
//
// Passphrases are accepted only over HTTPS admin (or on the box itself),
// go straight to the root helper through a RAM-only inbox, and are never
// shown, logged or stored by this page.

require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/uplink.php';
require_once __DIR__ . '/../../includes/fieldsync.php';

if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$chan = piratebox_admin_channel();
$secureChannel = in_array($chan, ['encrypted', 'local'], true);
$result = null;
$scan = null;

if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'POST') {
    if (empty($_POST['csrf_token']) || !hash_equals($_SESSION['csrf_token'], (string) $_POST['csrf_token'])) {
        $result = ['ok' => false, 'msg' => 'Form expired - reload the page and try again.'];
    } else {
        $action = (string) ($_POST['action'] ?? '');
        $uuid = (string) ($_POST['uuid'] ?? '');
        switch ($action) {
            case 'scan':
                $r = piratebox_uplink_request('scan', [], 50.0);
                if ($r['ok']) {
                    $scan = $r['networks'] ?? [];
                } else {
                    $result = ['ok' => false, 'msg' => piratebox_uplink_error_text((string) $r['error'])];
                }
                break;
            case 'add':
                if (!$secureChannel) {
                    // Refused here AND never forwarded: a passphrase must not
                    // have crossed the open Wi-Fi in clear text.
                    $result = ['ok' => false, 'msg' => 'For safety, Wi-Fi passwords can only be entered over HTTPS admin (https://10.0.0.1/admin/uplink.php). Nothing was saved.'];
                    break;
                }
                $ssid = (string) ($_POST['ssid'] ?? '');
                $open = !empty($_POST['open']);
                $psk = $open ? null : (string) ($_POST['psk'] ?? '');
                unset($_POST['psk']);
                $r = piratebox_uplink_request('add', ['ssid' => $ssid, 'psk' => $psk]);
                $psk = null;
                $result = $r['ok']
                    ? ['ok' => true, 'msg' => 'Saved "' . $ssid . '".' . ($open ? ' Open network: PirateBox will join it only when you press Connect.' : ' PirateBox may join it automatically when it is in range and Ethernet has no internet.')]
                    : ['ok' => false, 'msg' => piratebox_uplink_error_text((string) $r['error'])];
                break;
            case 'up':
            case 'down':
            case 'forget':
                $r = piratebox_uplink_request($action, ['uuid' => $uuid], $action === 'up' ? 60.0 : 20.0);
                $result = $r['ok']
                    ? ['ok' => true, 'msg' => ['up' => 'Connected. FieldSync will check for internet within a minute.', 'down' => 'Disconnected.', 'forget' => 'Network forgotten (its saved password is deleted).'][$action]]
                    : ['ok' => false, 'msg' => piratebox_uplink_error_text((string) $r['error'])];
                break;
        }
    }
}

$available = piratebox_uplink_available();
$status = $available ? piratebox_uplink_request('status', [], 8.0) : ['ok' => false, 'error' => 'not_installed'];
$profiles = ($available && !empty($status['enabled'])) ? piratebox_uplink_request('list', [], 10.0) : ['ok' => false];
$fs = piratebox_fs_load();
$up = is_array($fs['status']['uplink'] ?? null) ? $fs['status']['uplink'] : [];
$tls = piratebox_admin_tls_info();
$tok = $h($_SESSION['csrf_token']);
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Wi-Fi uplink - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="sit-page admin-fs">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; Wi-Fi uplink</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/uplink.php'); ?>
        <h1>Wi-Fi uplink</h1>
        <?= piratebox_admin_channel_banner() ?>
        <p class="muted">Optional: let PirateBox use its <strong>built-in</strong> Wi-Fi to reach the internet for <a href="/admin/fieldsync.php">FieldSync</a> when no Ethernet with internet is available. Visitors keep using PirateBox's own Wi-Fi exactly as before and <strong>never</strong> get internet access through it. Ethernet is always preferred.</p>

        <?php if ($result): ?>
            <p class="<?= $result['ok'] ? 'status-ok' : 'status-bad' ?>"><strong><?= $h($result['msg']) ?></strong></p>
        <?php endif; ?>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Status</h2></div>
            <?php if (!$available || !$status['ok']): ?>
                <p class="sit-warning">The Wi-Fi uplink is <strong>not enabled</strong> on this PirateBox. Everything else works without it.</p>
                <p class="muted">Enabling it is a one-time, supervised system change (docs/WIRELESS-UPLINK-DESIGN.md §8). Before then:</p>
                <ul>
                    <li><?= !empty($tls['enforced']) ? '<span class="status-ok">Done</span>' : 'Pending' ?> - HTTPS-only admin, so Wi-Fi passwords never cross the open network in clear text.</li>
                    <li>Pending - the field firewall (no management services on untrusted networks).</li>
                    <li>Pending - the onboard radio handed to NetworkManager (today it is deliberately left unused).</li>
                </ul>
            <?php else: ?>
                <dl class="sit-facts">
                    <dt>Onboard Wi-Fi</dt><dd><?= $h($status['interface'] ?? 'wlan0') ?> &middot; <?= !empty($status['enabled']) ? $h($status['device_state'] ?? '') : 'not enabled' ?></dd>
                    <dt>Connected to</dt><dd><?= !empty($status['connected']) ? ($status['profile'] === 'other' ? 'a network not saved here' : 'a saved network') : 'nothing' ?></dd>
                    <dt>FieldSync is using</dt><dd><?= ($up['kind'] ?? 'ethernet') === 'wifi' ? 'Wi-Fi' : 'Ethernet' ?> &middot; <?= $h($up['state'] ?? 'unknown') ?></dd>
                </dl>
            <?php endif; ?>
        </section>

        <?php if ($available && $status['ok'] && !empty($status['enabled'])): ?>
        <section class="sit-card">
            <div class="sit-card-head"><h2>Saved networks</h2></div>
            <?php $plist = $profiles['ok'] ? ($profiles['profiles'] ?? []) : []; ?>
            <?php if (!$plist): ?><p class="muted">None yet.</p><?php endif; ?>
            <ul>
            <?php foreach ($plist as $p): ?>
                <li><strong><?= $h($p['ssid'] ?? '') ?></strong> <span class="muted"><?= !empty($p['autoconnect']) ? 'joins automatically' : 'manual only' ?></span>
                    <?php foreach (['up' => 'Connect', 'down' => 'Disconnect', 'forget' => 'Forget'] as $act => $label): ?>
                    <form method="post" style="display:inline"><input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="<?= $act ?>"><input type="hidden" name="uuid" value="<?= $h($p['uuid'] ?? '') ?>"><button type="submit"><?= $label ?></button></form>
                    <?php endforeach; ?>
                </li>
            <?php endforeach; ?>
            </ul>
        </section>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Nearby networks</h2></div>
            <form method="post" class="admin-action-form" style="max-width:none"><input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="scan"><button type="submit">Scan (onboard Wi-Fi only)</button></form>
            <?php if (is_array($scan)): ?>
                <div class="sit-table-wrap"><table class="sit-table">
                    <thead><tr><th>Network</th><th>Signal</th><th>Band / channel</th><th>Security</th></tr></thead>
                    <tbody>
                    <?php foreach ($scan as $n): ?>
                        <tr><td><?= $h($n['ssid'] ?? '') ?></td><td><?= (int) ($n['signal'] ?? 0) ?>%</td><td><?= $h(($n['band'] ?? '') . ' / ' . ($n['channel'] ?? '')) ?></td><td><?= !empty($n['open']) ? 'open (no password)' : $h($n['security'] ?? '') ?></td></tr>
                    <?php endforeach; ?>
                    </tbody>
                </table></div>
                <?php if (!$scan): ?><p class="muted">No networks found.</p><?php endif; ?>
            <?php endif; ?>
        </section>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Add a network</h2></div>
            <?php if (!$secureChannel): ?>
                <p class="sit-warning">Passwords can only be entered over <a href="https://10.0.0.1/admin/uplink.php">HTTPS admin</a>. This page is plain HTTP.</p>
            <?php else: ?>
                <form method="post" class="admin-action-form" style="max-width:none" autocomplete="off">
                    <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="add">
                    <label>Network name (SSID) <input type="text" name="ssid" maxlength="32" required autocomplete="off"></label>
                    <label>Password <input type="password" name="psk" maxlength="64" autocomplete="new-password"></label>
                    <label><input type="checkbox" name="open" value="1"> Open network (no password) - PirateBox will not join it automatically</label>
                    <button type="submit">Save network</button>
                </form>
                <p class="muted">Hotel or caf&eacute; login pages ("captive portals") cannot be completed by PirateBox; FieldSync will report them. A phone hotspot or an Ethernet port is the practical alternative.</p>
            <?php endif; ?>
        </section>
        <?php endif; ?>
    </div>
</body>

</html>
