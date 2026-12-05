<?php
declare(strict_types=1);
// Wi-Fi uplink: the web side of piratebox_uplink.py (2026-12-05,
// docs/WIRELESS-UPLINK-DESIGN.md §3). PHP cannot run programs on this box
// (disable_functions includes proc_open), so a request is one small JSON
// file dropped into /run/piratebox-uplink/inbox (tmpfs - RAM, never the
// SD card); systemd's piratebox-uplink.path starts the root helper, which
// deletes the request before acting and answers in out/<id>.json.
// Nothing here is installed or reachable until the operator enables the
// feature (setup step in the design doc).

function piratebox_uplink_run_dir(): string
{
    $t = getenv('PIRATEBOX_UPLINK_TEST_RUN');
    return is_string($t) && $t !== '' ? $t : '/run/piratebox-uplink';
}

function piratebox_uplink_available(): bool
{
    $d = piratebox_uplink_run_dir();
    return @is_dir("$d/inbox") && @is_dir("$d/out");
}

/**
 * Send one request and wait up to $waitS seconds for the answer.
 * @return array{ok:bool,error?:string} plus the helper's fields
 */
function piratebox_uplink_request(string $verb, array $req = [], float $waitS = 20.0): array
{
    if (!in_array($verb, ['status', 'scan', 'list', 'add', 'up', 'down', 'forget'], true)) {
        return ['ok' => false, 'error' => 'unknown action'];
    }
    if (!piratebox_uplink_available()) {
        return ['ok' => false, 'error' => 'not_installed'];
    }
    $d = piratebox_uplink_run_dir();
    $id = bin2hex(random_bytes(8));
    $payload = json_encode(['verb' => $verb, 'req' => (object) $req, 'at' => time()]);
    $tmp = "$d/inbox/.$id.tmp";
    $old = umask(0077);
    $ok = @file_put_contents($tmp, $payload) === strlen((string) $payload) && @rename($tmp, "$d/inbox/$id.json");
    umask($old);
    if (!$ok) {
        @unlink($tmp);
        return ['ok' => false, 'error' => 'could not hand the request to the helper'];
    }
    $answer = "$d/out/$id.json";
    $deadline = microtime(true) + $waitS;
    while (microtime(true) < $deadline) {
        clearstatcache(true, $answer);
        if (is_file($answer)) {
            $a = json_decode((string) @file_get_contents($answer), true);
            if (is_array($a) && isset($a['ok'])) {
                return $a;
            }
        }
        usleep(250000);
    }
    return ['ok' => false, 'error' => 'timeout'];
}

/** Plain-language reason a request did not work. */
function piratebox_uplink_error_text(string $err): string
{
    return [
        'not_installed' => 'The Wi-Fi uplink is not installed on this PirateBox yet (docs/WIRELESS-UPLINK-DESIGN.md §8).',
        'timeout' => 'No answer from the Wi-Fi uplink helper yet - it may still be working. Reload in a few seconds.',
    ][$err] ?? $err;
}
