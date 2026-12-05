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

/**
 * FieldSync's view of the current Ethernet network: 'trusted', 'untrusted',
 * 'nolink', or null when unknown/stale. Read from FieldSync's public
 * status.json (the bare trust file is outside PHP's open_basedir - the
 * 2026-12-04 first version read it and so never warned).
 */
function piratebox_admin_uplink_trust(string $file = '/run/piratebox-fieldsync/status.json', ?int $now = null): ?string
{
    $raw = @file_get_contents($file);
    $d = is_string($raw) ? json_decode($raw, true) : null;
    if (!is_array($d) || !is_array($d['uplink'] ?? null)) return null;
    if (($now ?? time()) - (int) ($d['updated_at'] ?? 0) > 180) return null;
    $u = $d['uplink'];
    if (($u['carrier'] ?? null) === false) return 'nolink';
    if (($u['trusted'] ?? null) === true) return 'trusted';
    if (($u['trusted'] ?? null) === false) return 'untrusted';
    return null;
}

/**
 * HTTPS admin state from the convenience copy written by
 * setup_piratebox_admin_tls.sh (data/admin-tls-info.json). Display only:
 * the authoritative copy is root-owned under /etc/piratebox, and the
 * fingerprint a user must trust is the one on the OLED.
 */
function piratebox_admin_tls_info(?string $file = null): array
{
    $file = $file ?? __DIR__ . '/../data/admin-tls-info.json';
    $raw = @file_get_contents($file);
    $d = is_string($raw) ? json_decode($raw, true) : null;
    if (!is_array($d) || empty($d['installed'])) return ['installed' => false];
    $fp = static fn($v) => is_string($v) && preg_match('/^[0-9A-F:]{95}$/', $v) ? $v : null;
    return ['installed' => true, 'enforced' => !empty($d['enforced']),
            'ca_sha256' => $fp($d['ca_sha256'] ?? null), 'server_sha256' => $fp($d['server_sha256'] ?? null),
            'server_not_after' => is_string($d['server_not_after'] ?? null) ? substr($d['server_not_after'], 0, 40) : null,
            'server_san' => is_string($d['server_san'] ?? null) ? substr($d['server_san'], 0, 200) : null];
}

/**
 * Maintenance notes for the HTTPS admin certificate (2026-12-05), plain
 * text, [] when nothing is due. Renewal re-signs with the same CA, so no
 * device ever has to re-enrol for either reason below.
 */
function piratebox_admin_tls_notes(array $tls, ?int $now = null, ?string $serverAddr = null): array
{
    if (empty($tls['installed'])) return [];
    $now = $now ?? time();
    $notes = [];
    $exp = is_string($tls['server_not_after'] ?? null) ? strtotime($tls['server_not_after']) : false;
    if ($exp !== false) {
        $days = (int) floor(($exp - $now) / 86400);
        if ($days < 0) {
            $notes[] = 'The server certificate EXPIRED ' . (-$days) . ' day(s) ago - browsers now warn. Renew over SSH: sudo ./setup_piratebox_admin_tls.sh renew (devices stay enrolled).';
        } elseif ($days <= 60) {
            $notes[] = "The server certificate expires in $days day(s). Renew over SSH: sudo ./setup_piratebox_admin_tls.sh renew (devices stay enrolled).";
        }
    }
    $addr = $serverAddr ?? (string) ($_SERVER['SERVER_ADDR'] ?? '');
    if (filter_var($addr, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) && $addr !== '127.0.0.1'
        && !filter_var($addr, FILTER_VALIDATE_IP, FILTER_FLAG_NO_PRIV_RANGE)
        && is_string($tls['server_san'] ?? null) && strpos($tls['server_san'] . ',', 'IPAddress:' . $addr . ',') === false) {
        $notes[] = "This address ($addr) is not in the certificate, so HTTPS on it shows a warning. If the home network address changed: sudo ./setup_piratebox_admin_tls.sh renew (devices stay enrolled), or use https://piratebox.local/admin/.";
    }
    return $notes;
}

/** Banner HTML for the top of every admin page ('' when nothing to say). */
function piratebox_admin_channel_banner(?string $channel = null, ?string $trust = null): string
{
    $channel = $channel ?? piratebox_admin_channel();
    if ($channel === 'visitor_wifi') {
        $tls = piratebox_admin_tls_info();
        $fix = $tls['installed']
            ? 'Use <a href="https://10.0.0.1/admin/">https://10.0.0.1/admin/</a> instead (first time on this device: <a href="/admin-cert/">install the PirateBox certificate</a>). '
            : 'Prefer the Ethernet connection at home. ';
        return '<p class="admin-channel-warn" role="alert"><strong>You are signed in over the open PirateBox Wi-Fi without encryption.</strong> '
            . 'The admin password travels in the clear here and anyone nearby could capture it. '
            . $fix . 'If you have used admin this way in a public place, change the password afterwards.</p>';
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

/**
 * Start the admin session. Its own cookie (PBADMIN, path /admin/,
 * HttpOnly, SameSite=Strict, Secure whenever the request is HTTPS) so the
 * admin session id never rides along with public pages over plain HTTP.
 * Also sends the admin-only response headers.
 */
function piratebox_admin_session_start(): void
{
    if (PHP_SAPI === 'cli' || session_status() === PHP_SESSION_ACTIVE) return;
    $secure = piratebox_admin_channel() === 'encrypted';
    ini_set('session.use_strict_mode', '1');
    ini_set('session.use_only_cookies', '1');
    session_name($secure ? 'PBADMINS' : 'PBADMIN');
    session_set_cookie_params(['lifetime' => 0, 'path' => '/admin/', 'secure' => $secure, 'httponly' => true, 'samesite' => 'Strict']);
    session_start();
    if (!headers_sent()) {
        header('X-Frame-Options: DENY');
        header("Content-Security-Policy: frame-ancestors 'none'");
        header('Referrer-Policy: no-referrer');
        header('Cache-Control: no-store');
        header('X-Content-Type-Options: nosniff');
    }
}

