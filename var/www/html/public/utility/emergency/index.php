<?php
declare(strict_types=1);
session_start();

// Emergency / Outage Reference (Stage 3). Deliberately does NOT read
// piratebox_get_mode() - this page's content is identical in Normal and
// Emergency Mode by design (see docs/OPERATIONAL-DECISIONS.md).
//
// Reuses the exact same CSS classes and JS filter element IDs (#radioSearch,
// #radioChips, .radio-entry, .radio-chip, etc.) that Stage 2's Radio
// Reference introduced. This is a deliberate reuse of one shared
// "searchable reference list" UI component across every Utility Library
// section, not a copy/paste mistake - see OPERATIONAL-DECISIONS.md for the
// naming rationale. Because each page is loaded independently, reusing the
// same element IDs across different pages is safe and requires zero changes
// to the already-tested scripts.js filter logic.

require_once __DIR__ . '/../../../includes/content_profile.php';
require_once __DIR__ . '/../../../includes/library_links.php';

$DATA_DIR = __DIR__ . '/../../../data/utility/emergency';
// Cross-link to the Document Library - metadata-driven, see includes/library_links.php.
$libraryEntries = piratebox_get_library_entries_for_page('/utility/emergency/');
$libraryLinksHtml = piratebox_render_library_links_html($libraryEntries);
$libraryCount = count($libraryEntries);

// Page order (2026-12-06 redesign): act-now instructions, local numbers,
// quick situation tiles, search, guidance - source documents last.
require_once __DIR__ . '/../../../includes/local_info.php';
$emNumber = '911';
$emLocal = [];
$lp = piratebox_local_load();
if ($lp) {
    foreach (piratebox_local_select($lp, 'essential') as $e) {
        foreach ($e['phones'] ?? [] as $p) {
            if ($p['type'] !== 'emergency' || preg_replace('/\D/', '', $p['number']) === '911' || count($emLocal) >= 4) continue;
            $emLocal[] = ['n' => $p['number'], 'what' => preg_replace('/\s*\(.*$/', '', $e['title']), 'label' => (string) ($p['label'] ?? '')];
        }
    }
}
$quick = [
    ['Power outage', '#power-outage', '&#128268;'], ['Earthquake', '#earthquake', '&#127755;'],
    ['Wildfire & smoke', '#wildfire-smoke', '&#128293;'], ['Winter storm & cold', '#extreme-cold', '&#10052;'],
    ['Flooding', '#flood', '&#127754;'], ['Extreme heat', '#extreme-heat', '&#9728;'],
    ['Unsafe water', '#water-storage-safety', '&#128167;'], ['Medical emergency', '/utility/firstaid/', '&#9877;'],
    ['Phones & internet down', '#communications-outage', '&#128225;'], ['Evacuation', '#evacuation', '&#128664;'],
];

function ref_load_json(string $path): array
{
    $raw = @file_get_contents($path);
    if ($raw === false) return [];
    $decoded = json_decode($raw, true);
    return is_array($decoded) ? $decoded : [];
}

$topics = ref_load_json($DATA_DIR . '/topics.json');
$sources = ref_load_json($DATA_DIR . '/sources.json');

$groupLabels = [
    'hazards'   => 'Severe Weather & Hazards',
    'utilities' => 'Power, Utilities & Home Safety',
    'essentials'=> 'Water, Food & Sanitation',
    'planning'  => 'Planning & Communication',
    'pets'      => 'Pets',
];

$groups = [];
foreach ($groupLabels as $key => $label) $groups[$key] = [];
foreach ($topics as $t) {
    if (isset($groups[$t['category']])) $groups[$t['category']][] = $t;
}

// Stage 31 (content profiles): reorder each section's topics to surface
// the active deployment profile's most-relevant ones first - a display
// priority hint only, never a filter (every topic from every section
// still renders below, in every profile; see includes/content_profile.php).
$contentProfile = piratebox_get_content_profile();
foreach ($groups as $key => $groupTopics) {
    $groups[$key] = piratebox_apply_content_profile_order($groupTopics, $contentProfile);
}

