<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();
require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/helpers.php';
require_once __DIR__ . '/../../includes/metrics.php';
require_once __DIR__ . '/../../includes/content_profile.php';
require_once __DIR__ . '/../../includes/travel_mode.php';
require_once __DIR__ . '/../../includes/capability_state.php';
require_once __DIR__ . '/../../includes/device_memory.php';
require_once __DIR__ . '/../../includes/hardware_wiring.php';
require_once __DIR__ . '/../../includes/temp_unit.php';
require_once __DIR__ . '/../../includes/ups.php';
require_once __DIR__ . '/../../includes/power_off.php';
require_once __DIR__ . '/../../includes/board.php';
require_once __DIR__ . '/../../includes/mode.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
require_once __DIR__ . '/../../includes/uploads_moderation.php';

// PirateBox admin/status page - Phase 4.
//
// Access control is handled entirely by nginx (HTTP Basic Auth on the
// /admin/ location - see etc/nginx/sites-available/default and
// setup_admin_password.sh). This page assumes it is only ever reached by
// someone who has already authenticated at the web server level.
//
// Security boundaries (see docs/OPERATIONAL-DECISIONS.md for the full
// rationale):
//   - No arbitrary command execution is exposed here or anywhere in the
//     app. PHP's disable_functions already blocks exec/shell_exec/system/
//     passthru/proc_open/popen at the ini level, so even a bug in this
//     file could not shell out.
//   - The handful of stats that require reading privileged/system state
//     (Wi-Fi client count, per-service active/inactive, undervoltage) are
//     NOT gathered by this page directly. They come from
//     /run/piratebox/status.json, written every 30s by a separate,
//     narrowly-scoped root helper (piratebox_status_helper.sh, run via
//     systemd timer) that takes no input and does nothing but read system
//     state. www-data is never granted sudo and never runs that helper
//     itself - it only reads the (world-readable, tmpfs) file it leaves
//     behind.
//   - Destructive actions (clear chat, clear messages, purge uploads) are
//     deliberately narrow: each does exactly one thing, requires the same
//     CSRF token as the rest of the app plus an explicit confirmation
//     checkbox, and uses the same flock()-based locking as Phase 1's
//     chat.php/messages.php so it can never race a concurrent post. There
//     is no service-restart or reboot button - those remain SSH-only (see
//     README) because doing them safely from www-data would require
//     either broad sudo or a privileged helper with a much larger attack
//     surface than this page's other actions; not worth it for this phase.

if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}

$UPLOAD_DIR = __DIR__ . '/../uploads';
$DATA_DIR = __DIR__ . '/../../data';

$actionResult = null;

// Community boards (chat, logbook, bulletin, Lost & Found) are read and
// written only through includes/board.php (locks, ID counter, hiding).

/** Delete every regular file directly inside the uploads directory. */
function purgeUploadsDir(string $uploadDir): array
{
    $deleted = 0;
    $failed = 0;
    foreach ((is_dir($uploadDir) ? scandir($uploadDir) : []) as $entry) {
        if ($entry === '.' || $entry === '..') {
            continue;
        }
        $path = $uploadDir . '/' . $entry;
        if (is_file($path)) {
            if (@unlink($path)) {
                $deleted++;
            } else {
                $failed++;
            }
        }
    }
    return [$deleted, $failed];
}

// Stage 16: actions that are genuinely destructive/irreversible require the
// explicit confirmation checkbox, matching every existing action on this
// page. Replying to a recovery message is neither destructive nor
// irreversible (an admin can reply again to correct a mistake), so it's
// deliberately NOT in this set - it still requires the same CSRF token,
// same as everything else here.
/** A Lost & Found time in PirateBox's zone; old entries hold only UTC text. */
function piratebox_admin_recovery_time(array $e, string $which): string
{
    $unix = $e[$which . '_unix'] ?? null;
    if (!is_int($unix) && is_string($e[$which] ?? null)) {
        $dt = DateTimeImmutable::createFromFormat('!Y-m-d H:i', $e[$which], new DateTimeZone('UTC'));
        $unix = $dt ? $dt->getTimestamp() : null;
    }
    return is_int($unix) ? piratebox_local_time_html($unix, 'message-time') : '';
}

