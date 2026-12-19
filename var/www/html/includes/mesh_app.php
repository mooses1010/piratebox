<?php

declare(strict_types=1);

// Mesh Communications application shell (2026-12-05, docs/MESH-DESIGN.md §15-16).
//
// Shared by the visitor page (/mesh/) and the operator's sample-data preview
// (/admin/mesh-preview.php). Everything is drawn from ONE sanitised feed
// (piratebox_mesh_feed()); mesh.js renders the tabs on the viewing device.
// The server-rendered parts are the status strip, the conversation (so it
// works without JavaScript) and the sending/pass forms.

require_once __DIR__ . '/mesh.php';
require_once __DIR__ . '/i18n.php';

if (!function_exists('piratebox_mesh_app_render')) {
    /**
     * @param array $o feed, home, tz, preview(bool), result(?array), who(array), pol(array),
     *                 tok(string), mine(array), tx(array of daemon tx states)
     */
    function piratebox_mesh_app_render(array $o): void
    {
        $h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
        $feed = $o['feed'];
        $preview = !empty($o['preview']);
        $who = $o['who'] ?? ['kind' => 'visitor', 'id' => ''];
        $pol = $o['pol'] ?? piratebox_mesh_policy();
        $now = (int) ($feed['now'] ?? time());
        $txOn = !empty($feed['web_tx_enabled']);
        $chanName = [];
        foreach ($feed['channels'] as $c) $chanName[(int) $c['index']] = $c['name'];
        $txChannels = $pol['tx_channels'] ?? [];
        if (!empty($who['pass']['channels'])) $txChannels = array_values(array_intersect($txChannels, $who['pass']['channels']));
        $txChannels = array_values(array_filter($txChannels, static fn($i) => isset($chanName[$i])));
        $canSend = in_array($who['kind'], ['guest', 'trusted'], true);
        $canSubmit = $who['kind'] === 'visitor' && !empty($pol['moderation_enabled']) && ($pol['limits']['visitor_submissions_per_hour'] ?? 0) > 0;
        $maxBytes = min((int) ($pol['limits']['max_text_bytes'] ?? 200), (int) (($feed['capabilities']['max_text_bytes'] ?? 0) ?: 200));
        $tok = $h($o['tok'] ?? '');
        $mine = $o['mine'] ?? [];
        $labels = ['overview' => 'Overview', 'messages' => 'Messages', 'channels' => 'Channels', 'nodes' => 'Nodes',
                   'map' => 'Map', 'telemetry' => 'Telemetry', 'activity' => 'Activity', 'radio' => 'Radio'];
        $conn = piratebox_mesh_conn_label(['connection' => ['state' => $feed['state'], 'detail' => $feed['detail']]]);
        $boot = ['feed' => $feed, 'home' => $o['home'] ?? null, 'tz' => $o['tz'] ?? 'UTC', 'preview' => $preview,
                 'lang' => piratebox_get_locale(), 't' => piratebox_i18n_group('mesh.nodes.')];
        ?>
    <div class="sit-page mesh-page mesh-app<?= $preview ? ' mesh-preview' : '' ?>" id="mesh-app">
        <?php if ($preview): ?>
            <p class="mesh-preview-banner" role="note"><strong>Preview with sample data.</strong> Nothing on this page is real mesh traffic, and visitors never see it. It shows how the communications app looks when it is busy.</p>
        <?php endif; ?>
        <header class="mesh-head">
            <div class="mesh-title">
                <span class="mesh-logo" aria-hidden="true"><svg viewBox="0 0 32 32" width="30" height="30"><circle cx="16" cy="16" r="3" fill="currentColor"/><path d="M9 9a10 10 0 0 0 0 14M23 9a10 10 0 0 1 0 14M5 5a15.5 15.5 0 0 0 0 22M27 5a15.5 15.5 0 0 1 0 22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></span>
                <div><h1>Mesh</h1><span class="muted sit-small">LoRa radio messages, offline</span></div>
            </div>
            <div class="mesh-bar" id="mesh-status" data-render="bar" aria-live="polite">
                <span class="mesh-pill mesh-tone-<?= $h($conn['tone']) ?>"><span class="mesh-live" aria-hidden="true"></span><?= $h($conn['text']) ?></span>
                <?php if (!$txOn): ?><span class="mesh-pill mesh-pill-quiet">Receive-only</span><?php endif; ?>
            </div>
        </header>

        <?php if (!empty($o['result'])): ?>
            <p class="<?= !empty($o['result']['ok']) ? 'status-ok' : 'status-bad' ?> mesh-result" role="status"><strong><?= $h($o['result']['msg'] ?? '') ?></strong></p>
        <?php endif; ?>

        <nav class="mesh-tabs" id="mesh-tabs" aria-label="Mesh sections">
            <?php foreach ($labels as $k => $l): ?>
                <a href="#<?= $k ?>" data-tab="<?= $k ?>"><?= $l ?><span class="mesh-badge" data-badge="<?= $k ?>" hidden></span></a>
            <?php endforeach; ?>
        </nav>

        <section class="mesh-tab" id="overview" data-panel="overview" aria-label="Overview"><div data-render="overview"></div></section>

        <section class="mesh-tab" id="messages" data-panel="messages" aria-label="Messages">
            <div class="mesh-msg-layout">
                <aside class="mesh-chan-side" data-render="chanlist" aria-label="Conversations"></aside>
                <div class="mesh-convo">
                    <div class="mesh-convo-head" data-render="convo-head">
                        <h2>Public conversation</h2>
                    </div>
                    <div class="mesh-chat-wrap">
                        <ol class="mesh-chat" data-render="chat" aria-live="polite" aria-relevant="additions" tabindex="0" aria-label="Messages">
                            <?php $lastDay = null; $thisYear = piratebox_mesh_date('Y', $now); foreach (array_slice($feed['messages'], -100) as $m): $d = piratebox_mesh_date(piratebox_mesh_date('Y', (int) $m['rx_time']) === $thisYear ? 'D M j' : 'D M j, Y', (int) $m['rx_time']); ?>
                                <?php if ($d !== $lastDay): $lastDay = $d; ?><li class="mesh-day"><span><?= $h($d) ?></span></li><?php endif; ?>
                                <li class="mesh-msg<?= $m['mine'] ? ' mesh-mine' : '' ?>">
                                    <div class="mesh-msg-body">
                                        <div class="mesh-msg-head"><b class="mesh-sender"><?= $h($m['from']['name']) ?></b><?php if (!empty($m['from']['short'])): ?> <span class="mesh-short"><?= $h($m['from']['short']) ?></span><?php endif; ?>
                                            <time class="mesh-time"><?= $h(piratebox_mesh_date('H:i', (int) $m['rx_time'])) ?></time></div>
                                        <div class="mesh-msg-text"><?= $h($m['text']) ?></div>
                                        <div class="mesh-meta"><?= $h($m['channel_name'] ?? ('Channel ' . $m['channel'])) ?></div>
                                    </div>
                                </li>
                            <?php endforeach; ?>
                            <?php if (!$feed['messages']): ?><li class="mesh-empty"><?= $feed['state'] === 'connected' ? 'Listening. Public messages will appear here automatically as they are heard.' : 'No public messages stored yet.' ?></li><?php endif; ?>
                        </ol>
                        <button type="button" class="mesh-jump" data-render="jump" hidden>Latest messages &darr;</button>
                    </div>
                    <noscript><p class="muted sit-small">Reload the page to see new messages (live updates need JavaScript).</p></noscript>

                    <div class="mesh-compose-area" id="mesh-compose">
                        <?php if ($preview): ?>
                            <p class="mesh-rx-only"><span class="mesh-pill mesh-pill-quiet">Receive-only</span> Sending controls are not part of the preview.</p>
                        <?php else: ?>
                            <?php if (!$txOn): ?>
                                <p class="mesh-rx-only"><span class="mesh-pill mesh-pill-quiet">Receive-only</span>
                                    PirateBox is listening only. Sending from this website is switched off by the operator.</p>
                            <?php endif; ?>
                            <?php $formOpen = ($canSend || $canSubmit) && $txChannels; ?>
                            <?php if ($formOpen): ?>
                                <details class="mesh-compose-details"<?= $txOn ? ' open' : '' ?>>
                                    <summary><?= $canSend ? ($txOn ? 'Write a message' : 'Write a message (held until sending is switched on)') : 'Submit a message for operator review' ?></summary>
                                    <form method="post" class="mesh-compose">
                                        <input type="hidden" name="csrf" value="<?= $tok ?>"><input type="hidden" name="action" value="send">
                                        <label>Channel <select name="channel"><?php foreach ($txChannels as $ci): ?><option value="<?= (int) $ci ?>"><?= $h($chanName[$ci]) ?></option><?php endforeach; ?></select></label>
                                        <label for="mesh-text">Message <span class="muted sit-small">(up to <?= (int) $maxBytes ?> bytes; plain text)</span></label>
                                        <textarea id="mesh-text" name="text" rows="2" maxlength="<?= (int) $maxBytes ?>" required></textarea>
                                        <button type="submit"><?= $canSend ? 'Queue message' : 'Submit for review' ?></button>
                                        <p class="muted sit-small"><?= $canSend
                                            ? 'Messages wait in PirateBox\'s queue and go to the radio only while website sending is on, within your pass limit (' . (int) ($who['pass']['per_window'] ?? 3) . ' per 10 minutes) and the shared limits. They are public to everyone on the channel and cannot be recalled.'
                                            : 'Submitting does not transmit anything. Your message is held until an operator approves it' . ($txOn ? '' : ' and switches website sending on') . '. Messages are public and cannot be recalled once sent.' ?></p>
                                    </form>
                                </details>
                            <?php elseif ($canSend): ?>
                                <p class="muted sit-small">No channel is open for website messages right now.</p>
                            <?php endif; ?>
                            <details class="mesh-pass-details">
                                <?php if ($who['kind'] === 'visitor'): ?>
                                    <summary>Have a pass from the operator?</summary>
                                    <form method="post" class="mesh-pass">
                                        <input type="hidden" name="csrf" value="<?= $tok ?>"><input type="hidden" name="action" value="redeem">
                                        <label>Pass code <input type="text" name="code" autocomplete="off" placeholder="XXXXX-XXXXX" maxlength="16" required></label>
                                        <button type="submit">Use pass</button>
                                    </form>
                                    <p class="muted sit-small">A pass lets the operator allow you to write messages. It never switches sending on by itself.</p>
                                <?php else: ?>
                                    <summary>Your pass: <?= $h($who['label'] ?? '') ?> (until <?= $h(piratebox_mesh_date('M j, H:i', (int) ($who['pass']['expires'] ?? 0))) ?>)</summary>
                                    <form method="post" class="mesh-pass"><input type="hidden" name="csrf" value="<?= $tok ?>"><input type="hidden" name="action" value="leave"><button type="submit">Stop using pass</button></form>
                                <?php endif; ?>
                            </details>
                            <?php if ($mine): ?>
                                <details class="mesh-mine-details" open>
                                    <summary>Your messages (<?= count($mine) ?>)</summary>
                                    <ul class="mesh-outbox">
                                        <?php foreach (array_slice($mine, 0, 10) as $e): $s = piratebox_mesh_entry_state($e, $o['tx'] ?? []); ?>
                                            <li><span class="mesh-state mesh-tone-<?= $h($s['tone']) ?>"><?= $h($s['label']) ?></span>
                                                <span class="mesh-text"><?= $h($e['text'] !== '' ? $e['text'] : '(removed)') ?></span>
                                                <span class="mesh-meta"><?= $h(piratebox_mesh_ago((int) $e['created'], $now)) ?><?= $s['detail'] ? ' &middot; ' . $h($s['detail']) : '' ?></span></li>
                                        <?php endforeach; ?>
                                    </ul>
                                    <p class="muted sit-small">"Waiting for operator review" and "Queued in PirateBox" mean nothing has been transmitted<?= $txOn ? '' : ' (website sending is off, so queued messages stay queued)' ?>. "Accepted by the radio" means the radio took it to send; it does not prove anyone received it.</p>
                                </details>
                            <?php endif; ?>
                        <?php endif; ?>
                    </div>
                </div>
            </div>
        </section>

        <?php foreach (['channels', 'nodes', 'map', 'telemetry', 'activity', 'radio'] as $k): ?>
            <section class="mesh-tab" id="<?= $k ?>" data-panel="<?= $k ?>" aria-label="<?= $h($labels[$k]) ?>">
                <div data-render="<?= $k ?>"><noscript><div class="sit-card mesh-card"><h2><?= $h($labels[$k]) ?></h2><p class="sit-none">This section needs JavaScript.</p></div></noscript></div>
            </section>
        <?php endforeach; ?>

        <details class="mesh-foot">
            <summary>About PirateBox and the radio</summary>
            <p>PirateBox works as the radio's companion app, like the Meshtastic or MeshCore phone app: it reads what the radio hears and shows the public part here. It never changes the radio's name, settings, channels or keys. The radio's own firmware still sends small beacons and relays other people's messages on its own; that is normal mesh behaviour, not PirateBox. Private channels and direct messages are never shown on this page.</p>
        </details>
        <?php if (empty($preview)): ?><p class="pb-related muted sit-small">Related: <a href="/utility/local/#repeaters">Regional radio reference</a> (weather radio, repeaters, simplex) &middot; <a href="/utility/emergency/#communications-outage">When phones &amp; internet are down</a></p><?php endif; ?>
    </div>
    <script type="application/json" id="mesh-boot"><?= json_encode($boot, JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE | JSON_PARTIAL_OUTPUT_ON_ERROR) ?></script>
    <script src="/assets/pb-geo.js" defer></script>
    <script src="/assets/mesh-map.js" defer></script>
    <script src="/assets/mesh.js" defer></script>
        <?php
    }
}

