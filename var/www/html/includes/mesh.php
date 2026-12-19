<?php
declare(strict_types=1);

// PirateBox Mesh Communications - web side (docs/MESH-DESIGN.md §5-7).
//
// Roles: visitor (default, read-only public view + optional moderated
// submissions), approved guest and trusted user (operator-issued passes),
// operator (/admin/, HTTP Basic Auth). This file enforces the per-person and
// queue limits when something is submitted; piratebox_mesh.py enforces all
// limits again at the moment of transmission (the authoritative gate), and
// website transmission is off until an operator switches it on.
//
// Data (www-data writable, never deployed over): data/mesh/
//   policy.json     operator policy (mirrors piratebox_mesh_policy.DEFAULT_POLICY)
//   selection.json  which USB radio the daemon may open
//   passes.json     guest/trusted passes (codes stored only as salted HMACs)
//   outbox.json     submitted messages and their moderation status
//   attempts.json   pass-code attempts (brute-force limiting), hashed addresses
// Daemon output: /run/piratebox-mesh/{public,private}.json

require_once __DIR__ . '/mesh_hw.php';

const PIRATEBOX_MESH_AP_PREFIX = '10.0.0.';     // visitor Wi-Fi (pb-ap), see EXTERNAL-AP-ARCHITECTURE-DESIGN.md
const PIRATEBOX_MESH_WINDOW = 600;

const PIRATEBOX_MESH_BOOL_KEYS = ['web_tx_enabled', 'show_nodes_public', 'show_positions', 'show_identity_public',
    'moderation_enabled', 'allow_operator_over_wifi', 'show_stats_public', 'show_history_public',
    'show_radio_settings_public', 'show_channel_names_public', 'show_node_ids_public',
    'auto_public_standard', 'show_sender_names_public'];

const PIRATEBOX_MESH_DEFAULT_POLICY = [
    'web_tx_enabled' => false,
    'public_channels' => [],      // legacy indexes - reading now uses public_channel_keys
    'auto_public_standard' => true,
    'public_channel_keys' => [],
    'show_sender_names_public' => true,
    'tx_channels' => [],
    'show_nodes_public' => false,
    'show_positions' => false,
    'show_identity_public' => false,
    'show_stats_public' => true,
    'show_history_public' => true,
    'show_radio_settings_public' => false,
    'show_channel_names_public' => false,
    'show_node_ids_public' => false,
    'position_precision' => 'area',
    'moderation_enabled' => true,
    'allow_operator_over_wifi' => false,
    'limits' => [
        'guest_per_window' => 3, 'trusted_per_window' => 6, 'guests_total_per_window' => 10,
        'non_operator_total_per_window' => 15, 'operator_reserve_per_window' => 5, 'max_text_bytes' => 150,
        'dedupe_minutes' => 10, 'spacing_s' => 20, 'cooldown_s' => 30, 'channel_util_guest_max' => 25.0,
        'channel_util_all_max' => 40.0, 'airtime_guest_s_per_window' => 20.0, 'queue_max' => 50,
        'pending_expire_h' => 6, 'queued_expire_min' => 60, 'visitor_submissions_per_hour' => 3,
    ],
];
const PIRATEBOX_MESH_LIMIT_BOUNDS = [
    'guest_per_window' => [0, 10], 'trusted_per_window' => [0, 30], 'guests_total_per_window' => [0, 30],
    'non_operator_total_per_window' => [0, 60], 'operator_reserve_per_window' => [0, 20],
    'max_text_bytes' => [20, 200], 'dedupe_minutes' => [0, 120], 'spacing_s' => [5, 600], 'cooldown_s' => [0, 3600],
    'channel_util_guest_max' => [5.0, 100.0], 'channel_util_all_max' => [5.0, 100.0],
    'airtime_guest_s_per_window' => [1.0, 120.0], 'queue_max' => [5, 200], 'pending_expire_h' => [1, 48],
    'queued_expire_min' => [5, 720], 'visitor_submissions_per_hour' => [0, 20],
];

function piratebox_mesh_root(): array
{
    $t = getenv('PIRATEBOX_MESH_TEST_ROOT');
    if (is_string($t) && $t !== '') {
        return ['data' => "$t/data", 'run' => "$t/run"];
    }
    return ['data' => __DIR__ . '/../data/mesh', 'run' => '/run/piratebox-mesh'];
}

function piratebox_mesh_file(string $name): string
{
    if (!in_array($name, ['policy', 'selection', 'passes', 'outbox', 'attempts', 'control'], true)) {
        throw new InvalidArgumentException('unknown mesh file');
    }
    return piratebox_mesh_root()['data'] . "/$name.json";
}

function piratebox_mesh_read(string $name): array
{
    $p = piratebox_mesh_file($name);
    $raw = is_file($p) ? @file_get_contents($p, false, null, 0, 4 * 1024 * 1024) : false;
    $d = is_string($raw) ? json_decode($raw, true) : null;
    return is_array($d) ? $d : [];
}