$CONFIRM_REQUIRED_ACTIONS = ['clear_chat', 'clear_messages', 'clear_bulletin', 'purge_uploads', 'purge_recovery_one', 'purge_recovery_all'];

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $action = $_POST['action'] ?? '';
    if (empty($_POST['csrf_token']) || !is_string($_POST['csrf_token']) || !hash_equals($_SESSION['csrf_token'] ?? '', $_POST['csrf_token'])) {
        // The page was open past the session lifetime (2026-12-21): say so
        // and change nothing, instead of a bare "Invalid CSRF token."
        http_response_code(403);
        $actionResult = ['ok' => false, 'msg' => 'This page had been open a long time, so its security check had run out. Nothing was changed - please try again.'];
        $csrfExpired = true;
    } elseif (in_array($action, $CONFIRM_REQUIRED_ACTIONS, true) && empty($_POST['confirm'])) {
        $actionResult = ['ok' => false, 'msg' => 'Action not confirmed - nothing was done.'];
    } else {
        switch ($action) {
            case 'clear_chat':
                // Clearing keeps each board's ID counter (includes/board.php),
                // so visitors' open pages and unread badges stay right.
                $actionResult = piratebox_board_clear('chat')
                    ? ['ok' => true, 'msg' => 'Chat history cleared.']
                    : ['ok' => false, 'msg' => 'Failed to clear chat history.'];
                break;
            case 'clear_messages':
                $actionResult = piratebox_board_clear('logbook')
                    ? ['ok' => true, 'msg' => 'Logbook entries cleared.']
                    : ['ok' => false, 'msg' => 'Failed to clear the logbook.'];
                break;
            case 'clear_bulletin':
                $actionResult = piratebox_board_clear('bulletin')
                    ? ['ok' => true, 'msg' => 'Bulletin board posts cleared.']
                    : ['ok' => false, 'msg' => 'Failed to clear bulletin board.'];
                break;
            case 'purge_uploads':
                // Hidden files (uploads/.hidden/) are uploads too.
                [$deleted, $failed] = purgeUploadsDir($UPLOAD_DIR);
                [$deletedHidden, $failedHidden] = purgeUploadsDir(piratebox_uploads_hidden_dir());
                $deleted += $deletedHidden;
                $failed += $failedHidden;
                $actionResult = ['ok' => $failed === 0, 'msg' => "Deleted $deleted uploaded file(s)." . ($failed > 0 ? " $failed could not be deleted." : '')];
                break;
            case 'reply_recovery':
                $code = strtoupper(trim((string) ($_POST['code'] ?? '')));
                $replyText = piratebox_board_text($_POST['reply'] ?? '', 1000, true);
                $now = time();
                $saved = piratebox_board_update('found', $code, static function (array &$e) use ($replyText, $now) {
                    $e['reply'] = $replyText !== '' ? $replyText : null;
                    // UTC text kept for older readers; the Unix time is what is shown.
                    $e['replied_at'] = $replyText !== '' ? gmdate('Y-m-d H:i', $now) : null;
                    $e['replied_at_unix'] = $replyText !== '' ? $now : null;
                    $e['status'] = $replyText !== '' ? 'replied' : 'new';
                });
                $actionResult = $saved
                    ? ['ok' => true, 'msg' => "Reply saved for $code."]
                    : ['ok' => false, 'msg' => 'Could not save reply (message not found or write failed).'];
                break;
            case 'purge_recovery_one':
                $code = strtoupper(trim((string) ($_POST['code'] ?? '')));
                $actionResult = piratebox_board_delete('found', $code)
                    ? ['ok' => true, 'msg' => "Deleted recovery message $code."]
                    : ['ok' => false, 'msg' => 'Message not found or delete failed.'];
                break;
            case 'purge_recovery_all':
                $actionResult = piratebox_board_clear('found')
                    ? ['ok' => true, 'msg' => 'All recovery messages cleared.']
                    : ['ok' => false, 'msg' => 'Failed to clear recovery messages.'];
                break;
            case 'set_content_profile':
                // Stage 31: reordering which Emergency Reference topics
                // show first is neither destructive nor irreversible (it
                // can always be switched back), same reasoning as
                // reply_recovery above - deliberately not in
                // $CONFIRM_REQUIRED_ACTIONS.
                $profile = (string) ($_POST['profile'] ?? '');
                $actionResult = piratebox_set_content_profile($profile)
                    ? ['ok' => true, 'msg' => 'Content profile set to ' . (PIRATEBOX_CONTENT_PROFILES[$profile] ?? $profile) . '.']
                    : ['ok' => false, 'msg' => 'Invalid profile - nothing was changed.'];
                break;
            case 'set_travel_mode':
                // Post-Stage-32: toggling Travel Mode is fully reversible
                // (Local Information is suppressed, never deleted, and
                // restores exactly when turned back off) - same reasoning
                // as set_content_profile above, deliberately not in
                // $CONFIRM_REQUIRED_ACTIONS.
                $enabled = ($_POST['travel_mode'] ?? '') === 'on';
                $actionResult = piratebox_set_travel_mode($enabled)
                    ? ['ok' => true, 'msg' => 'Travel Mode turned ' . ($enabled ? 'ON - Local Information is now hidden.' : 'OFF - Local Information is showing again.')]
                    : ['ok' => false, 'msg' => 'Failed to change Travel Mode - nothing was changed.'];
                break;
            case 'set_temp_unit':
                // Purely a display preference - never touches canonical
                // Celsius data anywhere (ESP32 export, sensor history),
                // fully reversible, same reasoning as set_travel_mode/
                // set_content_profile above.
                $unit = (string) ($_POST['temp_unit'] ?? '');
                $actionResult = piratebox_set_temp_unit($unit)
                    ? ['ok' => true, 'msg' => 'Temperature display unit set to ' . ($unit === 'F' ? 'Fahrenheit' : 'Celsius') . '.']
                    : ['ok' => false, 'msg' => 'Invalid unit - nothing was changed.'];
                break;
            case 'mark_reviewed':
                // docs/DEVICE-MEMORY-DESIGN.md §3: sets a new "since last
                // review" boundary. Not destructive or irreversible (it
                // doesn't delete any history, just moves where the
                // summary starts counting from) - same reasoning as
                // set_travel_mode/set_content_profile above.
                $actionResult = piratebox_mark_reviewed()
                    ? ['ok' => true, 'msg' => 'Marked reviewed - future visits will summarize events after this point.']
                    : ['ok' => false, 'msg' => 'Failed to record the review boundary - nothing was changed.'];
                break;
            default:
                $actionResult = ['ok' => false, 'msg' => 'Unknown action.'];
        }
    }
}

$recoveryMessages = array_reverse(piratebox_board_read('found'));

// --- Gather status information (all read-only) ---

// disk_free_space()/disk_total_space() are subject to open_basedir like any
// other filesystem call - '/' itself is not in the allowed list (see
// php.ini), but /var/www/html is, and it's the same filesystem/mountpoint
// as '/' on this system (single-partition SD card), so the numbers are
// identical to what querying '/' directly would give.
$diskTotal = @disk_total_space(__DIR__ . '/../..');
$diskFree = @disk_free_space(__DIR__ . '/../..');

$uploadCount = 0;
$uploadBytes = 0;
foreach ((is_dir($UPLOAD_DIR) ? scandir($UPLOAD_DIR) : []) as $entry) {
    if ($entry === '.' || $entry === '..') continue;
    $path = $UPLOAD_DIR . '/' . $entry;
    if (is_file($path)) {
        $uploadCount++;
        $size = @filesize($path);
        if ($size !== false) $uploadBytes += $size;
    }
}

// Stage 27 (maintenance/consolidation): these all now come from the
// shared includes/metrics.php module the Stats page already uses
// (Stage 21), instead of a second copy of the same /proc reads and
// helper-snapshot logic living only here. Deliberately deferred at the
// time Stage 21 introduced that module - see docs/OPERATIONAL-
// DECISIONS.md for why refactoring this destructive-action-containing
// page wasn't worth doing in the same stage as adding a brand new one,
// and for this stage's regression testing before making the swap.
$uptimeSeconds = piratebox_get_uptime_seconds();
[$memTotalKb, $memAvailableKb] = piratebox_get_meminfo_kb();
$cpuTempC = piratebox_get_cpu_temp_c();

// Status snapshot from the root helper timer (Wi-Fi clients, per-service
// health, undervoltage). Treated as advisory/best-effort: if the file is
// missing or stale (timer not running, or its first run hasn't happened
// yet), we say so rather than guessing.
$helperResult = piratebox_get_helper_status();
$helperStatus = $helperResult['status'];
$helperStale = $helperResult['stale'];

$versionRaw = @file_get_contents(__DIR__ . '/../../includes/VERSION');
$versionLine = $versionRaw !== false ? trim($versionRaw) : null;

$contentProfile = piratebox_get_content_profile();