if (!function_exists('piratebox_mesh_preview_status')) {
    /**
     * Sample public status for the operator's layout preview ONLY
     * (/admin/mesh-preview.php). Every name is fictional and marked "Sample";
     * it is never written anywhere and never mixed into real history. It goes
     * through piratebox_mesh_feed() like real data, so it exercises the same
     * sanitising - including a hostile-looking name and a very long message.
     */
    /** Sample scenarios the operator preview can switch between. */
    if (!defined('PIRATEBOX_MESH_PREVIEW_SCENARIOS')) define('PIRATEBOX_MESH_PREVIEW_SCENARIOS', [
        'active' => 'Busy mesh, radio connected',
        'disconnected' => 'Radio unplugged, history kept',
        'quiet' => 'Connected, nothing heard yet',
        'private' => 'Visitor view with privacy settings on',
    ]);

    function piratebox_mesh_preview_status(int $now, ?array $home = null, string $scenario = 'active'): array
    {
        if (!isset(PIRATEBOX_MESH_PREVIEW_SCENARIOS[$scenario])) $scenario = 'active';
        $lat0 = $home['lat'] ?? 45.5; $lon0 = $home['lon'] ?? -122.4;
        $hr = intdiv($now, 3600) * 3600;
        $people = [
            ['Sample · Ridge Hiker', 'RH01', '!a1b2c3d4', 0.05, -0.08, 'HELTEC_V3', 'CLIENT', 87, false, 6.5, -71, 0],
            ['Sample · Harbor Base', 'HB', '!0badc0de', -0.02, 0.03, 'RAK4631', 'ROUTER', null, true, 9.25, -58, 0],
            ['Sample · 🌲 Trail Crew Ünïcode', '🌲TC', '!11223344', 0.12, 0.20, 'T_ECHO', 'CLIENT', 42, false, -3.5, -104, 2],
            ['Sample · <b>not bold</b> & "quoted"', 'XSS', '!55667788', -0.30, -0.35, 'TBEAM', 'CLIENT', 15, false, -12.75, -118, 3],
            ['Sample · Mobile Van', 'VAN', '!99aabbcc', 0.40, 0.55, 'STATION_G2', 'CLIENT_MUTE', null, true, 1.0, -96, 1],
            ['Sample · Quiet Node', 'QN', '!ddeeff00', null, null, 'XIAO_NRF52', 'CLIENT', 64, false, -19.5, -119, null],
        ];
        $nodes = [];
        foreach ($people as $i => $p) {
            $n = ['name' => $p[0], 'short' => $p[1], 'node_id' => $p[2], 'last_heard' => $now - [120, 400, 1500, 5400, 30000, 70000][$i],
                  'snr' => $p[9], 'rssi' => $p[10], 'hops' => $p[11], 'hw_model' => $p[5], 'role' => $p[6], 'route' => $p[11] === 0 ? 'direct' : ($p[11] ? 'relayed' : null)];
            if ($p[7] !== null) $n['battery'] = $p[7];
            if ($p[8]) $n['ext_power'] = true;
            $n['position'] = $p[3] !== null ? ['lat' => round($lat0 + $p[3], 2), 'lon' => round($lon0 + $p[4], 2), 'precision' => 'approx'] : null;
            $n['pos_at'] = $p[3] !== null ? ($i === 4 ? $now - 200000 : $now - [300, 900, 2000, 6000][$i] ) : null;
            $nodes[] = $n;
        }
        $lines = [
            [0, 0, 'Good morning mesh! Anyone up on the ridge?', 1500 + 86400],
            [1, 0, 'Harbor base checking in, solar at 100%.', 1450 + 86400],
            [2, 0, 'Trail crew here. Clear skies, a little frost on the bridge.', 1400 + 86400],
            [0, 1, 'Meet at the trailhead at 9?', 7200],
            [2, 1, 'On our way, ETA 20 min.', 7000],
            [3, 0, 'This message is deliberately long to check wrapping: ' . str_repeat('the quick brown fox jumps over the lazy dog, ', 6) . 'end.', 5000],
            [3, 0, '<script>alert("this must show as plain text")</script>', 4980],
            [0, 0, 'Copy that. Signal is good from up here.', 1900],
            [0, 0, 'Sending a second line right after the first.', 1880],
            [1, 0, 'Weather update: wind picking up after 3 pm.', 1200],
            [4, 0, 'Van passing through, relaying for a bit.', 600],
            [0, 0, 'Thanks all - heading down now. 73!', 90],
        ];
        $msgs = [];
        foreach ($lines as $i => $l) {
            $p = $people[$l[0]];
            $msgs[] = ['seq' => $i + 1, 'public' => true, 'channel' => $l[1], 'channel_name' => $l[1] ? 'Sample Trailhead' : 'LongFast',
                       'from' => ['name' => $p[0], 'short' => $p[1], 'node_id' => $p[2]], 'text' => $l[2], 'rx_time' => $now - $l[3],
                       'snr' => $p[9], 'rssi' => $p[10], 'hops' => $p[11], 'route' => $p[11] === 0 ? 'direct' : 'relayed', 'proto' => 'meshtastic'];
        }
        $hist = [];
        for ($k = 167; $k >= 0; $k--) {
            $t = $hr - $k * 3600;
            if ($k > 40 && $k < 60) { $hist[] = [$t, null, null, null, null, null, 0]; continue; }   // a period without a radio
            $d = (int) round(18 + 14 * sin($k / 3.8) + ($k % 5) * 2);
            $hist[] = [$t, max(0, $d), $k % 7 === 0 ? 2 : ($k % 3 === 0 ? 1 : 0), max(1, intdiv($d, 4)), round(6 + 4 * sin($k / 5), 1), round(0.3 + 0.2 * cos($k / 4), 2), $k === 0 ? (int) date('i', $now) : 60];
        }
        $st = [
            'updated_at' => $now, 'installed' => true, 'running' => true,
            'connection' => ['state' => 'connected', 'since' => $now - 3 * 3600 - 1200],
            'protocol' => 'meshtastic', 'web_tx_enabled' => false,
            'identity' => ['name' => 'Sample radio', 'short' => 'SMPL'],
            'radio_settings' => ['region' => 'US', 'modem' => 'LongFast', 'firmware' => '2.7.x (sample)', 'model' => 'Sample board'],
            'link' => ['mode' => 'auto', 'placement' => 'external'],
            'radio' => ['channel_util' => 7.4, 'air_util_tx' => 0.42, 'power' => 'external'],
            'capabilities' => ['text_messages' => true, 'direct_messages' => true, 'channels' => true, 'nodes' => true, 'position' => true,
                               'telemetry' => true, 'traceroute' => false, 'snr' => true, 'rssi' => true, 'hops' => true],
            'channels' => [['index' => 0, 'name' => 'LongFast', 'readable' => true, 'standard' => true],
                           ['index' => 1, 'name' => 'Sample Trailhead', 'readable' => true, 'standard' => false],
                           ['index' => 2, 'name' => 'Private', 'readable' => false, 'standard' => false]],
            'messages' => $msgs, 'nodes' => $nodes,
            'activity' => ['known_nodes' => 214, 'heard_15m' => 3, 'heard_1h' => 4, 'heard_24h' => 6, 'heard_ever' => 37,
                           'packets_1h' => 31, 'packets_24h' => 512, 'public_messages_24h' => 9, 'last_packet_at' => $now - 40,
                           'connected_since' => $now - 3 * 3600 - 1200, 'history' => $hist],
            'policy' => ['auto_public_standard' => true, 'show_nodes_public' => true, 'show_positions' => true, 'show_stats_public' => true,
                         'show_history_public' => true, 'show_sender_names_public' => true],
        ];
        if ($scenario === 'disconnected') {
            // unplugged 40 min ago: stored messages and nodes stay, live radio facts go
            $st['connection'] = ['state' => 'disconnected', 'since' => $now - 2400];
            $st['radio'] = [];
            $st['activity']['heard_15m'] = 0;
            $st['activity']['heard_1h'] = 2;
            $st['activity']['packets_1h'] = 9;
            $st['activity']['last_packet_at'] = $now - 2450;
            $st['activity']['connected_since'] = null;
        } elseif ($scenario === 'quiet') {
            $st['messages'] = [];
            $st['nodes'] = [];
            $st['connection']['since'] = $now - 300;
            $st['activity'] = ['known_nodes' => 0, 'heard_15m' => 0, 'heard_1h' => 0, 'heard_24h' => 0, 'heard_ever' => 0, 'packets_1h' => 0,
                'packets_24h' => 0, 'public_messages_24h' => 0, 'last_packet_at' => null, 'connected_since' => $now - 300, 'history' => []];
        } elseif ($scenario === 'private') {
            $st['policy'] = ['auto_public_standard' => true, 'show_nodes_public' => false, 'show_positions' => false, 'show_stats_public' => true,
                'show_history_public' => false, 'show_sender_names_public' => false];
        }
        return $st;
    }
}
