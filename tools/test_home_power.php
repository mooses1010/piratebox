<?php

declare(strict_types=1);

// Deterministic tests for includes/home_power.php - the homepage power
// indicator (2026-12-03). Every state the indicator can show, plus the
// honesty rules: no volts/amps/watts, "~" + "about" on the estimate,
// idle never shown as external/full while calibration is unverified,
// stale/unavailable data never shown as current, runtime hidden until
// explicitly enabled. Also static checks on index.php / scripts.js /
// styles.css wiring. Dependency-free, matching tools/test_*.php:
//   php tools/test_home_power.php

require_once __DIR__ . '/../var/www/html/includes/home_power.php';

$failures = [];
$passCount = 0;

function hp_assert(string $label, bool $ok, string $detail = ''): void
{
    global $failures, $passCount;
    if ($ok) {
        $passCount++;
    } else {
        $failures[] = $label . ($detail !== '' ? " ($detail)" : '');
    }
}

function hp_eq(string $label, $actual, $expected): void
{
    hp_assert($label, $actual === $expected, 'expected ' . var_export($expected, true) . ', got ' . var_export($actual, true));
}

const NOW = 2000000000;

function hp_block(array $over = []): array
{
    return array_replace_recursive([
        'monitor' => 'AVAILABLE',
        'read_at' => NOW - 10,
        'error' => null,
        'problems' => [],
        'measured' => ['battery_voltage_v' => 3.912, 'shunt_mv' => 42.0],
        'derived' => ['battery_current_a' => -0.84, 'battery_power_w' => 3.29],
        'inferred' => ['flow' => 'discharging', 'power_source' => 'battery'],
        'estimated' => ['percent' => 76, 'runtime_hours' => null, 'runtime_basis' => 'withheld'],
        'alert' => ['level' => 'normal'],
        'calibration' => ['shunt_ohms' => 0.05, 'shunt_scale_verified' => false, 'sign_convention_verified' => false],
    ], $over);
}

function hp_view(?array $block, bool $fresh = true, int $now = NOW): array
{
    return piratebox_home_power_view(piratebox_parse_ups_block($fresh ? $block : null, $fresh), $fresh, $now);
}

function hp_text(array $view): string
{
    // What a sighted visitor reads: tags stripped, visually-hidden text removed.
    $html = preg_replace('#<span class="visually-hidden">.*?</span>#', '', piratebox_home_power_inner_html($view));
    return trim(preg_replace('/\s+/', ' ', html_entity_decode(strip_tags($html))));
}

$verified = ['calibration' => ['shunt_scale_verified' => true, 'sign_convention_verified' => true]];

// --- each state ------------------------------------------------------------

$v = hp_view(hp_block());
hp_eq('discharging -> battery', $v['state'], 'battery');
hp_eq('discharging text', hp_text($v), 'Running on battery · ~76% remaining');

$v = hp_view(hp_block(['inferred' => ['flow' => 'charging', 'power_source' => 'external'], 'estimated' => ['percent' => 30]]));
hp_eq('charging -> charging', $v['state'], 'charging');
hp_eq('charging tone ok', $v['tone'], 'ok');
hp_eq('charging text', hp_text($v), 'External power · Battery charging · ~30%');

$v = hp_view(hp_block(['alert' => ['level' => 'low'], 'estimated' => ['percent' => 15]]));
hp_eq('low -> low', $v['state'], 'low');
hp_eq('low tone warn', $v['tone'], 'warn');
hp_eq('low text', hp_text($v), 'Running on battery · Low battery · ~15% remaining');

$v = hp_view(hp_block(['alert' => ['level' => 'critical'], 'estimated' => ['percent' => 4]]));
hp_eq('critical -> critical', $v['state'], 'critical');
hp_eq('critical tone bad', $v['tone'], 'bad');
hp_eq('critical text', hp_text($v), 'Running on battery · Critically low · ~4% remaining');

$v = hp_view(hp_block(['alert' => ['level' => 'low'], 'inferred' => ['flow' => 'idle', 'power_source' => 'external'], 'estimated' => ['percent' => 15]]));
hp_eq('low alert without discharge: no "on battery" claim', hp_text($v), 'Battery low · ~15% remaining');

// idle: ambiguous until calibration is verified
$idle = ['inferred' => ['flow' => 'idle', 'power_source' => 'external'], 'measured' => ['battery_voltage_v' => 4.17], 'estimated' => ['percent' => 98]];
$v = hp_view(hp_block($idle));
hp_eq('idle unverified -> uncertain', $v['state'], 'uncertain');
hp_eq('idle unverified text', hp_text($v), 'Battery · ~98% · power source not confirmed');
hp_assert('idle unverified never says external', stripos(hp_text($v), 'external') === false);
hp_assert('idle unverified never says full', stripos(hp_text($v), 'full') === false);