// Post-Stage-32: Travel Mode current state, for the toggle UI below.
$travelModeActive = piratebox_get_travel_mode();
$currentTempUnit = piratebox_get_temp_unit();

// Self-awareness (docs/ARCHITECTURE.md §6/§10): one shared, tested
// capability-state model - see includes/capability_state.php's own
// header for why this reads through piratebox_get_helper_status()
// rather than any new direct hardware access.
$capabilities = piratebox_get_capability_state();
$ups = piratebox_get_ups_status();
$operationalState = piratebox_get_operational_state();

// Self-describing device (docs/ARCHITECTURE.md §17): physical wiring
// assignments - the one explicit gap that section named ("reachable
// today only by reading this repository's own docs directly, not from
// a page"). Operator-maintained (mirrors docs/HARDWARE-INTEGRATION-
// DESIGN.md §2), not live-sensed - see includes/hardware_wiring.php's
// own header for why. null (not []) means the data file itself is
// missing/malformed, shown honestly rather than as "no wiring."
$gpioWiring = piratebox_get_gpio_wiring();

// Device Memory (docs/DEVICE-MEMORY-DESIGN.md): bounded operational
// event history - see includes/device_memory.php's own header for the
// "available=false means the write side hasn't been installed yet,
// never a fabricated zero" distinction.
$deviceMemory = piratebox_get_device_memory();
$reviewBoundary = piratebox_get_review_boundary();
$memorySince = piratebox_device_memory_since($deviceMemory, $reviewBoundary);

// Post-Stage-32: connection statistics - see piratebox_get_connection_stats()
// for the full privacy design (aggregate integer counts only, never a
// MAC/IP/hostname). null when the helper snapshot itself is stale.
$connStats = piratebox_get_connection_stats();

// Byte/duration formatting now lives in includes/helpers.php (Phase 5) as
// piratebox_fmt_bytes()/piratebox_fmt_duration() - index.php needs the
// same byte formatting for the file list, so this is now the one shared
// copy instead of a second one living only here.
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Admin</title>
    <link rel="stylesheet" href="../assets/styles.css">
</head>

