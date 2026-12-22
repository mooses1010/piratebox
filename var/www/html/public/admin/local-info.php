<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
piratebox_admin_session_start();

// Local Information - operator page (2026-12-06, docs/LOCAL-INFO-DESIGN.md).
//
// View the active regional pack, choose a different pack, import/export
// packs, edit or add entries (stored as an overlay in
// data/utility/local/state/edits/ so shipped updates never overwrite them),
// and review verification dates.
//
// Behind the /admin/ login. Changes are refused over the open visitor Wi-Fi
// unless the admin connection is HTTPS: a captured plain-HTTP login must not
// be enough to change the emergency numbers visitors read.

require_once __DIR__ . '/../../includes/local_info.php';

if (empty($_SESSION['csrf_token'])) $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$channel = piratebox_admin_channel();
$canWrite = $channel !== 'visitor_wifi';
$stateDir = piratebox_local_state_dir();
$result = null;

$packs = piratebox_local_packs();
$activeId = piratebox_local_active_id();

/** Parse "Label | number | type" lines into phone objects. */
$parsePhones = static function (string $txt): array {
    $out = [];
    foreach (preg_split('/\r?\n/', $txt) as $line) {
        $line = trim($line);
        if ($line === '') continue;
        $p = array_map('trim', explode('|', $line));
        if (count($p) === 1) $p = ['Phone', $p[0]];
        $out[] = ['label' => $p[0], 'number' => $p[1] ?? '', 'type' => $p[2] ?? 'info'];
    }
    return $out;
};
/** Structured phone rows (2026-12-06): phone_label[], phone_number[], phone_type[]; blank rows are ignored. */
$phonesFromRows = static function (): array {
    $out = [];
    $nums = is_array($_POST['phone_number'] ?? null) ? $_POST['phone_number'] : [];
    foreach (array_slice($nums, 0, 12, true) as $i => $num) {
        $num = trim((string) $num);
        if ($num === '') continue;
        $label = trim((string) ($_POST['phone_label'][$i] ?? '')) ?: 'Phone';
        $type = (string) ($_POST['phone_type'][$i] ?? 'info');
        $out[] = ['label' => $label, 'number' => $num, 'type' => in_array($type, ['emergency', 'non-emergency', '24h', 'info'], true) ? $type : 'info'];
    }
    return $out;
};
/** Radio fields for radio-category entries; null when the form had none. */
$radioFromPost = static function (): ?array {
    if (empty($_POST['has_radio'])) return null;
    $r = [];
    foreach (['listen_mhz', 'transmit_mhz', 'offset', 'tone', 'mode', 'callsign', 'service', 'nearest_city', 'transmitter', 'licence'] as $k) {
        $v = trim((string) ($_POST['radio_' . $k] ?? ''));
        if ($v !== '') $r[$k] = in_array($k, ['listen_mhz', 'transmit_mhz'], true) ? (float) $v : $v;
    }
    $r['receive_only'] = !empty($_POST['radio_receive_only']);
    return $r;
};
$fieldsFromPost = static function () use ($parsePhones, $phonesFromRows, $radioFromPost): array {
    $f = [];
    foreach (['title', 'summary', 'details', 'address', 'area', 'hours', 'source', 'source_url', 'verified', 'status', 'confidence', 'email'] as $k) {
        $f[$k] = trim((string) ($_POST[$k] ?? ''));
    }
    $f['phones'] = isset($_POST['phone_number']) ? $phonesFromRows() : $parsePhones((string) ($_POST['phones'] ?? ''));
    $f['radio'] = $radioFromPost();
    $lat = trim((string) ($_POST['lat'] ?? '')); $lon = trim((string) ($_POST['lon'] ?? ''));
    if ($lat !== '' && $lon !== '') { $f['lat'] = $lat; $f['lon'] = $lon; } else { $f['lat'] = null; $f['lon'] = null; }
    // Where the position came from (shown to visitors as provenance). The map
    // picker fills this in; it never touches "verified" - placing a pin is not verification.
    if (array_key_exists('coord_source', $_POST)) {
        $f['coord_source'] = $f['lat'] === null ? '' : mb_substr(trim((string) $_POST['coord_source']), 0, 300);
    }
    $f['essential'] = !empty($_POST['essential']);
    return $f;
};

