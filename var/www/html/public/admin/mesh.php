<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// Mesh Communications - operator page (2026-12-04, docs/MESH-DESIGN.md §6-7).
//
// Behind the /admin/ Basic Auth. Because that login travels as plain HTTP,
// any action that changes what the radio may transmit, or that reveals
// private traffic, is refused when the request comes from the open visitor
// Wi-Fi unless the operator explicitly allowed it (policy
// allow_operator_over_wifi). Switching website transmission OFF is always
// allowed, from anywhere, as a safety stop.

require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/mesh.php';

if (empty($_SESSION['csrf_token'])) $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$pol = piratebox_mesh_policy();
$netOk = piratebox_mesh_operator_net_ok($pol);
$result = null;
$newCode = null;
// Discovery settings that survive every rewrite of selection.json.
$keepSel = static function (array $d): array {
    $out = [];
    // 'internal' = pre-2026-12-10 designations by USB fingerprint: kept only so the
    // operator can see and forget them; the daemon never trusts them.
    foreach (['ignored', 'approve', 'internal'] as $k) $out[$k] = array_values(array_filter(is_array($d[$k] ?? null) ? $d[$k] : [], 'is_string'));
    $out['internal_radios'] = array_values(array_filter(is_array($d['internal_radios'] ?? null) ? $d['internal_radios'] : [], 'piratebox_mesh_valid_radio_key'));
    $out['auto_identify_new'] = !empty($d['auto_identify_new']);
    return $out;
};

$savePolicy = static function (array $p): array {
    return piratebox_mesh_update('policy', static function (array &$d) use ($p) {
        $d = $p;
        return ['write' => true, 'msg' => 'Saved.'];
    });
};

if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'POST') {
    $action = (string) ($_POST['action'] ?? '');
    if (empty($_POST['csrf_token']) || !hash_equals($_SESSION['csrf_token'], (string) $_POST['csrf_token'])) {
        $result = ['ok' => false, 'msg' => 'Form expired - reload the page and try again.'];
    } elseif ($action === 'tx_off') {
        $pol['web_tx_enabled'] = false;
        $result = $savePolicy($pol);
        if ($result['ok']) $result['msg'] = 'Website transmission is OFF. Nothing more will be sent from PirateBox (messages already handed to the radio may still go out).';
    } elseif (!$netOk) {
        $result = ['ok' => false, 'msg' => 'Refused: radio administration is only accepted from the management network (Ethernet/SSH), not the open visitor Wi-Fi, because the admin login is not encrypted there.'];
    } else {
        switch ($action) {
            case 'tx_on':
                $pol['web_tx_enabled'] = true;
                $result = $savePolicy($pol);
                if ($result['ok']) $result['msg'] = 'Website transmission is ON, within the limits below.';
                break;
            case 'mode':
                $mode = (string) ($_POST['mode'] ?? '');
                if (!in_array($mode, ['auto', 'off'], true)) { $result = ['ok' => false, 'msg' => 'Unknown mode.']; break; }
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($mode, $keepSel) {
                    $d = ['mode' => $mode, 'changed_at' => time()] + $keepSel($d);
                    return ['write' => true, 'msg' => $mode === 'auto'
                        ? 'Automatic: PirateBox reconnects radios it has identified before, and devices you approve with "Identify". Other devices stay closed.'
                        : 'Mesh radio off: PirateBox has closed any radio connection and opens nothing.'];
                });
                break;
            case 'designate':
                // The identity comes from the radio connected right now, as it reported
                // itself to the daemon - never from the form, a USB port or a serial number.
                // Several radios: the form names which one, but it is accepted only if
                // that identity is connected and verified right now.
                $priv = piratebox_mesh_status('private');
                $want = (string) ($_POST['radio'] ?? '');
                $live = piratebox_mesh_verified_radio_keys($priv);
                $rk = $want === '' ? (count($live) === 1 ? $live[0] : null) : (in_array($want, $live, true) ? $want : null);
                if (!piratebox_mesh_valid_radio_key($rk)) {
                    $result = ['ok' => false, 'msg' => 'No radio with a confirmed identity is connected. Wait until the radio is connected and its node ID is shown, then try again.'];
                    break;
                }
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($rk, $keepSel) {
                    $d = array_merge($d, $keepSel($d));
                    $prev = array_values(array_diff($d['internal_radios'], [$rk]));
                    $d['internal_radios'] = [$rk];   // exactly one internal radio; others stay external
                    unset($d['internal']);           // the old by-port mark is superseded
                    return ['write' => true, 'msg' => 'Designated ' . $rk . ' as PirateBox\'s own internal radio. It keeps this designation on any USB port; any other radio is external.'
                        . ($prev ? ' Replaced: ' . implode(', ', $prev) . '.' : '')
                        . ' PirateBox does not rename or reconfigure it.'];
                });
                break;
            case 'undesignate':
                $rk = (string) ($_POST['radio'] ?? '');
                if (!piratebox_mesh_valid_radio_key($rk)) { $result = ['ok' => false, 'msg' => 'Unknown radio.']; break; }
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($rk, $keepSel) {
                    $d = array_merge($d, $keepSel($d));
                    if (!in_array($rk, $d['internal_radios'], true)) return ['write' => false, 'ok' => false, 'msg' => 'That radio is not designated as internal.'];
                    $d['internal_radios'] = array_values(array_diff($d['internal_radios'], [$rk]));
                    return ['write' => true, 'msg' => $rk . ' is no longer PirateBox\'s internal radio. It is treated as an external radio, and website transmission cannot use it.'];
                });
                break;
            case 'forget_legacy':
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($keepSel) {
                    $d = array_merge($d, $keepSel($d));
                    unset($d['internal']);
                    return ['write' => true, 'msg' => 'Forgot the old USB-port designation.'];
                });
                break;
            case 'identify':
                $fp = (string) ($_POST['fp'] ?? '');
                if ($fp === '' || strlen($fp) > 120) { $result = ['ok' => false, 'msg' => 'Unknown device.']; break; }
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($fp, $keepSel) {
                    $d = array_merge($d, $keepSel($d));
                    $d['approve'] = array_slice(array_values(array_unique(array_merge($d['approve'], [$fp]))), -20);
                    if (($d['mode'] ?? 'auto') === 'off') $d['mode'] = 'auto';
                    return ['write' => true, 'msg' => 'PirateBox will check that device once (it listens first, then sends one read-only identification request) and connect if it is a supported radio. Nothing on the radio is changed. (Approving a USB device to be opened is not the same as trusting the radio: which radio it is comes from the radio\'s own report.)'];
                });
                break;
            case 'auto_new':
                $on = ($_POST['on'] ?? '') === '1';
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($on, $keepSel) {
                    $d = array_merge($d, $keepSel($d));
                    $d['auto_identify_new'] = $on;
                    return ['write' => true, 'msg' => $on
                        ? 'New devices on native-USB radio chips (Espressif, nRF52, RP2040, Seeed) will be identified without asking (listen first, then read-only requests). Generic USB-serial chips (CP210x, CH340) still wait for Identify - many non-radio devices use them. Opening a port can reset some boards.'
                        : 'New devices stay closed until you choose "Identify". Radios identified before still reconnect automatically.'];
                });
                break;
            case 'ignore': case 'unignore':
                $dev = (string) ($_POST['device'] ?? '');
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($dev, $action) {
                    $ign = array_values(array_filter(is_array($d['ignored'] ?? null) ? $d['ignored'] : [], 'is_string'));
                    $ign = $action === 'ignore' ? array_values(array_unique(array_merge($ign, [$dev]))) : array_values(array_diff($ign, [$dev]));
                    $d['ignored'] = array_slice($ign, -20);
                    return ['write' => true, 'msg' => $action === 'ignore' ? 'Automatic mode will not touch that device.' : 'Automatic mode may try that device again.'];
                });
                break;
            case 'clear':
                $what = array_values(array_intersect((array) ($_POST['what'] ?? []), ['messages', 'direct', 'nodes', 'activity']));
                if (!$what) { $result = ['ok' => false, 'msg' => 'Choose what to clear.']; break; }
                $result = piratebox_mesh_update('control', static function (array &$d) use ($what) {
                    $d = ['id' => bin2hex(random_bytes(8)), 'clear' => $what, 'at' => time()];
                    return ['write' => true, 'msg' => 'Cleared within a few seconds: ' . implode(', ', $what) . '.'];
                });
                break;
            case 'select':
                $proto = (string) ($_POST['protocol'] ?? '');
                $dev = (string) ($_POST['device'] ?? '');
                if (!in_array($proto, ['auto', 'meshtastic', 'meshcore', 'mock-meshtastic', 'mock-meshcore'], true)) {
                    $result = ['ok' => false, 'msg' => 'Choose a protocol.'];
                    break;
                }
                $priv = piratebox_mesh_status('private');
                $found = null;
                foreach ($priv['devices'] ?? [] as $d) if (($d['id'] ?? '') === $dev) $found = $d;
                if (!str_starts_with($proto, 'mock-') && (!$found || !empty($found['reserved']))) {
                    $result = ['ok' => false, 'msg' => 'That device is not available (it may be reserved for the hardware supervisor).'];
                    break;
                }
                $sel = ['mode' => 'manual', 'enabled' => true, 'protocol' => $proto, 'device' => str_starts_with($proto, 'mock-') ? null : $dev,
                        'serial' => $found['serial'] ?? null, 'selected_at' => time()] + $keepSel(piratebox_mesh_read('selection'));
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($sel) { $d = $sel; return ['write' => true, 'msg' => 'Radio selected. The mesh service connects within a few seconds; it only reads the radio and never changes its settings.']; });
                break;
            case 'deselect':
                $result = piratebox_mesh_update('selection', static function (array &$d) use ($keepSel) { $d = ['mode' => 'off', 'enabled' => false] + $keepSel($d); return ['write' => true, 'msg' => 'Radio released (mode: off). PirateBox has closed its connection.']; });
                break;
            case 'save_policy':
                $tx = array_map('intval', (array) ($_POST['tx'] ?? []));
                $raw = $pol;
                // Approvals are per radio + channel index + name. Keys for channels
                // not on the current radio are kept unless explicitly unticked here.
                $shown = array_map('strval', (array) ($_POST['ckey_shown'] ?? []));
                $ticked = array_map('strval', (array) ($_POST['pub_key'] ?? []));
                $raw['public_channel_keys'] = array_values(array_unique(array_merge(array_diff($pol['public_channel_keys'], $shown), array_intersect($ticked, $shown))));
                $raw['tx_channels'] = $tx;
                foreach (['show_nodes_public', 'show_positions', 'show_identity_public', 'moderation_enabled', 'allow_operator_over_wifi',
                          'show_stats_public', 'show_history_public', 'show_radio_settings_public', 'show_channel_names_public', 'show_node_ids_public',
                          'auto_public_standard', 'show_sender_names_public'] as $k) $raw[$k] = !empty($_POST[$k]);
                $raw['position_precision'] = (string) ($_POST['position_precision'] ?? 'area');
                foreach (PIRATEBOX_MESH_LIMIT_BOUNDS as $k => [$lo]) {
                    if (isset($_POST['lim'][$k]) && is_numeric($_POST['lim'][$k])) $raw['limits'][$k] = is_float($lo) ? (float) $_POST['lim'][$k] : (int) $_POST['lim'][$k];
                }
                $result = $savePolicy(piratebox_mesh_clean_policy($raw));
                break;
            case 'create_pass':
                $kind = ($_POST['kind'] ?? '') === 'trusted' ? 'trusted' : 'guest';
                $r = piratebox_mesh_create_pass($kind, (string) ($_POST['label'] ?? ''), (float) ($_POST['hours'] ?? 2),
                    (int) ($_POST['per_window'] ?? 3), !empty($_POST['dm']), array_map('intval', (array) ($_POST['channels'] ?? [])));
                $result = ['ok' => $r['ok'], 'msg' => $r['ok'] ? 'Pass created. Give this code to the person; it is shown only once.' : $r['msg']];
                $newCode = $r['code'] ?? null;
                break;
            case 'revoke':
                $result = piratebox_mesh_revoke_pass((string) ($_POST['id'] ?? ''));
                break;
            case 'approve': case 'reject': case 'delete':
                $result = piratebox_mesh_moderate((string) ($_POST['id'] ?? ''), $action);
                break;
            case 'op_send':
                $dest = trim((string) ($_POST['dest'] ?? ''));
                $result = piratebox_mesh_submit(['kind' => 'operator', 'id' => 'operator', 'label' => 'Operator', 'pass' => null],
                    (int) ($_POST['channel'] ?? 0), $dest === '' ? null : $dest, (string) ($_POST['text'] ?? ''), piratebox_mesh_status('private'));
                break;
            default:
                $result = ['ok' => false, 'msg' => 'Unknown action.'];
        }
    }
    $pol = piratebox_mesh_policy();
}