/** Locked read-modify-write. $fn receives the data by reference and returns a result array. */
function piratebox_mesh_update(string $name, callable $fn): array
{
    $p = piratebox_mesh_file($name);
    $dir = dirname($p);
    if (!is_dir($dir) && !@mkdir($dir, 0775, true)) {
        return ['ok' => false, 'msg' => 'Mesh data directory is not set up (run setup_piratebox_mesh.sh).'];
    }
    $lock = @fopen("$p.lock", 'c');
    if (!$lock || !flock($lock, LOCK_EX)) {
        return ['ok' => false, 'msg' => 'Could not lock mesh data.'];
    }
    try {
        $data = piratebox_mesh_read($name);
        $res = $fn($data);
        if (!empty($res['write'])) {
            $tmp = "$p.tmp" . getmypid();
            $ok = @file_put_contents($tmp, json_encode($data, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE)) !== false
                && @chmod($tmp, 0644) && @rename($tmp, $p);
            if (!$ok) return ['ok' => false, 'msg' => 'Could not save mesh data.'];
        }
        unset($res['write']);
        return $res + ['ok' => true];
    } finally {
        flock($lock, LOCK_UN);
        fclose($lock);
    }
}

/** Same rules as piratebox_mesh_policy.clean_policy() (parity-tested). */
function piratebox_mesh_clean_policy($raw): array
{
    $p = PIRATEBOX_MESH_DEFAULT_POLICY;
    if (!is_array($raw)) return $p;
    foreach (PIRATEBOX_MESH_BOOL_KEYS as $k) {
        if (isset($raw[$k]) && is_bool($raw[$k])) $p[$k] = $raw[$k];
    }
    if (isset($raw['position_precision']) && in_array($raw['position_precision'], ['area', 'approx', 'exact'], true)) {
        $p['position_precision'] = $raw['position_precision'];
    }
    foreach (['public_channels', 'tx_channels'] as $k) {
        if (isset($raw[$k]) && is_array($raw[$k])) {
            $v = array_values(array_unique(array_filter($raw[$k], static fn($x) => is_int($x) && $x >= 0 && $x <= 15)));
            sort($v);
            $p[$k] = $v;
        }
    }
    if (isset($raw['public_channel_keys']) && is_array($raw['public_channel_keys'])) {
        $v = array_values(array_unique(array_filter($raw['public_channel_keys'],
            static fn($x) => is_string($x) && mb_strlen($x) > 0 && mb_strlen($x) <= 120)));
        sort($v, SORT_STRING);
        $p['public_channel_keys'] = array_slice($v, 0, 32);
    }
    $lim = (isset($raw['limits']) && is_array($raw['limits'])) ? $raw['limits'] : [];
    foreach (PIRATEBOX_MESH_LIMIT_BOUNDS as $k => [$lo, $hi]) {
        $v = $lim[$k] ?? null;
        if ((is_int($v) || is_float($v))) {
            $v = max($lo, min($hi, $v));
            $p['limits'][$k] = is_float($lo) ? (float) $v : (int) $v;
        }
    }
    return $p;
}

function piratebox_mesh_policy(): array
{
    return piratebox_mesh_clean_policy(piratebox_mesh_read('policy'));
}

/** Daemon output. $which: public|private. Adds 'running' and 'age'. */
function piratebox_mesh_status(string $which = 'public'): array
{
    $p = piratebox_mesh_root()['run'] . '/' . ($which === 'private' ? 'private' : 'public') . '.json';
    $raw = is_readable($p) ? @file_get_contents($p, false, null, 0, 4 * 1024 * 1024) : false;
    $d = is_string($raw) ? json_decode($raw, true) : null;
    if (!is_array($d)) {
        return ['running' => false, 'installed' => is_dir(dirname($p)), 'connection' => ['state' => 'not_running']];
    }
    $age = time() - (int) ($d['updated_at'] ?? 0);
    $d['age'] = $age;
    $d['installed'] = true;
    $d['running'] = $age < 30;
    if (!$d['running']) $d['connection'] = ['state' => 'not_running', 'detail' => 'The mesh service has not reported for ' . $age . ' s'];
    return $d;
}

// ------------------------------------------------------------- identity
function piratebox_mesh_client_ip(): string
{
    return (string) ($_SERVER['REMOTE_ADDR'] ?? '');
}

/** Sensitive operator actions only from the management path unless the operator allowed Wi-Fi. */
function piratebox_mesh_operator_net_ok(array $policy, ?string $ip = null): bool
{
    $ip = $ip ?? piratebox_mesh_client_ip();
    if ($policy['allow_operator_over_wifi']) return true;
    // HTTPS admin (2026-12-04): the login is encrypted on any path, which
    // was the only reason for the Ethernet-only rule.
    if (function_exists('piratebox_admin_channel') && piratebox_admin_channel() === 'encrypted') return true;
    return $ip !== '' && !str_starts_with($ip, PIRATEBOX_MESH_AP_PREFIX);
}

function piratebox_mesh_session_start(): void
{
    if (session_status() === PHP_SESSION_ACTIVE) return;
    if (PHP_SAPI !== 'cli') {
        ini_set('session.use_strict_mode', '1');
        ini_set('session.use_only_cookies', '1');
        session_name('PBMESH');
        session_set_cookie_params(['lifetime' => 0, 'path' => '/mesh/', 'httponly' => true, 'samesite' => 'Strict']);
    }
    @session_start();
    if (empty($_SESSION['mesh_csrf'])) $_SESSION['mesh_csrf'] = bin2hex(random_bytes(16));
}

function piratebox_mesh_csrf_ok(): bool
{
    return isset($_POST['csrf'], $_SESSION['mesh_csrf']) && hash_equals((string) $_SESSION['mesh_csrf'], (string) $_POST['csrf']);
}

function piratebox_mesh_salt(): string
{
    $p = piratebox_mesh_read('passes');
    return (string) ($p['salt'] ?? 'unset');
}

function piratebox_mesh_hash_addr(string $ip): string
{
    return substr(hash_hmac('sha256', $ip, piratebox_mesh_salt()), 0, 16);
}

