<?php

declare(strict_types=1);

// "Switching off" on the admin page (docs/SAFE-SHUTDOWN.md). php tools/test_power_off_web.php

// The note shows the device's zone (piratebox_local_date); the expected texts
// below are in UTC, so pin it the way php.ini would, independent of this box.
if (get_cfg_var('date.timezone') !== 'UTC') {
    passthru(escapeshellarg(PHP_BINARY) . ' -d date.timezone=UTC ' . escapeshellarg(__FILE__), $rc);
    exit($rc);
}
date_default_timezone_set('UTC');
require __DIR__ . '/../var/www/html/includes/power_off.php';
$bad = $n = 0;
$ok = static function (string $what, bool $good) use (&$bad, &$n): void {
    $n++;
    if (!$good) { $bad++; echo "FAIL $what\n"; }
};
$text = static fn(?array $e): string => piratebox_power_ends_text(piratebox_power_ends($e));
$e = static fn(int $t, string $type, array $more = []): array => ['t' => $t, 'type' => $type] + $more;

$ok('nothing known', $text(null) === 'No orderly shutdown is on record.' && $text([]) === $text(null));
$ok('odd entries', $text([[], ['t' => 'x', 'type' => 'previous_boot_orderly'], ['t' => 5], ['t' => 5, 'type' => 7]]) === $text(null));
$auto = [$e(1000, 'autoshutdown_triggered', ['v' => 3.396]), $e(4000, 'previous_boot_orderly'), $e(4000, 'autoshutdown_completed_orderly')];
$ok('low battery, with time and voltage', $text($auto) === 'Last safe shutdown: 1 Jan 1970, 00:16, asked for by the low-battery protection at 3.40 V.');
$ok('cut since', str_contains($text([...$auto, $e(5000, 'previous_boot_unexpected'), $e(6000, 'previous_boot_unexpected')]), 'went away 2 times without one'));
$ok('button', $text([...$auto, $e(90000, 'previous_boot_orderly'), $e(90000, 'shutdown_by_button')]) === 'Last safe shutdown: before the start on 2 Jan 1970, 01:00, asked for by the button on the box, held for 4 seconds.');
$ok('panel', str_contains($text([$e(1, 'previous_boot_orderly'), $e(1, 'shutdown_by_panel')]), 'touch panel'));
$ok('restart', str_starts_with($text([$e(1, 'previous_boot_orderly'), $e(1, 'restart_by_command')]), 'Last orderly restart'));
$ok('not recorded, as before this version', str_contains($text([$e(1, 'previous_boot_orderly')]), 'not recorded'));
$ok('an old trigger belongs to the cut run', str_contains($text([$e(1, 'autoshutdown_triggered', ['v' => 3.2]), $e(2, 'previous_boot_unexpected'), $e(3, 'previous_boot_orderly')]), 'not recorded'));
$ok('unknown reason', str_contains($text([$e(1, 'previous_boot_orderly'), $e(1, 'shutdown_by_cat')]), 'not recorded'));
$page = (string) file_get_contents(__DIR__ . '/../var/www/html/public/admin/index.php');
$part = substr($page, (int) strpos($page, 'id="switching-off"'), 5000);
$part = substr($part, 0, (int) strpos($part, '$versionLine'));
$ok('the page has the section, with the state of knowledge marked', substr_count($part, 'section-tag') >= 6 && str_contains($part, 'estimate') && str_contains($part, 'not verified'));
$ok('nothing to press', !preg_match('/<(form|button|input)/', $part));
echo ($n - $bad) . " passed, $bad failed\n";
exit($bad ? 1 : 0);
