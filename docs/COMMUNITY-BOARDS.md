# Community boards, Lost & Found, shared files

Status: live since 2026-12-21 (Phase 2 "core functional repairs", deployed
`f7c129e`, accepted by the operator); see `docs/CHECKPOINTS.md`.

Chat, Logbook, Bulletin board and Lost & Found are four small message stores
with the same needs: many visitors at once, a Raspberry Pi 3 B+ with 1 GB and
an SD card, no database, no accounts. This document describes the one
implementation they now share and the rules visitors and the operator see.

| Piece | File |
|---|---|
| Storage, IDs, hiding, deleting, posting | `var/www/html/includes/board.php` |
| Flood limits | `var/www/html/includes/flood.php` |
| Forms: CSRF, expired sessions, duplicate submissions, visitor wording | `var/www/html/includes/forms.php` |
| Shared-file hiding | `var/www/html/includes/uploads_moderation.php` |
| One time format in PirateBox's zone | `piratebox_local_date()` / `piratebox_local_time_html()` in `includes/fieldtools_time.php` |
| Browser side (chat, unread badges, upload, form guards) | `public/assets/community.js` (plain ES5) |
| Unread badge counts | `public/board-counts.php` |
| Fresh token before an upload | `public/form-token.php` |
| Operator moderation | `public/admin/community.php` |
| Board sizes and flood limits | `PIRATEBOX_BOARDS` in `includes/config.php` |

## 1. Storage

The data files keep exactly the format they always had, so backups, the
restore script, the admin page and an older version of the site (rollback)
all still read them:

| Board | File | Order | Keeps |
|---|---|---|---|
| Chat | `data/chat.json` | oldest first | 100 (oldest dropped) |
| Logbook | `data/messages.json` | newest first | 100 (oldest dropped) |
| Bulletin | `data/bulletin.json` | newest first | 200 (oldest dropped) |
| Lost & Found | `data/recovery-messages.json` | oldest first | 300 (then new messages are refused, old ones are never dropped) |

Every change goes through `piratebox_board_mutate()`: one exclusive `flock`,
the file read again under the lock, the change, then an atomic write (temp
file in the same folder + `rename`). Readers never take the lock and never see
half a file. A file that no longer decodes is renamed to
`<file>.corrupt-<time>` (kept for the operator, logged) and the board starts
afresh; it is never overwritten.

New beside each board: `data/<file>.meta.json` = `{"next_id": N}`.

**IDs only go up.** The next ID is the larger of the counter and the highest
stored ID + 1, so it also survives a lost or older counter file. Clearing a
board, deleting entries and `purge_uploads.sh` keep the counter. The counter
is written before the board, so a power cut between the two skips an ID and
never reuses one.