$v = hp_view(hp_block(array_replace_recursive($idle, $verified)));
hp_eq('idle verified + high V -> full', $v['state'], 'full');
hp_eq('full text', hp_text($v), 'External power · Battery fully charged');

$v = hp_view(hp_block(array_replace_recursive($idle, $verified, ['measured' => ['battery_voltage_v' => 3.80]])));
hp_eq('idle verified but mid voltage -> still uncertain', $v['state'], 'uncertain');

$v = hp_view(hp_block(['inferred' => ['flow' => 'unknown', 'power_source' => 'unknown']]));
hp_eq('unknown flow -> uncertain', $v['state'], 'uncertain');

// --- unavailable / stale / unreliable -------------------------------------

$v = hp_view(hp_block(['monitor' => 'UNAVAILABLE', 'measured' => null, 'error' => '[Errno 121] Remote I/O error']));
hp_eq('monitor down -> unavailable', $v['state'], 'unavailable');
hp_eq('monitor down text', hp_text($v), 'Power status unavailable · Battery monitor not responding');
hp_eq('monitor down: no percent', $v['percent'], null);

$v = hp_view(null);
hp_eq('no ups block -> unavailable', $v['state'], 'unavailable');
hp_eq('no ups block text', hp_text($v), 'Power status unavailable · Battery monitor not reporting');

$v = hp_view(hp_block(), false);
hp_eq('stale helper -> stale', $v['state'], 'stale');
hp_eq('stale helper: no percent', $v['percent'], null);
hp_eq('stale helper text', hp_text($v), 'Power status unavailable · Status data is out of date');

$v = hp_view(hp_block(['read_at' => NOW - 121]));
hp_eq('old reading -> stale', $v['state'], 'stale');
hp_eq('old reading: no percent', $v['percent'], null);
hp_eq('old reading text', hp_text($v), 'Power status unavailable · Reading out of date');
hp_eq('reading at the limit still current', hp_view(hp_block(['read_at' => NOW - 120]))['state'], 'battery');
hp_eq('reading from the future -> stale', hp_view(hp_block(['read_at' => NOW + 600]))['state'], 'stale');
hp_eq('missing read_at -> stale', hp_view(hp_block(['read_at' => null]))['state'], 'stale');

$v = hp_view(hp_block(['monitor' => 'DEGRADED', 'problems' => ['shunt_saturated']]));
hp_eq('implausible reading -> unreliable', $v['state'], 'unreliable');
hp_eq('unreliable: no percent', $v['percent'], null);

$v = hp_view(hp_block(['monitor' => 'DEGRADED', 'measured' => ['battery_voltage_v' => null]]));
hp_eq('no voltage -> unreliable', $v['state'], 'unreliable');

// --- autoshutdown (2026-12-03) ----------------------------------------------

$autoBlock = fn(string $state, string $mode = 'enabled', bool $dry = false, ?string $kind = null) => hp_block([
    'alert' => ['level' => 'low'], 'estimated' => ['percent' => 6],
    'autoshutdown' => ['mode' => $mode, 'state' => $state, 'dry_run' => $dry, 'trigger_kind' => $kind],
]);
$v = hp_view($autoBlock('pending'));
hp_eq('autoshutdown pending -> shutdown_pending', $v['state'], 'shutdown_pending');
hp_eq('pending text', hp_text($v), 'Low battery · Preparing to shut down safely');
hp_eq('pending tone bad', $v['tone'], 'bad');
$v = hp_view($autoBlock('triggered', 'enabled', false, 'sustained'));
hp_eq('triggered text', hp_text($v), 'Shutting down safely · Low battery');
$v = hp_view($autoBlock('triggered', 'disabled', false, 'test'));
hp_eq('operator test text', hp_text($v), 'Shutting down safely · Planned test');
hp_eq('dry-run pending stays a plain low-battery state', hp_view($autoBlock('pending', 'dry-run', true))['state'], 'low');
hp_eq('dry-run trigger never says shutting down', hp_view($autoBlock('triggered', 'dry-run', true, 'dry-run'))['state'], 'low');
hp_eq('monitoring is not shown specially', hp_view($autoBlock('monitoring'))['state'], 'low');
hp_eq('pending but stale -> stale wins', hp_view(array_replace_recursive($autoBlock('pending'), ['read_at' => NOW - 500]))['state'], 'stale');

// --- honesty rules across every state --------------------------------------

