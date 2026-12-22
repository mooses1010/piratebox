<?php

declare(strict_types=1);

// "Switching off" on the admin page (docs/SAFE-SHUTDOWN.md): how the last run
// ended, from the power events that piratebox_power_journal.py adds at every
// start. Read-only; the website cannot switch PirateBox off.

require_once __DIR__ . '/fieldtools_time.php';

const PIRATEBOX_OFF_REASONS = [
    'battery' => 'the low-battery protection', 'button' => 'the button on the box, held for 4 seconds',
    'panel' => 'the Power menu of the touch panel', 'command' => 'a command (SSH or a maintenance program)',
];

if (!function_exists('piratebox_power_ends')) {
    /**
     * @param ?array $events data/device-history.json "power_events", in order of time
     * @return array{last: ?array, cut: int} the last orderly end, and how many starts since then came without one
     */
    function piratebox_power_ends(?array $events): array
    {
        $last = $auto = null;
        $cut = 0;
        foreach ($events ?? [] as $e) {
            $type = $e['type'] ?? null;
            if (!is_string($type) || !is_int($e['t'] ?? null)) continue;
            if ($type === 'autoshutdown_triggered') $auto = $e;
            elseif ($type === 'previous_boot_orderly') {
                $last = ['start' => $e['t'], 'at' => null, 'reason' => null, 'restart' => false, 'v' => null];
                $cut = 0;
            } elseif ($type === 'previous_boot_unexpected') {
                $cut++;
                $auto = null;
            } elseif ($last !== null && $cut === 0 && $type === 'autoshutdown_completed_orderly') {
                $v = $auto['v'] ?? null;
                $last = ['at' => $auto['t'] ?? null, 'reason' => 'battery', 'v' => is_int($v) || is_float($v) ? (float) $v : null] + $last;
                $auto = null;
            } elseif ($last !== null && $cut === 0 && $last['reason'] === null && preg_match('/^(shutdown|restart)_by_([a-z]+)$/D', $type, $m) && isset(PIRATEBOX_OFF_REASONS[$m[2]])) {
                $last = ['reason' => $m[2], 'restart' => $m[1] === 'restart'] + $last;
            }
        }
        return ['last' => $last, 'cut' => $cut];
    }

    /** One or two sentences in plain words. */
    function piratebox_power_ends_text(array $ends): string
    {
        $l = $ends['last'];
        $date = static fn(int $t): string => piratebox_local_date('j M Y, H:i', $t);
        $text = $l === null ? 'No orderly shutdown is on record.'
            : ($l['restart'] ? 'Last orderly restart: ' : 'Last safe shutdown: ') . ($l['at'] !== null ? $date($l['at']) : 'before the start on ' . $date($l['start']))
                . ', asked for by ' . ($l['reason'] === null ? 'someone or something that was not recorded' : PIRATEBOX_OFF_REASONS[$l['reason']])
                . ($l['v'] !== null ? ' at ' . number_format($l['v'], 2) . ' V' : '') . '.';
        if ($ends['cut'] > 0) {
            $text .= ($l === null ? ' The' : ' Since then the') . ' power went away ' . ($ends['cut'] === 1 ? 'once' : $ends['cut'] . ' times')
                . ' without one: switched off at the UPS, unplugged, or a crash. Software cannot tell which.';
        }
        return $text;
    }
}