New optional fields on an entry: `hidden` (time the operator hid it) and
`nonce` (the form's one-time token, see section 4). Neither is ever sent to
visitors. Lost & Found entries also gain `id`, `timestamp` and, for replies,
`replied_at_unix`; their old fields stay as they were.

## 2. Text

Text is stored as typed and escaped wherever it is shown
(`htmlspecialchars` in PHP, `textContent` in the browser). `strip_tags()` is no
longer used: it added no safety on top of escaping and silently cut text at the
first `<` ("I <3 you" became "I"). Before saving, `piratebox_board_text()`
makes the text valid UTF-8, removes control characters and Unicode direction
overrides, collapses runs of blank lines (single-line fields: all line breaks)
and applies the length caps (name 32, message 2000, Lost & Found 1000 /
contact 200). The JSON answers (`?fetch=1`) are served as
`application/json` with `nosniff` and escape `/`.

## 3. Flood protection

Limits are per visitor device and per board, all of which must hold:

| Board | Limits |
|---|---|
| Chat | 8 in 20 s, 40 in 10 min |
| Logbook | 3 per minute, 10 per hour |
| Bulletin | 3 in 2 min, 10 per hour |
| Lost & Found message | 2 in 10 min, 6 per day |
| Lost & Found code lookup | 6 per minute, 30 per hour |

A conversation never notices them; a script does. The answer is HTTP 429 with
`Retry-After` and a sentence saying how long to wait, and the visitor's text
stays in the form. Lost & Found used to have one global 30-second cooldown -
anyone could keep everyone else from leaving a message - and a lookup limit
per session, which clearing a cookie undid.

`data/flood.json` holds only recent posting times per **salted hash** of the
device address (16 hex characters, HMAC-SHA-256), never the address. The salt
is replaced every day (UTC), which also forgets every entry, so the file
cannot follow a visitor across days. It is working state: not backed up, not
deployed, not in git. If the file cannot be locked or written, the limit is
skipped (logged) - it never stops the boards from working.

## 4. Forms: expired sessions and duplicates

PHP forgets a session after 24 idle minutes, but the visitor's page stays
open. A stale page used to answer "Invalid CSRF token." and lose the message.
Now:

- **Plain forms** (Logbook, Bulletin, Lost & Found, Chat without scripts) are
  shown again with the visitor's text, name, category and contact still in
  them, a fresh token and the sentence "...nothing was saved yet. Your text
  is still here - check it and press the button again." (HTTP 403).
- **Chat** (script): the answer is JSON `{"error": "expired", "csrf_token":
  ...}`; the page takes the new token and sends once more, with the same
  nonce. A second expiry in a row is shown, never looped.
- **Upload**: the page fetches a fresh token (`form-token.php`) just before
  sending, so a page open for hours does not send 100 MiB only to be refused.
  Without scripts an expired upload explains itself on a styled page.
- **Admin pages** (moderation, mode, admin home) report "Nothing was changed -
  please try again" instead of dying; a Lost & Found reply being typed stays
  in its box.

**Duplicates.** Every form carries a one-time `nonce`. A board answers a nonce
it has already stored with the entry it created - a double tap, a reload of
the result page, or a retry after an answer was lost makes one entry. The
check runs again under the board's lock, so two copies arriving at the same
moment still make one. Buttons are also disabled once sent (and come back
after 15 s or on Back, in case the page never left). In chat, retrying the
same text reuses its nonce; different text gets a new one, so an edited
message is never mistaken for an earlier one that may have been saved.

## 5. Unread badges

`board-counts.php` answers for all three boards at once, without a session
(polling never writes the SD card), with an ETag (an unchanged answer is a
bodiless 304):

```json
{"chat": {"last": 57, "ids": [50, 51, 57]}, "logbook": {...}, "bulletin": {...}}
```

`last` is the highest ID ever given out; `ids` the entries visitors can see.
The page remembers the last ID seen per board (`localStorage`, the same keys
as before) and shows the number of visible IDs above it:

- **First visit:** everything so far counts as seen - newcomers are not
  greeted with "99 unread"; only what arrives afterwards counts.
- **Open board page:** counts as read.
- **Hidden or deleted entries** stop counting at the next poll (every 5 s
  while the tab is visible); a cleared board shows no badge.
- **A remembered ID above `last`** comes from an older numbering (before IDs
  were made permanent, or a restored backup) and is reset to `last`.
- No `localStorage` (private browsing): no badges, nothing breaks.

The open chat page polls `chat.php?fetch=1` every 1.5 s while visible (paused
when hidden, ETag/304 when nothing changed) and shows exactly what the server
says is visible: new messages are added, messages the operator hid disappear,
a cleared chat shows its empty state.

## 6. Moderation

`admin/community.php`, one board at a time (Chat, Logbook, Bulletin, Lost &
Found, Shared files), newest first, hidden entries marked:

- **Hide** takes an entry off every public page at once (open chat pages
  within seconds) and offers **Undo**.
- **Restore** brings it back exactly as it was.
- **Delete** for good is offered only for an entry that is already hidden,
  with a confirmation box - nothing is lost to a single slip.
- Clearing a whole board stays on the admin home page ("Destructive
  maintenance"); it keeps the ID counters.

Hidden entries still count toward a board's size and age out with it. A hidden
Lost & Found message is "Code not found" to a finder.

**Shared files:** Hide moves the file into `public/uploads/.hidden/` (a rename
on the same filesystem, name and upload time kept). nginx already refuses
every path under `/uploads/` that starts with a dot, and the file list skips
dot entries, so a hidden file can be neither seen nor downloaded. Restore moves
it back; if the name was taken meanwhile it gets `_1` (never replaces a file). Only
real files are moved, never links; a name with a folder or a leading dot is refused.
"Purge all uploads", `purge_uploads.sh`, the data backup and the restore script
all include hidden files.

## 7. Times

Every page shows times in PirateBox's own zone
(`piratebox_get_device_timezone()`): "Dec 21, 2026, 3:04 PM", with the zone
abbreviation and UTC offset as a tooltip. Stored times stay Unix timestamps;
DST comes from the IANA rules for each instant, so an old entry keeps the
offset that was in force when it was written, and changing the box's zone
changes only how times are shown. Older Lost & Found entries that only hold a
"Y-m-d H:i" text (written in UTC, PHP's zone on this box) are read back as UTC.
The JSON answers carry a ready `time` text, so the browser needs no date code
and every visitor sees the same time as the operator.

Also moved to the device zone: Captain's Log, Status, Manifest, admin home
(boots, review boundary, power events, certificate date), Switching off, GNSS
trips, the touch-panel lock time, Local Information dates.

## 8. Upload limits and feedback

One number, `PIRATEBOX_UPLOAD_MAX_BYTES` (120 MiB) in `includes/config.php`,
is used by the form, the browser check and `upload.php`. It must stay at or
below PHP's `upload_max_filesize` (120M), below `post_max_size` (130M) and
below nginx's `client_max_body_size` (150M), so the friendly check always fires
first; `tools/test_upload_limits.py` checks that order. (The old `ini_set()`
lines for these PHP limits did nothing - they cannot be changed at run time.)

Feedback, all in one styled notice: a file over the limit is refused in the
browser before anything is sent ("That file is 300 MiB - the limit here is
120 MiB"); progress bar while sending; success returns to the list with
"Shared: name.txt is now in the list below" (and whether the name was
adjusted); errors say what happened - too big (also when PHP or nginx refused
it), interrupted, no file, storage full, server problem - and the form comes
back for another try.

## 9. Older browsers

`community.js` is plain ES5 with `XMLHttpRequest` (Duktape, an ES5-only
engine, runs it in the tests). Every page works without scripts: plain posts,
server-rendered times, redirect after success. `scripts.js` (themes, clock,
file search and others) is unchanged and no longer carries any board code.

## 10. Rollback

Deploying the previous commit is enough: the data files are in their old
format. Differences an older version would show: entries the operator hid are
visible again (they were never deleted), and its `?fetch=1` would include the
`nonce` field (a random string). The `*.meta.json` files and `flood.json` are
simply unused by it; IDs keep counting from the highest stored ID.

## 10a. Backups

| What | Data backup (`tools/backup_piratebox_data.sh`, daily timer) | Disaster recovery (`recovery/backup.py`) |
|---|---|---|
| Boards, with hidden flags | yes | yes (community) |
| ID counters (`*.meta.json`) | yes | yes (community) |
| Shared files, hidden ones too, with dates | yes | yes (community) |
| Damaged files set aside (`*.corrupt-*`) | no (kept on the card) | yes (community) |
| `flood.json`, `data/mode-request/`, locks, half uploads | no - working state | no - listed as transient |

`tools/restore_piratebox_data.sh` keeps the live ID counter when it is higher
than the backup's (an older backup never makes a number come round again), and
replaces each file by rename, so a visitor posting during a restore never
meets half a file. `tools/test_data_backup_restore.py` restores both kinds of
backup onto empty scratch sites and checks all of this.

## 11. Tests

| Test | What |
|---|---|
| `tools/test_community_boards.py` | real pages in PHP's test server on scratch data: old files keep working (order, fields, IDs continue), damaged file kept aside, `<` kept and escaped everywhere, IDs after clear / lost counter / 40 concurrent posters / cap, badge endpoint (no session, ETag, hidden left out), flood limits and kept text, no addresses stored, Lost & Found cannot be blocked by others, expired sessions on every form, duplicates (sequential and simultaneous), moderation with undo and refusals, file hide/restore/name clash/escape attempts, uploads (JSON, plain, too big for PHP, expired, missing file, dangerous names), DST-correct device times |
| `tools/test_community_js.py` | the real `community.js` in Duktape: no newer syntax, badges (first visit, hidden, cleared, older numbering, open page, no storage, not on HTTPS admin), chat (follows the server, text never markup, expired-session retry with same nonce, no loop, failure keeps text, nonce rules, double tap), upload (too big, token refresh, errors) |
| `tools/test_upload_limits.py` | the limit order across config.php, php.ini and nginx |
| `tools/test_data_backup_restore.py` | both backup systems: new data saved and restored onto empty sites, working state left out, counters never lowered by an older backup |
| `tools/test_web_security.py` | hidden files unreachable by 18 URL forms in the real nginx rules; restored files served as before (download, sandbox, nosniff, PHP never run); links and odd names refused |