$all = [
    hp_block(),
    hp_block(['inferred' => ['flow' => 'charging']]),
    hp_block(['alert' => ['level' => 'critical']]),
    hp_block(array_replace_recursive($idle, $verified)),
    hp_block(['monitor' => 'UNAVAILABLE']),
];
foreach ($all as $i => $b) {
    $html = piratebox_home_power_inner_html(hp_view($b));
    hp_assert("state $i: no volts/amps/watts", !preg_match('/\d\s*(V|A|W|mV|mA)\b/', strip_tags($html)), strip_tags($html));
    hp_assert("state $i: icon decorative", str_contains($html, 'aria-hidden="true" focusable="false"'));
}
$html = piratebox_home_power_inner_html(hp_view(hp_block()));
hp_assert('percent marked as estimate for screen readers', str_contains($html, '<span class="visually-hidden">about 76 percent</span>'));
hp_assert('percent has an estimate tooltip', str_contains($html, 'title="Estimated from battery voltage"'));

// Runtime (2026-12-05): only the published RANGE, only on battery.
$rt = hp_block(['estimated' => ['runtime_hours' => 3.4, 'runtime_basis' => 'x']]);
hp_eq('single number without a range is never shown', hp_view($rt)['runtime_text'], null);
$rt = hp_block(['estimated' => ['runtime_hours' => 3.4, 'runtime_range_hours' => [3.0, 4.5], 'runtime_basis' => 'x']]);
hp_assert('range shown on battery', str_contains(hp_text(hp_view($rt)), "about 3\u{2013}4.5 h left"));
$rt = hp_block(['estimated' => ['runtime_range_hours' => [0.0, 1.0]]]);
hp_assert('short range says under 1 h', str_contains(hp_text(hp_view($rt)), 'under 1 h left'));
$rt = hp_block(['estimated' => ['runtime_range_hours' => [5.0, 2.0]]]);
hp_eq('inverted range rejected', hp_view($rt)['runtime_text'], null);
// Provisional calibration: idle near the ceiling = charged (not "fully")
$v = hp_view(hp_block(array_replace_recursive($idle, ['calibration' => ['shunt_ohms' => 0.01, 'provisional' => true]])));
hp_eq('idle provisional + high V -> full', $v['state'], 'full');
hp_eq('provisional wording', hp_text($v), 'External power · Battery charged');

// Battery icon fill quantised to quarters.
$icon = piratebox_home_power_icon('battery', 76);
hp_assert('76% -> 4/4 fill', str_contains($icon, 'width="15"'));
hp_assert('30% -> 2/4 fill', str_contains(piratebox_home_power_icon('battery', 30), 'width="7.5"'));
hp_assert('4% -> 1/4 fill', str_contains(piratebox_home_power_icon('battery', 4), 'width="3.75"'));

// --- wiring ------------------------------------------------------------------

$root = __DIR__ . '/../var/www/html';
$index = (string) file_get_contents("$root/public/index.php");
$js = (string) file_get_contents("$root/public/assets/scripts.js");
hp_assert('index: poll endpoint before session_start', strpos($index, "=== 'power'") < strpos($index, 'session_start();'));
hp_assert('index: indicator rendered', str_contains($index, 'id="power-status"'));
hp_assert('index: separate live region for state changes', str_contains($index, 'id="power-status-announce" aria-live="polite"'));
hp_assert('index: indicator itself not a live region (percent drift stays quiet)', !preg_match('/aria-live[^>]*id="power-status"|id="power-status"[^>]*aria-live/', $index));
hp_assert('js: announces state changes only', str_contains($js, 'stateChanged && powerAnnounce'));
hp_assert('index: indicator outside the mode branch', strpos($index, 'id="power-status"') < strpos($index, 'PIRATEBOX_MODE_EMERGENCY): ?>'));
hp_assert('js: polls ?fetch=power', str_contains($js, "fetch('/?fetch=power'"));
hp_assert('js: 30 s interval', str_contains($js, 'POWER_POLL_MS = 30000'));
hp_assert('js: pauses when hidden', str_contains($js, 'visibilitychange'));
hp_assert('js: says so when not updating', str_contains($js, 'Not updating'));
$css = (string) file_get_contents("$root/public/assets/styles.css");
foreach (['.home-status-line', '.power-status', '.power-tone-warn', '.power-tone-bad', '.visually-hidden'] as $sel) {
    hp_assert("css: $sel", str_contains($css, $sel));
}
hp_assert('css: theme variables only (no hex in indicator block)', !preg_match('/#[0-9a-f]{3,6}/i', substr($css, strpos($css, '.home-status-line {'), strpos($css, '.visually-hidden {') - strpos($css, '.home-status-line {'))));

