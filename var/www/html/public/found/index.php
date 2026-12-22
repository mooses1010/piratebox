<?php
declare(strict_types=1);
require_once __DIR__ . '/../../includes/device_id.php';
require_once __DIR__ . '/../../includes/board.php';
require_once __DIR__ . '/../../includes/forms.php';
require_once __DIR__ . '/../../includes/fieldtools_time.php';
piratebox_form_session();

// Found Device / Local Recovery Messages (Stage 16).
//
// A privacy-conscious, entirely local finder<->operator message system,
// deliberately kept separate from Chat/Logbook/uploads/normal public
// content (its own data file, never mixed with theirs). No operator PII
// (name/phone/email/address) is ever displayed here. Finder contact info
// is entirely optional. Messages never leave this device - there is no
// Internet connection for them to leave over in the first place.
//
// Since 2026-12-21 (docs/COMMUNITY-BOARDS.md) storage is the shared
// includes/board.php (same file and fields as before, plus an ID). Limits
// are per visitor device (salted, daily-forgotten hash - includes/flood.php)
// instead of the old global 30-second cooldown, with which one visitor could
// keep everyone else from leaving a message; the box holds at most 300
// messages and then refuses new ones rather than dropping old ones.

$CODE_ALPHABET = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'; // no 0/O/1/I/L - easy to read/type back

function recovery_gen_code(string $alphabet): string
{
    $part = function (int $len) use ($alphabet): string {
        $out = '';
        $max = strlen($alphabet) - 1;
        for ($i = 0; $i < $len; $i++) {
            $out .= $alphabet[random_int(0, $max)];
        }
        return $out;
    };
    return $part(4) . '-' . $part(2);
}

/** "H7K2MQ", " h7k2-mq " -> "H7K2-MQ"; anything else unchanged (and not found). */
function recovery_norm_code(string $in): string
{
    $c = strtoupper((string) preg_replace('/[\s-]+/', '', $in));
    return strlen($c) === 6 ? substr($c, 0, 4) . '-' . substr($c, 4) : $c;
}

/**
 * When an entry was written or answered, in PirateBox's own zone. Newer
 * entries carry Unix times; older ones only a "Y-m-d H:i" text written in
 * UTC (PHP's zone on this box), read back as UTC so their moment is kept.
 */
function recovery_time(array $e, string $which): string
{
    $unix = $e[$which . '_unix'] ?? null;
    if (!is_int($unix)) {
        $text = $e[$which] ?? null;
        $dt = is_string($text) ? DateTimeImmutable::createFromFormat('!Y-m-d H:i', $text, new DateTimeZone('UTC')) : false;
        $unix = $dt ? $dt->getTimestamp() : null;
    }
    return $unix === null ? '' : piratebox_local_time_html($unix, 'message-time');
}