if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'POST') {
    $action = (string) ($_POST['action'] ?? '');
    if (empty($_POST['csrf_token']) || !hash_equals($_SESSION['csrf_token'], (string) $_POST['csrf_token'])) {
        $result = ['ok' => false, 'msg' => 'Session expired - reload the page and try again.'];
    } elseif (!$canWrite) {
        $result = ['ok' => false, 'msg' => 'Refused: you are on the open visitor Wi-Fi without HTTPS. Use Ethernet or the HTTPS admin address to change Local Information.'];
    } else {
        switch ($action) {
            case 'activate':
                $id = (string) ($_POST['pack'] ?? '');
                if (!isset($packs[$id])) { $result = ['ok' => false, 'msg' => 'Unknown pack.']; break; }
                $v = piratebox_local_validate(piratebox_local_read_json($packs[$id]['path']));
                if (!$v['ok']) { $result = ['ok' => false, 'msg' => 'That pack does not validate: ' . implode(' ', $v['errors'])]; break; }
                $ok = piratebox_local_write_json($stateDir . '/selection.json', ['active' => $id, 'changed' => gmdate('c')]);
                $result = ['ok' => $ok, 'msg' => $ok ? 'Active region is now: ' . $packs[$id]['name'] : 'Could not save the selection (is data/utility/local writable by the web server?).'];
                if ($ok) $activeId = $id;
                break;
            case 'import':
                $f = $_FILES['packfile'] ?? null;
                if (!$f || ($f['error'] ?? 1) !== UPLOAD_ERR_OK || !is_uploaded_file($f['tmp_name'])) { $result = ['ok' => false, 'msg' => 'No file received.']; break; }
                if ($f['size'] > PIRATEBOX_LOCAL_MAX_BYTES) { $result = ['ok' => false, 'msg' => 'File is larger than 2 MB.']; break; }
                $v = piratebox_local_validate(json_decode((string) file_get_contents($f['tmp_name']), true));
                if (!$v['ok']) { $result = ['ok' => false, 'msg' => 'Not imported - the file does not validate: ' . implode(' ', $v['errors'])]; break; }
                $id = $v['pack']['id'];
                if (isset($packs[$id]) && $packs[$id]['origin'] === 'shipped') { $result = ['ok' => false, 'msg' => "Not imported - '$id' is a pack shipped with PirateBox. Give the imported pack a different id."]; break; }
                $ok = piratebox_local_write_json($stateDir . '/imported/' . $id . '.json', $v['pack']);
                $byCat = array_count_values(array_column($v['pack']['entries'], 'category'));
                $catNames = array_column($v['pack']['categories'], 'title', 'id');
                $result = ['ok' => $ok, 'msg' => $ok ? 'Imported "' . $v['pack']['name'] . '" for ' . ($v['pack']['region_label'] ?? 'an unnamed region') . ': ' . count($v['pack']['entries']) . ' entries ('
                    . implode(', ', array_map(static fn($c, $n) => ($catNames[$c] ?? $c) . ' ' . $n, array_keys($byCat), $byCat)) . ')'
                    . ($v['warnings'] ? '. ' . count($v['warnings']) . ' warning' . (count($v['warnings']) === 1 ? '' : 's') . ': ' . implode('; ', array_slice($v['warnings'], 0, 8)) . (count($v['warnings']) > 8 ? '; ...' : '') : '. No warnings')
                    . '. It is NOT active: review it, then choose "Make active" when you are ready.' : 'Could not save the imported pack.'];
                $packs = piratebox_local_packs();
                break;
            case 'delete_import':
                $id = (string) ($_POST['pack'] ?? '');
                if (!isset($packs[$id]) || $packs[$id]['origin'] !== 'imported' || $id === $activeId) { $result = ['ok' => false, 'msg' => 'Only an imported pack that is not active can be removed.']; break; }
                $ok = @unlink($packs[$id]['path']);
                $result = ['ok' => $ok, 'msg' => $ok ? 'Removed imported pack ' . $id . '.' : 'Could not remove it.'];
                $packs = piratebox_local_packs();
                break;
            case 'save_entry':
            case 'add_entry':
            case 'delete_entry':
            case 'revert_entry':
                if ($activeId === null) { $result = ['ok' => false, 'msg' => 'No active pack.']; break; }
                $eid = (string) ($_POST['entry'] ?? '');
                $edits = piratebox_local_edits($activeId);
                $base = piratebox_local_load($activeId, null, false, false);
                $baseIds = array_column($base['entries'] ?? [], 'id');
                $cats = array_column($base['categories'] ?? [], 'id');
                if ($action === 'add_entry') {
                    $f = $fieldsFromPost();
                    $title = $f['title'];
                    $cat = (string) ($_POST['category'] ?? '');
                    $eid = 'local-' . substr(preg_replace('/[^a-z0-9]+/', '-', strtolower($title)) ?: 'entry', 0, 40) . '-' . substr(bin2hex(random_bytes(3)), 0, 6);
                    [$clean, $err] = piratebox_local_clean_entry(['id' => $eid, 'category' => $cat] + array_filter($f, static fn($v) => $v !== null && $v !== ''), $cats);
                    if (!$clean) { $result = ['ok' => false, 'msg' => 'Not added: ' . implode('; ', $err)]; break; }
                    $edits['added'][] = $clean;
                } elseif ($action === 'save_entry') {
                    $f = $fieldsFromPost();
                    $current = null;
                    foreach (piratebox_local_load($activeId, null, false)['entries'] ?? [] as $e) if ($e['id'] === $eid) $current = $e;
                    if (!$current) { $result = ['ok' => false, 'msg' => 'Unknown entry.']; break; }
                    $merged = array_merge($current, array_filter($f, static fn($v) => $v !== null && $v !== ''));
                    if ($f['radio'] !== null) {
                        // keep shipped radio facts the form does not edit (sponsor, published code, power)
                        $keep = array_intersect_key($current['radio'] ?? [], array_flip(['sponsor', 'arrl_code', 'power_w']));
                        $merged['radio'] = $keep + $f['radio'];
                    } elseif (isset($current['radio'])) {
                        $merged['radio'] = $current['radio'];
                    } else {
                        unset($merged['radio']);
                    }
                    foreach (['summary', 'details', 'address', 'area', 'hours', 'source', 'source_url', 'email'] as $k) if (($f[$k] ?? '') === '') unset($merged[$k]);
                    if ($f['lat'] === null) unset($merged['lat'], $merged['lon'], $merged['coord_source']);
                    elseif (array_key_exists('coord_source', $f) && $f['coord_source'] === '') unset($merged['coord_source']);
                    if (!$f['phones']) unset($merged['phones']);
                    if (!$f['essential']) unset($merged['essential']);
                    [$clean, $err] = piratebox_local_clean_entry($merged, $cats);
                    if (!$clean) { $result = ['ok' => false, 'msg' => 'Not saved: ' . implode('; ', $err)]; break; }
                    $added = false;
                    foreach ($edits['added'] as $i => $a) if (($a['id'] ?? '') === $eid) { $edits['added'][$i] = $clean; $added = true; }
                    if (!$added) {
                        $orig = null;
                        foreach ($base['entries'] as $e) if ($e['id'] === $eid) $orig = $e;
                        $diff = [];
                        foreach ($clean as $k => $v) if ($k !== 'local_edit' && ($orig[$k] ?? null) !== $v) $diff[$k] = $v;
                        foreach ($orig ?? [] as $k => $v) if (!array_key_exists($k, $clean) && $k !== 'local_edit') $diff[$k] = null;
                        $edits['entries'][$eid] = $diff;
                    }
                    if ($err) $result = ['ok' => true, 'msg' => 'Saved with notes: ' . implode('; ', $err)];
                } elseif ($action === 'delete_entry') {
                    $before = count($edits['added']);
                    $edits['added'] = array_values(array_filter($edits['added'], static fn($a) => ($a['id'] ?? '') !== $eid));
                    if (count($edits['added']) === $before) {
                        if (!in_array($eid, $baseIds, true)) { $result = ['ok' => false, 'msg' => 'Unknown entry.']; break; }
                        $edits['entries'][$eid] = ['_deleted' => true];
                    }
                } else { // revert
                    unset($edits['entries'][$eid]);
                }
                $ok = piratebox_local_write_json(piratebox_local_edits_path($activeId), $edits + ['updated' => gmdate('c')]);
                $result = $result ?? ['ok' => $ok, 'msg' => $ok ? ['save_entry' => 'Entry saved.', 'add_entry' => 'Entry added.', 'delete_entry' => 'Entry hidden.', 'revert_entry' => 'Entry restored to the shipped version.'][$action] : 'Could not save the change.'];
                break;
            default:
                $result = ['ok' => false, 'msg' => 'Unknown action.'];
        }
    }
}