<body>
    <nav class="navbar">
        <div class="navbar-brand">
            <img src="../assets/500px-PirateBox-logo.svg.png" alt="PirateBox Logo">
            PirateBox Admin
        </div>
        <ul class="navbar-menu">
            <li><a href="/admin/fieldsync.php">FieldSync</a></li>
            <li><a href="/admin/mesh.php">Mesh</a></li>
            <li><a href="/admin/gnss.php">GNSS</a> <span class="muted">(position, privacy)</span></li>
            <li><a href="/admin/clock.php">Clock</a> <span class="muted">(time sources, RTC)</span></li>
            <li><a href="/admin/oled.php">OLED</a> <span class="muted">(presentation, preview, gallery)</span></li>
            <li><a href="/admin/lcd.php">LCD</a> <span class="muted">(optional 20x4 display, preview)</span></li>
            <li><a href="/admin/panel.php">Touch panel</a> <span class="muted">(keys and menus, lock, preview, labels)</span></li>
            <li><a href="/admin/mode.php">Normal / Emergency Mode</a> <span class="muted">(see and switch, saved across restarts)</span></li>
            <li><a href="/admin/community.php">Community moderation</a> <span class="muted">(hide, restore or delete single messages, posts and files)</span></li>
            <li><a href="/admin/local-info.php">Local Information</a> <span class="muted">(regional pack, edits, import/export)</span></li>
            <li><a href="/admin/uplink.php">Wi-Fi uplink</a> <span class="muted">(optional)</span></li>
            <li><a href="/">Back to PirateBox</a></li>
        </ul>
    </nav>

    <?= piratebox_admin_channel_banner() ?>

    <?php if ($actionResult !== null): ?>
        <p class="form-notice form-notice-<?= $actionResult['ok'] ? 'good' : 'bad' ?>" role="status"><?= htmlspecialchars($actionResult['msg']) ?></p>
    <?php endif; ?>

    <h2 class="admin-section-heading">System status <span class="section-tag">read-only</span></h2>
    <div class="stat-grid">
        <?php $adminMode = piratebox_get_mode(); $adminModeState = piratebox_mode_state(); ?>
        <div class="stat-card">
            <span class="stat-label">Mode</span>
            <span class="stat-value <?= $adminMode === PIRATEBOX_MODE_EMERGENCY ? 'status-bad' : 'status-ok' ?>"><?= $adminMode === PIRATEBOX_MODE_EMERGENCY ? 'Emergency' : 'Normal' ?></span>
            <span class="stat-sub"><?= $adminModeState === null ? 'not saved across restarts yet' : (!empty($adminModeState['saved']) ? 'saved for the next start' : 'NOT saved') ?> - <a href="/admin/mode.php">details / switch</a></span>
        </div>
        <div class="stat-card">
            <span class="stat-label">Storage free</span>
            <span class="stat-value"><?= piratebox_fmt_bytes($diskFree !== false ? (int) $diskFree : null) ?></span>
            <span class="stat-sub">of <?= piratebox_fmt_bytes($diskTotal !== false ? (int) $diskTotal : null) ?></span>
        </div>
        <div class="stat-card">
            <span class="stat-label">Uploads</span>
            <span class="stat-value"><?= $uploadCount ?> file<?= $uploadCount === 1 ? '' : 's' ?></span>
            <span class="stat-sub"><?= piratebox_fmt_bytes($uploadBytes) ?> total</span>
        </div>
        <div class="stat-card">
            <span class="stat-label">Uptime</span>
            <span class="stat-value"><?= piratebox_fmt_duration($uptimeSeconds) ?></span>
        </div>
        <div class="stat-card">
            <span class="stat-label">RAM available</span>
            <span class="stat-value"><?= $memAvailableKb !== null ? piratebox_fmt_bytes($memAvailableKb * 1024) : 'unknown' ?></span>
            <span class="stat-sub">of <?= $memTotalKb !== null ? piratebox_fmt_bytes($memTotalKb * 1024) : 'unknown' ?></span>
        </div>
        <div class="stat-card">
            <span class="stat-label">CPU temp</span>
            <span class="stat-value"><?= $cpuTempC !== null ? round(piratebox_convert_temp_c($cpuTempC, $currentTempUnit), 1) . piratebox_temp_unit_symbol($currentTempUnit) : 'unknown' ?></span>
        </div>
        <div class="stat-card">
            <span class="stat-label">Wi-Fi clients</span>
            <span class="stat-value"><?= ($helperStatus && !$helperStale) ? (int) $helperStatus['wifi_clients'] : '?' ?></span>
            <?php if ($helperStale): ?><span class="stat-sub status-bad">status helper not reporting</span><?php endif; ?>
        </div>
        <div class="stat-card">
            <span class="stat-label">Connections (24h)</span>
            <span class="stat-value"><?= $connStats !== null ? $connStats['last_24h'] : '?' ?></span>
            <span class="stat-sub"><?= $connStats !== null ? 'peak ' . $connStats['peak_24h'] . ' simultaneous' : 'unavailable' ?> - see <a href="/utility/status/">Stats</a> for detail</span>
        </div>
    </div>

    <h2>Services</h2>
    <div class="stat-grid">
        <?php
        $serviceNames = ['hostapd' => 'hostapd', 'dnsmasq' => 'dnsmasq', 'nginx' => 'nginx', 'php8.4-fpm' => 'PHP-FPM'];
        foreach ($serviceNames as $key => $label):
            $active = $helperStatus && !$helperStale ? ($helperStatus['services'][$key] ?? false) : null;
            ?>
            <div class="stat-card">
                <span class="stat-label"><?= htmlspecialchars($label) ?></span>
                <span class="stat-value <?= $active === true ? 'status-ok' : ($active === false ? 'status-bad' : '') ?>">
                    <?= $active === null ? 'unknown' : ($active ? 'active' : 'DOWN') ?>
                </span>
            </div>
        <?php endforeach; ?>
    </div>

    <h2>Secure administration <span class="section-tag">HTTPS</span></h2>
    <?php $tlsInfo = piratebox_admin_tls_info(); $chan = piratebox_admin_channel(); ?>
    <?php if (!$tlsInfo['installed']): ?>
        <p style="text-align:center;" class="muted">HTTPS admin is not installed. Over SSH: <code>sudo ./setup_piratebox_admin_tls.sh install</code> (docs/SECURE-ADMIN-DESIGN.md). Until then the admin password travels unencrypted on every network.</p>
    <?php else: ?>
        <div class="stat-grid">
            <div class="stat-card"><span class="stat-label">This page</span>
                <span class="stat-value <?= $chan === 'encrypted' ? 'status-ok' : 'status-bad' ?>"><?= $chan === 'encrypted' ? 'HTTPS' : 'plain HTTP' ?></span>
                <span class="stat-sub"><?= htmlspecialchars(['encrypted' => 'encrypted', 'visitor_wifi' => 'over the open Wi-Fi', 'ethernet' => 'over Ethernet', 'local' => 'on the box'][$chan] ?? $chan) ?></span></div>
            <div class="stat-card"><span class="stat-label">HTTP admin</span>
                <span class="stat-value <?= $tlsInfo['enforced'] ? 'status-ok' : '' ?>"><?= $tlsInfo['enforced'] ? 'redirected' : 'still open' ?></span>
                <span class="stat-sub"><?= $tlsInfo['enforced'] ? 'password never asked over HTTP' : 'enforce once HTTPS works for you' ?></span></div>
            <div class="stat-card"><span class="stat-label">Server certificate</span>
                <span class="stat-value"><?= htmlspecialchars((string) ($tlsInfo['server_not_after'] ? piratebox_local_date('Y-m-d', (int) strtotime($tlsInfo['server_not_after'])) : '?')) ?></span>
                <span class="stat-sub">expires; renew: <code>sudo ./setup_piratebox_admin_tls.sh renew</code></span></div>
        </div>
        <?php foreach (piratebox_admin_tls_notes($tlsInfo) as $tlsNote): ?>
        <p style="text-align:center;" class="status-bad"><?= htmlspecialchars($tlsNote) ?></p>
        <?php endforeach; ?>
        <p style="text-align:center;" class="muted">CA fingerprint (SHA-256) <code style="word-break:break-all;"><?= htmlspecialchars((string) $tlsInfo['ca_sha256']) ?></code><br>Trust it only if it matches the OLED "ADMIN CERT" page or <code>./setup_piratebox_admin_tls.sh status</code> over SSH. <a href="/admin-cert/">Enrolment instructions</a> · <a href="https://10.0.0.1/admin/">Open HTTPS admin</a></p>
    <?php endif; ?>

    <h2>Visitor Wi-Fi <span class="section-tag">access point health</span></h2>
    <?php $aph = ($helperStatus && !$helperStale && is_array($helperStatus['ap_health'] ?? null)) ? $helperStatus['ap_health'] : null; ?>
    <?php if ($aph === null): ?>
        <p style="text-align:center;" class="muted">Not reported<?= $helperStatus && !$helperStale ? ' - install with <code>sudo ./setup_piratebox_ap_health.sh</code>' : ' - status helper not updating' ?>. The service list above only says whether hostapd is running, not whether the network works.</p>
    <?php else: ?>
        <p style="text-align:center;"><strong class="<?= $aph['state'] === 'ok' ? 'status-ok' : 'status-bad' ?>"><?= htmlspecialchars(strtoupper((string) $aph['state'])) ?></strong> - <?= htmlspecialchars((string) ($aph['summary'] ?? '')) ?></p>
        <div class="stat-grid">
            <?php foreach (array_slice(is_array($aph['checks'] ?? null) ? $aph['checks'] : [], 0, 12) as $c): if (!is_array($c)) continue; $ok = $c['ok'] ?? null; ?>
                <div class="stat-card">
                    <span class="stat-label"><?= htmlspecialchars((string) ($c['label'] ?? '')) ?></span>
                    <span class="stat-value <?= $ok === true ? 'status-ok' : ($ok === false ? 'status-bad' : '') ?>"><?= $ok === null ? 'unknown' : ($ok ? 'OK' : 'PROBLEM') ?></span>
                    <span class="stat-sub"><?= htmlspecialchars((string) ($c['detail'] ?? '')) ?></span>
                </div>
            <?php endforeach; ?>
        </div>
        <p style="text-align:center;" class="muted">Checked from inside PirateBox. Whether a phone can actually join is only proven by a connected device<?= !empty($aph['confirmed_by_client']) ? ' - and one is connected now.' : '; none is connected now.' ?> Recovery stays automatic (USB replug restarts the access point); this section never restarts anything.</p>
    <?php endif; ?>

    <?php if ($helperStatus && !$helperStale && ($helperStatus['power']['undervoltage_now'] ?? false)): ?>
        <p style="text-align:center;"><strong class="status-bad">Under-voltage detected right now</strong> - known intermittent power issue on this hardware, see README. Not something this admin page can fix.</p>
    <?php elseif ($helperStatus && !$helperStale && ($helperStatus['power']['undervoltage_since_boot'] ?? false)): ?>
        <p style="text-align:center;" class="muted">Under-voltage occurred at least once since boot (not currently active).</p>
    <?php endif; ?>

    <h2>Battery <span class="section-tag">UPS HAT (D)</span></h2>
    <?php if ($ups['voltage_v'] === null): ?>
        <p style="text-align:center;" class="<?= $ups['state'] === 'UNKNOWN' ? 'muted' : 'status-bad' ?>">No battery reading (<?= htmlspecialchars($ups['state']) ?>)<?= $ups['reason'] !== null ? ' - ' . htmlspecialchars($ups['reason']) : '' ?>. Nothing is estimated in its place. See docs/POWER-UPS-DESIGN.md §10.</p>
        <p style="text-align:center;" class="<?= in_array($ups['autoshutdown']['state'], ['disabled', 'unknown'], true) ? 'muted' : 'status-bad' ?>">Low-battery shutdown: <?= htmlspecialchars(piratebox_autoshutdown_label($ups['autoshutdown'])) ?> - missing data is never treated as an empty battery.</p>
    <?php else: ?>
        <div class="stat-grid">
            <div class="stat-card">
                <span class="stat-label">Battery voltage</span>
                <span class="stat-value <?= in_array($ups['alert'], ['low', 'critical'], true) ? 'status-bad' : '' ?>"><?= number_format($ups['voltage_v'], 2) ?> V</span>
                <span class="stat-sub">measured<?= $ups['alert'] !== null && $ups['alert'] !== 'normal' ? ' - ' . htmlspecialchars(strtoupper($ups['alert'])) . ' (debounced)' : '' ?></span>
            </div>
            <div class="stat-card">
                <span class="stat-label">Charge</span>
                <span class="stat-value"><?= $ups['percent_estimate'] !== null ? '~' . (int) $ups['percent_estimate'] . '%' : '?' ?></span>
                <span class="stat-sub"><?= $ups['percent_kind'] === 'usable_before_shutdown' ? 'usable charge before the automatic shutdown point - from loaded voltage and one observed discharge' : 'state-of-charge estimate from voltage - reads high while charging' ?></span>
            </div>
            <div class="stat-card">
                <span class="stat-label">Power source</span>
                <span class="stat-value <?= $ups['flow'] === 'discharging' ? 'status-bad' : '' ?>"><?= htmlspecialchars(piratebox_ups_flow_label($ups['flow'])) ?></span>
                <span class="stat-sub">inferred from current direction (the HAT exposes no power-present signal)</span>
            </div>
            <div class="stat-card">
                <span class="stat-label">Battery current / power</span>
                <span class="stat-value"><?= $ups['current_a'] !== null ? sprintf('%+.2f A', $ups['current_a']) . ($ups['power_w'] !== null ? ' / ' . number_format($ups['power_w'], 1) . ' W' : '') : '?' ?></span>
                <span class="stat-sub"><?= htmlspecialchars(piratebox_ups_current_label($ups)) ?> from the measured shunt voltage<?= $ups['shunt_ohms'] !== null ? ' (' . htmlspecialchars(rtrim(rtrim(number_format($ups['shunt_ohms'], 3), '0'), '.')) . ' &#8486;)' : '' ?>; + = charging<?= $ups['calibration_basis'] !== null ? ' - ' . htmlspecialchars($ups['calibration_basis']) : '' ?></span>
            </div>
            <?php $auto = $ups['autoshutdown']; ?>
            <div class="stat-card">
                <span class="stat-label">Low-battery shutdown</span>
                <span class="stat-value <?= in_array($auto['state'], ['pending', 'triggered', 'no_data', 'error'], true) ? 'status-bad' : ($auto['state'] === 'armed' || $auto['state'] === 'monitoring' ? 'status-ok' : '') ?>"><?= htmlspecialchars(strtoupper(str_replace('_', ' ', $auto['state']))) ?><?= $auto['dry_run'] ? ' (DRY RUN)' : '' ?></span>
                <span class="stat-sub"><?= htmlspecialchars(piratebox_autoshutdown_label($auto)) ?><?php if ($auto['threshold_v'] !== null): ?> - clean poweroff below <?= number_format($auto['threshold_v'], 2) ?> V sustained ~2 min (or <?= number_format((float) $auto['floor_v'], 2) ?> V twice)<?php endif; ?><?= $auto['note'] !== null ? ' - ' . htmlspecialchars($auto['note']) : '' ?><?= $auto['config_error'] !== null ? ' - <strong>config: ' . htmlspecialchars($auto['config_error']) . '</strong>' : '' ?>. Mode: <code>sudo set_piratebox_ups_autoshutdown.sh</code></span>
            </div>
            <div class="stat-card">
                <span class="stat-label">Runtime</span>
                <span class="stat-value"><?= htmlspecialchars(piratebox_ups_runtime_text($ups['runtime_range_hours']) ?? '-') ?></span>
                <span class="stat-sub"><?= $ups['runtime_basis'] !== null ? htmlspecialchars($ups['runtime_basis']) : 'only estimated while on battery' ?></span>
            </div>
        </div>
    <?php endif; ?>

    <h2 id="switching-off">Switching off <span class="section-tag">read-only</span></h2>
    <p style="text-align:center;"><strong>A shutdown protects your data. It does not stop the battery from draining.</strong><br>After every shutdown, also set the switch on the UPS to OFF.</p>
    <div class="table-wrapper">
        <table>
            <thead><tr><th></th><th>Safe shutdown</th><th>Complete power-off</th></tr></thead>
            <tbody>
                <tr><td>What it does</td><td>Saves everything, stops Linux, closes the memory card.</td><td>Takes the 5 V supply away from the Pi, fans and everything on USB.</td></tr>
                <tr><td>How</td><td>Hold the button on the box for 4 seconds, or use Power &rarr; Shut down safely on the touch panel. On a low battery it happens by itself.</td><td>By hand only: the switch on the UPS. The maker's circuit diagram shows no way for software to do it.</td></tr>
                <tr><td>When</td><td>Always first.</td><td>When the LCD has gone dark, 10 seconds later. Without an LCD: 2 minutes after the shutdown began.</td></tr>
            </tbody>
        </table>
    </div>
    <p style="text-align:center;"><?= htmlspecialchars(piratebox_power_ends_text(piratebox_power_ends($deviceMemory['power_events_recent'] ?? null))) ?> <span class="section-tag">recorded</span></p>
    <details>
        <summary>What keeps drawing power after a shutdown</summary>
        <ul>
            <li><span class="section-tag">observed</span> The fans keep turning. The ESP32 kept running too, when it was last looked at (3 December, perhaps from another supply).</li>
            <li><span class="section-tag">circuit diagram</span> The 5 V supply for the Pi, the fans and the UPS's USB socket stays on until the UPS switch is OFF or the cells' protection cuts off.</li>
            <li><span class="section-tag">estimate</span> Together perhaps 1 to 2.5 W: a full battery would be empty in about 15 to 40 hours; what is left after a low-battery shutdown in anything from half an hour to a few hours.</li>
            <li><span class="section-tag">not verified</span> The real current after a shutdown, whether the USB sockets stay on, and at which voltage the cells' protection cuts off. How to measure it: docs/SAFE-SHUTDOWN.md, section 7.</li>
            <li><span class="section-tag">maker's manual</span> When the charger comes back, PirateBox does not start by itself while the UPS switch stayed ON: set it to OFF and back to ON.</li>
            <li><span class="section-tag">circuit diagram, not tried</span> Only if the battery became so empty that its protection cut off should it start as soon as the charger is plugged in.</li>
        </ul>
    </details>

    <p style="text-align:center;" class="muted">
        <?= $versionLine !== null ? 'Version: ' . htmlspecialchars($versionLine) : 'Version: unknown (no includes/VERSION file - see README)' ?>
    </p>

    <h2 class="admin-section-heading">Capabilities &amp; health <span class="section-tag">read-only</span></h2>
    <p class="muted" style="text-align:center;">docs/ARCHITECTURE.md's Core/Operational/Optional model, made concrete - <?= (int) piratebox_capability_summary_counts($capabilities)['AVAILABLE'] ?> available, <?= (int) piratebox_capability_summary_counts($capabilities)['NOT_INSTALLED'] ?> not installed. Mode: <?= htmlspecialchars(ucfirst($operationalState['mode'])) ?>, Travel Mode: <?= $operationalState['travel_mode'] ? 'on' : 'off' ?>.</p>
    <div class="table-wrapper">
        <table>
            <thead><tr><th>Layer</th><th>Capability</th><th>State</th><th>Provider</th><th>Notes</th></tr></thead>
            <tbody>
                <?php foreach (['core' => 'Core', 'operational' => 'Operational', 'optional' => 'Optional/Field'] as $layerKey => $layerLabel): ?>
                    <?php foreach ($capabilities as $capId => $c): if ($c['layer'] !== $layerKey) continue; ?>
                        <?php $diagnosis = piratebox_diagnose_capability($capId, $c); ?>
                        <tr>
                            <td><?= $layerLabel ?></td>
                            <td><?= htmlspecialchars($c['label']) ?></td>
                            <td class="<?= $c['state'] === 'AVAILABLE' ? 'status-ok' : (in_array($c['state'], ['DEGRADED', 'UNAVAILABLE'], true) ? 'status-bad' : '') ?>">
                                <?= htmlspecialchars($c['state']) ?><?= !empty($c['stale']) ? ' (stale)' : '' ?>
                            </td>
                            <td class="muted"><?= $c['provider'] !== null ? htmlspecialchars($c['provider']) : '-' ?></td>
                            <td class="muted">
                                <?php if ($diagnosis !== null): ?>
                                    <span class="status-bad"><?= htmlspecialchars($diagnosis) ?></span><br>
                                <?php endif; ?>
                                <?php if (isset($c['detail']) && is_array($c['detail'])): ?>
                                    <?php
                                    $bits = [];
                                    foreach ($c['detail'] as $k => $v) {
                                        if ($v === null) continue;
                                        $bits[] = $k . '=' . (is_bool($v) ? ($v ? 'true' : 'false') : (is_scalar($v) ? (string) $v : json_encode($v)));
                                    }
                                    echo htmlspecialchars(implode(', ', $bits));
                                    ?>
                                <?php endif; ?>
                            </td>
                        </tr>
                    <?php endforeach; ?>
                <?php endforeach; ?>
            </tbody>
        </table>
    </div>
    <p class="muted" style="text-align:center;">"Core dependency" (not shown per-row - see docs/ARCHITECTURE.md §2) is <code>true</code> only for the three Core rows above; every Operational/Optional row failing degrades only itself.</p>

    <h2 class="admin-section-heading">Physical wiring <span class="section-tag">self-description</span></h2>
    <?php if ($gpioWiring === null): ?>
        <p class="muted" style="text-align:center;">Wiring data unavailable - data/gpio-wiring.json is missing or malformed. Nothing fabricated in its place.</p>
    <?php else: ?>
        <p class="muted" style="text-align:center;">docs/ARCHITECTURE.md &sect;17 - so a future owner can understand this device's physical control wiring from the box itself, not only from its source repository. Operator-maintained, mirrors docs/HARDWARE-INTEGRATION-DESIGN.md &sect;2 (the authoritative source - update both together).</p>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr><th>Function</th><th>GPIO (BCM)</th><th>Physical pin</th><th>Status</th><th>Notes</th></tr>
                </thead>
                <tbody>
                    <?php foreach ($gpioWiring as $w): ?>
                        <tr>
                            <td><?= htmlspecialchars($w['function']) ?></td>
                            <td><?= htmlspecialchars($w['bcm']) ?></td>
                            <td><?= htmlspecialchars($w['physical_pin']) ?></td>
                            <td class="<?= str_contains($w['status'], 'Wired') && !str_contains($w['status'], 'Not wired') ? 'status-ok' : 'muted' ?>"><?= htmlspecialchars($w['status']) ?></td>
                            <td class="muted"><?= htmlspecialchars($w['notes']) ?></td>
                        </tr>
                    <?php endforeach; ?>
                </tbody>
            </table>
        </div>
    <?php endif; ?>

    <h2 class="admin-section-heading">Operational history <span class="section-tag">bounded, aggregate only</span></h2>
    <?php if (!$deviceMemory['available']): ?>
        <p class="muted" style="text-align:center;">Not currently available - the deployed status helper hasn't been updated to write this yet (a pending install step, same situation the time-source status hit once - see docs/OPERATIONAL-DECISIONS.md). Nothing is fabricated in its place.</p>
    <?php else: ?>
        <p class="muted" style="text-align:center;">docs/DEVICE-MEMORY-DESIGN.md's Operational History class - boot/undervoltage <em>events</em> only, never raw per-second telemetry. History recorded since <?= $deviceMemory['history_started_at'] !== null ? htmlspecialchars(piratebox_local_date('Y-m-d H:i', $deviceMemory['history_started_at'])) : 'unknown' ?>.</p>
        <div class="stat-grid">
            <div class="stat-card">
                <span class="stat-label">Boots recorded</span>
                <span class="stat-value"><?= (int) $deviceMemory['boot_count'] ?></span>
            </div>
            <div class="stat-card">
                <span class="stat-label">Last boot</span>
                <span class="stat-value"><?= $deviceMemory['last_boot_at'] !== null ? htmlspecialchars(piratebox_local_date('Y-m-d H:i', $deviceMemory['last_boot_at'])) : 'none recorded' ?></span>
            </div>
            <div class="stat-card">
                <span class="stat-label">Undervoltage events (90d)</span>
                <span class="stat-value <?= ($deviceMemory['undervoltage_events_total'] ?? 0) > 0 ? 'status-bad' : 'status-ok' ?>"><?= (int) $deviceMemory['undervoltage_events_total'] ?></span>
            </div>
        </div>
        <p class="muted" style="text-align:center;">"Boots recorded"/"Undervoltage events" above are raw totals since history tracking began - not a lifetime total for hardware installed earlier.</p>

        <h3 style="text-align:center;">Since last review</h3>
        <?php if ($reviewBoundary === null): ?>
            <p class="muted" style="text-align:center;">Never marked reviewed - the totals above already show everything on record.</p>
        <?php else: ?>
            <p class="muted" style="text-align:center;">Since <?= htmlspecialchars(piratebox_local_date('Y-m-d H:i', $reviewBoundary)) ?>: <strong><?= (int) $memorySince['boots_since'] ?></strong> boot(s), <strong class="<?= ($memorySince['undervoltage_events_since'] ?? 0) > 0 ? 'status-bad' : '' ?>"><?= (int) $memorySince['undervoltage_events_since'] ?></strong> undervoltage event(s), <strong><?= count($memorySince['power_events_since'] ?? []) ?></strong> UPS power event(s).</p>
        <?php endif; ?>
        <?php
        $powerEventLabels = [
            'on_battery' => 'Switched to battery',
            'external_power_restored' => 'External power restored',
            'battery_low' => 'Battery LOW warning',
            'battery_critical' => 'Battery CRITICAL warning',
            'ups_monitor_lost' => 'Battery monitor stopped answering',
            'ups_monitor_restored' => 'Battery monitor answering again',
            'autoshutdown_pending' => 'Low battery - automatic shutdown pending',
            'autoshutdown_cancelled' => 'Automatic shutdown cancelled (voltage recovered / charging / data gap)',
            'autoshutdown_triggered' => 'AUTOMATIC SHUTDOWN - low battery',
            'autoshutdown_retry' => 'Automatic shutdown retried (still running after 10 min)',
            'autoshutdown_poweroff_failed' => 'Automatic shutdown request FAILED',
            'autoshutdown_dry_run' => 'Dry run: would have shut down now',
            'autoshutdown_test' => 'Operator test shutdown',
            'shutdown_by_button' => 'That shutdown was asked for with the button',
            'shutdown_by_panel' => 'That shutdown was asked for on the touch panel',
            'shutdown_by_command' => 'That shutdown was a command',
            'restart_by_command' => 'That was a restart',
        ];
        $recentPowerEvents = array_slice(array_reverse($deviceMemory['power_events_recent'] ?? []), 0, 10);
        ?>
        <?php if ($recentPowerEvents !== []): ?>
            <h3 style="text-align:center;">Recent UPS power events</h3>
            <ul class="muted" style="max-width:32rem;margin:0 auto;">
                <?php foreach ($recentPowerEvents as $e): ?>
                    <li><?= htmlspecialchars(piratebox_local_date('Y-m-d H:i', $e['t'])) ?> - <?= htmlspecialchars($powerEventLabels[$e['type']] ?? $e['type']) ?><?= isset($e['v']) ? ' (' . number_format($e['v'], 2) . ' V)' : '' ?></li>
                <?php endforeach; ?>
            </ul>
        <?php endif; ?>
        <form method="post" class="admin-action-form" style="max-width:none;">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <input type="hidden" name="action" value="mark_reviewed">
            <button type="submit">Mark reviewed (starts a new boundary now)</button>
        </form>
    <?php endif; ?>

    <h2 class="admin-section-heading">Recovery messages <span class="section-tag">local only</span></h2>
    <p class="muted" style="text-align:center;">Stage 16 - separate from Chat/Logbook. Never transmitted over the Internet.</p>
    <?php if (empty($recoveryMessages)): ?>
        <p class="empty-state">No recovery messages.</p>
    <?php else: ?>
        <div class="message-container" style="max-width:900px;margin:0 auto 2rem auto;padding:0 1rem;">
            <?php foreach ($recoveryMessages as $rm): ?>
                <div class="message-card">
                    <div class="message-header">
                        <span class="message-name">
                            <?= htmlspecialchars($rm['code'] ?? '?') ?>
                            <span class="stat-sub"><?= ($rm['status'] ?? 'new') === 'replied' ? '(replied)' : '(new)' ?><?= !empty($rm['hidden']) ? ' (hidden - <a href="/admin/community.php?board=found">restore</a>)' : '' ?></span>
                        </span>
                        <?= piratebox_admin_recovery_time($rm, 'submitted_at') ?>
                    </div>
                    <div class="message-body"><?= htmlspecialchars($rm['message'] ?? '') ?></div>
                    <?php if (!empty($rm['contact'])): ?>
                        <p class="muted">Finder contact (optional, as given): <?= htmlspecialchars($rm['contact']) ?></p>
                    <?php endif; ?>
                    <?php if (!empty($rm['reply'])): ?>
                        <div class="message-card" style="border-left-color:#4ade80;">
                            <div class="message-header">
                                <span class="message-name">Your reply</span>
                                <?= piratebox_admin_recovery_time($rm, 'replied_at') ?>
                            </div>
                            <div class="message-body"><?= htmlspecialchars($rm['reply']) ?></div>
                        </div>
                    <?php endif; ?>
                    <form method="post" class="admin-action-form" style="max-width:none;">
                        <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
                        <input type="hidden" name="action" value="reply_recovery">
                        <input type="hidden" name="code" value="<?= htmlspecialchars($rm['code'] ?? '') ?>">
                        <label>Reply <textarea name="reply" maxlength="1000" rows="2"><?= htmlspecialchars(!empty($csrfExpired) && ($_POST['action'] ?? '') === 'reply_recovery' && ($_POST['code'] ?? '') === ($rm['code'] ?? null) ? (string) ($_POST['reply'] ?? '') : (string) ($rm['reply'] ?? '')) ?></textarea></label>
                        <button type="submit">Save Reply</button>
                    </form>
                    <form method="post" class="admin-action-form" style="max-width:none;" onsubmit="return confirm('Delete this recovery message? This cannot be undone.');">
                        <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
                        <input type="hidden" name="action" value="purge_recovery_one">
                        <input type="hidden" name="code" value="<?= htmlspecialchars($rm['code'] ?? '') ?>">
                        <label><input type="checkbox" name="confirm" value="1" required> Delete this message.</label>
                        <button type="submit" class="danger-button">Delete</button>
                    </form>
                </div>
            <?php endforeach; ?>
        </div>
        <div class="admin-actions">
            <form method="post" class="admin-action-form" onsubmit="return confirm('Delete ALL recovery messages? This cannot be undone.');">
                <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
                <input type="hidden" name="action" value="purge_recovery_all">
                <label><input type="checkbox" name="confirm" value="1" required> I understand this permanently deletes all recovery messages.</label>
                <button type="submit" class="danger-button">Purge all recovery messages</button>
            </form>
        </div>
    <?php endif; ?>

    <div class="admin-actions">
        <h2 class="admin-section-heading">Content profile <span class="section-tag">display order only</span></h2>
        <p class="maintenance-warning">
            Reorders which Emergency Reference topics show first within each
            of that page's sections, to match this device's actual
            deployment scenario. Nothing is ever hidden or removed - every
            topic still shows in every profile, in both Normal and
            Emergency Mode. Reversible at any time.
        </p>
        <form method="post" class="admin-action-form" style="max-width:none;">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <input type="hidden" name="action" value="set_content_profile">
            <label>Active profile:
                <select name="profile">
                    <?php foreach (PIRATEBOX_CONTENT_PROFILES as $key => $label): ?>
                        <option value="<?= htmlspecialchars($key) ?>"<?= $key === $contentProfile ? ' selected' : '' ?>><?= htmlspecialchars($label) ?></option>
                    <?php endforeach; ?>
                </select>
            </label>
            <button type="submit">Set content profile</button>
        </form>
    </div>

    <div class="admin-actions">
        <h2 class="admin-section-heading">Travel Mode <span class="section-tag">privacy</span></h2>
        <p class="maintenance-warning">
            Current state: <strong class="<?= $travelModeActive ? 'status-bad' : 'status-ok' ?>"><?= $travelModeActive ? 'ON - Local Information is hidden' : 'OFF - Local Information is showing normally' ?></strong>.
            While ON, this box's region-specific Local Information, its
            regional map catalog, and any local search results or
            downloadable bundles containing them are suppressed -
            including direct download links, not just navigation.
            Nothing is deleted; turning it back off restores everything
            exactly as it was. Reversible at any time. Previously
            downloaded copies from before Travel Mode was turned on
            cannot be affected by this toggle.
        </p>
        <form method="post" class="admin-action-form" style="max-width:none;">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <input type="hidden" name="action" value="set_travel_mode">
            <label><input type="checkbox" name="travel_mode" value="on"<?= $travelModeActive ? ' checked' : '' ?>> Travel Mode active (hide Local Information)</label>
            <button type="submit">Set Travel Mode</button>
        </form>
    </div>

    <div class="admin-actions">
        <h2 class="admin-section-heading">Display Preferences <span class="section-tag">device-wide</span></h2>
        <p class="maintenance-warning">
            Current temperature display unit: <strong><?= $currentTempUnit === 'F' ? 'Fahrenheit (&deg;F)' : 'Celsius (&deg;C)' ?></strong>.
            Applies everywhere a temperature is shown to a visitor -
            the Environment page's current readings and historical
            graphs, this admin page, the public status page, and the
            OLED display. Purely a display choice: sensor data and
            history remain stored in Celsius regardless of this
            setting, so switching back and forth never rewrites or
            loses anything.
        </p>
        <form method="post" class="admin-action-form" style="max-width:none;">
            <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
            <input type="hidden" name="action" value="set_temp_unit">
            <label><input type="radio" name="temp_unit" value="C"<?= $currentTempUnit !== 'F' ? ' checked' : '' ?>> Celsius (&deg;C)</label>
            <label><input type="radio" name="temp_unit" value="F"<?= $currentTempUnit === 'F' ? ' checked' : '' ?>> Fahrenheit (&deg;F)</label>
            <button type="submit">Set temperature unit</button>
        </form>
    </div>

    <div class="maintenance-zone" id="maintenance">
        <h2 class="admin-section-heading">Destructive maintenance <span class="section-tag">irreversible</span></h2>
        <p class="maintenance-warning">
            Each action below is independent and does exactly what it says - clearing
            chat does not touch the logbook or uploads, and vice versa. Every action
            requires the checkbox below AND a confirmation dialog, and cannot be
            undone. To take down a single message, post or file reversibly, use
            <a href="/admin/community.php">Community moderation</a> instead. Service restarts and reboot are intentionally not available
            here; see the README for the SSH commands.
        </p>
        <div class="admin-actions">
            <form method="post" class="admin-action-form" onsubmit="return confirm('Clear ALL chat history? This cannot be undone.');">
                <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
                <input type="hidden" name="action" value="clear_chat">
                <label><input type="checkbox" name="confirm" value="1" required> I understand this permanently deletes all live chat history.</label>
                <button type="submit" class="danger-button">Clear chat history</button>
            </form>

            <form method="post" class="admin-action-form" onsubmit="return confirm('Clear ALL logbook entries? This cannot be undone.');">
                <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
                <input type="hidden" name="action" value="clear_messages">
                <label><input type="checkbox" name="confirm" value="1" required> I understand this permanently deletes all logbook entries.</label>
                <button type="submit" class="danger-button">Clear logbook</button>
            </form>

            <form method="post" class="admin-action-form" onsubmit="return confirm('Clear ALL bulletin board posts? This cannot be undone.');">
                <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
                <input type="hidden" name="action" value="clear_bulletin">
                <label><input type="checkbox" name="confirm" value="1" required> I understand this permanently deletes all bulletin board posts.</label>
                <button type="submit" class="danger-button">Clear bulletin board</button>
            </form>

            <form method="post" class="admin-action-form" onsubmit="return confirm('Delete ALL uploaded files? This cannot be undone.');">
                <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
                <input type="hidden" name="action" value="purge_uploads">
                <label><input type="checkbox" name="confirm" value="1" required> I understand this permanently deletes every uploaded file.</label>
                <button type="submit" class="danger-button">Purge all uploads</button>
            </form>
        </div>
    </div>
</body>

</html>
