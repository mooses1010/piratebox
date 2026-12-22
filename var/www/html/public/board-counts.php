<?php
declare(strict_types=1);
// Unread badges (2026-12-21, docs/COMMUNITY-BOARDS.md "Unread badges"): one
// small answer for all three boards instead of three full downloads, and no
// session (polling never touches the SD card).
//   {"chat": {"last": 57, "ids": [50, 51, ...]}, "logbook": {...}, "bulletin": {...}}
// "last" is the highest ID ever given out - it never goes down, also when a
// board is cleared. "ids" are the entries visitors can see now (hidden ones
// left out), so the page counts unread = ids above what it last saw.
require_once __DIR__ . '/../includes/board.php';

$body = json_encode(piratebox_board_counts());
$etag = '"' . substr(md5($body), 0, 16) . '"';
header('Content-Type: application/json');
header('Cache-Control: no-cache');
header('ETag: ' . $etag);
if (trim((string) ($_SERVER['HTTP_IF_NONE_MATCH'] ?? '')) === $etag) {
    http_response_code(304);
    exit;
}
echo $body;