/** The current visitor's principal. Passes are bound to the address that redeemed them. */
function piratebox_mesh_principal(?int $now = null): array
{
    $now = $now ?? time();
    $ip = piratebox_mesh_client_ip();
    $pid = $_SESSION['mesh_pass'] ?? null;
    if (is_string($pid)) {
        foreach ((piratebox_mesh_read('passes')['items'] ?? []) as $p) {
            if (($p['id'] ?? '') !== $pid) continue;
            $valid = empty($p['revoked']) && (int) ($p['expires'] ?? 0) > $now
                && hash_equals((string) ($_SESSION['mesh_pass_addr'] ?? ''), piratebox_mesh_hash_addr($ip));
            if ($valid) {
                return ['kind' => $p['kind'], 'id' => 'pass:' . $p['id'], 'label' => $p['label'], 'pass' => $p];
            }
        }
        unset($_SESSION['mesh_pass'], $_SESSION['mesh_pass_addr']);
    }
    return ['kind' => 'visitor', 'id' => 'addr:' . piratebox_mesh_hash_addr($ip), 'label' => 'Visitor', 'pass' => null];
}

// ------------------------------------------------------------- passes
function piratebox_mesh_new_code(): string
{
    $alphabet = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789';  // no 0/O, 1/I/L
    $c = '';
    for ($i = 0; $i < 10; $i++) $c .= $alphabet[random_int(0, strlen($alphabet) - 1)];
    return substr($c, 0, 5) . '-' . substr($c, 5);
}

function piratebox_mesh_code_norm(string $c): string
{
    return preg_replace('/[^A-Z0-9]/', '', strtoupper($c)) ?? '';
}

/** Operator: create a pass. Returns ['ok', 'code' (shown once), 'pass']. */
function piratebox_mesh_create_pass(string $kind, string $label, float $hours, int $perWindow, bool $dm, array $channels): array
{
    if (!in_array($kind, ['guest', 'trusted'], true)) return ['ok' => false, 'msg' => 'Unknown pass type.'];
    $label = mb_substr(trim(strip_tags($label)), 0, 40) ?: ($kind === 'guest' ? 'Guest' : 'Trusted user');
    $maxH = $kind === 'guest' ? 72 : 24 * 90;
    $hours = max(0.25, min($maxH, $hours));
    $lim = $kind === 'guest' ? [1, 10] : [1, 30];
    $code = piratebox_mesh_new_code();
    return piratebox_mesh_update('passes', static function (array &$d) use ($kind, $label, $hours, $perWindow, $dm, $channels, $lim, $code) {
        if (empty($d['salt'])) $d['salt'] = bin2hex(random_bytes(16));
        $items = array_values(array_filter($d['items'] ?? [], static fn($p) => (int) ($p['expires'] ?? 0) > time() - 86400 * 7));
        if (count($items) >= 100) return ['ok' => false, 'msg' => 'Too many passes - revoke some first.'];
        $salt = bin2hex(random_bytes(8));
        $p = [
            'id' => bin2hex(random_bytes(6)), 'kind' => $kind, 'label' => $label, 'created' => time(),
            'expires' => time() + (int) round($hours * 3600), 'revoked' => false,
            'per_window' => max($lim[0], min($lim[1], $perWindow)), 'dm' => $kind === 'trusted' && $dm,
            'channels' => array_values(array_filter($channels, static fn($x) => is_int($x) && $x >= 0 && $x <= 15)),
            'code_salt' => $salt, 'code_hash' => hash_hmac('sha256', piratebox_mesh_code_norm($code), $salt),
        ];
        $items[] = $p;
        $d['items'] = $items;
        return ['write' => true, 'ok' => true, 'code' => $code, 'pass' => $p];
    });
}

function piratebox_mesh_revoke_pass(string $id): array
{
    return piratebox_mesh_update('passes', static function (array &$d) use ($id) {
        foreach ($d['items'] ?? [] as $i => $p) {
            if (($p['id'] ?? '') === $id) {
                $d['items'][$i]['revoked'] = true;
                return ['write' => true, 'msg' => 'Pass revoked. It stops working immediately.'];
            }
        }
        return ['ok' => false, 'msg' => 'No such pass.'];
    });
}

/** Visitor: redeem a code. Brute-force limited per address and globally. */
function piratebox_mesh_redeem(string $code, ?int $now = null): array
{
    $now = $now ?? time();
    $addr = piratebox_mesh_hash_addr(piratebox_mesh_client_ip());
    $gate = piratebox_mesh_update('attempts', static function (array &$d) use ($addr, $now) {
        $all = array_values(array_filter($d['all'] ?? [], static fn($t) => $now - (int) $t < 3600));
        $mine = array_values(array_filter($d['by'][$addr] ?? [], static fn($t) => $now - (int) $t < PIRATEBOX_MESH_WINDOW));
        if (count($mine) >= 5 || count($all) >= 30) {
            return ['ok' => false, 'msg' => 'Too many attempts. Please wait a few minutes and ask the operator for help.'];
        }
        $all[] = $now;
        $mine[] = $now;
        $d['all'] = $all;
        $by = array_filter($d['by'] ?? [], static fn($l) => is_array($l) && $l && $now - (int) max($l) < 3600);
        $by[$addr] = $mine;
        $d['by'] = $by;
        return ['write' => true];
    });
    if (!$gate['ok']) return $gate;
    $norm = piratebox_mesh_code_norm($code);
    if (strlen($norm) !== 10) return ['ok' => false, 'msg' => 'That code is not valid.'];
    foreach ((piratebox_mesh_read('passes')['items'] ?? []) as $p) {
        $h = hash_hmac('sha256', $norm, (string) ($p['code_salt'] ?? ''));
        if (hash_equals((string) ($p['code_hash'] ?? ''), $h)) {
            if (!empty($p['revoked']) || (int) $p['expires'] <= $now) return ['ok' => false, 'msg' => 'That pass has expired or was revoked.'];
            if (session_status() === PHP_SESSION_ACTIVE) session_regenerate_id(true);
            $_SESSION['mesh_pass'] = $p['id'];
            $_SESSION['mesh_pass_addr'] = $addr;
            return ['ok' => true, 'msg' => 'Pass accepted: ' . $p['label'] . '.'];
        }
    }
    return ['ok' => false, 'msg' => 'That code is not valid.'];
}

