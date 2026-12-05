<?php
/**
 * Which network path is this admin request using? (2026-12-04)
 *
 * The admin site uses HTTP Basic auth over plain HTTP. Basic auth is an
 * encoding, not encryption, and the browser re-sends it with every request.
 * On the open visitor Wi-Fi (pb-ap, 10.0.0.0/24) anyone in radio range can
 * capture it. This is the shared foundation the secure-administration plan
 * (docs/SECURE-ADMIN-DESIGN.md) builds on: today it only *tells* the
 * operator which channel they are on; later phases (local HTTPS, a
 * management-only listener) use the same classification to *enforce*.
 *
 * Classification, from the request alone (no root, no network calls):
 *   encrypted     HTTPS (a later phase) - safe on any network
 *   local         loopback (on-box tools)
 *   visitor_wifi  arrived on the open PirateBox Wi-Fi - credentials exposed
 *   ethernet      anything else: the wired management path (trusted at home,
 *                 untrusted on a field network - see FieldSync trust)
 */
const PIRATEBOX_ADMIN_VISITOR_PREFIX = '10.0.0.';   // pb-ap subnet (EXTERNAL-AP-ARCHITECTURE-DESIGN.md)

function piratebox_admin_channel(?array $server = null): string
{
    $s = $server ?? $_SERVER;
    $https = strtolower((string) ($s['HTTPS'] ?? '')) ;
    if ($https !== '' && $https !== 'off') return 'encrypted';
    $remote = (string) ($s['REMOTE_ADDR'] ?? '');
    $local = (string) ($s['SERVER_ADDR'] ?? '');
    if ($remote === '127.0.0.1' || $remote === '::1') return 'local';
    if (str_starts_with($remote, PIRATEBOX_ADMIN_VISITOR_PREFIX) || str_starts_with($local, PIRATEBOX_ADMIN_VISITOR_PREFIX)) return 'visitor_wifi';
    return 'ethernet';
}

/** FieldSync's single trust word for the current Ethernet network, or null. */
function piratebox_admin_uplink_trust(string $file = '/run/piratebox-fieldsync/trust'): ?string
{
    $w = @file_get_contents($file, false, null, 0, 16);
    $w = is_string($w) ? trim($w) : '';
    return in_array($w, ['trusted', 'untrusted', 'nolink', 'stopped'], true) ? $w : null;
}

/** Banner HTML for the top of every admin page ('' when nothing to say). */
function piratebox_admin_channel_banner(?string $channel = null, ?string $trust = null): string
{
    $channel = $channel ?? piratebox_admin_channel();
    if ($channel === 'visitor_wifi') {
        return '<p class="admin-channel-warn" role="alert"><strong>You are signed in over the open PirateBox Wi-Fi.</strong> '
            . 'The admin password travels unencrypted here and anyone nearby could capture it. '
            . 'Prefer the Ethernet connection at home; if you have used admin over Wi-Fi in a public place, change the password afterwards. '
            . 'See docs/SECURE-ADMIN-DESIGN.md.</p>';
    }
    if ($channel === 'ethernet') {
        $trust = $trust ?? piratebox_admin_uplink_trust();
        if ($trust === 'untrusted') {
            return '<p class="admin-channel-warn" role="alert"><strong>This Ethernet network is not one you have marked as trusted.</strong> '
                . 'The admin password travels unencrypted on it.</p>';
        }
    }
    return '';
}
