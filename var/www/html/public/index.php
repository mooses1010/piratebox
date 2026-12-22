<?php
declare(strict_types=1);

// Homepage power indicator poll (2026-12-03): tiny JSON answer for
// scripts.js, handled before the session/upload-scan work below so a
// 30 s poll costs one status.json read. Same view function as the
// server-rendered indicator - see includes/home_power.php.
if (($_GET['fetch'] ?? null) === 'power') {
    require_once __DIR__ . '/../includes/home_power.php';
    $powerBundle = piratebox_get_home_power_bundle();
    $powerView = $powerBundle['view'];
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    echo json_encode([
        'state' => $powerView['state'],
        'tone' => $powerView['tone'],
        'html' => piratebox_home_power_inner_html($powerView),
        'panel' => $powerBundle['panel'],
    ]);
    exit;
}

session_start();
require_once __DIR__ . '/../includes/config.php';
require_once __DIR__ . '/../includes/uploads_moderation.php';
require_once __DIR__ . '/../includes/helpers.php';
require_once __DIR__ . '/../includes/mode.php';
require_once __DIR__ . '/../includes/metrics.php';
require_once __DIR__ . '/../includes/i18n.php';
require_once __DIR__ . '/../includes/home_power.php';
require_once __DIR__ . '/../includes/home_clock.php';
require_once __DIR__ . '/../includes/fieldtools_time.php';
require_once __DIR__ . '/../includes/fieldsync.php';
require_once __DIR__ . '/../includes/display_entry.php';
require_once __DIR__ . '/../includes/mesh.php';
require_once __DIR__ . '/../includes/mesh_entry.php';

$piratebox_mode = piratebox_get_mode();
$connStats = piratebox_get_connection_stats();
$powerBundle = piratebox_get_home_power_bundle();
$powerView = $powerBundle['view'];
// FieldSync chip (2026-12-04 PM): compact state + count of official alerts in effect.
$fsHome = piratebox_fs_load();
$fsSummary = piratebox_fs_summary($fsHome);
$fsAlerts = piratebox_fs_alerts($fsHome);
// Only alerts whose area includes this location raise the chip; statewide ones are on the Situation Room.
$fsActive = count(array_filter($fsAlerts['active'], static fn($a) => ($a['scope'] ?? '') === 'local'));
$fsStateActive = count($fsAlerts['active']) - $fsActive;

if (empty($_SESSION['csrf_token'])) {
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
}

$UPLOAD_DIR = piratebox_uploads_dir();
$MAX_SIZE = PIRATEBOX_UPLOAD_MAX_BYTES; // includes/config.php, the one upload limit
$OPEN_FILE_TYPES = ['mp4','mp3','png','jpg','jpeg','gif'];

// Ensure the upload folder exists
if (!is_dir($UPLOAD_DIR)) {
    mkdir($UPLOAD_DIR, 0755, true);
}

$files = [];
foreach ((is_dir($UPLOAD_DIR) ? scandir($UPLOAD_DIR) : []) as $entry) {
    if ($entry === '.' || $entry === '..')
        continue;

    // Skip dotfiles - in particular upload.php's brief ".incoming-*"
    // staging files (see upload.php), which should never normally be
    // visible here but could linger if a worker were killed mid-upload.
    if (str_starts_with($entry, '.'))
        continue;

    $fullPath = $UPLOAD_DIR . '/' . $entry;

    if (!is_file($fullPath))
        continue;

    // A file can vanish between scandir() and here (e.g. an admin purge
    // running at the same moment someone is loading this page) - skip it
    // rather than showing a broken row with a false/empty size or date.
    $size = @filesize($fullPath);
    $mtime = @filemtime($fullPath);
    if ($size === false || $mtime === false)
        continue;

    $files[] = [
        'name' => $entry,
        'size' => $size,
        'uploaded' => $mtime,   // timestamp of last modification (upload time)
    ];
}

// Sort newest first
usort($files, fn($a, $b) => $b['uploaded'] <=> $a['uploaded']);

