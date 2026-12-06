<?php
declare(strict_types=1);

// Mesh Communications - public page (2026-12-04, docs/MESH-DESIGN.md §5).
//
// Visitors see only what the operator explicitly made public (channels,
// optionally node names/signal) and can, if the operator allows it, submit
// a message for review - which never transmits by itself. A guest/trusted
// pass from the operator unlocks sending, within server-enforced limits.
// Direct messages, private channel messages and keys never appear here.
// Anonymous activity counts are shown by default; node names, IDs, rounded
// positions, channel names and radio settings only if the operator enables
// them (admin Mesh page, "Visibility"; docs/MESH-DESIGN.md).

require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/mode.php';
require_once __DIR__ . '/../../includes/i18n.php';
require_once __DIR__ . '/../../includes/mesh.php';

piratebox_mesh_session_start();
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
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
        $result = piratebox_mesh_submit($who, (int) ($_POST['channel'] ?? -1), null, (string) ($_POST['text'] ?? ''), piratebox_mesh_status());
        if ($result['ok'] ?? false) {
            $_SESSION['mesh_mine'] = array_slice(array_merge($_SESSION['mesh_mine'] ?? [], [$result['id']]), -20);
        }
    }
}

$st = piratebox_mesh_status('public');
$pol = piratebox_mesh_policy();
$who = piratebox_mesh_principal();
$conn = piratebox_mesh_conn_label($st);
$caps = $st['capabilities'] ?? [];
// Readable (public) channels only; name-only channels are listed separately below.
$channels = array_values(array_filter($st['channels'] ?? [], static fn($c) => ($c['readable'] ?? true) !== false));
$chanName = [];
foreach ($channels as $c) $chanName[(int) $c['index']] = $c['name'];
$txChannels = $pol['tx_channels'];
if (!empty($who['pass']['channels'])) $txChannels = array_values(array_intersect($txChannels, $who['pass']['channels']));
$msgs = array_reverse($st['messages'] ?? []);
$now = time();
$canSend = in_array($who['kind'], ['guest', 'trusted'], true);
$canSubmit = $who['kind'] === 'visitor' && $pol['moderation_enabled'] && $pol['limits']['visitor_submissions_per_hour'] > 0;
$mineIds = $_SESSION['mesh_mine'] ?? [];
$outbox = piratebox_mesh_read('outbox')['items'] ?? [];
$mine = array_reverse(array_values(array_filter($outbox, static fn($e) => in_array($e['id'] ?? '', $mineIds, true) || ($e['principal'] ?? '') === $who['id'])));
$tok = $h($_SESSION['mesh_csrf']);
$maxBytes = min($pol['limits']['max_text_bytes'], (int) (($caps['max_text_bytes'] ?? 0) ?: 200));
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
    <div class="sit-page mesh-page">
        <header class="hero sit-hero">
            <div class="hero-tagline">Mesh Communications</div>
            <h1>LoRa Mesh</h1>
            <p class="sit-status sit-status-<?= $h($conn['tone'] === 'bad' ? 'warn' : $conn['tone']) ?>"><span class="sit-dot" aria-hidden="true"></span>
                <strong><?= $h($conn['text']) ?></strong>
                <?php if (!empty($st['protocol']) && ($st['connection']['state'] ?? '') === 'connected'): ?><span class="muted">&mdash; <?= $h(ucfirst($st['protocol'])) ?><?php if (!empty($st['identity']['name'])): ?> &middot; <?= $h($st['identity']['name']) ?><?php endif; ?></span><?php endif; ?>
            </p>
            <p class="muted sit-small">PirateBox can show what a connected LoRa radio (Meshtastic or MeshCore) hears on channels the operator has made public. LoRa mesh is a shared, slow, low-power radio network: every message uses airtime for everyone nearby, so sending from this website is tightly limited and controlled by the operator.</p>
        </header>

        <?php if ($result): ?>
            <p class="<?= !empty($result['ok']) ? 'status-ok' : 'status-bad' ?>" role="status"><strong><?= $h($result['msg'] ?? '') ?></strong></p>
        <?php endif; ?>

        <section class="sit-card mesh-card" aria-labelledby="mesh-msgs-h">
            <div class="sit-card-head"><h2 id="mesh-msgs-h">Public messages</h2>
                <?php if ($channels): ?><span class="muted sit-small">Channels: <?= $h(implode(', ', array_values($chanName))) ?></span><?php endif; ?>
            </div>
            <?php if (!$st['running']): ?>
                <p class="sit-none">The mesh service isn't running, so there is nothing to show. This is a PirateBox status, not a statement about the mesh itself.</p>
            <?php elseif (!$pol['public_channels']): ?>
                <p class="sit-none">The operator hasn't made any mesh channel public yet.</p>
            <?php elseif (!$msgs): ?>
                <p class="sit-none">Nothing heard on the public channels<?= ($st['connection']['state'] ?? '') === 'connected' ? ' since the radio was connected' : '' ?>.</p>
            <?php else: ?>
                <ol class="mesh-msgs">
                    <?php foreach (array_slice($msgs, 0, 80) as $m): ?>
                        <li class="mesh-msg<?= !empty($m['mine']) ? ' mesh-mine' : '' ?>">
                            <span class="mesh-from"><?= $h(!empty($m['mine']) ? 'PirateBox' : ($m['from'] ?? 'unknown')) ?></span>
                            <span class="mesh-text"><?= $h($m['text']) ?></span>
                            <span class="mesh-meta"><?= $h($chanName[(int) ($m['channel'] ?? 0)] ?? ('Channel ' . (int) ($m['channel'] ?? 0))) ?> &middot; <?= $h(piratebox_mesh_ago((int) ($m['rx_time'] ?? 0), $now)) ?>
                                <?php if (isset($m['snr']) && empty($m['mine'])): ?> &middot; SNR <?= $h($m['snr']) ?> dB<?php endif; ?>
                                <?php if (isset($m['hops']) && empty($m['mine'])): ?> &middot; <?= (int) $m['hops'] === 0 ? 'direct' : (int) $m['hops'] . ' hop' . ((int) $m['hops'] === 1 ? '' : 's') ?><?php endif; ?></span>
                        </li>
                    <?php endforeach; ?>
                </ol>
            <?php endif; ?>
        </section>

        <section class="sit-card mesh-card" aria-labelledby="mesh-send-h">
            <div class="sit-card-head"><h2 id="mesh-send-h">Send a message</h2>
                <span class="muted sit-small">You are: <strong><?= $h($who['kind'] === 'visitor' ? 'Visitor' : $who['label'] . ' (' . ($who['kind'] === 'guest' ? 'approved guest' : 'trusted user') . ')') ?></strong></span>
            </div>
            <?php if (!$pol['web_tx_enabled']): ?>
                <p class="mesh-tx-off">Sending from this website is <strong>switched off</strong> by the operator.<?= $canSubmit ? ' You can still submit a message; it is held until an operator approves it and switches sending on.' : '' ?></p>
            <?php endif; ?>
            <?php if (($canSend || $canSubmit) && $txChannels): ?>
                <form method="post" class="mesh-compose">
                    <input type="hidden" name="csrf" value="<?= $tok ?>"><input type="hidden" name="action" value="send">
                    <label>Channel
                        <select name="channel"><?php foreach ($txChannels as $ci): ?><option value="<?= (int) $ci ?>"><?= $h($chanName[$ci] ?? "Channel $ci") ?></option><?php endforeach; ?></select>
                    </label>
                    <label for="mesh-text">Message <span class="muted sit-small">(up to <?= (int) $maxBytes ?> bytes; plain text)</span></label>
                    <textarea id="mesh-text" name="text" rows="2" maxlength="<?= (int) $maxBytes ?>" required></textarea>
                    <button type="submit"><?= $canSend ? 'Send' : 'Submit for review' ?></button>
                    <p class="muted sit-small"><?= $canSend
                        ? 'Limit: ' . (int) ($who['pass']['per_window'] ?? 3) . ' messages per 10 minutes, plus shared limits for all guests. Messages are public to everyone on the channel and cannot be recalled.'
                        : 'Submitting does not transmit anything. An operator reviews each message first. Messages are public and cannot be recalled once sent.' ?></p>
                </form>
            <?php elseif ($canSend || $canSubmit): ?>
                <p class="sit-none">No channel is open for website messages right now.</p>
            <?php else: ?>
                <p class="sit-none">Sending is limited to people the operator has given a pass.</p>
            <?php endif; ?>

            <?php if ($who['kind'] === 'visitor'): ?>
                <form method="post" class="mesh-pass">
                    <input type="hidden" name="csrf" value="<?= $tok ?>"><input type="hidden" name="action" value="redeem">
                    <label>Have a pass from the operator? <input type="text" name="code" autocomplete="off" placeholder="XXXXX-XXXXX" maxlength="16" required></label>
                    <button type="submit">Use pass</button>
                </form>
            <?php else: ?>
                <form method="post" class="mesh-pass"><input type="hidden" name="csrf" value="<?= $tok ?>"><input type="hidden" name="action" value="leave">
                    <span class="muted sit-small">Pass valid until <?= $h(date('M j, H:i', (int) $who['pass']['expires'])) ?>.</span> <button type="submit">Stop using pass</button></form>
            <?php endif; ?>

            <?php if ($mine): ?>
                <h3>Your messages</h3>
                <ul class="mesh-outbox">
                    <?php foreach (array_slice($mine, 0, 10) as $e): $s = piratebox_mesh_entry_state($e, $st['tx'] ?? []); ?>
                        <li><span class="mesh-state mesh-tone-<?= $h($s['tone']) ?>"><?= $h($s['label']) ?></span>
                            <span class="mesh-text"><?= $h($e['text'] !== '' ? $e['text'] : '(removed)') ?></span>
                            <span class="mesh-meta"><?= $h(piratebox_mesh_ago((int) $e['created'], $now)) ?><?= $s['detail'] ? ' &middot; ' . $h($s['detail']) : '' ?></span></li>
                    <?php endforeach; ?>
                </ul>
                <p class="muted sit-small">"Accepted by the radio" means the radio took the message to transmit; it does not prove anyone received it. "Acknowledged" appears only when the mesh protocol confirms it.</p>
            <?php endif; ?>
        </section>

        <?php $act = is_array($st['activity'] ?? null) ? $st['activity'] : []; ?>
        <?php if (isset($act['heard_24h'])): ?>
            <section class="sit-card mesh-card" aria-labelledby="mesh-act-h">
                <div class="sit-card-head"><h2 id="mesh-act-h">Mesh activity</h2><span class="muted sit-small">counts only - what PirateBox itself heard</span></div>
                <dl class="sit-facts">
                    <dt>Nodes heard</dt><dd><?= (int) ($act['heard_15m'] ?? 0) ?> in the last 15 min &middot; <?= (int) ($act['heard_1h'] ?? 0) ?> in the last hour &middot; <?= (int) $act['heard_24h'] ?> in 24 h</dd>
                    <dt>Packets heard</dt><dd><?= (int) ($act['packets_1h'] ?? 0) ?> in the last hour &middot; <?= (int) ($act['packets_24h'] ?? 0) ?> in 24 h</dd>
                    <dt>Last packet</dt><dd><?= $h(piratebox_mesh_ago(isset($act['last_packet_at']) ? (int) $act['last_packet_at'] : null, $now)) ?></dd>
                    <?php if (isset($act['known_nodes'])): ?><dt>Radio's stored list</dt><dd><?= (int) $act['known_nodes'] ?> nodes <span class="muted sit-small">(everything the radio has ever heard - not who is active or reachable now)</span></dd><?php endif; ?>
                    <?php if (!empty($st['radio']['air_util_tx'])): ?><dt>This radio's airtime</dt><dd><?= $h($st['radio']['air_util_tx']) ?>% <span class="muted sit-small">(its own firmware's transmissions)</span></dd><?php endif; ?>
                    <?php if (!empty($st['radio']['power'])): ?><dt>Radio power</dt><dd><?= $st['radio']['power'] === 'external' ? 'External power' : 'Its own battery' . (isset($st['radio']['battery']) ? ' (' . (int) $st['radio']['battery'] . '%)' : '') ?></dd><?php endif; ?>
                    <?php $rs = is_array($st['radio_settings'] ?? null) ? array_filter($st['radio_settings']) : []; ?>
                    <?php if ($rs): ?><dt>Radio settings</dt><dd><?= $h(implode(' · ', $rs)) ?></dd><?php endif; ?>
                </dl>
                <?php if (!empty($act['history'])): $mx = max(1, ...array_map(static fn($r) => (int) ($r[1] ?? 0), $act['history'])); ?>
                    <div class="mesh-hist" role="img" aria-label="Packets heard per hour over the last 24 hours, peak <?= (int) $mx ?>">
                        <?php foreach ($act['history'] as $r): ?><span style="height:<?= max(((int) $r[1]) ? 4 : 1, (int) round(((int) $r[1]) / $mx * 100)) ?>%" title="<?= (int) $r[1] ?> packets, <?= (int) ($r[3] ?? 0) ?> nodes"></span><?php endforeach; ?>
                    </div>
                    <p class="muted sit-small">Packets heard per hour, last 24 hours (peak <?= (int) $mx ?>).</p>
                <?php endif; ?>
            </section>
        <?php endif; ?>

        <?php if (!empty($st['nodes'])): ?>
            <section class="sit-card mesh-card" aria-labelledby="mesh-nodes-h">
                <div class="sit-card-head"><h2 id="mesh-nodes-h">Nodes heard</h2><span class="muted sit-small"><?= count($st['nodes']) ?> heard by PirateBox in the last 24 h</span></div>
                <div class="table-wrapper"><table class="sit-table">
                    <?php $showId = !empty($st['nodes'][0]['node_id']); $showPos = array_key_exists('position', $st['nodes'][0]); ?>
                    <thead><tr><th>Name</th><?php if ($showId): ?><th>ID</th><?php endif; ?><th>Last heard</th><?php if (!empty($caps['snr'])): ?><th>SNR</th><?php endif; ?><?php if (!empty($caps['hops'])): ?><th>Hops</th><?php endif; ?><?php if ($showPos): ?><th>Position</th><?php endif; ?></tr></thead>
                    <tbody><?php foreach (array_slice($st['nodes'], 0, 50) as $n): ?>
                        <tr><td><?= $h($n['name'] ?? $n['short'] ?? '?') ?><?= !empty($n['kind']) && $n['kind'] !== 'node' && $n['kind'] !== 'chat' ? ' <span class="muted sit-small">(' . $h($n['kind']) . ')</span>' : '' ?></td>
                            <?php if ($showId): ?><td class="sit-small"><?= $h($n['node_id'] ?? '') ?></td><?php endif; ?>
                            <td><?= $h(piratebox_mesh_ago(isset($n['last_heard']) ? (int) $n['last_heard'] : null, $now)) ?></td>
                            <?php if (!empty($caps['snr'])): ?><td><?= isset($n['snr']) ? $h($n['snr']) . ' dB' : '&ndash;' ?></td><?php endif; ?>
                            <?php if (!empty($caps['hops'])): ?><td><?= isset($n['hops']) ? (int) $n['hops'] : '&ndash;' ?></td><?php endif; ?>
                            <?php if ($showPos): ?><td class="sit-small"><?= !empty($n['position']) ? $h($n['position']['lat'] . ', ' . $n['position']['lon']) . ' <span class="muted">(' . $h(['area' => '~10 km', 'approx' => '~1 km', 'exact' => 'exact'][$n['position']['precision'] ?? 'area'] ?? '') . ')</span>' : '&ndash;' ?></td><?php endif; ?></tr>
                    <?php endforeach; ?></tbody>
                </table></div>
            </section>
        <?php endif; ?>

        <section class="sit-card mesh-card" aria-labelledby="mesh-about-h">
            <div class="sit-card-head"><h2 id="mesh-about-h">About this radio link</h2></div>
            <dl class="sit-facts">
                <dt>Website sending</dt><dd><?= $pol['web_tx_enabled'] ? 'On, within limits set by the operator' : 'Off' ?></dd>
                <?php $named = array_filter($st['channels'] ?? [], static fn($c) => empty($c['readable'])); ?>
                <?php if ($named): ?><dt>Other channels</dt><dd><?= $h(implode(', ', array_map(static fn($c) => $c['name'] ?? ('#' . (int) $c['index']), $named))) ?> <span class="muted sit-small">(names only - their messages are private)</span></dd><?php endif; ?>
                <?php if (!empty($st['radio']['channel_util'])): ?><dt>Channel use</dt><dd><?= $h($st['radio']['channel_util']) ?>% (as reported by the radio)</dd><?php endif; ?>
                <dt>Capabilities</dt><dd><?= $caps ? $h(implode(', ', array_keys(array_filter($caps, static fn($v) => $v === true)))) : 'unknown until a radio is connected' ?></dd>
            </dl>
            <p class="muted sit-small">The radio's own firmware also sends things on its own (position or presence beacons, relaying other people's messages, telemetry). That traffic is the radio's normal behaviour and is not controlled by PirateBox's website switch. PirateBox never changes the radio's settings, channels or keys.</p>
        </section>
    </div>
    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