// ------------------------------------------------------------- messages
function piratebox_mesh_clean_text(string $t): string
{
    $t = preg_replace('/[\x00-\x08\x0B-\x1F\x7F]/u', '', $t) ?? '';
    return trim(preg_replace('/\s+/u', ' ', $t) ?? '');
}

/** Submit a message. Never transmits: it only adds to the outbox, which the daemon processes under policy. */
function piratebox_mesh_submit(array $principal, int $channel, ?string $dest, string $text, ?array $radioStatus = null, ?int $now = null): array
{
    $now = $now ?? time();
    // Several radios: website messages go only to the verified internal radio,
    // chosen explicitly - never "whichever radio is first" (MESH-DESIGN.md §21).
    $radioStatus = piratebox_mesh_tx_radio($radioStatus);
    $pol = piratebox_mesh_policy();
    $lim = $pol['limits'];
    $kind = $principal['kind'];
    $text = piratebox_mesh_clean_text($text);
    if ($text === '') return ['ok' => false, 'msg' => 'Write a message first.'];
    if (!mb_check_encoding($text, 'UTF-8')) return ['ok' => false, 'msg' => 'Message is not valid text.'];
    $cap = min($lim['max_text_bytes'], (int) (($radioStatus['capabilities']['max_text_bytes'] ?? 0) ?: 200));
    if (strlen($text) > $cap) return ['ok' => false, 'msg' => "Too long: " . strlen($text) . " bytes, the limit is $cap."];
    if ($dest !== null) {
        if (!preg_match('/^(![0-9a-f]{8}|[0-9a-f]{12})$/', $dest)) return ['ok' => false, 'msg' => 'Unknown recipient.'];
        if ($kind !== 'operator' && empty($principal['pass']['dm'])) return ['ok' => false, 'msg' => 'Direct messages are not permitted for your access level.'];
    }
    if ($kind !== 'operator' && $dest === null) {
        $allowed = $pol['tx_channels'];
        if (!empty($principal['pass']['channels'])) $allowed = array_values(array_intersect($allowed, $principal['pass']['channels']));
        if (!in_array($channel, $allowed, true)) return ['ok' => false, 'msg' => 'That channel is not open for website messages.'];
    }
    if ($kind === 'visitor' && (!$pol['moderation_enabled'] || $lim['visitor_submissions_per_hour'] === 0)) {
        return ['ok' => false, 'msg' => 'Message submissions are closed right now.'];
    }
    // Bind to the radio connected right now (2026-12-06). No radio, no queue:
    // the daemon refuses entries bound to another radio and never redirects.
    $radioId = piratebox_mesh_radio_id($radioStatus);
    if ($radioId === null) return ['ok' => false, 'msg' => 'No radio is connected, so nothing was queued.'];
    // Only PirateBox's own radio, recognised by the identity it reports (never by
    // USB port or serial number), carries website messages (2026-12-10).
    if (($radioStatus['link']['placement'] ?? null) !== 'internal') {
        return ['ok' => false, 'msg' => 'Website messages are sent only through PirateBox\'s own internal radio, and the connected radio is not it (or its identity is not confirmed yet). Nothing was queued.'];
    }
    // Channel binding (2026-12-10): the exact channel on that radio,
    // "<protocol>:<node id>:<index>:<name>"; the daemon refuses it if the radio's
    // channel at that index changed in the meantime.
    $ckey = null;
    if ($dest === null) {
        foreach (is_array($radioStatus['channels'] ?? null) ? $radioStatus['channels'] : [] as $c) {
            if (is_array($c) && (int) ($c['index'] ?? -1) === $channel && is_string($c['ckey'] ?? null)) $ckey = $c['ckey'];
        }
        if ($ckey === null || !str_starts_with($ckey, $radioId . ':')) return ['ok' => false, 'msg' => 'That channel is not on the connected radio right now. Nothing was queued.'];
    }
    $entry = [
        'id' => bin2hex(random_bytes(8)), 'radio' => $radioId, 'ckey' => $ckey, 'kind' => $kind, 'principal' => $principal['id'], 'label' => $principal['label'],
        'channel' => $channel, 'dest' => $dest, 'text' => $text, 'created' => $now,
        'status' => $kind === 'visitor' ? 'pending_review' : 'approved',
        'approved_at' => $kind === 'visitor' ? null : $now,
        'pass_limits' => $principal['pass'] ? ['per_window' => $principal['pass']['per_window'], 'dm' => (bool) $principal['pass']['dm']] : null,
    ];
    return piratebox_mesh_update('outbox', static function (array &$d) use ($entry, $lim, $now, $kind, $principal) {
        $items = piratebox_mesh_prune($d['items'] ?? [], $lim, $now);
        $live = array_filter($items, static fn($e) => in_array($e['status'], ['pending_review', 'approved'], true));
        $mineRecent = array_filter($items, static fn($e) => $e['principal'] === $principal['id'] && $now - (int) $e['created'] < PIRATEBOX_MESH_WINDOW && $e['status'] !== 'rejected');
        if ($kind === 'visitor') {
            $pending = array_filter($items, static fn($e) => $e['status'] === 'pending_review');
            $mineHour = array_filter($items, static fn($e) => $e['principal'] === $principal['id'] && $now - (int) $e['created'] < 3600);
            if (count($mineHour) >= $lim['visitor_submissions_per_hour']) return ['ok' => false, 'msg' => 'You have reached the submission limit for this hour.'];
            if (count($pending) >= $lim['queue_max']) return ['ok' => false, 'msg' => 'The review queue is full. Try again later.'];
        } elseif ($kind !== 'operator') {
            $per = (int) ($principal['pass']['per_window'] ?? ($kind === 'trusted' ? $lim['trusted_per_window'] : $lim['guest_per_window']));
            if (count($mineRecent) >= $per) return ['ok' => false, 'msg' => "Limit reached: $per messages per 10 minutes."];
            if (count($live) >= $lim['queue_max']) return ['ok' => false, 'msg' => 'The send queue is full. Try again later.'];
        }
        $items[] = $entry;
        $d['items'] = array_values($items);
        $msg = $kind === 'visitor'
            ? 'Submitted for operator review. Nothing is transmitted unless an operator approves it.'
            : 'Queued. PirateBox will hand it to the radio when the transmission rules allow.';
        return ['write' => true, 'ok' => true, 'msg' => $msg, 'id' => $entry['id']];
    });
}

