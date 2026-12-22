<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
piratebox_admin_session_start();

// FieldSync admin (2026-12-04, docs/FIELDSYNC-DESIGN.md §8). Behind the same
// nginx Basic Auth as the rest of /admin/, with the same CSRF token. Writes
// only two operator files under data/fieldsync/ (config + requests); the
// unprivileged FieldSync daemon reads them. Nothing here touches network,
// firewall or system settings.

require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
require_once __DIR__ . '/../../includes/fieldsync.php';

if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$result = null;
$cfg = piratebox_fs_config();
$cfg += ['location' => ['active' => 'home', 'home' => [], 'operating' => []], 'providers' => [], 'budgets' => []];

if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'POST') {
    if (empty($_POST['csrf_token']) || !hash_equals($_SESSION['csrf_token'], (string) $_POST['csrf_token'])) {
        $result = ['ok' => false, 'msg' => 'Form expired - reload the page and try again.'];
    } else {
        switch ((string) ($_POST['action'] ?? '')) {
            case 'sync_now':
                $result = piratebox_fs_request('sync_now');
                if ($result['ok']) $result['msg'] = 'Sync requested. It starts within a few seconds if internet is available, otherwise as soon as it is.';
                break;
            case 'trust_current':
                $label = mb_substr(trim(strip_tags((string) ($_POST['label'] ?? 'Home'))), 0, 40) ?: 'Trusted network';
                $result = piratebox_fs_request('trust_current', ['label' => $label]);
                if ($result['ok']) $result['msg'] = "The network currently on Ethernet will be remembered as \"$label\".";
                break;
            case 'forget_trust':
                $fp = (string) ($_POST['fp'] ?? '');
                $fp = preg_match('/^([0-9a-f]{20}|\*)$/', $fp) ? $fp : '';
                $result = $fp === '' ? ['ok' => false, 'msg' => 'Unknown network.'] : piratebox_fs_request('forget_trust', ['fp' => $fp]);
                break;
            case 'save_location':
                $errs = [];
                foreach (['home', 'operating'] as $prof) {
                    [$clean, $err] = piratebox_fs_clean_location((array) ($_POST[$prof] ?? []));
                    if ($err) $errs[] = ucfirst($prof) . ': ' . $err;
                    else $cfg['location'][$prof] = $clean;
                }
                $cfg['location']['active'] = ($_POST['active'] ?? '') === 'operating' ? 'operating' : 'home';
                if ($cfg['location']['active'] === 'operating' && empty($cfg['location']['operating'])) {
                    $errs[] = 'Fill in the operating location before making it active.';
                    $cfg['location']['active'] = 'home';
                }
                $result = $errs ? ['ok' => false, 'msg' => implode(' ', $errs)] : piratebox_fs_write_json_locked(piratebox_fs_path('config'), $cfg);
                break;
            case 'save_sync':
                $cfg['auto_sync'] = !empty($_POST['auto_sync']);
                $cfg['auto_sync_untrusted'] = !empty($_POST['auto_sync_untrusted']);
                $cfg['bulk_enabled'] = !empty($_POST['bulk_enabled']);
                $prof = (string) ($_POST['sync_profile'] ?? 'auto');
                $cfg['sync_profile'] = in_array($prof, ['auto', 'home', 'field', 'emergency', 'manual'], true) ? $prof : 'auto';
                $s = (float) ($_POST['session_mb'] ?? 20);
                $q = (float) ($_POST['storage_mb'] ?? 40);
                $cfg['budgets'] = ['session_mb' => max(1, min(500, $s)), 'storage_mb' => max(5, min(2000, $q))];
                foreach ((array) ($_POST['prov'] ?? []) as $pid => $p) {
                    if (!preg_match('/^[a-z0-9_]{1,40}$/', (string) $pid) || !is_array($p)) continue;
                    // Blank = follow the synchronization profile; a number overrides it.
                    $iv = trim((string) ($p['interval'] ?? '')) === '' ? 0 : (int) $p['interval'];
                    $cfg['providers'][$pid] = ['enabled' => !empty($p['enabled']), 'interval_min' => $iv >= 5 && $iv <= 10080 ? $iv : null];
                }
                $result = piratebox_fs_write_json_locked(piratebox_fs_path('config'), $cfg);
                break;
            default:
                $result = ['ok' => false, 'msg' => 'Unknown action.'];
        }
    }
}

