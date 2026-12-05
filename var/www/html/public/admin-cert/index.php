<?php
declare(strict_types=1);
// Admin certificate enrolment (2026-12-04, docs/SECURE-ADMIN-DESIGN.md §7).
//
// Public on purpose and only useful to the operator: ordinary visitors
// never need it. It explains how to install PirateBox's own certificate
// authority on the operator's devices so https://10.0.0.1/admin/ is
// trusted. The fingerprint printed here arrives over plain HTTP and could
// be forged by anyone on the network - so the page always tells the
// reader to compare against the OLED or an SSH session, never to trust
// this page's copy.
require_once __DIR__ . '/../../includes/config.php';
require_once __DIR__ . '/../../includes/admin_channel.php';
$h = static fn($s) => htmlspecialchars((string) $s, ENT_QUOTES);
$tls = piratebox_admin_tls_info();
$fp = (string) ($tls['ca_sha256'] ?? '');
header('Cache-Control: no-store');
// 2026-12-05 HTTP guard (SECURE-ADMIN-DESIGN.md §10): nginx sends a first
// plain-HTTP visit to /admin/ here. "Continue over HTTP" is a deliberate
// choice, remembered for 12 h by a cookie scoped to /admin/ (it carries
// no secret - it only skips this page). GET is fine: it changes nothing
// but that cookie.
if (($_GET['http'] ?? '') === '1') {
    setcookie('pb_admin_http', '1', ['expires' => time() + 12 * 3600, 'path' => '/admin/', 'httponly' => true, 'samesite' => 'Lax']);
    header('Location: /admin/', true, 302);
    exit;
}
$fromGuard = ($_GET['from'] ?? '') === 'http-admin';
$hostForHttps = preg_match('/^[A-Za-z0-9.\-]{1,253}$/', (string) ($_SERVER['HTTP_HOST'] ?? '')) ? (string) $_SERVER['HTTP_HOST'] : '10.0.0.1';
$httpsAdmin = 'https://' . $hostForHttps . '/admin/';
?>
<!DOCTYPE html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Admin certificate - PirateBox</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>
<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>
    <main class="container admin-cert">
        <h1>PirateBox admin certificate</h1>
        <p class="muted">For the PirateBox <strong>operator</strong> only. Visitors never need this: everything public on PirateBox works without it.</p>
        <?php if ($fromGuard && $tls['installed']): ?>
        <section class="admin-cert-guard" aria-labelledby="guard-h">
            <h2 id="guard-h">Open admin securely</h2>
            <p>You opened the admin page over plain HTTP. The admin password would be sent <strong>unencrypted</strong> over this network.</p>
            <p class="admin-cert-trust" data-tls-check="<?= $h('https://' . $hostForHttps . '/tls-check') ?>" aria-live="polite">Checking whether this device trusts PirateBox's certificate&hellip;</p>
            <p><a class="maplib-btn" href="<?= $h($httpsAdmin) ?>">Open HTTPS admin</a>
               <a class="maplib-btn maplib-btn-secondary" href="?http=1" rel="nofollow">Continue over HTTP (unencrypted)</a></p>
            <p class="muted">Not set up yet on this device? Follow the steps below once. HTTP admin keeps working until the operator turns on HTTPS-only.</p>
        </section>
        <?php endif; ?>
        <?php if (!$tls['installed']): ?>
            <p><strong>HTTPS administration is not set up on this PirateBox yet.</strong></p>
        <?php else: ?>
            <h2>1. Download</h2>
            <p><a class="maplib-btn" href="/piratebox-admin-ca.crt" download>Download piratebox-admin-ca.crt</a></p>

            <h2>2. Check the fingerprint - do not skip</h2>
            <p>Look at PirateBox's small display: while enrolment is open it shows an <strong>ADMIN CERT</strong> page with 64 characters in four rows. Over SSH, <code>./setup_piratebox_admin_tls.sh status</code> shows the same. When your device shows the certificate's <strong>SHA-256 fingerprint</strong>, every character must match. If it does not, someone may be tampering with this network: do not install it.</p>
            <p class="muted">This page's copy (sent unencrypted, so it proves nothing on its own):<br><code style="word-break:break-all;"><?= $h($fp) ?></code></p>

            <h2>3. Install it</h2>
            <details><summary><strong>Android</strong> (Chrome)</summary>
                <p>Settings &rarr; Security &amp; privacy &rarr; More security settings &rarr; Encryption &amp; credentials &rarr; Install a certificate &rarr; <em>CA certificate</em> &rarr; pick the downloaded file &rarr; accept the warning. (Menu names vary by maker; search Settings for "CA certificate".) Chrome trusts it; some other apps deliberately do not, which does not matter here.</p></details>
            <details><summary><strong>iPhone / iPad</strong> (Safari)</summary>
                <p>Open the download link in Safari &rarr; Allow &rarr; Settings &rarr; <em>Profile Downloaded</em> &rarr; Install. Then <strong>also</strong>: Settings &rarr; General &rarr; About &rarr; Certificate Trust Settings &rarr; turn on "PirateBox Admin CA". The fingerprint is under Settings &rarr; General &rarr; VPN &amp; Device Management &rarr; the profile &rarr; More Details.</p></details>
            <details><summary><strong>Windows</strong></summary>
                <p>Double-click the file &rarr; Details tab shows the SHA-256 fingerprint ("Thumbprint" is SHA-1 - use the SHA-256 field) &rarr; General &rarr; Install Certificate &rarr; Current User &rarr; "Place all certificates in the following store" &rarr; <em>Trusted Root Certification Authorities</em> &rarr; Finish. Restart the browser. (Firefox keeps its own list: Settings &rarr; Privacy &amp; Security &rarr; Certificates &rarr; View &rarr; Authorities &rarr; Import, tick "identify websites".)</p></details>
            <details><summary><strong>macOS</strong></summary>
                <p>Double-click the file &rarr; Keychain Access adds it to the <em>login</em> keychain &rarr; double-click "PirateBox Admin CA" &rarr; Trust &rarr; "When using this certificate: Always Trust". The SHA-256 fingerprint is at the bottom of that window.</p></details>
            <details><summary><strong>Linux</strong></summary>
                <p>Chrome/Chromium: Settings &rarr; Privacy and security &rarr; Security &rarr; Manage certificates &rarr; Authorities &rarr; Import. Firefox: as on Windows. System-wide (Debian/Ubuntu): copy to <code>/usr/local/share/ca-certificates/</code> and run <code>sudo update-ca-certificates</code>.</p></details>

            <h2>4. Use it</h2>
            <p class="admin-cert-trust" data-tls-check="<?= $h('https://' . $hostForHttps . '/tls-check') ?>" aria-live="polite"><?= $fromGuard ? '' : 'Checking whether this device trusts PirateBox\'s certificate&hellip;' ?></p>
            <p>Open <a href="https://10.0.0.1/admin/">https://10.0.0.1/admin/</a> on PirateBox Wi-Fi, or <code>https://piratebox.local/admin/</code> on your home network. No warning should appear. If one does, stop and re-check the fingerprint.</p>

            <h2>Why this is safe to install</h2>
            <p class="muted">This certificate authority was created on this PirateBox and is limited by a built-in rule ("name constraints") to the names <code>piratebox</code> and <code>piratebox.local</code> and private network addresses. Even if its key were ever stolen, it could not be used to impersonate any internet website to your device. Its private key never leaves PirateBox and the web server cannot read it. Remove it from your device whenever you like.</p>
        <?php endif; ?>
    </main>
    <script>
    // Password-free trust check (2026-12-05): fetch() over HTTPS cannot
    // click through a certificate warning, so success means this browser
    // already trusts the PirateBox CA. Nothing is sent but the request.
    (function () {
        var els = document.querySelectorAll('.admin-cert-trust[data-tls-check]');
        if (!els.length || !window.fetch) { return; }
        var url = els[0].getAttribute('data-tls-check');
        var say = function (ok, text) {
            for (var i = 0; i < els.length; i++) {
                els[i].textContent = text;
                els[i].className = 'admin-cert-trust ' + (ok ? 'status-ok' : 'status-bad');
            }
        };
        var ctl = window.AbortController ? new AbortController() : null;
        var timer = setTimeout(function () { if (ctl) { ctl.abort(); } }, 6000);
        fetch(url, { cache: 'no-store', credentials: 'omit', signal: ctl ? ctl.signal : undefined })
            .then(function (r) { return r.text(); })
            .then(function (t) {
                clearTimeout(timer);
                if (t.indexOf('piratebox-admin-tls-ok') === 0) {
                    say(true, 'This device trusts PirateBox\'s admin certificate - HTTPS admin will open without a warning.');
                } else {
                    say(false, 'Unexpected answer from the HTTPS check - re-check the fingerprint before entering a password.');
                }
            })
            .catch(function () {
                clearTimeout(timer);
                say(false, 'This device does not trust PirateBox\'s certificate yet (or HTTPS is not reachable). Install it with the steps on this page.');
            });
    })();
    </script>
</body>
</html>