/** The radio website messages may use: the connected, verified internal radio.
 *  A multi-radio status lists radios in "radios"; an older status is one radio. */
function piratebox_mesh_tx_radio(?array $st): ?array
{
    if (!$st) return null;
    if (!is_array($st['radios'] ?? null)) return $st;
    foreach ($st['radios'] as $r) {
        if (is_array($r) && ($r['live'] ?? false) === true && (($r['link']['placement'] ?? null) === 'internal')
            && (($r['connection']['state'] ?? '') === 'connected')) {
            return $r;
        }
    }
    return ['connection' => ['state' => 'none'], 'link' => ['placement' => null]];
}

/** Identities of radios connected and verified right now (private status). */
function piratebox_mesh_verified_radio_keys(?array $priv): array
{
    if (!$priv) return [];
    $out = [];
    $list = is_array($priv['radios'] ?? null) ? $priv['radios'] : [$priv + ['live' => true, 'key' => $priv['radio_key'] ?? null]];
    foreach ($list as $r) {
        if (is_array($r) && ($r['live'] ?? false) === true && (($r['connection']['state'] ?? '') === 'connected')
            && piratebox_mesh_valid_radio_key($r['key'] ?? null)) $out[] = $r['key'];
    }
    return array_values(array_unique($out));
}

/** A verified radio identity key, "<protocol>:<node id>" (MESH-DESIGN.md §20). */
function piratebox_mesh_valid_radio_key($k): bool
{
    return is_string($k) && (bool) preg_match('/^[a-z]{2,20}:[A-Za-z0-9!_-]{1,64}$/', $k);
}

/** "<protocol>:<node id>" of the radio connected now (private status), or null. */
function piratebox_mesh_radio_id(?array $st): ?string
{
    if (!$st || (($st['connection']['state'] ?? '') !== 'connected')) return null;
    $proto = (string) ($st['protocol'] ?? '');
    $nid = (string) ($st['identity']['node_id'] ?? '');
    if ($proto === '' || $nid === '' || !preg_match('/^[A-Za-z0-9!:_-]{1,80}$/', $proto . $nid)) return null;
    return $proto . ':' . $nid;
}

/** Expire old pending entries, cap history. */
function piratebox_mesh_prune(array $items, array $lim, int $now): array
{
    foreach ($items as $i => $e) {
        if (($e['status'] ?? '') === 'pending_review' && $now - (int) $e['created'] > $lim['pending_expire_h'] * 3600) {
            $items[$i]['status'] = 'expired';
            $items[$i]['text'] = '';
        }
    }
    $items = array_values(array_filter($items, static fn($e) => is_array($e) && isset($e['id'], $e['status'], $e['created'])));
    return array_slice($items, -300);
}

/** Operator moderation: approve | reject | delete. */
function piratebox_mesh_moderate(string $id, string $action, ?int $now = null): array
{
    $now = $now ?? time();
    if (!in_array($action, ['approve', 'reject', 'delete'], true)) return ['ok' => false, 'msg' => 'Unknown action.'];
    return piratebox_mesh_update('outbox', static function (array &$d) use ($id, $action, $now) {
        foreach ($d['items'] ?? [] as $i => $e) {
            if (($e['id'] ?? '') !== $id) continue;
            if ($action === 'delete') {
                $d['items'][$i]['status'] = 'deleted';
                $d['items'][$i]['text'] = '';
                return ['write' => true, 'msg' => 'Deleted.'];
            }
            if (($e['status'] ?? '') !== 'pending_review') return ['ok' => false, 'msg' => 'That message is no longer waiting for review.'];
            $d['items'][$i]['status'] = $action === 'approve' ? 'approved' : 'rejected';
            $d['items'][$i]['approved_at'] = $action === 'approve' ? $now : null;
            return ['write' => true, 'msg' => $action === 'approve' ? 'Approved - it will be sent when the transmission rules allow.' : 'Rejected. It will not be sent.'];
        }
        return ['ok' => false, 'msg' => 'No such message.'];
    });
}