$st = piratebox_mesh_status('private');
$conn = piratebox_mesh_conn_label($st);
$sel = piratebox_mesh_read('selection');
$caps = $st['capabilities'] ?? [];
$chanName = [];
foreach ($st['channels'] ?? [] as $c) $chanName[(int) $c['index']] = $c['name'];
$outbox = array_reverse(piratebox_mesh_read('outbox')['items'] ?? []);
$pending = array_values(array_filter($outbox, static fn($e) => ($e['status'] ?? '') === 'pending_review'));
$passes = array_reverse(piratebox_mesh_read('passes')['items'] ?? []);
$now = time();
$tok = $h($_SESSION['csrf_token']);
$form = static fn(string $action, string $inner = '', string $cls = '') => '<form method="post" class="admin-inline-form ' . $cls . '" style="display:inline"><input type="hidden" name="csrf_token" value="' . $GLOBALS['tok'] . '"><input type="hidden" name="action" value="' . $action . '">' . $inner . '</form>';
$LIMIT_LABELS = [
    'guest_per_window' => 'Messages per guest / 10 min', 'trusted_per_window' => 'Messages per trusted user / 10 min',
    'guests_total_per_window' => 'All guests combined / 10 min', 'non_operator_total_per_window' => 'Everyone except operator / 10 min',
    'operator_reserve_per_window' => 'Extra capacity reserved for operator / 10 min', 'max_text_bytes' => 'Maximum message size (bytes)',
    'dedupe_minutes' => 'Block identical messages for (min)', 'spacing_s' => 'Minimum gap between website messages (s)',
    'cooldown_s' => 'Per-person cooldown (s)', 'channel_util_guest_max' => 'Pause guests above channel use (%)',
    'channel_util_all_max' => 'Pause all but operator above channel use (%)', 'airtime_guest_s_per_window' => 'Guest airtime budget (s / 10 min)',
    'queue_max' => 'Queue size', 'pending_expire_h' => 'Unreviewed submissions expire after (h)',
    'queued_expire_min' => 'Approved but unsent messages expire after (min)', 'visitor_submissions_per_hour' => 'Visitor submissions per person / hour (0 = closed)',
];
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Mesh - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="sit-page mesh-page">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; Mesh Communications</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/mesh.php'); ?>
        <h1>Mesh Communications</h1>
        <?= piratebox_admin_channel_banner() ?>
        <p class="sit-small"><a href="/mesh/">Visitor page</a> &middot; <a href="/admin/mesh-map.php">Private map (exact positions)</a> &middot; <a href="/admin/mesh-preview.php">Layout preview with sample data</a></p>

        <?php if ($result): ?><p class="<?= !empty($result['ok']) ? 'status-ok' : 'status-bad' ?>" role="status"><strong><?= $h($result['msg'] ?? '') ?></strong></p><?php endif; ?>
        <?php if ($newCode): ?><p class="mesh-code">Pass code: <strong><?= $h($newCode) ?></strong> <span class="muted sit-small">- the person enters it on <a href="/mesh/">/mesh/</a>. It works only from the device that redeems it.</span></p><?php endif; ?>
        <?php if (!$netOk): ?>
            <p class="sit-warning">You are connected over the open visitor Wi-Fi, where the admin login is not encrypted. Radio administration and private messages are hidden here; use the management network (Ethernet) instead. The <strong>Stop</strong> button still works.</p>
        <?php endif; ?>

        <section class="sit-card mesh-card">
            <div class="sit-card-head"><h2>Website transmission</h2>
                <span class="mesh-state mesh-tone-<?= $pol['web_tx_enabled'] ? 'warn' : 'muted' ?>"><?= $pol['web_tx_enabled'] ? 'ON' : 'OFF' ?></span></div>
            <p>Controls only messages that originate from this website (guests, trusted users, approved visitor submissions, and your own sends below). The radio's own firmware traffic - beacons, telemetry, relaying for others - is not affected.</p>
            <?php if ($pol['web_tx_enabled']): ?>
                <?= $form('tx_off', '<button type="submit" class="button-danger">Stop website transmission now</button>') ?>
            <?php elseif ($netOk): ?>
                <?= $form('tx_on', '<button type="submit">Allow website transmission</button>') ?>
            <?php endif; ?>
        </section>

        <section class="sit-card mesh-card">
            <div class="sit-card-head"><h2>Radio</h2><span class="sit-status sit-status-<?= $h($conn['tone'] === 'bad' ? 'warn' : $conn['tone']) ?>"><span class="sit-dot"></span> <?= $h($conn['text']) ?></span></div>
            <?php if (!$st['running']): ?><p class="sit-warning">The mesh service is not running. Install it with <code>sudo ./setup_piratebox_mesh.sh</code> (docs/MESH-DESIGN.md §11).</p><?php endif; ?>
            <?php if (!empty($conn['detail'])): ?><p class="muted"><?= $h($conn['detail']) ?></p><?php endif; ?>
            <?php if (($st['connection']['state'] ?? '') === 'connected' && $netOk): $id = $st['identity'] ?? []; ?>
                <dl class="sit-facts">
                    <dt>Protocol</dt><dd><?= $h(ucfirst((string) ($st['protocol'] ?? '?'))) ?><?= !empty($st['device']['simulated']) ? ' <strong>(simulated radio - not real hardware)</strong>' : '' ?></dd>
                    <dt>Radio</dt><dd><?= $h(trim(($id['name'] ?? '') . ' ' . (!empty($id['short']) ? '(' . $id['short'] . ')' : ''))) ?: '&ndash;' ?> <span class="muted"><?= $h($id['node_id'] ?? '') ?></span></dd>
                    <dt>Firmware</dt><dd><?= $h(trim(($id['firmware'] ?? '?') . ' ' . ($id['model'] ?? ''))) ?></dd>
                    <dt>Radio settings</dt><dd><?= $h(implode(' · ', array_filter([$id['region'] ?? null, $id['modem'] ?? null, isset($id['tx_power_dbm']) ? $id['tx_power_dbm'] . ' dBm' : null]))) ?: '&ndash;' ?> <span class="muted sit-small">(read only - PirateBox never changes these)</span></dd>
                    <?php if (isset($id['tx_enabled']) && !$id['tx_enabled']): ?><dt>Radio TX</dt><dd class="status-bad">The radio's own transmit setting is off.</dd><?php endif; ?>
                    <?php if (!empty($st['radio'])): $r = $st['radio']; ?><dt>Radio health</dt><dd><?= $h(implode(' · ', array_filter([
                        piratebox_mesh_battery_text($r) !== '' ? 'battery ' . piratebox_mesh_battery_text($r) : null, isset($r['voltage']) ? $r['voltage'] . ' V' : null,
                        isset($r['channel_util']) ? 'channel use ' . $r['channel_util'] . '%' : null, isset($r['air_util_tx']) ? 'own airtime ' . $r['air_util_tx'] . '%' : null,
                        isset($r['queue_free']) ? 'TX queue free ' . $r['queue_free'] : null]))) ?></dd><?php endif; ?>
                    <?php $pl = $st['link']['placement'] ?? null; $rk = $st['radio_key'] ?? null; $dsc = $st['discovery'] ?? [];
                          $others = array_values(array_diff($dsc['internal_radios'] ?? [], [$rk])); ?>
                    <dt>Placement</dt><dd>
                        <?php if ($pl === 'internal'): ?>
                            <strong>PirateBox's own internal radio</strong> <span class="muted">(recognised by its identity <?= $h($rk) ?>)</span>
                            <?= $form('undesignate', '<input type="hidden" name="radio" value="' . $h($rk) . '"><button type="submit" class="sit-small">Remove internal designation</button>') ?>
                        <?php elseif ($pl === 'unverified' || !piratebox_mesh_valid_radio_key($rk)): ?>
                            Not known yet: waiting for the radio to report its identity.
                        <?php else: ?>
                            External radio (plugged in) <span class="muted"><?= $h($rk) ?></span>
                            <?= $form('designate', '<button type="submit" class="sit-small">Designate this radio as PirateBox\'s internal radio</button>') ?>
                            <?php if ($others): ?><br><span class="sit-small">PirateBox's internal radio is <?= $h(implode(', ', $others)) ?> (not connected). Designating this one replaces it.</span><?php endif; ?>
                            <?php if (!empty($dsc['legacy_match'])): ?><br><span class="sit-small"><strong>Note:</strong> this USB port was marked as the internal radio before PirateBox checked radio identity. That mark is no longer trusted, because a different radio can use the same port. If this is PirateBox's own radio, designate it with the button above.</span><?php endif; ?>
                        <?php endif; ?>
                        <br><span class="muted sit-small">Recognised by the node ID the radio reports, not by USB port, cable or serial number: the internal radio stays internal on any port, and another radio on its old port is external. Only the internal radio can carry website messages. PirateBox never renames a radio (name it, e.g. PirateBox / PBOX, with its own app).</span></dd>
                    <dt>Supports</dt><dd><?= $h(implode(', ', array_keys(array_filter($caps, static fn($v) => $v === true)))) ?>; max <?= (int) ($caps['max_text_bytes'] ?? 0) ?> bytes</dd>
                </dl>
            <?php endif; ?>
            <?php if ($netOk): $disc = $st['discovery'] ?? []; $mode = $disc['mode'] ?? (($sel['mode'] ?? null) ?: (!empty($sel['enabled']) ? 'manual' : (isset($sel['enabled']) ? 'off' : 'auto'))); ?>
                <?php $dsc = $st['discovery'] ?? []; $ints = $dsc['internal_radios'] ?? []; $idents = is_array($st['identities'] ?? null) ? $st['identities'] : []; ?>
                <?php $allR = is_array($st['radios'] ?? null) ? $st['radios'] : []; if (count(array_filter($allR, static fn($x) => ($x['designation'] ?? '') !== 'archive')) > 1): ?>
                <h3>Radios</h3>
                <p class="muted sit-small">Each radio runs on its own: its own connection, history, channels and nodes. Nothing is forwarded between radios. The details above are for <strong><?= $h($allR[array_search($st['primary'] ?? '', array_column($allR, 'ref'), true) ?: 0]['label'] ?? 'the main radio') ?></strong> (the internal radio when it is connected).</p>
                <div class="table-wrapper"><table class="sit-table">
                    <thead><tr><th>Radio</th><th>Identity</th><th>Status</th><th>USB</th><th>Settings</th><th>Activity</th><th></th></tr></thead><tbody>
                    <?php foreach ($allR as $rr): $rid = $rr['identity'] ?? []; $rc = piratebox_mesh_conn_label($rr + ['running' => $st['running'] ?? false, 'installed' => $st['installed'] ?? false]);
                          $rkk = $rr['key'] ?? null; $rv = $rr['radio'] ?? []; $usb = $rr['usb'] ?? []; ?>
                        <tr>
                            <td><strong><?= $h(trim(($rid['name'] ?? '') . (!empty($rid['short']) ? ' (' . $rid['short'] . ')' : '')) ?: ($rr['label'] ?? 'Radio')) ?></strong><br>
                                <span class="sit-small"><?= $h(['internal' => 'PirateBox internal radio', 'external' => 'External radio', 'archive' => 'Earlier history (before multi-radio)'][$rr['designation'] ?? ''] ?? '') ?></span></td>
                            <td class="sit-small"><?= $h(ucfirst((string) ($rr['protocol'] ?? ($rid['protocol'] ?? '')))) ?><br><span class="muted"><?= $h($rkk ?? 'not verified yet') ?></span><br><?= $h(trim(($rid['firmware'] ?? '') . ' ' . ($rid['model'] ?? ''))) ?></td>
                            <td class="sit-small"><?= $h($rc['text']) ?><?= !empty($rr['live']) && ($rr['connection']['state'] ?? '') === 'connected' ? '<br><span class="muted">since ' . $h(piratebox_mesh_date('M j, H:i', (int) ($rr['connection']['since'] ?? $now))) . '</span>' : '' ?></td>
                            <td class="sit-small"><?= !empty($rr['live']) ? $h(($usb['port'] ?? '?') . ' · ' . ($usb['tty'] ?? '')) : '<span class="muted">not plugged in</span>' ?></td>
                            <td class="sit-small"><?= $h(implode(' · ', array_filter([$rid['region'] ?? null, $rid['modem'] ?? null]))) ?: '&ndash;' ?></td>
                            <td class="sit-small"><?= $h(implode(' · ', array_filter([isset($rv['channel_util']) ? 'channel ' . $rv['channel_util'] . '%' : null, isset($rv['air_util_tx']) ? 'own TX ' . $rv['air_util_tx'] . '%' : null,
                                isset($rr['activity']['heard_1h']) ? $rr['activity']['heard_1h'] . ' nodes heard/h' : null]))) ?: '&ndash;' ?></td>
                            <td><?php if ($netOk && piratebox_mesh_valid_radio_key($rkk) && ($rr['designation'] ?? '') === 'external' && !empty($rr['live']) && ($rr['connection']['state'] ?? '') === 'connected'): ?>
                                    <?= $form('designate', '<input type="hidden" name="radio" value="' . $h($rkk) . '"><button type="submit" class="sit-small">Make internal</button>') ?>
                                <?php endif; ?></td>
                        </tr>
                    <?php endforeach; ?>
                </tbody></table></div>
                <p class="muted sit-small">Only the one internal radio can carry website messages; external radios never inherit that, whatever port they use. Up to <?= (int) ($dsc['max_live'] ?? 4) ?> radios are opened at once.</p>
                <?php endif; ?>
                <h3>Internal radio</h3>
                <?php if ($ints): ?>
                    <?php foreach ($ints as $ik): $ir = is_array($idents[$ik] ?? null) ? $idents[$ik] : []; ?>
                        <p><strong><?= $h(trim(($ir['name'] ?? '') . (!empty($ir['short']) ? ' (' . $ir['short'] . ')' : ''))) ?: 'Radio' ?></strong>
                            <span class="muted"><?= $h($ik) ?><?= !empty($ir['last_seen']) ? ' &middot; last seen ' . $h(piratebox_mesh_date('Y-m-d H:i', (int) $ir['last_seen'])) : '' ?></span>
                            <?= ($st['radio_key'] ?? null) === $ik && ($st['link']['placement'] ?? null) === 'internal' ? ' &middot; connected now' : ' &middot; not connected' ?>
                            <?= $form('undesignate', '<input type="hidden" name="radio" value="' . $h($ik) . '"><button type="submit" class="sit-small">Remove designation</button>') ?></p>
                    <?php endforeach; ?>
                <?php else: ?>
                    <p>No internal radio is designated. Every radio is treated as external, and website transmission cannot use any of them.</p>
                <?php endif; ?>
                <?php if (!empty($dsc['legacy_internal'])): ?>
                    <p class="sit-small">An older designation by USB port is stored (<?= $h(implode(', ', $dsc['legacy_internal'])) ?>). It is no longer trusted, because the port does not identify the radio. <?= $form('forget_legacy', '<button type="submit" class="sit-small">Forget it</button>') ?></p>
                <?php endif; ?>
                <p class="muted sit-small">Designate the connected radio under "Radio" above. The designation is the radio's own node ID, so it survives restarts and moving the radio to another USB port or hub.</p>
                <h3>Connection mode</h3>
                <p><strong><?= $h(['auto' => 'Automatic (plug and play)', 'manual' => 'Manual - a device you chose', 'off' => 'Off - no radio is opened'][$mode] ?? $mode) ?></strong>
                    <?php foreach (isset($disc['probing']['device']) ? [$disc['probing']] : (is_array($disc['probing'] ?? null) ? $disc['probing'] : []) as $pr): ?><span class="muted"> &middot; identifying <?= $h($pr['device'] ?? '') ?> (<?= $h($pr['stage'] ?? '') ?> check, <?= (int) ($pr['elapsed'] ?? 0) ?> s)</span><?php endforeach; ?></p>
                <?= $mode !== 'auto' ? $form('mode', '<input type="hidden" name="mode" value="auto"><button type="submit">Use automatic mode</button>') : '' ?>
                <?= $mode !== 'off' ? $form('mode', '<input type="hidden" name="mode" value="off"><button type="submit">Turn mesh radio off</button>') : '' ?>
                <p class="muted sit-small"><strong>Automatic</strong> (default) reconnects, without asking, a radio PirateBox has identified before (recognised by its USB chip, serial number and - for generic serial numbers - its USB port), and asks it only its own protocol's read-only question. A <strong>new</strong> device is listed but not opened until you choose <strong>Identify</strong>: PirateBox then listens for 3 seconds without sending anything, and only if the device looks like a radio (or stays silent) sends one read-only identification request - Meshtastic's "send me your configuration", then MeshCore's device query. Devices that print MeshCore console text or GPS sentences are never written to. Opening a USB serial port can reset some boards (that is how Arduino-style boards work); that is why unknown devices are not opened automatically. Nothing is ever flashed, renamed or reconfigured. This is careful, not a guarantee for arbitrary USB serial hardware.</p>
                <p class="sit-small"><?= !empty($disc['auto_identify_new'])
                    ? 'New devices on native-USB radio chips: <strong>identified automatically</strong> (generic CP210x/CH340 serial chips still wait for Identify). ' . $form('auto_new', '<input type="hidden" name="on" value="0"><button type="submit" class="sit-small">Ask me first instead</button>')
                    : 'New devices: <strong>wait for you to choose Identify</strong>. ' . $form('auto_new', '<input type="hidden" name="on" value="1"><button type="submit" class="sit-small">Identify new mesh-radio USB devices automatically</button>') ?></p>

                <h3>USB devices</h3>
                <p class="muted sit-small">Listed without opening them. The hardware supervisor's port is reserved and can never be chosen. Pick a device below to connect to it manually (for a radio on an unusual USB chip, choose "Identify automatically").</p>
                <p class="muted sit-small"><strong>While connected, PirateBox acts as this radio's companion app.</strong> Disconnect your phone's Bluetooth app from the radio first. On MeshCore, messages PirateBox collects from the radio's queue are not delivered to your phone afterwards (they stay visible here). PirateBox never changes the radio's settings, channels or keys.</p>
                <form method="post" class="admin-action-form" style="max-width:none">
                    <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="select">
                    <div class="table-wrapper"><table class="sit-table">
                        <thead><tr><th></th><th>Device</th><th>USB</th><th>Automatic mode</th><th>Notes</th></tr></thead>
                        <tbody>
                        <?php $ignored = $disc['ignored'] ?? []; $curDev = $st['device']['id'] ?? null; ?>
                        <?php foreach ($st['devices'] ?? [] as $d): $pr = is_array($d['probe'] ?? null) ? $d['probe'] : null; $isIgn = in_array($d['id'], $ignored, true); ?>
                            <tr><td><input type="radio" name="device" value="<?= $h($d['id']) ?>"<?= !empty($d['reserved']) ? ' disabled' : '' ?><?= ($sel['device'] ?? '') === $d['id'] ? ' checked' : '' ?> aria-label="Select <?= $h($d['id']) ?>"></td>
                                <td><?= $h($d['product'] ?? $d['id']) ?><br><span class="muted sit-small"><?= $h($d['id']) ?></span></td>
                                <td class="sit-small"><?= $h(($d['vid'] ?? '?') . ':' . ($d['pid'] ?? '?')) ?></td>
                                <td class="sit-small"><?php
                                    if (!empty($d['reserved'])) echo 'never opened';
                                    elseif ($curDev === $d['id'] && in_array($st['connection']['state'] ?? '', ['connected', 'connecting'], true)) echo '<span class="status-ok">connected</span> (' . $h($st['protocol'] ?? '') . ')';
                                    elseif ($isIgn) echo 'ignored by you';
                                    elseif (!empty($d['known'])) echo 'known radio (' . $h($d['known']) . ') - reconnects automatically';
                                    elseif ($pr && $pr['state'] === 'awaiting_approval') echo 'new device - not opened' . (!empty($d['fp']) ? '<br><button type="submit" form="mesh-identify" name="fp" value="' . $h($d['fp']) . '" class="sit-small">Identify</button>' : '');
                                    elseif ($pr) echo $h(['identified' => 'identified as ' . ($pr['protocol'] ?? '?'), 'unidentified' => 'not identified', 'retry' => 'not identified yet - one more try', 'busy' => 'in use by another program', 'awaiting_approval' => 'not opened'][$pr['state']] ?? $pr['state']) . (!empty($pr['detail']) && $pr['state'] !== 'identified' ? '<br><span class="muted">' . $h($pr['detail']) . '</span>' : '');
                                    else echo 'will be tried';
                                ?></td>
                                <td class="sit-small"><?= $h($d['reserved_reason'] ?? $d['hint'] ?? 'Unknown device') ?></td></tr>
                        <?php endforeach; ?>
                        <?php if (empty($st['devices'])): ?><tr><td colspan="5" class="muted">No USB serial devices<?= $st['running'] ? '' : ' (service not running)' ?>.</td></tr><?php endif; ?>
                        </tbody>
                    </table></div>
                    <fieldset><legend>Protocol</legend>
                        <?php foreach (['auto' => 'Identify automatically (read-only check)', 'meshtastic' => 'Meshtastic', 'meshcore' => 'MeshCore (companion radio firmware)', 'mock-meshtastic' => 'Simulated Meshtastic radio (testing)', 'mock-meshcore' => 'Simulated MeshCore radio (testing)'] as $v => $l): ?>
                            <label><input type="radio" name="protocol" value="<?= $v ?>"<?= ($sel['protocol'] ?? '') === $v ? ' checked' : '' ?>> <?= $h($l) ?></label><br>
                        <?php endforeach; ?>
                    </fieldset>
                    <button type="submit">Connect manually</button>
                </form>
                <form method="post" id="mesh-identify" hidden><input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="identify"></form>
                <?php $nonRes = array_filter($st['devices'] ?? [], static fn($d) => empty($d['reserved'])); ?>
                <?php if ($nonRes): ?><p class="sit-small">Automatic mode exceptions:
                    <?php foreach ($nonRes as $d): $isIgn = in_array($d['id'], $ignored, true); ?>
                        <?= $form($isIgn ? 'unignore' : 'ignore', '<input type="hidden" name="device" value="' . $h($d['id']) . '"><button type="submit" class="sit-small">' . ($isIgn ? 'Allow ' : 'Never touch ') . $h($d['product'] ?? $d['id']) . ' automatically</button>') ?>
                    <?php endforeach; ?></p><?php endif; ?>
                <?php if ($mode === 'manual'): ?><?= $form('deselect', '<button type="submit">Release radio</button>') ?><?php endif; ?>
                <?php if (!empty($st['conn_log'])): ?>
                    <details class="mesh-log"><summary>Connection history (<?= count($st['conn_log']) ?>)</summary><ol class="sit-small">
                        <?php foreach (array_reverse($st['conn_log']) as $e): ?><li><?= $h(piratebox_mesh_date('M j H:i:s', (int) $e[0])) ?> &middot; <strong><?= $h($e[1]) ?></strong><?= !empty($e[4]) ? ' &middot; ' . $h($e[4]) : '' ?><?= !empty($e[2]) ? ' &middot; ' . $h($e[2]) : '' ?></li><?php endforeach; ?>
                    </ol></details>
                <?php endif; ?>
            <?php endif; ?>
        </section>

        <?php if ($pending): ?>
            <section class="sit-card mesh-card">
                <div class="sit-card-head"><h2>Waiting for review</h2><span class="muted sit-small"><?= count($pending) ?> submission<?= count($pending) === 1 ? '' : 's' ?></span></div>
                <ul class="mesh-outbox">
                    <?php foreach ($pending as $e): ?>
                        <li><span class="mesh-text"><?= $h($e['text']) ?></span>
                            <span class="mesh-meta"><?= $h($chanName[(int) $e['channel']] ?? 'Channel ' . (int) $e['channel']) ?> &middot; <?= $h(piratebox_mesh_ago((int) $e['created'], $now)) ?> &middot; visitor <?= $h(substr((string) $e['principal'], 5, 6)) ?></span>
                            <?php if ($netOk): ?><?= $form('approve', '<input type="hidden" name="id" value="' . $h($e['id']) . '"><button type="submit">Approve</button>') ?><?= $form('reject', '<input type="hidden" name="id" value="' . $h($e['id']) . '"><button type="submit">Reject</button>') ?><?php endif; ?>
                            <?= $netOk ? $form('delete', '<input type="hidden" name="id" value="' . $h($e['id']) . '"><button type="submit">Delete</button>') : '' ?></li>
                    <?php endforeach; ?>
                </ul>
            </section>
        <?php endif; ?>

        <?php if ($netOk): ?>
        <section class="sit-card mesh-card">
            <div class="sit-card-head"><h2>Send as operator</h2></div>
            <form method="post" class="mesh-compose">
                <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="op_send">
                <label>Channel <select name="channel"><?php foreach ($st['channels'] ?? [] as $c): ?><option value="<?= (int) $c['index'] ?>"><?= $h($c['name']) ?></option><?php endforeach; ?></select></label>
                <?php if (!empty($caps['direct_messages'])): ?><label>or direct to <select name="dest"><option value="">(channel broadcast)</option><?php foreach (array_slice($st['nodes'] ?? [], 0, 100) as $n): ?><option value="<?= $h($n['node_id']) ?>"><?= $h(($n['name'] ?? $n['short'] ?? '?') . ' ' . $n['node_id']) ?></option><?php endforeach; ?></select></label><?php endif; ?>
                <textarea name="text" aria-label="Message text" rows="2" maxlength="<?= (int) min($pol['limits']['max_text_bytes'], ($caps['max_text_bytes'] ?? 200) ?: 200) ?>" required></textarea>
                <button type="submit">Queue message</button>
                <p class="muted sit-small">Operator messages use the reserved capacity and skip guest limits, but still respect spacing, de-duplication and the master switch above.</p>
            </form>
        </section>

        <section class="sit-card mesh-card">
            <div class="sit-card-head"><h2>Website-originated messages</h2></div>
            <?php $recent = array_values(array_filter($outbox, static fn($e) => ($e['status'] ?? '') !== 'pending_review')); ?>
            <?php if (!$recent): ?><p class="sit-none">None yet.</p><?php else: ?>
                <ul class="mesh-outbox"><?php foreach (array_slice($recent, 0, 30) as $e): $s = piratebox_mesh_entry_state($e, $st['tx'] ?? []); ?>
                    <li><span class="mesh-state mesh-tone-<?= $h($s['tone']) ?>"><?= $h($s['label']) ?></span>
                        <span class="mesh-text"><?= $h($e['text'] !== '' ? $e['text'] : '(removed)') ?></span>
                        <span class="mesh-meta"><?= $h($e['label'] ?? $e['kind']) ?> (<?= $h($e['kind']) ?>) &middot; <?= $e['dest'] ? 'direct to ' . $h($e['dest']) : $h($chanName[(int) $e['channel']] ?? 'Channel ' . (int) $e['channel']) ?> &middot; <?= $h(piratebox_mesh_ago((int) $e['created'], $now)) ?><?= $s['detail'] ? ' &middot; ' . $h($s['detail']) : '' ?></span></li>
                <?php endforeach; ?></ul>
            <?php endif; ?>
        </section>

        <section class="sit-card mesh-card">
            <div class="sit-card-head"><h2>Channels &amp; visibility</h2></div>
            <form method="post" class="admin-action-form" style="max-width:none">
                <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="save_policy">
                <div class="table-wrapper"><table class="sit-table">
                    <thead><tr><th>Channel</th><th>Encryption</th><th>Visitors can read</th><th>Guests may send</th></tr></thead>
                    <tbody>
                    <?php $KEYS = ['default' => 'standard public key', 'simple' => 'well-known Meshtastic key (anyone can read)', 'hashtag' => 'hashtag channel (key derived from its name)', 'none' => 'unencrypted', 'custom' => 'private key']; ?>
                    <?php foreach ($st['channels'] ?? [] as $c): $i = (int) $c['index']; ?>
                        <tr><td><?= $h($c['name']) ?> <span class="muted sit-small">#<?= $i ?></span><?= !empty($c['standard']) ? ' <span class="status-ok sit-small">standard public channel</span>' : '' ?></td>
                            <td class="sit-small"><?= $h($KEYS[$c['key'] ?? ''] ?? 'not checked') ?></td>
                            <td><?php if (!empty($c['standard'])): ?><?= $pol['auto_public_standard'] ? 'yes (automatic)' : 'no - switched off below' ?>
                                <?php else: ?><input type="hidden" name="ckey_shown[]" value="<?= $h($c['ckey'] ?? '') ?>"><label><input type="checkbox" name="pub_key[]" value="<?= $h($c['ckey'] ?? '') ?>"<?= in_array($c['ckey'] ?? '', $pol['public_channel_keys'], true) ? ' checked' : '' ?>> approve</label><?php endif; ?></td>
                            <td><input type="checkbox" name="tx[]" value="<?= $i ?>"<?= in_array($i, $pol['tx_channels'], true) ? ' checked' : '' ?>></td></tr>
                    <?php endforeach; ?>
                    <?php if (empty($st['channels'])): ?><tr><td colspan="4" class="muted">Connect a radio to list its channels.</td></tr><?php endif; ?>
                    </tbody>
                </table></div>
                <?php $stale = array_diff($pol['public_channel_keys'], array_column($st['channels'] ?? [], 'ckey')); ?>
                <?php if ($stale): ?><p class="muted sit-small">Also approved, on radios/channels not connected now: <?= $h(implode('; ', $stale)) ?></p><?php endif; ?>
                <label><input type="checkbox" name="auto_public_standard"<?= $pol['auto_public_standard'] ? ' checked' : '' ?>> <strong>Show the standard public channel conversation to visitors</strong> <span class="muted sit-small">(default on)</span><br>
                    <span class="muted sit-small">Only a channel PirateBox can verify from the radio's own settings as the protocol's standard public channel (Meshtastic: default key and default name, e.g. LongFast; MeshCore: the well-known Public key). Anything else - including channels with well-known or hashtag keys - is shown only if you approve it above. Approvals apply to this radio, index and name only.</span></label><br>
                <label><input type="checkbox" name="show_sender_names_public"<?= $pol['show_sender_names_public'] ? ' checked' : '' ?>> <strong>Sender names in the public conversation</strong> <span class="status-bad sit-small">identifying</span><br>
                    <span class="muted sit-small">The name each sender broadcasts with their message (already public on that channel). Does not publish the node list, IDs or positions. Off: messages show "A node".</span></label><br>
                <fieldset class="mesh-vis"><legend>What visitors and Live Display can see</legend>
                    <?php $vis = static function (string $k, string $label, string $exposes, bool $identifying) use ($pol, $h): string {
                        return '<label><input type="checkbox" name="' . $h($k) . '"' . (!empty($pol[$k]) ? ' checked' : '') . '> <strong>' . $h($label) . '</strong>'
                            . ($identifying ? ' <span class="status-bad sit-small">identifying</span>' : ' <span class="muted sit-small">anonymous</span>')
                            . '<br><span class="muted sit-small">' . $h($exposes) . '</span></label><br>';
                    }; ?>
                    <?= $vis('show_stats_public', 'Activity counts', 'How many nodes PirateBox heard (15 min / 1 h / 24 h), packets heard, last packet time, channel use, this radio\'s airtime and power source. Numbers only - no names or IDs.', false) ?>
                    <?= $vis('show_history_public', 'Activity history', 'Packets and distinct nodes per hour for the last 24 hours (a bar chart). Numbers only.', false) ?>
                    <?= $vis('show_radio_settings_public', 'Radio settings', 'This radio\'s region and modem preset (e.g. "US · LongFast"). Never channels or keys.', false) ?>
                    <?= $vis('show_channel_names_public', 'Channel names', 'The names of all channels on the radio. Messages on them stay private unless the channel is ticked "Visitors can read" above.', true) ?>
                    <?= $vis('show_identity_public', 'This radio\'s name', 'The node name of PirateBox\'s radio (e.g. "Meshtastic 180b").', true) ?>
                    <?= $vis('show_nodes_public', 'Nodes heard recently', 'Names, last heard, signal, hops, hardware model, role and reported battery of nodes PirateBox itself heard in the last 24 hours - on the Mesh page and Live Display. Never the radio\'s whole stored list. Untick and save to hide them again.', true) ?>
                    <?= $vis('show_node_ids_public', '...with node IDs', 'Adds each node\'s permanent ID (!xxxxxxxx) to that list. IDs can be looked up on public mesh maps.', true) ?>
                    <?= $vis('show_positions', '...with positions', 'Adds the last position each node broadcast, rounded as set below. Live Display never shows positions.', true) ?>
                    <label>Position precision <select name="position_precision">
                        <?php foreach (['area' => 'Area - rounded to ~10 km', 'approx' => 'Approximate - rounded to ~1 km', 'exact' => 'Exact - as broadcast (not recommended)'] as $v => $l): ?>
                            <option value="<?= $h($v) ?>"<?= ($pol['position_precision'] ?? 'area') === $v ? ' selected' : '' ?>><?= $h($l) ?></option>
                        <?php endforeach; ?></select></label>
                    <p class="muted sit-small">Defaults: anonymous counts and history on; everything identifying off. Direct messages, private channel messages and keys are never shown to visitors, whatever is ticked here.</p>
                </fieldset>
                <label><input type="checkbox" name="moderation_enabled"<?= $pol['moderation_enabled'] ? ' checked' : '' ?>> Visitors without a pass may submit messages for review</label><br>
                <label><input type="checkbox" name="allow_operator_over_wifi"<?= $pol['allow_operator_over_wifi'] ? ' checked' : '' ?>> Allow radio administration from the visitor Wi-Fi <span class="status-bad sit-small">(not recommended: the admin login is unencrypted there)</span></label>
                <h3>Limits</h3>
                <div class="mesh-limits">
                    <?php foreach (PIRATEBOX_MESH_LIMIT_BOUNDS as $k => [$lo, $hi]): ?>
                        <label><?= $h($LIMIT_LABELS[$k] ?? $k) ?> <input type="number" name="lim[<?= $h($k) ?>]" min="<?= $h($lo) ?>" max="<?= $h($hi) ?>" step="<?= is_float($lo) ? '0.5' : '1' ?>" value="<?= $h($pol['limits'][$k]) ?>"></label>
                    <?php endforeach; ?>
                </div>
                <p class="muted sit-small">The mesh service checks every limit again at the moment of transmission, using its own record of what was actually sent.</p>
                <button type="submit">Save</button>
            </form>
        </section>

        <section class="sit-card mesh-card">
            <div class="sit-card-head"><h2>Passes</h2></div>
            <form method="post" class="admin-action-form" style="max-width:none">
                <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="create_pass">
                <label>Type <select name="kind"><option value="guest">Approved guest (up to 72 h)</option><option value="trusted">Trusted user (up to 90 days)</option></select></label>
                <label>Name <input type="text" name="label" maxlength="40" placeholder="e.g. Sam (camp 3)"></label>
                <label>Valid for (hours) <input type="number" name="hours" min="0.25" max="2160" step="0.25" value="2"></label>
                <label>Messages / 10 min <input type="number" name="per_window" min="1" max="30" value="3"></label>
                <label><input type="checkbox" name="dm"> Direct messages (trusted only)</label>
                <?php if ($pol['tx_channels']): ?><fieldset><legend>Channels (none ticked = all guest channels)</legend><?php foreach ($pol['tx_channels'] as $i): ?><label><input type="checkbox" name="channels[]" value="<?= (int) $i ?>"> <?= $h($chanName[$i] ?? "Channel $i") ?></label> <?php endforeach; ?></fieldset><?php endif; ?>
                <button type="submit">Create pass</button>
            </form>
            <?php if ($passes): ?><div class="table-wrapper"><table class="sit-table">
                <thead><tr><th>Name</th><th>Type</th><th>Limit</th><th>Status</th><th></th></tr></thead><tbody>
                <?php foreach (array_slice($passes, 0, 50) as $p): $live = empty($p['revoked']) && (int) $p['expires'] > $now; ?>
                    <tr><td><?= $h($p['label']) ?></td><td><?= $h($p['kind']) ?><?= !empty($p['dm']) ? ' + DM' : '' ?></td><td><?= (int) $p['per_window'] ?>/10 min</td>
                        <td><?= !empty($p['revoked']) ? 'revoked' : ((int) $p['expires'] > $now ? 'valid until ' . $h(piratebox_mesh_date('M j H:i', (int) $p['expires'])) : 'expired') ?></td>
                        <td><?= $live ? $form('revoke', '<input type="hidden" name="id" value="' . $h($p['id']) . '"><button type="submit">Revoke</button>') : '' ?></td></tr>
                <?php endforeach; ?></tbody></table></div><?php endif; ?>
        </section>

        <section class="sit-card mesh-card">
            <div class="sit-card-head"><h2>All messages heard</h2><span class="muted sit-small">operator only</span></div>
            <?php $all = array_reverse(array_merge(
                array_map(static fn($m) => $m + ['_k' => 'ch'], $st['messages'] ?? []),
                array_map(static fn($m) => $m + ['_k' => 'dm'], $st['direct'] ?? [])));
                usort($all, static fn($a, $b) => (int) ($b['rx_time'] ?? 0) <=> (int) ($a['rx_time'] ?? 0)); ?>
            <?php if (!$all): ?><p class="sit-none">Nothing heard yet.</p><?php else: ?>
                <ol class="mesh-msgs"><?php foreach (array_slice($all, 0, 100) as $m): ?>
                    <li class="mesh-msg<?= !empty($m['mine']) ? ' mesh-mine' : '' ?><?= $m['_k'] === 'dm' ? ' mesh-dm' : '' ?>">
                        <span class="mesh-from"><?= $h(!empty($m['mine']) ? 'PirateBox' : ($m['from'] ?? '?')) ?></span>
                        <span class="mesh-text"><?= $h($m['text']) ?></span>
                        <span class="mesh-meta"><?= $m['_k'] === 'dm' ? '<strong>direct message</strong>' : $h($m['channel_name'] ?? $chanName[(int) ($m['channel'] ?? 0)] ?? 'Channel ' . (int) ($m['channel'] ?? 0)) . (!empty($m['std']) ? ' <span class="status-ok">public</span>' : ' <span class="muted">private</span>') ?><?= !empty($m['route']) ? ' &middot; ' . $h(['direct' => 'heard directly', 'relayed' => 'relayed', 'mqtt' => 'via MQTT'][$m['route']] ?? '') : '' ?> &middot; <?= $h(piratebox_mesh_ago((int) ($m['rx_time'] ?? 0), $now)) ?><?= isset($m['snr']) ? ' &middot; SNR ' . $h($m['snr']) . ' dB' : '' ?><?= isset($m['rssi']) ? ' &middot; RSSI ' . $h($m['rssi']) . ' dBm' : '' ?><?= isset($m['hops']) ? ' &middot; ' . (int) $m['hops'] . ' hops' : '' ?></span></li>
                <?php endforeach; ?></ol>
            <?php endif; ?>
        </section>

        <section class="sit-card mesh-card">
            <div class="sit-card-head"><h2>Stored history</h2><span class="muted sit-small">on PirateBox's SD card</span></div>
            <?php $stg = $st['storage'] ?? []; $pubCount = count(array_filter($st['messages'] ?? [], static fn($m) => !empty($m['std']))); ?>
            <p><?= count($st['messages'] ?? []) ?> channel messages (<?= $pubCount ?> on standard public channels) &middot; <?= count($st['direct'] ?? []) ?> direct messages &middot; <?= count($st['nodes'] ?? []) ?> nodes &middot;
                files: <?= $h(implode(', ', array_map(static fn($k, $v) => $k . ' ' . round($v / 1024) . ' KB', array_keys($stg), $stg))) ?></p>
            <p class="muted sit-small">Kept: standard-public channel messages up to 1000 / 30 days; other channel messages up to 200 / 7 days; direct messages up to 100 / 7 days; activity 48 hours. Saved in batches (messages within ~20 s, everything else every 5 min) with atomic writes, so a power cut loses at most a few minutes and never corrupts the file.</p>
            <?= $form('clear', '<label><input type="checkbox" name="what[]" value="messages"> channel messages</label> <label><input type="checkbox" name="what[]" value="direct"> direct messages</label> <label><input type="checkbox" name="what[]" value="nodes"> node list</label> <label><input type="checkbox" name="what[]" value="activity"> activity counts</label> <button type="submit" class="button-danger">Clear selected</button>') ?>
        </section>

        <section class="sit-card mesh-card">
            <?php $liveN = count(array_filter($st['nodes'] ?? [], static fn($n) => !empty($n['heard_live']))); ?>
            <div class="sit-card-head"><h2>Nodes</h2><span class="muted sit-small"><?= count($st['nodes'] ?? []) ?> known &middot; <?= $liveN ?> heard over the air by PirateBox</span></div>
            <?php $aa = is_array($st['activity'] ?? null) ? $st['activity'] : []; ?>
            <?php if ($aa): ?><p><strong>Heard by PirateBox:</strong> <?= (int) ($aa['heard_15m'] ?? 0) ?> nodes in 15 min &middot; <?= (int) ($aa['heard_1h'] ?? 0) ?> in 1 h &middot; <?= (int) ($aa['heard_24h'] ?? 0) ?> in 24 h &middot; <?= (int) ($aa['heard_ever'] ?? 0) ?> ever &middot; <?= (int) ($aa['packets_1h'] ?? 0) ?> packets in the last hour, <?= (int) ($aa['packets_24h'] ?? 0) ?> in 24 h &middot; last packet <?= $h(piratebox_mesh_ago(isset($aa['last_packet_at']) ? (int) $aa['last_packet_at'] : null, $now)) ?></p><?php endif; ?>
            <p class="muted sit-small">Most entries come from the radio's own stored node list ("Last heard" is the radio's record and may predate PirateBox). <strong>Heard by PirateBox</strong> is set only when a packet from that node arrives while PirateBox is connected.</p>
            <?php if (empty($st['nodes'])): ?><p class="sit-none">No nodes yet.</p><?php else: ?>
            <div class="mesh-tools" id="adm-node-tools"><input type="search" class="mesh-search" id="adm-node-q" placeholder="Search name or ID" aria-label="Search nodes">
                <select id="adm-node-f" aria-label="Filter nodes"><option value="all">All</option><option value="live">Heard by PirateBox</option><option value="15">Heard in 15 min</option><option value="stored">Radio's list only</option><option value="pos">With position</option></select></div>
            <div class="table-wrapper"><table class="sit-table" id="adm-nodes">
                <thead><tr><th data-sort="name">Name</th><th>ID</th><th data-sort="heard">Last heard (radio)</th><th data-sort="live">Heard by PirateBox</th><th data-sort="snr">SNR</th><th data-sort="hops">Hops</th><th>Hardware / role</th><th>Battery</th><th>Position</th></tr></thead><tbody>
                <?php foreach (array_slice($st['nodes'], 0, 300) as $n): ?>
                    <tr data-name="<?= $h(strtolower(($n['name'] ?? '') . ' ' . ($n['short'] ?? '') . ' ' . $n['node_id'])) ?>" data-heard="<?= (int) ($n['last_heard'] ?? 0) ?>" data-live="<?= (int) ($n['heard_live'] ?? 0) ?>" data-snr="<?= isset($n['snr']) ? (float) $n['snr'] : -99 ?>" data-hops="<?= isset($n['hops']) ? (int) $n['hops'] : 99 ?>" data-pos="<?= !empty($n['position']) ? 1 : 0 ?>">
                        <td><?= $h($n['name'] ?? '?') ?><?= !empty($n['short']) ? ' <span class="muted">(' . $h($n['short']) . ')</span>' : '' ?><?= !empty($n['via_mqtt']) ? ' <span class="muted sit-small">via MQTT</span>' : '' ?></td><td class="sit-small"><?= $h($n['node_id']) ?></td>
                        <td><?= $h(piratebox_mesh_ago(isset($n['last_heard']) ? (int) $n['last_heard'] : null, $now)) ?></td>
                        <td><?= !empty($n['heard_live']) ? $h(piratebox_mesh_ago((int) $n['heard_live'], $now)) : '<span class="muted">radio\'s list only</span>' ?></td>
                        <td><?= isset($n['snr']) ? $h($n['snr']) : '&ndash;' ?></td><td><?= isset($n['hops']) ? (int) $n['hops'] : '&ndash;' ?></td>
                        <td class="sit-small"><?= $h(trim(($n['hw_model'] ?? '') . ' ' . (!empty($n['role']) ? '· ' . $n['role'] : ''))) ?: '&ndash;' ?></td>
                        <td><?= piratebox_mesh_battery_text($n) !== '' ? $h(piratebox_mesh_battery_text($n)) : '&ndash;' ?></td>
                        <td class="sit-small"><?= !empty($n['position']) ? $h($n['position']['lat'] . ', ' . $n['position']['lon']) . (!empty($n['pos_at']) ? ' <span class="status-ok">heard ' . $h(piratebox_mesh_ago((int) $n['pos_at'], $now)) . '</span>' : ' <span class="muted">(stored)</span>') : '&ndash;' ?></td></tr>
                <?php endforeach; ?></tbody></table></div>
            <p class="muted sit-small">Click a column heading to sort. Positions are exact here (operator only); visitors see them only if enabled, rounded as set above.</p>
            <script>
            (function () {
                var t = document.getElementById('adm-nodes'), q = document.getElementById('adm-node-q'), f = document.getElementById('adm-node-f');
                if (!t) return;
                var rows = Array.prototype.slice.call(t.tBodies[0].rows), now = <?= (int) $now ?>;
                function apply() {
                    var s = q.value.toLowerCase(), v = f.value;
                    rows.forEach(function (r) {
                        var d = r.dataset, ok = !s || d.name.indexOf(s) >= 0;
                        if (v === 'live') ok = ok && +d.live > 0; else if (v === '15') ok = ok && now - d.live < 900;
                        else if (v === 'stored') ok = ok && +d.live === 0; else if (v === 'pos') ok = ok && d.pos === '1';
                        r.hidden = !ok;
                    });
                }
                q.addEventListener('input', apply); f.addEventListener('change', apply);
                Array.prototype.forEach.call(t.tHead.querySelectorAll('[data-sort]'), function (th) {
                    th.style.cursor = 'pointer'; th.tabIndex = 0;
                    function sortBy() {
                        var k = th.dataset.sort, asc = k === 'name' || k === 'hops';
                        rows.sort(function (a, b) { var x = a.dataset[k], y = b.dataset[k]; return k === 'name' ? x.localeCompare(y) : (asc ? x - y : y - x); });
                        rows.forEach(function (r) { t.tBodies[0].appendChild(r); });
                    }
                    th.addEventListener('click', sortBy);
                    th.addEventListener('keydown', function (e) { if (e.key === 'Enter') sortBy(); });
                });
            }());
            </script>
            <?php endif; ?>
        </section>
        <?php endif; ?>
    </div>
</body>

</html>
