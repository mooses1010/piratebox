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
$feed = piratebox_mesh_feed($st);
$fsLoc = piratebox_fs_load($now)['location'] ?? [];
$home = (is_numeric($fsLoc['lat'] ?? null) && is_numeric($fsLoc['lon'] ?? null))
    ? ['lat' => round((float) $fsLoc['lat'], 2), 'lon' => round((float) $fsLoc['lon'], 2), 'label' => mb_substr((string) ($fsLoc['label'] ?? $fsLoc['city'] ?? 'PirateBox'), 0, 40)]
    : null;
$boot = ['feed' => $feed, 'home' => $home, 'tz' => piratebox_get_device_timezone()['name'] ?? 'UTC'];
$pubMsgs = $feed['messages'];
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
    <div class="sit-page mesh-page mesh-app" id="mesh-app">
        <header class="mesh-app-head">
            <div>
                <div class="hero-tagline">Mesh Communications</div>
                <h1>LoRa Mesh</h1>
            </div>
            <p class="sit-status sit-status-<?= $h($conn['tone'] === 'bad' ? 'warn' : $conn['tone']) ?>" id="mesh-status" aria-live="polite"><span class="sit-dot" aria-hidden="true"></span>
                <strong><?= $h($conn['text']) ?></strong>
                <?php if (!empty($st['protocol']) && ($st['connection']['state'] ?? '') === 'connected'): ?><span class="muted">&mdash; <?= $h(ucfirst($st['protocol'])) ?></span><?php endif; ?>
            </p>
        </header>

        <?php if ($result): ?>
            <p class="<?= !empty($result['ok']) ? 'status-ok' : 'status-bad' ?>" role="status"><strong><?= $h($result['msg'] ?? '') ?></strong></p>
        <?php endif; ?>

        <nav class="mesh-tabs" id="mesh-tabs" aria-label="Mesh sections">
            <?php foreach (['overview' => 'Overview', 'messages' => 'Messages', 'channels' => 'Channels', 'nodes' => 'Nodes', 'map' => 'Map', 'telemetry' => 'Telemetry', 'activity' => 'Activity', 'radio' => 'Radio'] as $k => $l): ?>
                <a href="#<?= $k ?>" data-tab="<?= $k ?>"><?= $l ?><span class="mesh-badge" data-badge="<?= $k ?>" hidden></span></a>
            <?php endforeach; ?>
        </nav>

        <section class="mesh-tab" id="overview" data-panel="overview" aria-label="Overview"><div data-render="overview"></div></section>

        <section class="mesh-tab" id="messages" data-panel="messages" aria-label="Messages">
            <div class="sit-card mesh-card mesh-convo">
                <div class="sit-card-head"><h2>Public conversation</h2><span class="muted sit-small" data-render="convo-note"></span></div>
                <div class="mesh-chips" data-render="chips" role="toolbar" aria-label="Filter by channel"></div>
                <div data-render="convo-state"></div>
                <ol class="mesh-chat" data-render="chat" aria-live="polite" aria-relevant="additions">
                    <?php foreach (array_slice($pubMsgs, -100) as $m): ?>
                        <li class="mesh-bubble<?= $m['mine'] ? ' mesh-mine' : '' ?>">
                            <div class="mesh-bubble-head"><b><?= $h($m['from']['name']) ?></b><?php if (!empty($m['from']['short'])): ?> <span class="mesh-short"><?= $h($m['from']['short']) ?></span><?php endif; ?>
                                <span class="mesh-meta"><?= $h($m['channel_name'] ?? ('Channel ' . $m['channel'])) ?> &middot; <?= $h(piratebox_mesh_ago($m['rx_time'], $now)) ?></span></div>
                            <div class="mesh-bubble-text"><?= $h($m['text']) ?></div>
                        </li>
                    <?php endforeach; ?>
                </ol>
                <noscript><p class="muted sit-small">Reload the page to see new messages (live updates need JavaScript).</p></noscript>
            </div>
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

        </section>

        <?php foreach (['channels' => 'Channels', 'nodes' => 'Nodes', 'map' => 'Map', 'telemetry' => 'Telemetry', 'activity' => 'Network activity', 'radio' => 'Radio'] as $k => $l): ?>
            <section class="mesh-tab" id="<?= $k ?>" data-panel="<?= $k ?>" aria-label="<?= $h($l) ?>">
                <div data-render="<?= $k ?>"><noscript><div class="sit-card mesh-card"><h2><?= $h($l) ?></h2><p class="sit-none">This section needs JavaScript.</p></div></noscript></div>
            </section>
        <?php endforeach; ?>

        <p class="muted sit-small mesh-foot">PirateBox only listens unless the operator switches website sending on. The radio's own firmware still sends on its own (position or presence beacons, telemetry, relaying other people's messages) - that is normal radio behaviour, not PirateBox. PirateBox never changes the radio's settings, channels or keys.</p>
    </div>
    <script type="application/json" id="mesh-boot"><?= json_encode($boot, JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE | JSON_PARTIAL_OUTPUT_ON_ERROR) ?></script>
    <script src="/mesh/mesh.js" defer></script>
    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
