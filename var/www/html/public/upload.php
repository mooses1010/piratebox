<?php
declare(strict_types=1);
session_start();
require_once __DIR__ . '/../includes/config.php';
require_once __DIR__ . '/../includes/uploads_moderation.php';
require_once __DIR__ . '/../includes/forms.php';

// Upload limits (2026-12-21): the one number is PIRATEBOX_UPLOAD_MAX_BYTES in
// includes/config.php. PHP's own limits (upload_max_filesize 120M,
// post_max_size 130M) are set in php.ini - ini_set() cannot change them at
// run time, so the old ini_set() lines here did nothing - and nginx allows
// 150M. tools/test_upload_limits.py keeps that order.
$UPLOAD_DIR = piratebox_uploads_dir();
$MAX_SIZE = PIRATEBOX_UPLOAD_MAX_BYTES;
$MAX_MIB = (int) round($MAX_SIZE / 1048576);
$wantsJson = piratebox_form_wants_json();

/** Answer a failed upload: JSON for the page's script, a styled page otherwise. */
function piratebox_upload_fail(int $status, string $code, string $msg, bool $json): void
{
    http_response_code($status);
    if ($json) {
        piratebox_form_json($status, ['ok' => false, 'error' => $code, 'message' => $msg]);
        exit;
    }
    $GLOBALS['msg'] = $msg;
}

// Make sure the uploads directory exists (same as index.php)
if (!is_dir($UPLOAD_DIR)) {
    mkdir($UPLOAD_DIR, 0755, true);
}

$msg = null;
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    header('Location: /');
    exit;
}
if (!isset($_FILES['file'])) {
    // A body over post_max_size reaches PHP with no fields and no file at
    // all; it used to send the visitor home without a word.
    if ($_POST === [] && (int) ($_SERVER['CONTENT_LENGTH'] ?? 0) > 0) {
        piratebox_upload_fail(413, 'too_big', "That file is too big to share here - the limit is $MAX_MIB MiB.", $wantsJson);
    } elseif ($_POST === []) {
        header('Location: /');
        exit;
    } else {
        piratebox_upload_fail(400, 'no_file', 'No file was chosen. Choose a file, then press Upload.', $wantsJson);
    }
} elseif (!piratebox_form_csrf_ok()) {
    // The page's script fetches a fresh token just before uploading
    // (form-token.php), so this is rare: a form left open with scripts off.
    piratebox_upload_fail(403, 'expired', 'This page was open for a long time, so its security check had run out and the file was not saved. Please choose the file again and press Upload.', $wantsJson);
}

