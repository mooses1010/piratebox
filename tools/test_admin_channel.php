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
t('visitor banner warns', str_contains(piratebox_admin_channel_banner('visitor_wifi'), 'unencrypted'));
t('trusted Ethernet: no banner', piratebox_admin_channel_banner('ethernet', 'trusted') === '');
t('untrusted Ethernet warns', str_contains(piratebox_admin_channel_banner('ethernet', 'untrusted'), 'not one you have marked as trusted'));
t('encrypted: no banner', piratebox_admin_channel_banner('encrypted') === '');
$f = tempnam(sys_get_temp_dir(), 'tr'); file_put_contents($f, "untrusted\n");
t('trust word read', piratebox_admin_uplink_trust($f) === 'untrusted');
file_put_contents($f, "<script>"); t('unknown trust word ignored', piratebox_admin_uplink_trust($f) === null); unlink($f);
foreach (['index', 'fieldsync', 'mesh'] as $p) {
    t("admin/$p.php shows the banner", str_contains((string) file_get_contents(__DIR__ . "/../var/www/html/public/admin/$p.php"), 'piratebox_admin_channel_banner()'));
}
echo "$pass passed, $fail failed\n";
exit($fail ? 1 : 0);