/** Human status for an outbox entry, combining moderation state and the daemon's tx record. */
function piratebox_mesh_entry_state(array $e, array $tx): array
{
    $LABEL = [
        'pending_review' => ['Waiting for operator review', 'muted'],
        'rejected' => ['Rejected by operator - not sent', 'bad'],
        'deleted' => ['Deleted', 'muted'], 'expired' => ['Expired without review', 'muted'],
        'queued' => ['Queued in PirateBox', 'muted'], 'submitted' => ['Handed to the radio', 'warn'],
        'accepted' => ['Accepted by the radio for transmission', 'ok'],
        'acknowledged' => ['Acknowledged', 'ok'], 'failed' => ['Not sent', 'bad'],
    ];
    $st = $e['status'] ?? '';
    if ($st === 'approved') {
        $rec = $tx[$e['id']] ?? null;
        $st = is_array($rec) ? (string) ($rec['state'] ?? 'queued') : 'queued';
        $detail = is_array($rec) ? ($rec['detail'] ?? null) : 'waiting for the mesh service';
    } else {
        $detail = null;
    }
    [$label, $tone] = $LABEL[$st] ?? ['Unknown', 'muted'];
    return ['state' => $st, 'label' => $label, 'tone' => $tone, 'detail' => $detail];
}

function piratebox_mesh_conn_label(array $st): array
{
    $c = $st['connection']['state'] ?? 'not_running';
    $map = [
        'not_running' => ['Mesh service not running', 'muted'], 'no_radio' => ['No radio connected', 'muted'],
        'disconnected' => ['Radio disconnected', 'warn'], 'connecting' => ['Connecting to radio...', 'warn'],
        'identifying' => ['Identifying a radio...', 'warn'],
        'connected' => ['Radio connected', 'ok'], 'error' => ['Radio error', 'bad'], 'stopped' => ['Mesh service stopped', 'muted'],
    ];
    [$t, $tone] = $map[$c] ?? ['Unknown', 'muted'];
    return ['text' => $t, 'tone' => $tone, 'detail' => $st['connection']['detail'] ?? null];
}

/** Battery for a node/radio record: Meshtastic's 101 % means "external
 *  power" (no percentage), never shown as a number over 100. */
function piratebox_mesh_battery_text(array $r): string
{
    if (!empty($r['ext_power']) || (isset($r['battery']) && (int) $r['battery'] > 100)) {
        return 'external power';
    }
    return isset($r['battery']) ? (int) $r['battery'] . '%' : '';
}

/** date() in PirateBox's own zone. PHP's default on this box is UTC, and no mesh page says so. */
function piratebox_mesh_date(string $format, int $ts, ?string $tz = null): string
{
    static $device = null;
    if ($tz === null) {
        require_once __DIR__ . '/fieldtools_time.php';
        $tz = $device ??= piratebox_get_device_timezone()['name'];
    }
    return (new DateTimeImmutable('@' . $ts))->setTimezone(new DateTimeZone($tz))->format($format);
}

function piratebox_mesh_ago(?int $ts, ?int $now = null): string
{
    if (!$ts) return 'never';
    $d = max(0, ($now ?? time()) - $ts);
    if ($d < 60) return 'just now';
    if ($d < 3600) return intdiv($d, 60) . ' min ago';
    if ($d < 172800) return intdiv($d, 3600) . ' h ago';
    return intdiv($d, 86400) . ' days ago';
}

// ------------------------------------------------------------------ public communications feed
// (2026-12-05, docs/MESH-DESIGN.md §15). Everything the visitor-facing /mesh/
// application and its live updates receive. Built ONLY from public.json
// (which the daemon has already filtered by policy) and re-sanitised here:
// every string bounded, every number typed, messages kept only when the
// daemon marked them public (fail closed). No private.json, ever.

if (!function_exists('piratebox_mesh_heard_nodes')) {
    /**
     * The daemon's public nodes without PirateBox's own radio. The radio reports
     * its own telemetry over USB, so the daemon lists it as just heard - but it was
     * never received, and its name is private unless show_identity_public is on.
     * A received Meshtastic packet always carries at least one of these fields.
     * MeshCore contacts may legitimately have none, so they are left alone.
     */
    function piratebox_mesh_heard_nodes(array $st): array
    {
        $nodes = array_filter(is_array($st['nodes'] ?? null) ? $st['nodes'] : [], 'is_array');
        if (($st['protocol'] ?? null) !== 'meshtastic') return array_values($nodes);
        return array_values(array_filter($nodes, static fn($n) => isset($n['snr']) || isset($n['rssi']) || isset($n['hops']) || isset($n['route'])));
    }
}

