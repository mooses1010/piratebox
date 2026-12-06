<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/admin_channel.php';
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
$fieldsFromPost = static function () use ($parsePhones): array {
    $f = [];
    foreach (['title', 'summary', 'details', 'address', 'area', 'hours', 'source', 'source_url', 'verified', 'status', 'confidence', 'email'] as $k) {
        $f[$k] = trim((string) ($_POST[$k] ?? ''));
    }
    $f['phones'] = $parsePhones((string) ($_POST['phones'] ?? ''));
    $lat = trim((string) ($_POST['lat'] ?? '')); $lon = trim((string) ($_POST['lon'] ?? ''));
    if ($lat !== '' && $lon !== '') { $f['lat'] = $lat; $f['lon'] = $lon; } else { $f['lat'] = null; $f['lon'] = null; }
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
                $result = ['ok' => $ok, 'msg' => $ok ? 'Imported "' . $v['pack']['name'] . '" (' . count($v['pack']['entries']) . ' entries' . ($v['warnings'] ? ', ' . count($v['warnings']) . ' warnings: ' . implode('; ', array_slice($v['warnings'], 0, 5)) : '') . '). It is not active until you select it.' : 'Could not save the imported pack.'];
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
                    foreach (['summary', 'details', 'address', 'area', 'hours', 'source', 'source_url', 'email'] as $k) if (($f[$k] ?? '') === '') unset($merged[$k]);
                    if ($f['lat'] === null) unset($merged['lat'], $merged['lon']);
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
$filter = (string) ($_GET['cat'] ?? '');
$sort = (string) ($_GET['sort'] ?? 'category');
$list = $pack['entries'] ?? [];
if ($filter !== '') $list = array_values(array_filter($list, static fn($e) => $e['category'] === $filter));
if ($sort === 'verified') usort($list, static fn($a, $b) => strcmp($a['verified'] ?? '0000', $b['verified'] ?? '0000'));
$staleBefore = date('Y-m-d', strtotime('-12 months'));
$stale = array_filter($pack['entries'] ?? [], static fn($e) => ($e['verified'] ?? '0000') < $staleBefore);
$cats = $pack['categories'] ?? [];
$counts = array_count_values(array_column($pack['entries'] ?? [], 'category'));
$phonesText = static function (array $e): string {
    return implode("\n", array_map(static fn($p) => $p['label'] . ' | ' . $p['number'] . ' | ' . $p['type'], $e['phones'] ?? []));
};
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
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <div class="sit-page li-admin">
        <p class="utility-breadcrumb"><a href="/admin/">Admin</a> &rsaquo; Local Information</p>
        <h1>Local Information</h1>
        <?= piratebox_admin_channel_banner() ?>
        <p class="sit-small"><a href="/utility/local/">Visitor page</a> &middot; Edits are stored separately from the shipped packs, so PirateBox updates never overwrite them. The region is never chosen automatically.</p>
        <?php if ($result): ?><p class="<?= !empty($result['ok']) ? 'status-ok' : 'status-bad' ?>" role="status"><strong><?= $h($result['msg']) ?></strong></p><?php endif; ?>
        <?php if (!$canWrite): ?><p class="sit-warning">You are on the open visitor Wi-Fi without HTTPS. You can review everything here, but changes are refused. Use Ethernet or the HTTPS admin address.</p><?php endif; ?>

        <section class="sit-card">
            <div class="sit-card-head"><h2>Regional packs</h2></div>
            <table class="li-table">
                <thead><tr><th>Pack</th><th>Origin</th><th>Entries</th><th>Researched</th><th></th></tr></thead>
                <tbody>
                <?php foreach ($packs as $p): ?>
                    <tr>
                        <td><strong><?= $h($p['name']) ?></strong><br><span class="muted sit-small"><?= $h($p['id']) ?></span></td>
                        <td><?= $h($p['origin']) ?></td><td><?= (int) $p['entries'] ?></td><td><?= $h($p['verified']) ?></td>
                        <td>
                            <?php if ($p['id'] === $activeId): ?><strong>Active</strong><?php else: ?>
                                <form method="post" class="inline-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="action" value="activate"><input type="hidden" name="pack" value="<?= $h($p['id']) ?>"><button type="submit"<?= $canWrite ? '' : ' disabled' ?>>Make active</button></form>
                                <?php if ($p['origin'] === 'imported'): ?><form method="post" class="inline-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="action" value="delete_import"><input type="hidden" name="pack" value="<?= $h($p['id']) ?>"><button type="submit"<?= $canWrite ? '' : ' disabled' ?>>Remove</button></form><?php endif; ?>
                            <?php endif; ?>
                        </td>
                    </tr>
                <?php endforeach; ?>
                </tbody>
            </table>
            <h3>Import a pack</h3>
            <p class="sit-small">A JSON file in the <code>piratebox-local-pack</code> v2 format (the same format as the export below). It is validated: unknown fields are dropped, links must be http(s) or site-relative, phone numbers must look like phone numbers. Imported packs are not activated automatically.</p>
            <form method="post" enctype="multipart/form-data"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="action" value="import">
                <input type="file" name="packfile" accept="application/json,.json" required> <button type="submit"<?= $canWrite ? '' : ' disabled' ?>>Validate and import</button></form>
            <h3>Export</h3>
            <p class="sit-small"><a href="/utility/local/export.php?sheet=all&amp;format=json">Active pack with your edits (JSON)</a> &middot; <a href="/utility/local/export.php?sheet=all&amp;format=csv">All entries (CSV)</a> &middot; edits only: <code><?= $h('data/utility/local/state/edits/' . ($activeId ?? '') . '.json') ?></code></p>
        </section>

        <?php if ($pack): ?>
        <section class="sit-card">
            <div class="sit-card-head"><h2>Active: <?= $h($pack['name']) ?></h2></div>
            <p><?= count($pack['entries']) ?> entries &middot; <?= count($edits['entries']) - count($deleted) ?> edited &middot; <?= count($edits['added']) ?> added &middot; <?= count($deleted) ?> hidden &middot;
                <?= count($stale) ?> not verified in the last 12 months (before <?= $h($staleBefore) ?>).</p>
            <p class="sit-small">
                <a href="/admin/local-info.php">All</a>
                <?php foreach ($cats as $c): ?> &middot; <a href="?cat=<?= $h($c['id']) ?>"><?= $h($c['title']) ?> (<?= (int) ($counts[$c['id']] ?? 0) ?>)</a><?php endforeach; ?>
                &middot; <a href="?sort=verified<?= $filter ? '&amp;cat=' . $h($filter) : '' ?>">Oldest verification first</a>
            </p>
            <?php if ($deleted): ?><p class="sit-small">Hidden entries: <?php foreach ($deleted as $d): ?><form method="post" class="inline-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="action" value="revert_entry"><input type="hidden" name="entry" value="<?= $h($d) ?>"><button type="submit"<?= $canWrite ? '' : ' disabled' ?>>Restore <?= $h($d) ?></button></form> <?php endforeach; ?></p><?php endif; ?>
            <div class="li-table-wrap">
                <table class="li-table">
                    <thead><tr><th>Entry</th><th>Category</th><th>Verified</th><th>Confidence</th><th>Source</th><th></th></tr></thead>
                    <tbody>
                    <?php foreach ($list as $e): ?>
                        <tr>
                            <td><?= $h($e['title']) ?><?= !empty($e['local_edit']) ? ' <span class="li-badge li-badge-edit">edited</span>' : '' ?></td>
                            <td><?= $h($e['category']) ?></td>
                            <td<?= ($e['verified'] ?? '0000') < $staleBefore ? ' class="status-bad"' : '' ?>><?= $h($e['verified'] ?? '-') ?></td>
                            <td><?= $h($e['confidence'] ?? '') ?></td>
                            <td class="sit-small"><?= !empty($e['source_url']) && str_starts_with($e['source_url'], 'http') ? '<a href="' . $h($e['source_url']) . '" rel="noopener noreferrer">' . $h(mb_strimwidth($e['source'] ?? $e['source_url'], 0, 40, '...')) . '</a>' : $h(mb_strimwidth($e['source'] ?? '', 0, 40, '...')) ?></td>
                            <td><a href="?edit=<?= $h(rawurlencode($e['id'])) ?>#edit">Edit</a></td>
                        </tr>
                    <?php endforeach; ?>
                    </tbody>
                </table>
            </div>
        </section>

        <?php $formEntry = $editing ?? ['category' => $filter ?: ($cats[0]['id'] ?? ''), 'status' => 'static', 'confidence' => 'medium', 'verified' => date('Y-m-d')]; ?>
        <section class="sit-card" id="edit">
            <div class="sit-card-head"><h2><?= $editing ? 'Edit: ' . $h($editing['title']) : 'Add an entry' ?></h2></div>
            <form method="post" class="li-edit-form">
                <input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>">
                <input type="hidden" name="action" value="<?= $editing ? 'save_entry' : 'add_entry' ?>">
                <?php if ($editing): ?><input type="hidden" name="entry" value="<?= $h($editing['id']) ?>"><p class="sit-small">Id <code><?= $h($editing['id']) ?></code> &middot; category <?= $h($editing['category']) ?></p>
                <?php else: ?><label>Category <select name="category"><?php foreach ($cats as $c): ?><option value="<?= $h($c['id']) ?>"<?= $c['id'] === $formEntry['category'] ? ' selected' : '' ?>><?= $h($c['title']) ?></option><?php endforeach; ?></select></label><?php endif; ?>
                <label>Title <input type="text" name="title" maxlength="200" required value="<?= $h($formEntry['title'] ?? '') ?>"></label>
                <label>Summary <textarea name="summary" rows="2" maxlength="600"><?= $h($formEntry['summary'] ?? '') ?></textarea></label>
                <label>Phones <span class="muted sit-small">one per line: <code>Label | number | type</code> (type: emergency, non-emergency, 24h, info)</span>
                    <textarea name="phones" rows="3"><?= $h($phonesText($formEntry)) ?></textarea></label>
                <label>Address <input type="text" name="address" maxlength="300" value="<?= $h($formEntry['address'] ?? '') ?>"></label>
                <div class="li-edit-row"><label>Latitude <input type="text" name="lat" inputmode="decimal" value="<?= $h($formEntry['lat'] ?? '') ?>"></label>
                    <label>Longitude <input type="text" name="lon" inputmode="decimal" value="<?= $h($formEntry['lon'] ?? '') ?>"></label></div>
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
                    <?php if ($editing): ?><a href="/admin/local-info.php">Cancel</a><?php endif; ?></p>
            </form>
            <?php if ($editing): ?>
                <form method="post" class="inline-form"><input type="hidden" name="csrf_token" value="<?= $h($_SESSION['csrf_token']) ?>"><input type="hidden" name="entry" value="<?= $h($editing['id']) ?>">
                    <?php if (!empty($editing['local_edit']) && isset($edits['entries'][$editing['id']])): ?><button type="submit" name="action" value="revert_entry"<?= $canWrite ? '' : ' disabled' ?>>Revert to shipped version</button><?php endif; ?>
                    <button type="submit" name="action" value="delete_entry"<?= $canWrite ? '' : ' disabled' ?>>Hide this entry</button></form>
                <p class="muted sit-small">Radio details, guides and tags are kept as shipped; edit them through an exported and re-imported pack.</p>
            <?php endif; ?>
        </section>
        <?php endif; ?>
    </div>
    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