// ---- Battery panel (2026-12-05) ----
function hp_panel(?array $block, bool $fresh = true, int $now = NOW): string
{
    $ups = piratebox_parse_ups_block($fresh ? $block : null, $fresh);
    $html = piratebox_home_power_panel_html(piratebox_home_power_view($ups, $fresh, $now), $ups, $now);
    return trim(preg_replace('/\s+/', ' ', html_entity_decode(strip_tags($html))));
}
$auto = static fn(array $a) => ['autoshutdown' => array_merge(['mode' => 'enabled', 'state' => 'monitoring', 'dry_run' => false, 'threshold_v' => 3.4, 'floor_v' => 3.25], $a)];
$prov = ['calibration' => ['shunt_ohms' => 0.01, 'provisional' => true]];
$p = hp_panel(hp_block());
hp_assert('panel: unverified calibration hides current/power', str_contains($p, 'Not shown - current sensor calibration unverified') && !str_contains($p, '0.84 A'), $p);
hp_assert('panel: voltage measured', str_contains($p, '3.91 V (measured)'), $p);
hp_assert('panel: percent labelled estimate', str_contains($p, '~76%') && str_contains($p, 'estimated from battery voltage'), $p);
hp_assert('panel: no runtime without a published range', str_contains($p, 'Not estimated yet'), $p);
hp_assert('panel: battery temperature honest', str_contains($p, 'Not measured - no battery sensor fitted yet'));
hp_assert('panel: links to Stats', str_contains(piratebox_home_power_panel_html(hp_view(hp_block()), piratebox_parse_ups_block(hp_block(), true), NOW), 'href="/utility/status/"'));
$p = hp_panel(hp_block($prov + ['estimated' => ['runtime_range_hours' => [2.5, 4.0]]] + $auto([])));
hp_assert('panel: provisional current/power labelled', str_contains($p, '0.84 A from battery · 3.3 W (calculated, provisional calibration)'), $p);
hp_assert('panel: runtime range when published', str_contains($p, 'about 2.5–4 h to safe shutdown (estimate'), $p);
hp_assert('panel: autoshutdown enabled + threshold', str_contains($p, 'will power off cleanly (at 3.40 V)'), $p);
$p = hp_panel(hp_block($prov + ['inferred' => ['flow' => 'charging'], 'derived' => ['battery_current_a' => 0.98, 'battery_power_w' => 3.6]] + $auto(['state' => 'armed'])));
hp_assert('panel: charging direction', str_contains($p, '0.98 A into battery') && str_contains($p, 'External power, battery charging (inferred)'), $p);
hp_assert('panel: no runtime on external power', str_contains($p, 'Not applicable on external power'), $p);
$p = hp_panel(hp_block($auto(['mode' => 'dry-run', 'dry_run' => true])));
hp_assert('panel: dry run said plainly', str_contains($p, 'dry run - would not power off'), $p);
$p = hp_panel(hp_block(['alert' => ['level' => 'critical'], 'measured' => ['battery_voltage_v' => 3.28]]));
hp_assert('panel: critical warning', str_contains($p, 'Battery critically low. Connect external power now.'), $p);
$p = hp_panel(hp_block(), false);
hp_assert('panel: stale status shows no values', !str_contains($p, ' V (measured)') && !str_contains($p, '~76%') && str_contains($p, 'No battery values are shown'), $p);
$p = hp_panel(hp_block(['read_at' => NOW - 1000]));
hp_assert('panel: old reading shows no values', !str_contains($p, '3.91 V'), $p);
$p = hp_panel(hp_block(['problems' => ['voltage_out_of_range']]));
hp_assert('panel: implausible reading shows no values', !str_contains($p, '3.91 V'), $p);
$hostile = hp_block(['autoshutdown' => ['mode' => 'enabled', 'state' => 'armed', 'note' => '<script>x</script>']]);
hp_assert('panel: no raw markup from status', !str_contains(piratebox_home_power_panel_html(hp_view($hostile), piratebox_parse_ups_block($hostile, true), NOW), '<script>'));
hp_assert('index: indicator inside a details disclosure', (bool) preg_match('#<details class="home-clock home-power" id="power-details">\s*<summary[^>]*><span class="power-status#', $index));
hp_assert('index: panel rendered server-side (works without JS)', str_contains($index, "<?= \$powerBundle['panel'] ?>"));
hp_assert('fetch=power returns the panel', str_contains($index, "'panel' => \$powerBundle['panel']"));
hp_assert('js: Escape + outside tap close the panel', str_contains($js, "powerDetails.open = false") && str_contains($js, "!powerDetails.contains(ev.target)"));
hp_assert('js: unreachable clears panel values', str_contains($js, 'no battery values are shown'));

if ($failures !== []) {
    fwrite(STDERR, "FAIL:\n  " . implode("\n  ", $failures) . "\n");
    echo "Home power tests: $passCount passed, " . count($failures) . " failed.\n";
    exit(1);
}
echo "Home power tests: $passCount passed, 0 failed.\n";