$fs = piratebox_fs_load();
$st = $fs['status'];
$now = $fs['now'];
$summary = piratebox_fs_summary($fs);
$deviceTz = piratebox_get_device_timezone();
$tok = $h($_SESSION['csrf_token']);
$up = $st['uplink'] ?? [];
$UPLINK = ['no_link' => 'No cable / no link', 'no_address' => 'Link up, waiting for an address (DHCP)', 'no_gateway' => 'Address but no route out',
           'local_only' => 'Local network only - no internet', 'captive' => 'Login page or restricted network detected', 'internet' => 'Internet available (verified HTTPS)'];
$FS_PROFILES = ['home' => 'Home / Stationary', 'field' => 'Travel / Field', 'emergency' => 'Emergency', 'manual' => 'Manual only'];
$FS_PROFILES_HELP = [
    'auto' => ['Automatic', 'Home on a trusted network, Travel / Field on any other (recommended)'],
    'home' => ['Home / Stationary', 'alerts and earthquakes every 5 min, weather 15, news 30'],
    'field' => ['Travel / Field', 'alerts 5 min, earthquakes 10, weather 30, news 60 - less data'],
    'emergency' => ['Emergency', 'alerts, earthquakes and weather first and often; news only every 2 h'],
    'manual' => ['Manual only', 'never automatically - only when you press Sync now'],
];
$locField = static function (string $prof, string $key, string $label, string $hint = '') use ($cfg, $h): string {
    $v = $cfg['location'][$prof][$key] ?? '';
    return '<label>' . $h($label) . ' <input type="text" name="' . $h($prof) . '[' . $h($key) . ']" value="' . $h($v) . '"' . ($hint ? ' placeholder="' . $h($hint) . '"' : '') . '></label>';
};
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>FieldSync - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="sit-page admin-fs">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; FieldSync</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/fieldsync.php'); ?>
        <h1>FieldSync</h1>
        <?= piratebox_admin_channel_banner() ?>
        <p class="muted">Refreshes the <a href="/situation/">Situation Room</a> whenever PirateBox is plugged into Ethernet with internet access. Outbound HTTPS to the listed sources only; visitors never get internet access, and nothing about them is uploaded.</p>

        <?php if ($result): ?>
            <p class="<?= $result['ok'] ? 'status-ok' : 'status-bad' ?>"><strong><?= $h($result['msg']) ?></strong></p>
        <?php endif; ?>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Status</h2></div>
            <?php if (!$fs['installed']): ?>
                <p class="sit-warning">FieldSync is not installed yet. Run <code>sudo ./setup_piratebox_fieldsync.sh</code> from the repository (see docs/FIELDSYNC-DESIGN.md §10). Settings saved here are kept and used once it is.</p>
            <?php elseif (!$fs['running']): ?>
                <p class="sit-warning">The FieldSync service is not running (no fresh status). Check <code>systemctl status piratebox-fieldsync</code>.</p>
            <?php endif; ?>
            <p class="sit-status sit-status-<?= $h($summary['tone']) ?>"><span class="sit-dot"></span> <strong><?= $h($summary['text']) ?></strong> <span class="muted">&mdash; <?= $h($summary['detail']) ?></span></p>
            <dl class="sit-facts">
                <dt>Ethernet</dt><dd><?= $h($UPLINK[$up['state'] ?? ''] ?? 'Unknown') ?><?= !empty($up['trusted']) ? ' &middot; trusted network: <strong>' . $h($up['trust_label']) . '</strong>' : (!empty($up['carrier']) ? ' &middot; untrusted (field) network' : '') ?></dd>
                <dt>Last sync</dt><dd><?= $h(piratebox_fs_ago(isset($fs['stats']['last_success_at']) ? (int) $fs['stats']['last_success_at'] : null, $now)) ?><?php if (!empty($st['last_session'])): ?> &middot; <?= $h($st['last_session']['result'] ?? '') ?>, <?= number_format(((int) ($st['last_session']['bytes'] ?? 0)) / 1024) ?> KB<?php endif; ?></dd>
                <dt>Safe to unplug</dt><dd><?= !empty($st['session']) ? '<strong class="status-bad">No - synchronizing now</strong>' : 'Yes' ?></dd>
                <?php if (!empty($fs['clock']['note'])): ?><dt>Clock</dt><dd><?= $h($fs['clock']['note']) ?></dd><?php endif; ?>
                <?php $sch = is_array($st['schedule'] ?? null) ? $st['schedule'] : []; ?>
                <?php if ($sch): ?>
                <dt>Automatic sync</dt><dd><?php if (($sch['profile'] ?? '') === 'manual'): ?>Off (Manual only)<?php elseif (empty($sch['automatic'])): ?>Off on this network (untrusted networks are excluded)<?php else: ?>On &middot; profile <strong><?= $h($FS_PROFILES[$sch['profile']] ?? $sch['profile']) ?></strong><?= ($sch['profile_setting'] ?? 'auto') === 'auto' ? ' <span class="muted">(chosen automatically)</span>' : '' ?><?php endif; ?></dd>
                <dt>Next sync</dt><dd><?php $nd = $sch['next_due_at'] ?? null; ?><?= !$nd ? '&ndash;' : (empty($up['state']) || $up['state'] !== 'internet' ? 'when internet is available' : ($nd <= $now + 60 ? 'within a minute' : 'in ' . $h(piratebox_fs_duration((int) $nd - $now)))) ?></dd>
                <?php if (!empty($sch['online_since'])): ?><dt>This connection</dt><dd>online for <?= $h(piratebox_fs_duration($now - (int) $sch['online_since'])) ?> &middot; <?= (int) ($sch['sessions_this_connection'] ?? 0) ?> full sync<?= (int) ($sch['sessions_this_connection'] ?? 0) === 1 ? '' : 's' ?> and <?= (int) ($sch['routine_this_connection'] ?? 0) ?> routine source checks, <?= number_format(((int) ($sch['bytes_this_connection'] ?? 0)) / 1024) ?> KB downloaded</dd><?php endif; ?>
                <?php if (!empty($sch['retries_pending'])): ?><dt>Retrying</dt><dd><?= (int) $sch['retries_pending'] ?> source(s) failed and will be retried with back-off</dd><?php endif; ?>
                <?php endif; ?>
                <?php $runs = (int) ($fs['stats']['supply_runs'] ?? 0); $allRuns = (int) ($fs['stats']['sessions'] ?? 0); ?>
                <dt>Lifetime</dt><dd><?= $runs ?> full sync<?= $runs === 1 ? '' : 's' ?> (on connecting, Sync Now or stale data) &middot; <?= max(0, $allRuns - $runs) ?> routine source checks (each checks only the sources that are due) &middot; <?= number_format(((int) ($fs['stats']['bytes_total'] ?? 0)) / 1048576, 1) ?> MB downloaded (counted by FieldSync itself)</dd>
                <?php if (!empty($st['pending'])): ?><dt>Pending</dt><dd><?= $h(implode(', ', $st['pending'])) ?> (waiting for internet)</dd><?php endif; ?>
            </dl>
            <div class="hero-actions">
                <form method="post" class="admin-action-form" style="max-width:none;display:inline">
                    <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="sync_now">
                    <button type="submit">Sync now</button>
                </form>
            </div>
        </section>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Trusted networks</h2></div>
            <p class="muted">Any network plugged into Ethernet is treated as an untrusted field network unless you save it here. Only a salted fingerprint of the network's router is stored - no addresses, names or MACs. (Trust is used for status today; the field firewall profile in docs/FIELDSYNC-DESIGN.md §4 will use it once installed.)</p>
            <?php $tn = $st['trusted_networks'] ?? []; ?>
            <?php if ($tn): ?><ul><?php foreach ($tn as $n): ?>
                <li><?= $h($n['label']) ?> <form method="post" style="display:inline"><input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="forget_trust"><input type="hidden" name="fp" value="<?= $h($n['fp']) ?>"><button type="submit">Forget</button></form></li>
            <?php endforeach; ?></ul><?php else: ?><p>No trusted networks saved.</p><?php endif; ?>
            <?php if (!empty($up['carrier']) && empty($up['trusted'])): ?>
                <form method="post" class="admin-action-form" style="max-width:none">
                    <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="trust_current">
                    <label>Name <input type="text" name="label" value="Home" maxlength="40"></label>
                    <button type="submit">Trust the network on Ethernet now</button>
                </form>
            <?php endif; ?>
        </section>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Location</h2></div>
            <p class="muted">Used to choose which alerts, forecast and hazards to download. Coordinates are optional (city-level is enough; NWS forecasts need them). Never taken from IP geolocation. A GPS receiver could fill the operating location later.</p>
            <form method="post" class="admin-action-form fs-loc-form" style="max-width:none">
                <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="save_location">
                <fieldset><legend>Use for downloads</legend>
                    <label><input type="radio" name="active" value="home"<?= ($cfg['location']['active'] ?? 'home') !== 'operating' ? ' checked' : '' ?>> Home location</label>
                    <label><input type="radio" name="active" value="operating"<?= ($cfg['location']['active'] ?? '') === 'operating' ? ' checked' : '' ?>> Temporary operating location (Travel)</label>
                </fieldset>
                <?php foreach (['home' => 'Home location', 'operating' => 'Temporary operating location'] as $prof => $title): ?>
                    <fieldset class="fs-loc"><legend><?= $h($title) ?></legend>
                        <?= $locField($prof, 'label', 'Label', $prof === 'home' ? 'Home' : 'e.g. Coast trip') ?>
                        <?= $locField($prof, 'country', 'Country code', 'US') ?>
                        <?= $locField($prof, 'country_name', 'Country', 'United States') ?>
                        <?= $locField($prof, 'subdivision', 'State/province code', 'OR') ?>
                        <?= $locField($prof, 'subdivision_name', 'State/province', 'Oregon') ?>
                        <?= $locField($prof, 'county', 'County') ?>
                        <?= $locField($prof, 'region', 'Region') ?>
                        <?= $locField($prof, 'city', 'City') ?>
                        <?= $locField($prof, 'lat', 'Latitude', '45.50') ?>
                        <?= $locField($prof, 'lon', 'Longitude', '-122.43') ?>
                        <?= $locField($prof, 'timezone', 'Timezone', 'America/Los_Angeles') ?>
                    </fieldset>
                <?php endforeach; ?>
                <button type="submit">Save location</button>
            </form>
            <?php $locTz = $fs['location']['timezone'] ?? ''; ?>
            <?php if ($locTz && ($deviceTz['source'] ?? '') !== 'location' && $locTz !== ($deviceTz['name'] ?? '')): ?>
                <p class="sit-warning">This location uses <strong><?= $h($locTz) ?></strong>, but the PirateBox clock is set to <strong><?= $h($deviceTz['name'] ?? 'UTC') ?></strong>. The homepage clock follows the device setting (change it over SSH with <code>timedatectl set-timezone</code>); the Situation Room shows times in the location's zone.</p>
            <?php endif; ?>
        </section>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Synchronization</h2></div>
            <form method="post" class="admin-action-form" style="max-width:none">
                <input type="hidden" name="csrf_token" value="<?= $tok ?>"><input type="hidden" name="action" value="save_sync">
                <label><input type="checkbox" name="auto_sync"<?= ($cfg['auto_sync'] ?? true) ? ' checked' : '' ?>> Synchronize automatically when internet is available</label><br>
                <label><input type="checkbox" name="auto_sync_untrusted"<?= ($cfg['auto_sync_untrusted'] ?? true) ? ' checked' : '' ?>> &hellip;also on untrusted (field) networks</label><br>
                <fieldset><legend>Synchronization profile</legend>
                    <?php $curProf = $cfg['sync_profile'] ?? 'auto'; ?>
                    <?php foreach ($FS_PROFILES_HELP as $val => [$label, $help]): ?>
                        <label><input type="radio" name="sync_profile" value="<?= $h($val) ?>"<?= $curProf === $val ? ' checked' : '' ?>> <strong><?= $h($label) ?></strong> <span class="muted sit-small">&mdash; <?= $h($help) ?></span></label><br>
                    <?php endforeach; ?>
                </fieldset>
                <label><input type="checkbox" name="bulk_enabled"<?= !empty($cfg['bulk_enabled']) ? ' checked' : '' ?>> Allow large offline asset updates (manual only; none are configured yet)</label>
                <p>
                    <label>Download budget per session (MB) <input type="number" name="session_mb" min="1" max="500" value="<?= $h($cfg['budgets']['session_mb'] ?? 20) ?>"></label>
                    <label>Cache storage limit (MB) <input type="number" name="storage_mb" min="5" max="2000" value="<?= $h($cfg['budgets']['storage_mb'] ?? 40) ?>"></label>
                </p>
                <div class="table-wrapper"><table class="sit-table">
                    <thead><tr><th>On</th><th>Source</th><th>Priority</th><th>Every (min)</th><th>Last / next</th></tr></thead>
                    <tbody>
                    <?php $rows = $fs['providers']; uasort($rows, static fn($a, $b) => [(int) ($a['tier'] ?? 9), (string) ($a['id'] ?? '')] <=> [(int) ($b['tier'] ?? 9), (string) ($b['id'] ?? '')]); ?>
                    <?php foreach ($rows as $pid => $p): ?>
                        <tr>
                            <td><input type="checkbox" name="prov[<?= $h($pid) ?>][enabled]"<?= !empty($p['enabled']) ? ' checked' : '' ?><?= !empty($p['bulk']) && empty($cfg['bulk_enabled']) ? ' disabled' : '' ?> aria-label="Enable <?= $h($p['name'] ?? $pid) ?>"></td>
                            <td><?= $h($p['name'] ?? $pid) ?><br><span class="muted sit-small"><?= $h($p['source'] ?? '') ?><?= !empty($p['unavailable']) ? ' &middot; ' . $h($p['unavailable']) : '' ?></span></td>
                            <td><?= (int) ($p['tier'] ?? 0) ?></td>
                            <?php $ovr = $cfg['providers'][$pid]['interval_min'] ?? null; ?>
                            <td><input type="number" min="5" max="10080" name="prov[<?= $h($pid) ?>][interval]" value="<?= $ovr ? (int) $ovr : '' ?>" placeholder="<?= (int) ($p['interval_min'] ?? 60) ?>" style="width:6em" aria-label="Minutes between updates for <?= $h($p['name'] ?? $pid) ?> (blank = profile)"><br><span class="muted sit-small"><?= ($p['interval_source'] ?? '') === 'operator' ? 'your setting' : 'profile' ?></span></td>
                            <td class="sit-small"><?= $h(piratebox_fs_ago(isset($p['last_success']) ? (int) $p['last_success'] : null, $now)) ?><?php if (!empty($p['next_due_at']) && !empty($p['enabled'])): ?><br><span class="muted">next <?= (int) $p['next_due_at'] <= $now + 60 ? 'within a minute' : 'in ' . $h(piratebox_fs_duration((int) $p['next_due_at'] - $now)) ?></span><?php endif; ?><?= !empty($p['last_error']) ? '<br><span class="status-bad">' . $h($p['last_error']) . '</span>' : '' ?></td>
                        </tr>
                    <?php endforeach; ?>
                    </tbody>
                </table></div>
                <p class="muted sit-small">Leave "Every" blank to follow the profile. Every download is conditional, so a source that has not changed costs one tiny "not modified" reply. Failed sources retry with growing back-off (2 min up to 6 h).</p>
                <?php if (!$rows): ?><p class="muted">The source list appears once the FieldSync service has started.</p><?php endif; ?>
                <button type="submit">Save synchronization settings</button>
            </form>
        </section>
    </div>
</body>

</html>