// array_merge in clean_entry keeps "null" overlays from erasing fields; strip them here for display.
$pack = $activeId ? piratebox_local_load($activeId, null, false) : null;
if ($pack) foreach ($pack['entries'] as &$e) foreach ($e as $k => $v) if ($v === null) unset($e[$k]);
unset($e);
$edits = $activeId ? piratebox_local_edits($activeId) : ['entries' => [], 'added' => []];
$deleted = array_keys(array_filter($edits['entries'], static fn($c) => !empty($c['_deleted'])));
$editId = (string) ($_GET['edit'] ?? '');
$editing = null;
foreach ($pack['entries'] ?? [] as $e) if ($e['id'] === $editId) $editing = $e;
// Entry browser (2026-12-06): search + filters + sort + pages, all GET so the
// view is linkable and works without JavaScript.
$staleBefore = piratebox_local_date('Y-m-d', (int) strtotime('-12 months'));
$addedIds = array_column($edits['added'], 'id');
$stateOf = static fn(array $e): string => in_array($e['id'], $addedIds, true) ? 'added' : (isset($edits['entries'][$e['id']]) ? 'edited' : 'shipped');
$F = [
    'q' => mb_substr(trim((string) ($_GET['q'] ?? '')), 0, 80),
    'cat' => (string) ($_GET['cat'] ?? ''),
    'conf' => (string) ($_GET['conf'] ?? ''),
    'age' => (string) ($_GET['age'] ?? ''),
    'state' => (string) ($_GET['state'] ?? ''),
    'sort' => (string) ($_GET['sort'] ?? 'category'),
];
$filter = $F['cat'];
$list = array_values(array_filter($pack['entries'] ?? [], static function ($e) use ($F, $staleBefore, $stateOf) {
    if ($F['cat'] !== '' && $e['category'] !== $F['cat']) return false;
    if ($F['conf'] !== '' && ($e['confidence'] ?? '') !== $F['conf']) return false;
    if ($F['age'] === 'stale' && ($e['verified'] ?? '0000') >= $staleBefore) return false;
    if ($F['age'] === 'recent' && ($e['verified'] ?? '0000') < $staleBefore) return false;
    if ($F['state'] !== '' && $stateOf($e) !== $F['state']) return false;
    if ($F['q'] !== '') {
        $blob = piratebox_local_search_blob($e) . ' ' . strtolower($e['id']);
        foreach (preg_split('/\s+/', strtolower($F['q'])) as $w) if ($w !== '' && !str_contains($blob, $w)) return false;
    }
    return true;
}));
$catOrder = array_flip(array_column($pack['categories'] ?? [], 'id'));
usort($list, match ($F['sort']) {
    'verified' => static fn($a, $b) => strcmp($a['verified'] ?? '0000', $b['verified'] ?? '0000'),
    'title' => static fn($a, $b) => strcasecmp($a['title'], $b['title']),
    default => static fn($a, $b) => (($catOrder[$a['category']] ?? 99) <=> ($catOrder[$b['category']] ?? 99)) ?: strcasecmp($a['title'], $b['title']),
});
$perPage = 40;
$total = count($list);
$pages = max(1, (int) ceil($total / $perPage));
$pageNo = min($pages, max(1, (int) ($_GET['page'] ?? 1)));
$list = array_slice($list, ($pageNo - 1) * $perPage, $perPage);
$qs = static fn(array $over) => '?' . http_build_query(array_filter($over + $F, static fn($v) => $v !== '' && $v !== 'category' && $v !== 1));
$stale = array_filter($pack['entries'] ?? [], static fn($e) => ($e['verified'] ?? '0000') < $staleBefore);
$cats = $pack['categories'] ?? [];
$counts = array_count_values(array_column($pack['entries'] ?? [], 'category'));
$catTitles = array_column($cats, 'title', 'id');
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex">
    <title>Local Information - PirateBox Admin</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
    <script src="/assets/pb-geo.js" defer></script>
    <script src="/assets/geo-picker.js" defer></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="sit-page li-admin">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; Local Information</p>
        <?php require_once __DIR__ . '/../../includes/admin_nav.php'; echo piratebox_admin_jump('/admin/local-info.php'); ?>
        <h1>Local Information</h1>
        <?= piratebox_admin_channel_banner() ?>
        <p class="sit-small"><a href="/utility/local/">Visitor page</a> &middot; Edits are stored separately from the shipped packs, so PirateBox updates never overwrite them. The region is never chosen automatically.</p>
        <?php if ($result): ?><p class="<?= !empty($result['ok']) ? 'status-ok' : 'status-bad' ?>" role="status"><strong><?= $h($result['msg']) ?></strong></p><?php endif; ?>
        <?php if (!$canWrite): ?><p class="sit-warning">You are on the open visitor Wi-Fi without HTTPS. You can review everything here, but changes are refused. Use Ethernet or the HTTPS admin address.</p><?php endif; ?>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Regional packs</h2></div>
            <div class="li-table-wrap"><table class="li-table">
                <thead><tr><th>Pack</th><th>Origin</th><th>Entries</th><th>Researched</th><th></th></tr></thead>
                <tbody>
                <?php foreach ($packs as $p): ?>
                    <tr>
                        <td><strong><?= $h($p['name']) ?></strong><br><span class="muted sit-small"><?= $h($p['id']) ?></span></td>
                        <td><?= $h($p['origin']) ?></td><td><?= (int) $p['entries'] ?></td><td><?= $h($p['verified']) ?></td>
                        <td>
                            <?php if ($p['id'] === $activeId): ?><strong>Active</strong><?php else: ?>
                                <form method="post" class="inline-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="action" value="activate"><input type="hidden" name="pack" value="<?= $h($p['id']) ?>"><button type="submit" data-confirm="Make this the active region? Visitors will see its information immediately."<?= $canWrite ? '' : ' disabled' ?>>Make active</button></form>
                                <?php if ($p['origin'] === 'imported'): ?><form method="post" class="inline-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="action" value="delete_import"><input type="hidden" name="pack" value="<?= $h($p['id']) ?>"><button type="submit" class="button-danger" data-confirm="Remove this imported pack from PirateBox? Edits made to it are kept but unused."<?= $canWrite ? '' : ' disabled' ?>>Remove</button></form><?php endif; ?>
                            <?php endif; ?>
                        </td>
                    </tr>
                <?php endforeach; ?>
                </tbody>
            </table></div>
            <details class="li-import"><summary><h3>Import a pack</h3></summary>
            <p class="sit-small">A JSON file in the <code>piratebox-local-pack</code> v2 format (the same format as the export below). It is validated: unknown fields are dropped, links must be http(s) or site-relative, phone numbers must look like phone numbers. Imported packs are not activated automatically.</p>
            <form method="post" enctype="multipart/form-data" class="pb-form-plain li-import-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="action" value="import">
                <input type="file" name="packfile" aria-label="Local Information pack (JSON file)" accept="application/json,.json" required> <button type="submit"<?= $canWrite ? '' : ' disabled' ?>>Validate and import</button></form>
            </details>
            <h3>Export</h3>
            <p class="sit-small"><a href="/utility/local/export.php?sheet=all&amp;format=json">Active pack with your edits (JSON)</a> &middot; <a href="/utility/local/export.php?sheet=all&amp;format=csv">All entries (CSV)</a> &middot; edits only: <code><?= $h('data/utility/local/state/edits/' . ($activeId ?? '') . '.json') ?></code></p>
        </section>

        <?php if ($pack): ?>
        <section class="sit-card">
            <div class="sit-card-head"><h2>Active: <?= $h($pack['name']) ?></h2></div>
            <p><?= count($pack['entries']) ?> entries &middot; <?= count($edits['entries']) - count($deleted) ?> edited &middot; <?= count($edits['added']) ?> added &middot; <?= count($deleted) ?> hidden &middot;
                <?= count($stale) ?> not verified in the last 12 months (before <?= $h($staleBefore) ?>).</p>
            <form method="get" class="li-filter-form pb-toolbar" role="search" aria-label="Find entries">
                <input type="search" name="q" value="<?= $h($F['q']) ?>" placeholder="Search name, number, town, frequency, id" aria-label="Search entries">
                <label>Category <select name="cat"><option value="">All</option><?php foreach ($cats as $c): ?><option value="<?= $h($c['id']) ?>"<?= $F['cat'] === $c['id'] ? ' selected' : '' ?>><?= $h($c['title']) ?> (<?= (int) ($counts[$c['id']] ?? 0) ?>)</option><?php endforeach; ?></select></label>
                <label>Confidence <select name="conf"><option value="">Any</option><?php foreach (PIRATEBOX_LOCAL_CONFIDENCE as $c): ?><option<?= $F['conf'] === $c ? ' selected' : '' ?>><?= $h($c) ?></option><?php endforeach; ?></select></label>
                <label>Verified <select name="age"><option value="">Any time</option><option value="stale"<?= $F['age'] === 'stale' ? ' selected' : '' ?>>Over 12 months ago</option><option value="recent"<?= $F['age'] === 'recent' ? ' selected' : '' ?>>Within 12 months</option></select></label>
                <label>State <select name="state"><option value="">All</option><?php foreach (['shipped' => 'As shipped', 'edited' => 'Edited here', 'added' => 'Added here'] as $k => $l): ?><option value="<?= $k ?>"<?= $F['state'] === $k ? ' selected' : '' ?>><?= $l ?></option><?php endforeach; ?></select></label>
                <label>Sort <select name="sort"><?php foreach (['category' => 'Category', 'title' => 'Name', 'verified' => 'Oldest verification first'] as $k => $l): ?><option value="<?= $k ?>"<?= $F['sort'] === $k ? ' selected' : '' ?>><?= $l ?></option><?php endforeach; ?></select></label>
                <button type="submit">Apply</button> <a href="/admin/local-info.php">Clear</a>
            </form>
            <p class="sit-small" aria-live="polite"><?= $total ?> matching <?= $total === 1 ? 'entry' : 'entries' ?><?= $pages > 1 ? ' &middot; page ' . $pageNo . ' of ' . $pages : '' ?></p>
            <?php if ($deleted): ?>
                <details class="li-hidden-list"><summary>Hidden entries (<?= count($deleted) ?>) - not shown to visitors</summary>
                    <ul><?php foreach ($deleted as $d): ?><li><code><?= $h($d) ?></code> <form method="post" class="inline-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="action" value="revert_entry"><input type="hidden" name="entry" value="<?= $h($d) ?>"><button type="submit"<?= $canWrite ? '' : ' disabled' ?>>Restore</button></form></li><?php endforeach; ?></ul>
                </details>
            <?php endif; ?>
            <div class="li-table-wrap li-admin-table">
                <table class="li-table">
                    <thead><tr><th scope="col">Entry</th><th scope="col">State</th><th scope="col">Category</th><th scope="col">Verified</th><th scope="col">Confidence</th><th scope="col">Source</th><th scope="col"><span class="visually-hidden">Actions</span></th></tr></thead>
                    <tbody>
                    <?php foreach ($list as $e): $stt = $stateOf($e); ?>
                        <tr<?= $editId === $e['id'] ? ' class="is-current"' : '' ?>>
                            <td><strong><?= $h($e['title']) ?></strong><br><span class="muted sit-small"><?= $h($e['id']) ?></span></td>
                            <td><span class="li-state li-state-<?= $stt ?>"><?= ['shipped' => 'shipped', 'edited' => 'edited', 'added' => 'added'][$stt] ?></span></td>
                            <td><?= $h($catTitles[$e['category']] ?? $e['category']) ?></td>
                            <td<?= ($e['verified'] ?? '0000') < $staleBefore ? ' class="status-bad" title="Not verified in the last 12 months"' : '' ?>><?= $h($e['verified'] ?? '-') ?></td>
                            <td><span class="li-conf li-conf-<?= $h($e['confidence'] ?? '') ?>"><?= $h($e['confidence'] ?? '') ?></span></td>
                            <td class="sit-small"><?= !empty($e['source_url']) && str_starts_with($e['source_url'], 'http') ? '<a href="' . $h($e['source_url']) . '" rel="noopener noreferrer">' . $h(mb_strimwidth($e['source'] ?? $e['source_url'], 0, 48, '...')) . '</a>' : $h(mb_strimwidth($e['source'] ?? '', 0, 48, '...')) ?></td>
                            <td><a class="button-link li-edit-link" href="<?= $h($qs(['edit' => $e['id'], 'page' => $pageNo])) ?>#edit">Edit</a></td>
                        </tr>
                    <?php endforeach; ?>
                    <?php if (!$list): ?><tr><td colspan="7" class="pb-empty">No entry matches these filters.</td></tr><?php endif; ?>
                    </tbody>
                </table>
            </div>
            <?php if ($pages > 1): ?>
                <nav class="li-pages" aria-label="Pages">
                    <?php if ($pageNo > 1): ?><a href="<?= $h($qs(['page' => $pageNo - 1])) ?>">&larr; Previous</a><?php endif; ?>
                    <?php for ($i = 1; $i <= $pages; $i++): ?><a href="<?= $h($qs(['page' => $i])) ?>"<?= $i === $pageNo ? ' aria-current="page"' : '' ?>><?= $i ?></a><?php endfor; ?>
                    <?php if ($pageNo < $pages): ?><a href="<?= $h($qs(['page' => $pageNo + 1])) ?>">Next &rarr;</a><?php endif; ?>
                </nav>
            <?php endif; ?>
        </section>

        <?php $formEntry = $editing ?? ['category' => $filter ?: ($cats[0]['id'] ?? ''), 'status' => 'static', 'confidence' => 'medium', 'verified' => piratebox_local_date('Y-m-d', time())]; ?>
        <section class="sit-card" id="edit">
            <details class="li-edit-details"<?= $editing || ($result && !$result['ok'] && in_array($_POST['action'] ?? '', ['add_entry', 'save_entry'], true)) ? ' open' : '' ?>>
            <summary><h2><?= $editing ? 'Edit: ' . $h($editing['title']) : 'Add a new entry' ?></h2></summary>
            <form method="post" class="li-edit-form">
                <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
                <input type="hidden" name="action" value="<?= $editing ? 'save_entry' : 'add_entry' ?>">
                <?php if ($editing): ?><input type="hidden" name="entry" value="<?= $h($editing['id']) ?>"><p class="sit-small">Id <code><?= $h($editing['id']) ?></code> &middot; category <?= $h($editing['category']) ?></p>
                <?php else: ?><label>Category <select name="category"><?php foreach ($cats as $c): ?><option value="<?= $h($c['id']) ?>"<?= $c['id'] === $formEntry['category'] ? ' selected' : '' ?>><?= $h($c['title']) ?></option><?php endforeach; ?></select></label><?php endif; ?>
                <label>Title <input type="text" name="title" maxlength="200" required value="<?= $h($formEntry['title'] ?? '') ?>"></label>
                <label>Summary <textarea name="summary" rows="2" maxlength="600"><?= $h($formEntry['summary'] ?? '') ?></textarea></label>
                <fieldset class="li-phones-edit">
                    <legend>Telephone numbers</legend>
                    <p class="muted sit-small"><strong>Emergency</strong>: call-now lines (911, gas leak, crisis). <strong>24/7</strong>: answered around the clock but not for emergencies. <strong>Non-emergency</strong>: police/fire non-emergency dispatch. <strong>Information</strong>: offices and help lines. Leave a row's number empty to remove it.</p>
                    <?php $phRows = $formEntry['phones'] ?? []; $phRows[] = ['label' => '', 'number' => '', 'type' => 'info']; if (count($phRows) < 2) $phRows[] = ['label' => '', 'number' => '', 'type' => 'info']; ?>
                    <div class="li-phone-rows">
                    <?php foreach ($phRows as $pr): ?>
                        <div class="li-phone-row">
                            <label>Label <input type="text" name="phone_label[]" maxlength="80" value="<?= $h($pr['label']) ?>" placeholder="e.g. Report an outage"></label>
                            <label>Number <input type="tel" name="phone_number[]" maxlength="40" value="<?= $h($pr['number']) ?>" placeholder="503-555-0100"></label>
                            <label>Type <select name="phone_type[]"><?php foreach (['emergency' => 'Emergency', '24h' => '24/7', 'non-emergency' => 'Non-emergency', 'info' => 'Information'] as $tk => $tl): ?><option value="<?= $tk ?>"<?= ($pr['type'] ?? 'info') === $tk ? ' selected' : '' ?>><?= $tl ?></option><?php endforeach; ?></select></label>
                            <button type="button" class="li-phone-remove" hidden aria-label="Remove this number">Remove</button>
                        </div>
                    <?php endforeach; ?>
                    </div>
                    <button type="button" class="li-phone-add" hidden>Add another number</button>
                </fieldset>
                <?php if (($formEntry['category'] ?? '') === 'radio' || isset($formEntry['radio'])): $rd = $formEntry['radio'] ?? []; ?>
                <fieldset class="li-radio-edit">
                    <legend>Radio</legend>
                    <input type="hidden" name="has_radio" value="1">
                    <div class="li-edit-row">
                        <label>Listen MHz <input type="number" step="0.0001" min="0" name="radio_listen_mhz" value="<?= $h($rd['listen_mhz'] ?? '') ?>"></label>
                        <label>Transmit MHz <input type="number" step="0.0001" min="0" name="radio_transmit_mhz" value="<?= $h($rd['transmit_mhz'] ?? '') ?>"></label>
                        <label>Offset <input type="text" name="radio_offset" maxlength="20" value="<?= $h($rd['offset'] ?? '') ?>" placeholder="+0.6"></label>
                        <label>Tone <input type="text" name="radio_tone" maxlength="80" value="<?= $h($rd['tone'] ?? '') ?>" placeholder="leave empty if not published"></label>
                    </div>
                    <div class="li-edit-row">
                        <label>Mode <input type="text" name="radio_mode" maxlength="40" value="<?= $h($rd['mode'] ?? '') ?>" placeholder="FM, D-STAR, ..."></label>
                        <label>Callsign <input type="text" name="radio_callsign" maxlength="20" value="<?= $h($rd['callsign'] ?? '') ?>"></label>
                        <label>Service <input type="text" name="radio_service" maxlength="60" value="<?= $h($rd['service'] ?? '') ?>" placeholder="Amateur, GMRS, NOAA"></label>
                        <label>Nearest town <input type="text" name="radio_nearest_city" maxlength="80" value="<?= $h($rd['nearest_city'] ?? '') ?>"></label>
                    </div>
                    <label>Transmitter location <input type="text" name="radio_transmitter" maxlength="120" value="<?= $h($rd['transmitter'] ?? '') ?>"></label>
                    <label>Licence note <input type="text" name="radio_licence" maxlength="160" value="<?= $h($rd['licence'] ?? '') ?>"></label>
                    <label class="li-check"><input type="checkbox" name="radio_receive_only" value="1"<?= !empty($rd['receive_only']) ? ' checked' : '' ?>> Receive only (no transmit frequency)</label>
                    <p class="muted sit-small">Only enter what a source publishes. An empty tone is shown to visitors as "not listed", never as "no tone".</p>
                </fieldset>
                <?php endif; ?>
                <label>Address <input type="text" name="address" maxlength="300" value="<?= $h($formEntry['address'] ?? '') ?>"></label>
                <?php $pickCenter = $pack['map']['center'] ?? null; ?>
                <fieldset class="li-fieldset li-position" data-geo-picker data-center="<?= $h(json_encode($pickCenter)) ?>">
                    <legend>Map position</legend>
                    <div class="li-edit-row"><label>Latitude <input type="text" name="lat" inputmode="decimal" value="<?= $h($formEntry['lat'] ?? '') ?>"></label>
                        <label>Longitude <input type="text" name="lon" inputmode="decimal" value="<?= $h($formEntry['lon'] ?? '') ?>"></label></div>
                    <label>Position source <input type="text" name="coord_source" maxlength="300" value="<?= $h($formEntry['coord_source'] ?? '') ?>" placeholder="e.g. NOAA transmitter list; approximate: from street address"></label>
                    <p class="muted sit-small">Include the word "approximate" unless the coordinates are published by the source; visitors then see a hollow marker. Choosing a point on the map does not change "Verified".</p>
                </fieldset>
                <p class="muted sit-small">Only enter coordinates of public places. Do not put a private home here - this page is public.</p>
                <label>Serves (area) <input type="text" name="area" maxlength="300" value="<?= $h($formEntry['area'] ?? '') ?>"></label>
                <label>Hours <input type="text" name="hours" maxlength="300" value="<?= $h($formEntry['hours'] ?? '') ?>"></label>
                <label>Email <input type="email" name="email" maxlength="120" value="<?= $h($formEntry['email'] ?? '') ?>"></label>
                <label>Details <textarea name="details" rows="4" maxlength="4000"><?= $h($formEntry['details'] ?? '') ?></textarea></label>
                <div class="li-edit-row">
                    <label>Status <select name="status"><?php foreach (PIRATEBOX_LOCAL_STATUSES as $s): ?><option<?= ($formEntry['status'] ?? 'static') === $s ? ' selected' : '' ?>><?= $h($s) ?></option><?php endforeach; ?></select></label>
                    <label>Confidence <select name="confidence"><?php foreach (PIRATEBOX_LOCAL_CONFIDENCE as $s): ?><option<?= ($formEntry['confidence'] ?? 'medium') === $s ? ' selected' : '' ?>><?= $h($s) ?></option><?php endforeach; ?></select></label>
                    <label>Verified <input type="date" name="verified" value="<?= $h($formEntry['verified'] ?? '') ?>"></label>
                    <label><input type="checkbox" name="essential" value="1"<?= !empty($formEntry['essential']) ? ' checked' : '' ?>> Show in "Call quickly"</label>
                </div>
                <label>Source <input type="text" name="source" maxlength="300" value="<?= $h($formEntry['source'] ?? '') ?>"></label>
                <label>Source URL <input type="url" name="source_url" maxlength="500" value="<?= $h($formEntry['source_url'] ?? '') ?>"></label>
                <p><button type="submit"<?= $canWrite ? '' : ' disabled' ?>><?= $editing ? 'Save changes' : 'Add entry' ?></button>
                    <?php if ($editing): ?><a href="<?= $h($qs([])) ?>">Cancel</a><?php endif; ?></p>
            </form>
            </details>
            <?php if ($editing): ?>
                <form method="post" class="inline-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="entry" value="<?= $h($editing['id']) ?>">
                    <?php if (!empty($editing['local_edit']) && isset($edits['entries'][$editing['id']])): ?><button type="submit" name="action" value="revert_entry" data-confirm="Discard your edits to this entry and restore the shipped version?"<?= $canWrite ? '' : ' disabled' ?>>Revert to shipped version</button><?php endif; ?>
                    <button type="submit" name="action" value="delete_entry" class="button-danger" data-confirm="Hide this entry from visitors? You can restore it later from the Hidden entries list."<?= $canWrite ? '' : ' disabled' ?>>Hide this entry</button></form>
                <p class="muted sit-small">Radio details, guides and tags are kept as shipped; edit them through an exported and re-imported pack.</p>
            <?php endif; ?>
        </section>
        <?php endif; ?>
    </div>
    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