// Storage visibility (Phase 4) - reuses the same PIRATEBOX_MIN_FREE_BYTES
// reserve upload.php enforces (see includes/config.php), so the number
// shown here always matches the point at which an upload actually gets
// rejected. Shown as a friendly warning once free space is within 2x the
// reserve, well before it actually blocks anything.
// Shown once after an upload (set by upload.php).
$uploadNotice = is_array($_SESSION['upload_notice'] ?? null) ? $_SESSION['upload_notice'] : null;
unset($_SESSION['upload_notice']);

$freeBytes = @disk_free_space($UPLOAD_DIR);
$lowStorage = $freeBytes !== false && $freeBytes < (PIRATEBOX_MIN_FREE_BYTES * 2);
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title><?= $piratebox_mode === PIRATEBOX_MODE_EMERGENCY ? 'PirateBox - Local Emergency Information Network' : 'PirateBox - Offline File Share' ?></title>
    <link rel="stylesheet" href="assets/styles.css">
    <script src="assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../includes/navbar.php'; ?>

    <!-- Homepage status line: connection activity + clock (2026-12-04,
         includes/home_clock.php) + power indicator (2026-12-03). One quiet, wrapping row - not a dashboard. The
         power half is decided server-side (includes/home_power.php)
         and refreshed every 30 s by scripts.js via ?fetch=power. -->
    <div class="home-status-line">
        <?php if ($connStats !== null): ?>
            <span class="conn-status-line muted" title="Counts Wi-Fi association activity, not people or devices - a device that disconnects and reconnects (e.g. Wi-Fi sleep/wake) is counted again. See the Stats page for detail.">
                <span class="<?= $connStats['current'] > 0 ? 'status-ok' : '' ?>">&#9679;</span>
                <?= $connStats['current'] ?> connected &middot; <?= $connStats['last_24h'] ?> connection<?= $connStats['last_24h'] === 1 ? '' : 's' ?> in 24h
            </span>
        <?php endif; ?>
        <?= piratebox_render_home_clock(piratebox_get_home_clock_view()) ?>
        <span class="visually-hidden" id="power-status-announce" aria-live="polite"></span>
        <!-- Battery panel (2026-12-05): a <details> disclosure like the
             clock - opens without JavaScript too, and links to Stats. -->
        <details class="home-clock home-power" id="power-details">
            <summary aria-label="Power status. Show battery details."><span class="power-status power-tone-<?= htmlspecialchars($powerView['tone']) ?>" id="power-status" data-power-state="<?= htmlspecialchars($powerView['state']) ?>" title="Power status - the battery percentage is an estimate. Select for battery details."><?= piratebox_home_power_inner_html($powerView) ?></span></summary>
            <?= $powerBundle['panel'] ?>
        </details>
        <a class="fs-status fs-tone-<?= htmlspecialchars($fsActive ? 'alert' : $fsSummary['tone']) ?>" id="fs-status" href="/situation/" data-fs-state="<?= htmlspecialchars($fsSummary['state']) ?>" title="Situation Room - <?= htmlspecialchars($fsSummary['detail'] . ($fsStateActive ? " · $fsStateActive other alert" . ($fsStateActive === 1 ? '' : 's') . ' elsewhere in the state' : '')) ?>">
            <span class="fs-status-icon" aria-hidden="true"><?= $fsActive ? '&#9888;' : '&#128225;' ?></span>
            <span class="fs-status-text"><?= $fsActive ? htmlspecialchars($fsActive . ' alert' . ($fsActive === 1 ? '' : 's') . ' for this area') : htmlspecialchars(!empty($fsHome['travel']) ? 'Travel Mode: local alerts hidden' : $fsSummary['text']) ?></span>
        </a>
    </div>

    <?php if ($piratebox_mode === PIRATEBOX_MODE_EMERGENCY): ?>
        <div class="hero hero-emergency">
            <div class="hero-tagline">Emergency Mode is Active</div>
            <h1>This Network Does Not Require Internet Access</h1>
            <p>This is an intentionally local, offline network - it is designed to run on battery power, and does not provide or require Internet access.</p>
            <p>Emergency, First Aid, Radio, Maps, and Local Information have been prioritized below because they're likely to be most useful right now - the same file sharing and chat/community tools from normal operation still work too, just further down this page.</p>
            <p class="muted">PirateBox is not an official emergency service and does not replace calling 911 or your local emergency services for anything urgent.</p>
        </div>

        <div class="utility-grid">
            <a class="utility-card" href="/situation/">
                <span class="utility-card-icon" aria-hidden="true">&#128225;</span>
                <span class="utility-card-title">Situation Room</span>
                <span class="utility-card-desc"><?= $fsActive ? htmlspecialchars($fsActive . ' official alert' . ($fsActive === 1 ? '' : 's') . ' for this area') : 'Alerts, weather &amp; hazards' . ($fsStateActive ? ' &middot; ' . $fsStateActive . ' statewide alert' . ($fsStateActive === 1 ? '' : 's') : '') ?></span>
            </a>
            <a class="utility-card" href="/utility/emergency/">
                <span class="utility-card-icon" aria-hidden="true">🚨</span>
                <span class="utility-card-title">Emergency Info</span>
                <span class="utility-card-desc">Outage, storm &amp; disaster guidance</span>
            </a>
            <a class="utility-card" href="/utility/firstaid/">
                <span class="utility-card-icon" aria-hidden="true">🩹</span>
                <span class="utility-card-title">First Aid</span>
                <span class="utility-card-desc">Basic conservative reference</span>
            </a>
            <a class="utility-card" href="/utility/radio/">
                <span class="utility-card-icon" aria-hidden="true">📻</span>
                <span class="utility-card-title">Radio</span>
                <span class="utility-card-desc">Bands, frequencies &amp; modes</span>
            </a>
            <a class="utility-card" href="/utility/maps/">
                <span class="utility-card-icon" aria-hidden="true">🗺️</span>
                <span class="utility-card-title">Maps</span>
                <span class="utility-card-desc">Local &amp; regional maps</span>
            </a>
            <a class="utility-card" href="/utility/search/">
                <span class="utility-card-icon" aria-hidden="true">🔍</span>
                <span class="utility-card-title">Search</span>
                <span class="utility-card-desc">Search everything on this network</span>
            </a>
            <a class="utility-card" href="/utility/library/">
                <span class="utility-card-icon" aria-hidden="true">📚</span>
                <span class="utility-card-title">Library</span>
                <span class="utility-card-desc">Manuals &amp; reference documents</span>
            </a>
            <a class="utility-card" href="/chat.php">
                <span class="utility-card-icon" aria-hidden="true">💬</span>
                <span class="utility-card-title">Messages / Chat</span>
                <span class="utility-card-desc">Talk with others connected here</span>
            </a>
            <a class="utility-card" href="#files">
                <span class="utility-card-icon" aria-hidden="true">📁</span>
                <span class="utility-card-title">Files</span>
                <span class="utility-card-desc">Share &amp; download files</span>
            </a>
        </div>

        <section class="help-section">
            <h2>Also on this network</h2>
            <div class="hero-actions">
                <a href="/messages.php">Logbook</a>
                <a href="/display/"><?= htmlspecialchars(piratebox_t('home.display.title')) ?></a>
                <a href="/mesh/"><?= htmlspecialchars(piratebox_t('home.mesh.title')) ?></a>
                <a href="/help.php">Help / About This PirateBox</a>
                <a href="/utility/">Full Utility Library</a>
            </div>
        </section>
    <?php endif; ?>

    <div class="hero" id="files">
        <div class="hero-tagline">Offline File Sharing</div>
        <?= $piratebox_mode === PIRATEBOX_MODE_EMERGENCY ? '<h2>PirateBox</h2>' : '<h1>PirateBox</h1>' ?>
        <p>This is a local, offline network - no Internet connection is used or required. Share files, chat, and leave messages with anyone else connected to this Wi-Fi.</p>
        <?php if ($piratebox_mode !== PIRATEBOX_MODE_EMERGENCY): ?>
            <p>The operator can switch PirateBox to Emergency Mode to put outage and disaster material first. <span class="muted">PirateBox is not an official emergency service.</span></p>
        <?php endif; ?>
        <div class="hero-actions">
            <a href="#upload-form">Upload a file</a>
            <a href="chat.php">Chat</a>
            <a href="messages.php">Logbook</a>
            <a href="help.php">Help</a>
        </div>
    </div>

    <?php if ($piratebox_mode !== PIRATEBOX_MODE_EMERGENCY): ?>
        <!-- Landing-page discoverability (round 8): a first-time visitor
             could previously only discover the offline reference library
             by noticing the "Utility" navbar link or a sentence of hero
             text. This section makes the site's two major halves visible
             immediately, without listing every one of the ~14 Utility
             categories here - each side links to a handful of
             representative destinations plus one door into the rest
             ("Offline Reference Library" -> /utility/, itself a full
             category grid). Deliberately absent from Emergency Mode:
             that mode already reorders its own card grid above to lead
             with Emergency/First Aid/Radio/Maps/Search/Library, so this
             generic two-sided framing would be redundant there, not
             additive. -->
        <section class="landing-sides">
            <h2><?= htmlspecialchars(piratebox_t('landing.sides_heading')) ?></h2>
            <div class="landing-sides-grid">
                <div class="landing-side">
                    <h3><?= htmlspecialchars(piratebox_t('landing.connect_heading')) ?></h3>
                    <p><?= htmlspecialchars(piratebox_t('landing.connect_desc')) ?></p>
                    <div class="utility-grid landing-mini-grid">
                        <a class="utility-card" href="/chat.php">
                            <span class="utility-card-icon" aria-hidden="true">💬</span>
                            <span class="utility-card-title"><?= htmlspecialchars(piratebox_t('nav.chat')) ?></span>
                        </a>
                        <a class="utility-card" href="/bulletin.php">
                            <span class="utility-card-icon" aria-hidden="true">📌</span>
                            <span class="utility-card-title"><?= htmlspecialchars(piratebox_t('nav.bulletin')) ?></span>
                        </a>
                        <a class="utility-card" href="/messages.php">
                            <span class="utility-card-icon" aria-hidden="true">📜</span>
                            <span class="utility-card-title"><?= htmlspecialchars(piratebox_t('nav.messages')) ?></span>
                        </a>
                        <a class="utility-card" href="#files">
                            <span class="utility-card-icon" aria-hidden="true">📁</span>
                            <span class="utility-card-title"><?= htmlspecialchars(piratebox_t('nav.files')) ?></span>
                        </a>
                    </div>
                </div>
                <div class="landing-side">
                    <h3><?= htmlspecialchars(piratebox_t('landing.explore_heading')) ?></h3>
                    <p><?= htmlspecialchars(piratebox_t('landing.explore_desc')) ?></p>
                    <div class="utility-grid landing-mini-grid">
                        <a class="utility-card" href="/utility/emergency/">
                            <span class="utility-card-icon" aria-hidden="true">🚨</span>
                            <span class="utility-card-title"><?= htmlspecialchars(piratebox_t('utility.card.emergency.title')) ?></span>
                        </a>
                        <a class="utility-card" href="/utility/">
                            <span class="utility-card-icon" aria-hidden="true">📚</span>
                            <span class="utility-card-title"><?= htmlspecialchars(piratebox_t('landing.explore.reference_title')) ?></span>
                        </a>
                        <a class="utility-card" href="/utility/maps/">
                            <span class="utility-card-icon" aria-hidden="true">🗺️</span>
                            <span class="utility-card-title"><?= htmlspecialchars(piratebox_t('utility.card.maps.title')) ?></span>
                        </a>
                        <a class="utility-card" href="/utility/search/">
                            <span class="utility-card-icon" aria-hidden="true">🔍</span>
                            <span class="utility-card-title"><?= htmlspecialchars(piratebox_t('utility.card.search.title')) ?></span>
                        </a>
                    </div>
                </div>
            </div>
            <p class="landing-sides-more"><a href="/utility/"><?= htmlspecialchars(piratebox_t('landing.explore.more_link')) ?></a></p>
        </section>

        <?php $homeMesh = piratebox_mesh_home_summary(piratebox_mesh_status('public'), piratebox_mesh_policy()); ?>
        <div class="home-display-wrap<?= $homeMesh !== null ? ' home-entry-pair' : '' ?>">
            <?= piratebox_render_display_card(piratebox_display_screen_count()) ?>
            <?= $homeMesh !== null ? piratebox_render_mesh_card($homeMesh) : '' ?>
        </div>
    <?php endif; ?>

    <?php if ($uploadNotice !== null && !empty($uploadNotice['ok'])): ?>
        <p class="form-notice form-notice-good" role="status">Shared: <strong><?= htmlspecialchars((string) ($uploadNotice['name'] ?? '')) ?></strong> is now in the list below<?= !empty($uploadNotice['renamed']) ? ' (its name was adjusted to be safe to share)' : '' ?>.</p>
    <?php endif; ?>

    <form action="/upload.php" method="post" enctype="multipart/form-data" id="upload-form">
        <input type="hidden" name="csrf_token" value="<?= htmlspecialchars($_SESSION['csrf_token']) ?>">
        <label>Select a file (max <?= (int) round($MAX_SIZE / 1048576) ?> MiB):
            <input type="file" name="file" required data-max-size="<?= $MAX_SIZE ?>">
        </label>
        <span id="selected-filename" class="muted" aria-live="polite"></span>
        <p id="upload-status" class="form-notice" role="status" hidden></p>
        <button type="submit">Upload</button>
        <div class="upload-progress" id="upload-progress" role="progressbar" aria-label="Upload progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" hidden>
            <div class="upload-progress-bar" id="upload-progress-bar"></div>
        </div>
        <span class="upload-progress-label" id="upload-progress-label" aria-hidden="true" hidden></span>
    </form>

    <?php if ($freeBytes !== false): ?>
        <p class="storage-notice<?= $lowStorage ? ' low' : '' ?>">
            <?= $lowStorage ? 'Storage is running low - ' : '' ?><?= piratebox_fmt_bytes((int) $freeBytes) ?> free
        </p>
    <?php endif; ?>

    <?php if (empty($files)): ?>
        <p class="empty-state">No files uploaded yet - be the first to share something!</p>
    <?php else: ?>
        <h2>Available files</h2>
        <div class="list-controls">
            <div class="search-container">
                <input type="text" id="fileSearch" placeholder="Search files..." aria-label="Search files">
            </div>
            <label for="fileSort">Sort by
                <select id="fileSort" aria-label="Sort files">
                    <option value="newest">Newest</option>
                    <option value="oldest">Oldest</option>
                    <option value="name">Name</option>
                    <option value="size">Size</option>
                </select>
            </label>
        </div>
        <div class="table-wrapper">
            <table id="file-table">
                <thead>
                    <tr>
                        <th class="sortable" data-sort-key="name">Name</th>
                        <th class="sortable" data-sort-key="size">Size</th>
                        <th class="sortable" data-sort-key="uploaded">Uploaded</th>
                    </tr>
                </thead>
                <tbody>
                    <?php foreach ($files as $f): ?>
                        <?php
                        $download = "";
                        if (!in_array(pathinfo(rawurlencode($f['name']), PATHINFO_EXTENSION), $OPEN_FILE_TYPES)) {
                            $download = "download";
                        }
                        ?>
                        <tr data-name="<?= htmlspecialchars(strtolower($f['name'])) ?>" data-size="<?= $f['size'] ?>" data-uploaded="<?= $f['uploaded'] ?>">
                            <td><a href="uploads/<?= rawurlencode($f['name']) ?>" <?= $download ?>><?= htmlspecialchars($f['name']) ?></a></td>
                            <td><?= piratebox_fmt_bytes($f['size']) ?></td>
                            <td><?= piratebox_local_time_html((int) $f['uploaded'], 'file-timestamp') ?></td>
                        </tr>
                    <?php endforeach; ?>
                </tbody>
            </table>
        </div>
    <?php endif; ?>

    <?php require_once __DIR__ . '/../includes/footer.php'; ?>
</body>

</html>