function ref_search_blob(array $fields): string
{
    $parts = [];
    foreach ($fields as $f) {
        if (is_array($f)) $parts[] = implode(' ', $f);
        elseif ($f !== null) $parts[] = (string) $f;
    }
    return htmlspecialchars(strtolower(implode(' ', $parts)));
}

function ref_source_line(array $sources, ?string $sourceId, ?string $secondaryId, ?string $confidence, ?string $note): string
{
    $bits = [];
    if ($sourceId !== null && isset($sources[$sourceId])) {
        $s = $sources[$sourceId];
        $name = htmlspecialchars($s['name']);
        if (!empty($s['url'])) {
            $bits[] = '<a href="' . htmlspecialchars($s['url']) . '" target="_blank" rel="noopener">' . $name . '</a>';
        } else {
            $bits[] = $name;
        }
        if (!empty($s['retrieved'])) $bits[0] .= ' (retrieved ' . htmlspecialchars($s['retrieved']) . ')';
    }
    if ($secondaryId !== null && isset($sources[$secondaryId])) {
        $bits[] = 'plus ' . htmlspecialchars($sources[$secondaryId]['name']);
    }
    $out = 'Source: ' . implode('; ', $bits ?: ['unspecified']);
    if ($confidence !== null) {
        $out .= ' &mdash; confidence: <span class="radio-confidence confidence-' . htmlspecialchars($confidence) . '">' . htmlspecialchars($confidence) . '</span>';
    }
    if (!empty($note)) $out .= '<br>' . htmlspecialchars($note);
    return $out;
}
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Emergency Reference</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../../includes/navbar.php'; ?>

    <div class="radio-page">
        <h1>Emergency / Outage Reference</h1>
        <p class="utility-breadcrumb"><a href="/utility/">&larr; Utility Library</a></p>

        <section class="em-now" aria-labelledby="em-now-h">
            <h2 id="em-now-h">If someone is in danger right now</h2>
            <a class="em-911" href="tel:<?= htmlspecialchars($emNumber) ?>"><span class="em-911-num">Call <?= htmlspecialchars($emNumber) ?></span><span class="em-911-what">Fire &middot; medical emergency &middot; crime in progress &middot; danger to life</span></a>
            <ul class="em-now-list">
                <li><strong>Call <?= htmlspecialchars($emNumber) ?></strong> for fire, a medical emergency, a crime in progress or anyone in immediate danger. If a voice call will not go through, try texting <?= htmlspecialchars($emNumber) ?> where text-to-911 is available, or ask someone else to call.</li>
                <li><strong>Get away from the hazard first:</strong> smoke, gas smell, rising water, downed power lines. Then call.</li>
                <li><strong>Follow official instructions.</strong> Evacuation orders and instructions from emergency responders come first; this page helps you act quickly, it does not replace them.</li>
            </ul>
            <?php if ($emLocal): ?>
                <p class="em-now-sub" id="em-now-sub">Crisis and other urgent lines &mdash; not a replacement for <?= htmlspecialchars($emNumber) ?> when someone is in danger:</p>
                <ul class="em-now-local" aria-labelledby="em-now-sub" data-count="<?= count($emLocal) ?>">
                    <?php foreach ($emLocal as $c): ?><li><a href="<?= htmlspecialchars(piratebox_local_tel($c['n'])) ?>"><span class="em-num"><?= htmlspecialchars($c['n']) ?></span><span class="em-what"><?= htmlspecialchars($c['what']) ?></span><?php if ($c['label'] !== '' && stripos($c['what'], $c['label']) === false): ?><span class="em-label"><?= htmlspecialchars($c['label']) ?></span><?php endif; ?></a></li><?php endforeach; ?>
                </ul>
            <?php endif; ?>
            <p class="em-now-links">
                <a class="button-link" href="/utility/local/#li-dial-h">Local emergency &amp; help numbers</a>
                <a href="/situation/">Situation Room</a> <span class="muted">(last-synchronized alerts and weather - check their age)</span>
                &middot; <a href="/utility/firstaid/">First Aid</a>
                &middot; <a href="#international-emergency-numbers">Outside North America?</a>
            </p>
        </section>

        <nav class="em-quick" aria-label="Common situations">
            <h2>What's happening?</h2>
            <ul class="em-quick-grid">
                <?php foreach ($quick as [$label, $href, $icon]): ?>
                    <li><a class="em-quick-tile" href="<?= htmlspecialchars($href) ?>"><span class="em-quick-icon" aria-hidden="true"><?= $icon ?></span><span><?= htmlspecialchars($label) ?></span></a></li>
                <?php endforeach; ?>
            </ul>
        </nav>

        <p class="muted sit-small">Everything on this page is static reference information stored on PirateBox and works with no internet. It is general guidance, not a live alert: for current conditions see the Situation Room, which shows when its information was last synchronized.</p>

        <?php if ($contentProfile !== 'general_community'): ?>
            <p class="muted">Showing <strong><?= htmlspecialchars(PIRATEBOX_CONTENT_PROFILES[$contentProfile]) ?></strong>-prioritized order, set by this device's operator - every topic below is still shown, just reordered within its section to surface what's most relevant first.</p>
        <?php endif; ?>

        <div class="radio-search-bar">
            <input type="search" id="radioSearch" placeholder="Search: flood, generator, water, hypothermia, evacuation..." aria-label="Search emergency reference">
            <div class="radio-chip-row" id="radioChips" role="group" aria-label="Filter by category">
                <button type="button" class="radio-chip active" data-group="all">All</button>
                <?php foreach ($groupLabels as $key => $label): ?>
                    <button type="button" class="radio-chip" data-group="<?= htmlspecialchars($key) ?>"><?= htmlspecialchars($label) ?></button>
                <?php endforeach; ?>
            </div>
        </div>

        <p class="radio-no-results" id="radioNoResults" hidden>No matches. Try a different search term or choose "All".</p>

        <div id="radioResults">
            <?php foreach ($groupLabels as $groupKey => $groupLabel): ?>
                <?php if (empty($groups[$groupKey])) continue; ?>
                <section class="radio-group" data-group-section="<?= htmlspecialchars($groupKey) ?>">
                    <h2 class="radio-group-heading"><?= htmlspecialchars($groupLabel) ?></h2>
                    <?php foreach ($groups[$groupKey] as $t): ?>
                        <?php $search = ref_search_blob([$t['title'], $t['summary'], $t['keywords'] ?? [], $t['category']]); ?>
                        <details class="radio-entry" id="<?= htmlspecialchars($t['id']) ?>" data-group="<?= htmlspecialchars($groupKey) ?>" data-search="<?= $search ?>">
                            <summary>
                                <span class="radio-entry-name"><?= htmlspecialchars($t['title']) ?></span>
                                <span class="em-entry-summary"><?= htmlspecialchars($t['summary']) ?></span>
                            </summary>
                            <div class="radio-entry-detail">
                                <?php if (!empty($t['quick_actions'])): ?>
                                    <ul class="ref-quick-actions">
                                        <?php foreach ($t['quick_actions'] as $qa): ?>
                                            <li><?= htmlspecialchars($qa) ?></li>
                                        <?php endforeach; ?>
                                    </ul>
                                <?php endif; ?>
                                <?php if (!empty($t['table'])): ?>
                                    <?php if (!empty($t['table_caption'])): ?><p><strong><?= htmlspecialchars($t['table_caption']) ?></strong></p><?php endif; ?>
                                    <div class="table-wrapper">
                                        <table class="radio-channel-table">
                                            <?php
                                            $tCols = [];
                                            foreach ($t['table'] as $row) {
                                                foreach (array_keys($row) as $k) {
                                                    if (!in_array($k, $tCols, true)) $tCols[] = $k;
                                                }
                                            }
                                            ?>
                                            <thead>
                                                <tr><?php foreach ($tCols as $c): ?><th><?= htmlspecialchars(ucfirst(str_replace('_', ' ', $c))) ?></th><?php endforeach; ?></tr>
                                            </thead>
                                            <tbody>
                                                <?php foreach ($t['table'] as $row): ?>
                                                    <tr>
                                                        <?php foreach ($tCols as $c): ?><td><?= htmlspecialchars((string) ($row[$c] ?? '')) ?></td><?php endforeach; ?>
                                                    </tr>
                                                <?php endforeach; ?>
                                            </tbody>
                                        </table>
                                    </div>
                                <?php endif; ?>
                                <?php if ($t['id'] === 'ten-essentials'): ?>
                                    <p><a href="/utility/outdoor/">Knots &amp; hitches for basic field utility</a> - useful for the repair-kit/shelter items on this checklist.</p>
                                <?php endif; ?>
                                <?php if ($t['id'] === 'ground-to-air-signals'): ?>
                                    <div class="radio-spectrum-wrap">
                                        <?php require __DIR__ . '/ground-to-air-signals.svg.php'; ?>
                                    </div>
                                    <p class="radio-spectrum-caption">Standardized ICAO/FAA ground-to-air visual signal code, publicly documented and internationally recognized (not owned by any single organization) - build each symbol at least 8 feet across from any available material (rocks, logs, tarps, footprints in snow/sand) so it reads clearly from the air. PirateBox-authored diagram of this public standard.</p>
                                <?php endif; ?>
                                <?php if (!empty($t['diagram'])): ?>
                                    <div class="doc-figure-gallery">
                                        <figure class="doc-figure" style="max-width:480px;">
                                            <img src="/utility/emergency/images/<?= rawurlencode($t['diagram']['image']) ?>" alt="<?= htmlspecialchars($t['diagram']['alt']) ?>" loading="lazy">
                                            <figcaption><?= htmlspecialchars($t['diagram']['caption']) ?><span class="doc-figure-source"><?= $t['diagram']['source_line'] ?></span></figcaption>
                                        </figure>
                                    </div>
                                <?php endif; ?>
                                <?php if (!empty($t['more_info'])): ?>
                                    <p><?= htmlspecialchars($t['more_info']) ?></p>
                                <?php endif; ?>
                                <?php
                                // Metadata-driven Document Library cross-link, per-topic (not
                                // page-level) - see includes/library_links.php. Only topics a
                                // catalog entry actually names get a box.
                                echo piratebox_render_library_links_html(piratebox_get_library_entries_for_page('/utility/emergency/#' . $t['id']));
                                ?>
                                <p class="radio-entry-source"><?= ref_source_line($sources, $t['source_id'] ?? null, $t['secondary_source_id'] ?? null, $t['confidence'] ?? null, $t['source_note'] ?? null) ?></p>
                            </div>
                        </details>
                    <?php endforeach; ?>
                </section>
            <?php endforeach; ?>
        </div>

        <?php if ($libraryLinksHtml !== ''): ?>
            <details class="em-sources" id="sources">
                <summary>Original source documents (<?= (int) $libraryCount ?>) - full official guides stored offline, with provenance</summary>
                <?= $libraryLinksHtml ?>
            </details>
        <?php endif; ?>

        <div class="hero-actions">
            <a href="/utility/">Utility Library</a>
            <a href="/utility/firstaid/">First Aid</a>
            <a href="/utility/local/">Local Information</a>
            <a href="/utility/search/">Search</a>
            <a href="/utility/download/">Take This With You</a>
        </div>
    </div>

    <?php require_once __DIR__ . '/../../../includes/footer.php'; ?>
</body>

</html>
