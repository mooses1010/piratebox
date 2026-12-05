<?php
declare(strict_types=1);
session_start();
// Themes page (2026-12-04, docs/THEME-SYSTEM-DESIGN.md): every theme,
// grouped, with a live preview built from that theme's own tokens in
// assets/styles.css (includes/theme.php piratebox_theme_tokens()). The
// "Use this theme" buttons drive the navbar's own <select>, so applying
// and saving a theme still has exactly one code path (assets/scripts.js).
require_once __DIR__ . '/../includes/mode.php';
require_once __DIR__ . '/../includes/device_id.php';
require_once __DIR__ . '/../includes/i18n.php';
require_once __DIR__ . '/../includes/theme.php';
$piratebox_mode = piratebox_get_mode();
$piratebox_device_id = piratebox_get_device_id();
$piratebox_locale = piratebox_get_locale();
?>
<!doctype html>
<html lang="<?= htmlspecialchars($piratebox_locale) ?>"<?php require_once __DIR__ . '/../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - <?= htmlspecialchars(piratebox_t('themes.title')) ?></title>
    <link rel="stylesheet" href="assets/styles.css">
    <script src="assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../includes/navbar.php'; ?>

    <div class="theme-gallery">
        <h1><?= htmlspecialchars(piratebox_t('themes.title')) ?></h1>
        <p><?= htmlspecialchars(piratebox_t('themes.intro')) ?></p>
        <noscript><p class="help-note"><?= htmlspecialchars(piratebox_t('themes.nojs')) ?></p></noscript>

        <div class="theme-motion help-note">
            <p><button type="button" id="motionToggle" aria-pressed="true"
                    data-label-on="<?= htmlspecialchars(piratebox_t('themes.motion_on')) ?>"
                    data-label-off="<?= htmlspecialchars(piratebox_t('themes.motion_off')) ?>"><?= htmlspecialchars(piratebox_t('themes.motion_on')) ?></button></p>
            <p class="muted"><?= htmlspecialchars(piratebox_t('themes.motion_note')) ?></p>
        </div>

        <?php foreach (PIRATEBOX_THEME_GROUPS as $group => $ids): ?>
            <h2 class="theme-group-heading"><?= htmlspecialchars(piratebox_t('theme.group.' . $group)) ?></h2>
            <div class="theme-grid">
                <?php foreach ($ids as $id): ?>
                    <?php $name = piratebox_t('theme.' . $id); ?>
                    <section class="theme-card" data-theme-card="<?= htmlspecialchars($id) ?>" aria-current="false" aria-labelledby="theme-name-<?= htmlspecialchars($id) ?>">
                        <div class="theme-preview" style="<?= htmlspecialchars(piratebox_theme_preview_style($id)) ?>" aria-hidden="true">
                            <div class="tp-bar"><span>PirateBox</span><span class="tp-dot"></span></div>
                            <div class="tp-panel">
                                <strong><?= htmlspecialchars($name) ?></strong>
                                <div class="tp-muted">Offline file sharing &middot; 3 connected</div>
                                <span class="tp-btn">Files</span>
                            </div>
                            <div class="tp-swatches">
                                <span style="background:var(--accent)"></span>
                                <span style="background:var(--color-success)"></span>
                                <span style="background:var(--color-warning)"></span>
                                <span style="background:var(--color-danger)"></span>
                            </div>
                        </div>
                        <h3 id="theme-name-<?= htmlspecialchars($id) ?>"><?= htmlspecialchars($name) ?></h3>
                        <p><?= htmlspecialchars(piratebox_t('theme.desc.' . $id)) ?></p>
                        <button type="button" data-theme-use="<?= htmlspecialchars($id) ?>"><?= htmlspecialchars(piratebox_t('themes.use')) ?></button>
                    </section>
                <?php endforeach; ?>
            </div>
        <?php endforeach; ?>
    </div>

    <?php require_once __DIR__ . '/../includes/footer.php'; ?>
</body>

</html>