$submitResult = null; // ['ok' => bool, 'msg' => string, 'code' => ?string]
$lookupResult = null; // ['found' => bool, 'entry' => ?array]

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $action = $_POST['action'] ?? '';
    $csrfOk = piratebox_form_csrf_ok();

    if ($action === 'submit_recovery') {
        $message = piratebox_board_text($_POST['message'] ?? '', 1000, true);
        $contact = piratebox_board_text($_POST['contact'] ?? '', 200);

        if (!$csrfOk) {
            http_response_code(403);
            $submitResult = ['ok' => false, 'msg' => piratebox_form_expired_message(), 'code' => null];
        } elseif ($message === '') {
            $submitResult = ['ok' => false, 'msg' => 'Please enter a message before submitting.', 'code' => null];
        } else {
            $now = time();
            $r = piratebox_board_post('found', [], [
                'nonce' => $_POST['nonce'] ?? null,
                'now' => $now,
                'build' => static function (array $entries) use ($CODE_ALPHABET, $message, $contact, $now): array {
                    $taken = array_flip(array_map(static fn($e) => (string) ($e['code'] ?? ''), $entries));
                    do {
                        $code = recovery_gen_code($CODE_ALPHABET);
                    } while (isset($taken[$code]));
                    return [
                        'code' => $code,
                        'message' => $message,
                        'contact' => $contact,
                        // Kept for older readers: UTC text, as always.
                        'submitted_at' => gmdate('Y-m-d H:i', $now),
                        'submitted_at_unix' => $now,
                        'reply' => null,
                        'replied_at' => null,
                        'status' => 'new',
                    ];
                },
            ]);
            if ($r['ok']) {
                $submitResult = ['ok' => true, 'msg' => 'Message received - thank you.', 'code' => (string) ($r['item']['code'] ?? '')];
            } else {
                http_response_code($r['error'] === 'flood' ? 429 : ($r['error'] === 'storage' ? 507 : 500));
                $submitResult = ['ok' => false, 'msg' => piratebox_form_error_message($r, 'message'), 'code' => null];
            }
        }
    } elseif ($action === 'lookup_recovery') {
        if (!$csrfOk) {
            http_response_code(403);
            $lookupResult = ['found' => false, 'entry' => null, 'expired' => true];
        } elseif (piratebox_flood_hit('found-lookup', piratebox_flood_client(), PIRATEBOX_FOUND_LOOKUP_FLOOD, time()) > 0) {
            http_response_code(429);
            $lookupResult = ['found' => false, 'entry' => null, 'throttled' => true];
        } else {
            $codeInput = recovery_norm_code(is_string($_POST['code'] ?? null) ? $_POST['code'] : '');
            $match = null;
            // Hidden messages are treated as unknown codes.
            foreach (piratebox_board_public(piratebox_board_read('found')) as $e) {
                if (($e['code'] ?? null) === $codeInput) {
                    $match = $e;
                    break;
                }
            }
            $lookupResult = ['found' => $match !== null, 'entry' => $match, 'throttled' => false];
        }
    }
}
$submitFailed = $submitResult !== null && !$submitResult['ok'];
$nonce = piratebox_form_nonce();

$deviceId = piratebox_get_device_id();
?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - Found This Device</title>
    <link rel="stylesheet" href="/assets/styles.css">
    <script src="/assets/scripts.js"></script>
</head>