if ($msg === null) {
    $err = $_FILES['file']['error'];
    $tmp = $_FILES['file']['tmp_name'];
    $name = basename($_FILES['file']['name']);

    $errorWords = [
        UPLOAD_ERR_INI_SIZE => "That file is too big to share here - the limit is $MAX_MIB MiB.",
        UPLOAD_ERR_FORM_SIZE => "That file is too big to share here - the limit is $MAX_MIB MiB.",
        UPLOAD_ERR_PARTIAL => 'The upload was interrupted before the whole file arrived (the Wi-Fi connection may have dropped). Please try again.',
        UPLOAD_ERR_NO_FILE => 'No file was chosen. Choose a file, then press Upload.',
    ];
    if ($err !== UPLOAD_ERR_OK) {
        $msg = $errorWords[$err] ?? "PirateBox could not receive the file (server problem, code $err). Please let the operator know.";
        $failCode = $err === UPLOAD_ERR_NO_FILE ? 'no_file' : (in_array($err, [UPLOAD_ERR_INI_SIZE, UPLOAD_ERR_FORM_SIZE], true) ? 'too_big' : 'receive');
    } elseif ($_FILES['file']['size'] > $MAX_SIZE) {
        $msg = "That file is too big to share here - the limit is $MAX_MIB MiB.";
        $failCode = 'too_big';
    } elseif (
        ($freeBytes = @disk_free_space($UPLOAD_DIR)) !== false
        && ($freeBytes - $_FILES['file']['size']) < PIRATEBOX_MIN_FREE_BYTES
    ) {
        // Storage-exhaustion guard: never let an upload consume the last bit of
        // free space on the SD card. Existing files are never touched or
        // deleted to make room - the upload is simply refused before it's
        // committed to permanent storage.
        $msg = "There is not enough free storage space to accept this file right now. "
            . "Please try again later, or let the PirateBox operator know storage is running low.";
        $failCode = 'storage';
    } else {

        // Security: Prevent PHP execution by renaming dangerous extensions
        if (preg_match('/\.(php|phtml|phar|pl|py|rb|cgi|sh|exe)$/i', $name)) {
            $name .= '.txt';
        }
        // Security: Prevent hidden system files (like .htaccess)
        if (str_starts_with($name, '.')) {
            $name = '_' . substr($name, 1);
        }
        $safe = preg_replace('/[^A-Za-z0-9._-]/', '_', $name);

        // Cap filename length. ext4 rejects a filename component over 255
        // bytes outright; without this, a very long original filename would
        // fail move_uploaded_file()/link() with a confusing "check permissions"
        // error further down instead of just... having a shorter name.
        $info = pathinfo($safe);
        $base = $info['filename'];
        $ext = isset($info['extension']) && $info['extension'] !== '' ? '.' . $info['extension'] : '';
        $maxBaseLen = 180; // leaves headroom for "_NNN" + extension well under 255
        if (strlen($base) > $maxBaseLen) {
            $base = substr($base, 0, $maxBaseLen);
        }
        if ($base === '') {
            $base = 'file';
        }

        // Receive the upload into a privately-named staging file first (the
        // random name can never collide with anything, so this step alone is
        // always safe), then atomically claim the real, user-facing filename
        // with link() - which fails with EEXIST rather than silently
        // overwriting if another request claimed that name microseconds
        // earlier. This is what actually makes two clients uploading the same
        // filename at the same moment safe: the old file_exists()-then-move
        // approach had a race where the loser's file would silently replace
        // the winner's. Both staging and the final uploads/ dir are on the
        // same filesystem (Phase 4 also moved PHP's own upload_tmp_dir here),
        // so link() always works. See docs/OPERATIONAL-DECISIONS.md.
        $staging = $UPLOAD_DIR . '/.incoming-' . bin2hex(random_bytes(16));
        if (!move_uploaded_file($tmp, $staging)) {
            $msg = 'PirateBox could not store the file (server problem). Please let the operator know.';
            $failCode = 'save';
        } else {
            $dest = $UPLOAD_DIR . '/' . $base . $ext;
            $claimed = false;
            for ($i = 0; $i <= 1000; $i++) {
                $candidate = $i === 0 ? $dest : ($UPLOAD_DIR . '/' . $base . '_' . $i . $ext);
                if (@link($staging, $candidate)) {
                    $dest = $candidate;
                    $claimed = true;
                    break;
                }
                if (!file_exists($candidate)) {
                    // link() failed for a reason other than the name already
                    // existing (permissions, filesystem full, etc.) - retrying
                    // with a different name won't help.
                    break;
                }
            }
            @unlink($staging);

            if ($claimed) {
                // SUCCESS: the file list shows a styled notice once (PRG).
                $shared = basename($dest);
                $_SESSION['upload_notice'] = ['ok' => true, 'name' => $shared, 'renamed' => $shared !== $name];
                if ($wantsJson) {
                    piratebox_form_json(200, ['ok' => true, 'name' => $shared, 'size' => (int) @filesize($dest)]);
                    exit;
                }
                header('Location: /#files');
                exit;
            } else {
                $msg = 'PirateBox could not save the file (server problem or storage full). Please let the operator know.';
                $failCode = 'save';
            }
        }
    }
    if ($msg !== null) {
        $status = ['too_big' => 413, 'storage' => 507, 'no_file' => 400, 'receive' => 400][$failCode ?? ''] ?? 500;
        piratebox_upload_fail($status, $failCode ?? 'save', $msg, $wantsJson);
    }
}

?>
<!doctype html>
<html lang="en"<?php require_once __DIR__ . '/../includes/season.php'; echo piratebox_season_html_attr(); ?>>

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>PirateBox - The file was not shared</title>
    <link rel="stylesheet" href="/assets/styles.css">
</head>

<body class="centered-page">
    <h1>The file was not shared</h1>
    <p class="form-notice form-notice-bad" role="alert"><?= htmlspecialchars((string) $msg) ?></p>
    <p><a class="button-link" href="/#upload-form">Back to files</a></p>
</body>

</html>