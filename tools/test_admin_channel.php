<?php
// Admin request-channel classification and banner (includes/admin_channel.php).
require __DIR__ . '/../var/www/html/includes/admin_channel.php';
$pass = 0; $fail = 0;
function t($n, $c) { global $pass, $fail; if ($c) { $pass++; } else { $fail++; echo "FAIL: $n\n"; } }
t('phone on visitor Wi-Fi', piratebox_admin_channel(['REMOTE_ADDR' => '10.0.0.23', 'SERVER_ADDR' => '10.0.0.1']) === 'visitor_wifi');
t('request to 10.0.0.1 from elsewhere still counts as visitor side', piratebox_admin_channel(['REMOTE_ADDR' => '172.16.0.5', 'SERVER_ADDR' => '10.0.0.1']) === 'visitor_wifi');
t('home LAN over Ethernet', piratebox_admin_channel(['REMOTE_ADDR' => '192.168.1.50', 'SERVER_ADDR' => '192.168.1.94']) === 'ethernet');
t('IPv6 on Ethernet', piratebox_admin_channel(['REMOTE_ADDR' => '2601:db8::5', 'SERVER_ADDR' => '2601:db8::1']) === 'ethernet');
t('loopback', piratebox_admin_channel(['REMOTE_ADDR' => '127.0.0.1']) === 'local');
t('HTTPS wins on any network', piratebox_admin_channel(['HTTPS' => 'on', 'REMOTE_ADDR' => '10.0.0.23']) === 'encrypted');
t('HTTPS=off is plain', piratebox_admin_channel(['HTTPS' => 'off', 'REMOTE_ADDR' => '10.0.0.23']) === 'visitor_wifi');
t('visitor banner warns', str_contains(piratebox_admin_channel_banner('visitor_wifi'), 'without encryption'));
t('trusted Ethernet: no banner', piratebox_admin_channel_banner('ethernet', 'trusted') === '');
t('untrusted Ethernet warns', str_contains(piratebox_admin_channel_banner('ethernet', 'untrusted'), 'not one you have marked as trusted'));
t('encrypted: no banner', piratebox_admin_channel_banner('encrypted') === '');
$f = tempnam(sys_get_temp_dir(), 'tr');
$st = fn(array $u, int $age = 5) => file_put_contents($f, json_encode(['updated_at' => time() - $age, 'uplink' => $u]));
$st(['carrier' => true, 'trusted' => false]); t('untrusted read from FieldSync status.json', piratebox_admin_uplink_trust($f) === 'untrusted');
$st(['carrier' => true, 'trusted' => true]); t('trusted read', piratebox_admin_uplink_trust($f) === 'trusted');
$st(['carrier' => false, 'trusted' => true]); t('no carrier -> nolink', piratebox_admin_uplink_trust($f) === 'nolink');
$st(['carrier' => true, 'trusted' => false], 999); t('stale status -> unknown', piratebox_admin_uplink_trust($f) === null);
file_put_contents($f, "<script>"); t('garbage -> unknown', piratebox_admin_uplink_trust($f) === null);
t('default path is inside open_basedir', str_contains((string) file_get_contents(__DIR__ . '/../var/www/html/includes/admin_channel.php'), "'/run/piratebox-fieldsync/status.json'"));
file_put_contents($f, json_encode(['installed' => true, 'enforced' => true, 'ca_sha256' => str_repeat('AB:', 31) . 'AB']));
$ti = piratebox_admin_tls_info($f); t('tls info parsed', $ti['installed'] && $ti['enforced'] && strlen((string) $ti['ca_sha256']) === 95);
file_put_contents($f, json_encode(['installed' => true, 'ca_sha256' => '<b>x</b>'])); t('malformed fingerprint dropped', piratebox_admin_tls_info($f)['ca_sha256'] === null);
t('missing info -> not installed', piratebox_admin_tls_info('/nonexistent') === ['installed' => false]);
unlink($f);
$src = (string) file_get_contents(__DIR__ . '/../var/www/html/includes/admin_channel.php');
t('admin session: own cookie name, path /admin/, HttpOnly, SameSite Strict', str_contains($src, "'path' => '/admin/'") && str_contains($src, "'httponly' => true") && str_contains($src, "'samesite' => 'Strict'"));
t('admin session: Secure when HTTPS', str_contains($src, "'secure' => \$secure"));
t('admin pages refuse framing', str_contains($src, "frame-ancestors 'none'") && str_contains($src, 'X-Frame-Options: DENY'));
foreach (['index', 'fieldsync', 'mesh'] as $p) {
    $ps = (string) file_get_contents(__DIR__ . "/../var/www/html/public/admin/$p.php");
    t("admin/$p.php starts the admin session (no bare session_start)", str_contains($ps, 'piratebox_admin_session_start();') && !preg_match('/^session_start\(\);/m', $ps));
}
t('mesh operator gate accepts HTTPS from Wi-Fi', str_contains((string) file_get_contents(__DIR__ . '/../var/www/html/includes/mesh.php'), "piratebox_admin_channel() === 'encrypted'"));
foreach (['index', 'fieldsync', 'mesh'] as $p) {
    t("admin/$p.php shows the banner", str_contains((string) file_get_contents(__DIR__ . "/../var/www/html/public/admin/$p.php"), 'piratebox_admin_channel_banner()'));
}
// TLS maintenance notes (2026-12-05)
$tlsI = ['installed' => true, 'server_not_after' => 'Feb 12 06:01:48 2029 GMT', 'server_san' => 'DNS:piratebox,DNS:piratebox.local,IPAddress:10.0.0.1,IPAddress:192.168.1.94'];
$n0 = strtotime('2026-12-05 12:00 UTC');
t('notes: nothing due', piratebox_admin_tls_notes($tlsI, $n0, '192.168.1.94') === []);
t('notes: visitor address is in the SAN', piratebox_admin_tls_notes($tlsI, $n0, '10.0.0.1') === []);
t('notes: loopback ignored', piratebox_admin_tls_notes($tlsI, $n0, '127.0.0.1') === []);
t('notes: changed home address flagged', count(piratebox_admin_tls_notes($tlsI, $n0, '192.168.1.95')) === 1);
t('notes: 192.168.1.9 is not a prefix match of .94', count(piratebox_admin_tls_notes($tlsI, $n0, '192.168.1.9')) === 1);
t('notes: public address not flagged', piratebox_admin_tls_notes($tlsI, $n0, '8.8.8.8') === []);
t('notes: renewal due inside 60 days', str_contains(implode('', piratebox_admin_tls_notes($tlsI, strtotime('2029-01-01 UTC'), '10.0.0.1')), 'expires in 42 day'));
t('notes: expired', str_contains(implode('', piratebox_admin_tls_notes($tlsI, strtotime('2029-03-01 UTC'), '10.0.0.1')), 'EXPIRED'));
t('notes: not installed -> none', piratebox_admin_tls_notes(['installed' => false], $n0, '1.2.3.4') === []);
$cert = (string) file_get_contents(__DIR__ . '/../var/www/html/public/admin-cert/index.php');
t('cert page: HTTP opt-in cookie scoped to /admin/, httponly', str_contains($cert, "'path' => '/admin/', 'httponly' => true"));
t('cert page: trust check fetch omits credentials', str_contains($cert, "credentials: 'omit'"));
t('cert page: Host header is validated before use in links', str_contains($cert, "preg_match('/^[A-Za-z0-9.\\-]{1,253}$/'"));
echo "$pass passed, $fail failed\n";
exit($fail ? 1 : 0);