<body>
    <?php require_once __DIR__ . '/../../includes/navbar.php'; ?>

    <h1>Found This Device</h1>

    <section class="help-section">
        <p>PirateBox is a small, self-contained offline Wi-Fi appliance - a local file-sharing and reference network, not connected to the Internet. <a href="/help.php">Read more about what PirateBox is</a>.</p>

        <div class="help-note">
            <p><strong>Just seeing the "PirateBox" Wi-Fi network?</strong> That's not a reason to look for the physical device - you're welcome to connect and use what it offers. There's normally no need to locate it.</p>
        </div>

        <p>If you've <strong>physically found the appliance itself</strong> and think it may be lost, displaced, or abandoned: it's an offline network appliance, not dangerous, and not something that needs to be reset, erased, or taken apart just because it was found. If it's safe and reasonable to do so, please leave it where it is (or somewhere equally safe) and consider leaving a message below so the operator knows where it is.</p>

        <p class="muted"><strong>Safety and property concerns always come first.</strong> If leaving it in place isn't appropriate for your situation, use your own judgment - this page is guidance, not a rule that overrides it.</p>

        <?php if ($deviceId !== null): ?>
            <p>This device's ID: <strong class="help-url"><?= htmlspecialchars($deviceId) ?></strong> <span class="muted">(mention this if you contact anyone about it)</span></p>
        <?php endif; ?>
    </section>

    <section class="help-section">
        <h2>Leave a Recovery Message</h2>
        <p class="muted">Messages are stored locally on this PirateBox and are not transmitted over the Internet - there's no connection for them to leave over. The operator reviews messages here and decides whether and how to respond. Your contact information is entirely optional.</p>

        <?php if ($submitResult !== null): ?>
            <p class="form-notice form-notice-<?= $submitResult['ok'] ? 'good' : 'bad' ?>" role="<?= $submitResult['ok'] ? 'status' : 'alert' ?>"><?= htmlspecialchars($submitResult['msg']) ?></p>
            <?php if ($submitResult['ok'] && $submitResult['code']): ?>
                <div class="help-note">
                    <p><strong>Your recovery code:</strong> <span class="help-url"><?= htmlspecialchars($submitResult['code']) ?></span></p>
                    <p>Write this down. You can return to this page later, enter this code below, and see if the operator has replied - without revealing any contact information to do so.</p>
                </div>
            <?php endif; ?>
        <?php endif; ?>

        <form method="post" data-submit-once>
            <?= piratebox_form_hidden($submitFailed ? $nonce : piratebox_form_nonce_new()) ?>
            <input type="hidden" name="action" value="submit_recovery">
            <label>Your message
                <textarea name="message" maxlength="1000" rows="4" required placeholder="e.g. I found this near ___. It looked safe so I left it there."><?= $submitFailed ? htmlspecialchars(piratebox_form_old('message')) : '' ?></textarea>
            </label>
            <label>Contact info (optional)
                <input type="text" name="contact" maxlength="200" placeholder="Only if you want a way to be reached - entirely optional" value="<?= $submitFailed ? htmlspecialchars(piratebox_form_old('contact')) : '' ?>">
            </label>
            <button type="submit">Send Message</button>
        </form>
    </section>

    <section class="help-section">
        <h2>Check for a Reply</h2>
        <p class="muted">Enter the recovery code you received when you submitted a message.</p>

        <?php if ($lookupResult !== null): ?>
            <?php if (!empty($lookupResult['expired'])): ?>
                <p class="form-notice form-notice-bad" role="alert">This page was open for a long time, so its security check had run out. Your code is still in the box - press Check again.</p>
            <?php elseif (!empty($lookupResult['throttled'])): ?>
                <p class="form-notice form-notice-bad" role="alert">That is a lot of tries in a short time. Please wait a minute and try again.</p>
            <?php elseif ($lookupResult['found']): ?>
                <div class="message-card">
                    <div class="message-header">
                        <span class="message-name">Your message</span>
                        <?= recovery_time($lookupResult['entry'], 'submitted_at') ?>
                    </div>
                    <div class="message-body"><?= htmlspecialchars((string) ($lookupResult['entry']['message'] ?? '')) ?></div>
                </div>
                <?php if (!empty($lookupResult['entry']['reply'])): ?>
                    <div class="message-card">
                        <div class="message-header">
                            <span class="message-name">Operator reply</span>
                            <?= recovery_time($lookupResult['entry'], 'replied_at') ?>
                        </div>
                        <div class="message-body"><?= htmlspecialchars((string) $lookupResult['entry']['reply']) ?></div>
                    </div>
                <?php else: ?>
                    <p class="empty-state">No reply yet - check back later.</p>
                <?php endif; ?>
            <?php else: ?>
                <p class="form-notice form-notice-bad" role="alert">Code not found. Check it against what you wrote down (it looks like H7K2-MQ).</p>
            <?php endif; ?>
        <?php endif; ?>

        <form method="post">
            <?= piratebox_form_hidden(piratebox_form_nonce_new()) ?>
            <input type="hidden" name="action" value="lookup_recovery">
            <label>Recovery code
                <input type="text" name="code" maxlength="16" placeholder="e.g. H7K2-MQ" required style="text-transform:uppercase;" value="<?= !empty($lookupResult['expired']) || !empty($lookupResult['throttled']) ? htmlspecialchars(piratebox_form_old('code')) : '' ?>">
            </label>
            <button type="submit">Check</button>
        </form>
    </section>

    <div class="hero-actions">
        <a href="/help.php">Help / About</a>
        <a href="/">Home</a>
    </div>

    <?php require_once __DIR__ . '/../../includes/footer.php'; ?>
</body>

</html>