if (!function_exists('piratebox_mesh_feed')) {
    /**
     * Several radios (2026-12-10, MESH-DESIGN.md §21): the top level stays the
     * single-radio feed of the primary radio (the internal one when connected),
     * so single-radio pages are unchanged; "radios" holds one feed per radio,
     * "combined" the daemon's de-duplicated counts. A daemon from before
     * multi-radio (no "radios") gives radios = [].
     */
    function piratebox_mesh_feed(array $st, int $since = 0, ?int $now = null): array
    {
        $now = $now ?? time();
        $top = piratebox_mesh_feed_one($st, $since, $now);
        $radios = [];
        foreach (array_slice(is_array($st['radios'] ?? null) ? $st['radios'] : [], 0, 12) as $r) {
            if (!is_array($r) || !preg_match('/^[ru][0-9]{1,6}$/', (string) ($r['ref'] ?? ''))) continue;
            $r['installed'] = $st['installed'] ?? false;
            $r['running'] = $st['running'] ?? false;
            if (empty($r['running'])) $r['connection'] = $st['connection'] ?? ['state' => 'not_running'];
            $one = piratebox_mesh_feed_one($r, $since, $now);
            $one['ref'] = (string) $r['ref'];
            $label = trim(preg_replace('/\s+/u', ' ', preg_replace('/[\x00-\x1F\x7F]+/u', ' ', (string) ($r['label'] ?? '')) ?? '') ?? '');
            $one['label'] = $label === '' ? 'Radio' : mb_substr($label, 0, 40);
            $one['designation'] = in_array($r['designation'] ?? null, ['internal', 'external', 'archive'], true) ? $r['designation'] : 'external';
            $one['live'] = ($r['live'] ?? false) === true;
            $radios[] = $one;
        }
        $top['radios'] = $radios;
        $top['primary'] = preg_match('/^[ru][0-9]{1,6}$/', (string) ($st['primary'] ?? '')) ? (string) $st['primary'] : null;
        $c = is_array($st['combined'] ?? null) ? $st['combined'] : [];
        $top['combined'] = [];
        foreach (['radios_live', 'radios_connected', 'radios_stored', 'radios_real', 'heard_15m', 'heard_1h', 'heard_24h', 'heard_ever', 'public_messages_24h'] as $k) {
            if (isset($c[$k]) && is_int($c[$k])) $top['combined'][$k] = $c[$k];
        }
        return $top;
    }

    function piratebox_mesh_feed_one(array $st, int $since = 0, ?int $now = null): array
    {
        $now = $now ?? time();
        $str = static function ($v, int $max): ?string {
            if (!is_string($v) && !is_int($v) && !is_float($v)) return null;
            $v = trim(preg_replace('/[\x00-\x1F\x7F]+/u', ' ', (string) $v) ?? '');
            return $v === '' ? null : mb_substr($v, 0, $max);
        };
        $num = static fn($v, int $dp = 1) => (is_int($v) || is_float($v)) && is_finite((float) $v) ? round((float) $v, $dp) : null;
        $int = static fn($v) => is_int($v) || (is_float($v) && is_finite($v)) ? (int) $v : null;
        $conn = is_array($st['connection'] ?? null) ? $st['connection'] : [];
        $pol = is_array($st['policy'] ?? null) ? $st['policy'] : [];
        $caps = [];
        foreach (is_array($st['capabilities'] ?? null) ? $st['capabilities'] : [] as $k => $v) {
            if (is_bool($v) && is_string($k)) $caps[mb_substr($k, 0, 30)] = $v;
        }
        $channels = [];
        foreach (is_array($st['channels'] ?? null) ? $st['channels'] : [] as $c) {
            if (!is_array($c)) continue;
            $channels[] = ['index' => (int) ($c['index'] ?? 0), 'name' => $str($c['name'] ?? null, 30) ?? ('Channel ' . (int) ($c['index'] ?? 0)),
                           'readable' => ($c['readable'] ?? false) === true, 'standard' => ($c['standard'] ?? false) === true];
        }
        $messages = [];
        foreach (is_array($st['messages'] ?? null) ? $st['messages'] : [] as $m) {
            if (!is_array($m) || ($m['public'] ?? false) !== true) continue;     // daemon's verdict; fail closed
            $seq = $int($m['seq'] ?? null) ?? 0;
            if ($seq <= $since) continue;
            $f = is_array($m['from'] ?? null) ? $m['from'] : ['name' => $m['from'] ?? null];
            $from = ['name' => $str($f['name'] ?? null, 40) ?? 'Unknown'];
            if (($s = $str($f['short'] ?? null, 8)) !== null) $from['short'] = $s;
            if (($s = $str($f['node_id'] ?? null, 16)) !== null) $from['node_id'] = $s;
            $messages[] = ['seq' => $seq, 'channel' => (int) ($m['channel'] ?? 0), 'channel_name' => $str($m['channel_name'] ?? null, 30),
                           'from' => $from, 'text' => $str($m['text'] ?? null, 500) ?? '', 'rx_time' => $int($m['rx_time'] ?? null),
                           'snr' => $num($m['snr'] ?? null), 'rssi' => $int($m['rssi'] ?? null), 'hops' => $int($m['hops'] ?? null),
                           'route' => in_array($m['route'] ?? null, ['direct', 'relayed', 'mqtt'], true) ? $m['route'] : null,
                           'mine' => !empty($m['mine']), 'proto' => in_array($m['proto'] ?? null, ['meshtastic', 'meshcore'], true) ? $m['proto'] : null]
                         + (is_string($m['mkey'] ?? null) && preg_match('/^[0-9a-f]{12}$/', $m['mkey']) ? ['mkey' => $m['mkey']] : []);
        }
        $nodes = [];
        foreach (array_slice(piratebox_mesh_heard_nodes($st), 0, 100) as $n) {
            if (!is_array($n)) continue;
            $o = ['name' => $str($n['name'] ?? null, 40), 'short' => $str($n['short'] ?? null, 8), 'last_heard' => $int($n['last_heard'] ?? null),
                  'snr' => $num($n['snr'] ?? null), 'hops' => $int($n['hops'] ?? null), 'kind' => $str($n['kind'] ?? null, 12),
                  'hw_model' => piratebox_mesh_hw_label($str($n['hw_model'] ?? null, 30)), 'role' => $str($n['role'] ?? null, 20),
                  'battery' => $int($n['battery'] ?? null), 'ext_power' => !empty($n['ext_power']),
                  'voltage' => $num($n['voltage'] ?? null, 2), 'rssi' => $int($n['rssi'] ?? null), 'route' => in_array($n['route'] ?? null, ['direct', 'relayed', 'mqtt'], true) ? $n['route'] : null];
            if (isset($n['node_id'])) $o['node_id'] = $str($n['node_id'], 16);
            if (is_string($n['nkey'] ?? null) && preg_match('/^[0-9a-f]{12}$/', $n['nkey'])) $o['nkey'] = $n['nkey'];
            if (array_key_exists('position', $n)) {
                $p = is_array($n['position']) ? $n['position'] : null;
                $o['position'] = $p && is_numeric($p['lat'] ?? null) && is_numeric($p['lon'] ?? null)
                    ? ['lat' => (float) $p['lat'], 'lon' => (float) $p['lon'], 'precision' => in_array($p['precision'] ?? '', ['area', 'approx', 'exact'], true) ? $p['precision'] : 'area']
                    : null;
                $o['pos_at'] = $int($n['pos_at'] ?? null);
            }
            $nodes[] = $o;
        }
        $act = is_array($st['activity'] ?? null) ? $st['activity'] : [];
        $activity = [];
        // messages_24h (all channels) is deliberately NOT passed: visitors only get
        // counts of messages they can read (public_messages_24h).
        foreach (['known_nodes', 'heard_15m', 'heard_1h', 'heard_24h', 'heard_ever', 'packets_1h', 'packets_24h', 'public_messages_24h', 'last_packet_at', 'connected_since'] as $k) {
            if (array_key_exists($k, $act)) $activity[$k] = $int($act[$k]);
        }
        if (isset($act['history']) && is_array($act['history'])) {
            $activity['history'] = [];
            // [hour, packets, public messages, distinct nodes, ch_util %, air_tx %, minutes listening].
            // null counts = PirateBox was not collecting that hour (never shown as zero).
            foreach (array_slice($act['history'], -168) as $row) {
                if (!is_array($row) || count($row) < 4) continue;
                $row = array_values($row);
                $activity['history'][] = [(int) $row[0], $int($row[1] ?? null), $int($row[2] ?? null), $int($row[3] ?? null),
                                          $num($row[4] ?? null), $num($row[5] ?? null, 2), $int($row[6] ?? null)];
            }
        }
        $r = is_array($st['radio'] ?? null) ? $st['radio'] : [];
        $rs = is_array($st['radio_settings'] ?? null) ? $st['radio_settings'] : [];
        $id = is_array($st['identity'] ?? null) ? $st['identity'] : [];
        return [
            'schema' => 1, 'now' => $now, 'updated_at' => $int($st['updated_at'] ?? null),
            'installed' => (bool) ($st['installed'] ?? false), 'running' => (bool) ($st['running'] ?? false),
            'state' => $str($conn['state'] ?? null, 20) ?? 'not_running', 'detail' => $str($conn['detail'] ?? null, 200),
            'since' => $int($conn['since'] ?? null), 'protocol' => in_array($st['protocol'] ?? null, ['meshtastic', 'meshcore'], true) ? $st['protocol'] : null,
            'web_tx_enabled' => !empty($st['web_tx_enabled']),
            'identity' => array_filter(['name' => $str($id['name'] ?? null, 40), 'short' => $str($id['short'] ?? null, 8)]),
            'radio_settings' => array_filter(['region' => $str($rs['region'] ?? null, 20), 'modem' => $str($rs['modem'] ?? null, 40),
                                              'firmware' => $str($rs['firmware'] ?? null, 32), 'model' => $str($rs['model'] ?? null, 40)]),
            'link' => ['mode' => in_array($st['link']['mode'] ?? null, ['auto', 'manual', 'off'], true) ? $st['link']['mode'] : null,
                       'placement' => in_array($st['link']['placement'] ?? null, ['internal', 'external', 'unverified'], true) ? $st['link']['placement'] : null],
            'radio' => array_filter(['channel_util' => $num($r['channel_util'] ?? null), 'air_util_tx' => $num($r['air_util_tx'] ?? null, 2),
                                     'power' => in_array($r['power'] ?? null, ['external', 'battery'], true) ? $r['power'] : null,
                                     'battery' => $int($r['battery'] ?? null), 'voltage' => $num($r['voltage'] ?? null, 2)], static fn($v) => $v !== null),
            'tx_channels' => !empty($st['web_tx_enabled']) ? array_values(array_filter(array_map($int, is_array($pol['tx_channels'] ?? null) ? $pol['tx_channels'] : []), static fn($v) => $v !== null)) : [],
            'capabilities' => $caps, 'channels' => $channels, 'messages' => array_slice($messages, -300),
            'nodes' => $nodes, 'activity' => $activity,
            'visibility' => [
                'public_conversation' => ($pol['auto_public_standard'] ?? true) === true || array_filter($channels, static fn($c) => $c['readable']) !== [],
                'nodes' => !empty($pol['show_nodes_public']), 'positions' => !empty($pol['show_positions']),
                'stats' => !empty($pol['show_stats_public']), 'history' => !empty($pol['show_history_public']),
                'sender_names' => ($pol['show_sender_names_public'] ?? true) === true,
            ],
        ];
    }
}
