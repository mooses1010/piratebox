# Emergency Mode: state, saving, switching, conflicts

Status: live since 2026-12-21 (installed 18:37, accepted by the operator). Not yet
exercised: the boot restore through a real power cycle (deferred hardware
acceptance test). See `docs/CHECKPOINTS.md`.
The physical switch (GPIO17) is **not wired**; nothing reads it.

Emergency Mode changes presentation only: the same offline content, with
outage and disaster material first, the Emergency banner for visitors, and
Emergency pages on the OLED and LCD. It is not an official emergency service.

## 1. One state, one writer, many readers

| What | Where | Who |
|---|---|---|
| In force now | `/tmp/piratebox/mode` ("normal"/"emergency"; missing or anything else = Normal) | read by the website (`includes/mode.php`), the OLED (`read_mode()`), the LCD (`piratebox_lcd_pages.py`) - the same file and the same rule, so they cannot disagree for longer than one display refresh |
| Saved choice | `/var/lib/piratebox-mode/state` (`mode=`, `source=`, `at=`; root, 0644, SD card) | written and flushed to disk before success is reported; put back at every start |
| Operator view | `/tmp/piratebox/mode-state.json` | mode, who chose it, when, whether it is saved, the last admin request's outcome |
| History | `data/mode-transitions.log` ("<unix time> <mode>", unchanged format) | the Stats page's Emergency runtime; only real changes are logged |

`set_piratebox_mode.sh` is the only program that writes any of them:

```
sudo set_piratebox_mode.sh emergency | normal | status   # operator over SSH (the existing sudo lines)
set_piratebox_mode.sh restore                             # piratebox-mode-restore.service, at start-up
set_piratebox_mode.sh apply-requests                      # piratebox-mode-request.service, for the admin page
set_piratebox_mode.sh adopt                               # the installer, once
set_piratebox_mode.sh <mode> switch                       # the future switch daemon (section 4)
```

## 2. Restarts and power loss

`piratebox-mode-restore.service` (oneshot, before nginx, PHP, OLED, LCD and
the button service) runs `restore`: the saved choice goes back into
`/tmp/piratebox/mode`. No saved choice, or a damaged one, means Normal - the
safe default it always was - and says so in the journal. A restore is not a
new transition and is not logged.

The saved file is written with temp file + `sync` + `rename` + `sync` of the
folder, so a power cut leaves the old choice or the new one, never half. If
the SD card cannot be written, the change still takes effect, the program
warns, and the admin page says "not saved - lost at restart".

## 3. The admin page

`/admin/mode.php` (also a card on the admin home):

- shows what is in force, what comes back after a restart (and who chose it,
  when), the switch status ("Not wired"), and the last eight changes;
- switches only over the secure admin site (HTTPS) or the SSH tunnel, signed
  in, with the page's CSRF token and a confirmation box. Over plain HTTP from
  visitor Wi-Fi or Ethernet the page only shows the state.

The page never writes the mode. It leaves one line,
`<normal|emergency> <unix time> <16 hex id>`, in `data/mode-request/`
(www-data, 0700; a hidden temp name first, then rename).
`piratebox-mode-request.path` (DirectoryNotEmpty) starts
`piratebox-mode-request.service` as root, which runs `apply-requests`:

- each request is removed **before** it is acted on;
- anything other than exactly that line is refused: older than 120 s, from
  the future, wrong words, a link, a folder, more than 64 bytes;
- the result (applied / expired) is written to `mode-state.json`, where the
  page waits up to four seconds for it and then tells the operator what
  happened ("No answer yet" if the service is not running).

PHP on this box cannot run programs (`disable_functions`), and there is no
sudo line for the web user: this inbox is the whole privileged boundary, the
same pattern as the Wi-Fi uplink's. Both services are hardened (no network,
read-only system except the three folders they write, no new privileges).

## 4. Conflicting inputs and the physical switch

Decided 2026-12-21:

1. **The most recent deliberate change wins** - an operator command over
   SSH, an admin request, or (once wired and enabled) a *flip* of the switch.
2. **At start-up** the saved choice comes back. A wired, enabled switch then
   reads its position and, if it differs, that position wins - as
   `docs/HARDWARE-INTEGRATION-DESIGN.md` section 3 requires ("switched to
   EMERGENCY before powering on, it boots into Emergency Mode").
3. After that, the switch only acts when it is **moved**. An admin change
   that disagrees with the switch's position stays in force until the switch
   is next flipped or the box restarts; the admin page will show the switch
   position next to the mode so the operator sees the disagreement.

For the switch daemon this means: on its first read and on every debounced
transition it calls `set_piratebox_mode.sh <mode> switch` (instead of writing
`/tmp/piratebox/mode` itself as the hardware design first sketched), so the
choice is saved, logged and shown exactly like the others. Until the switch is
approved and wired, nothing reads GPIO17 and the admin page says "Not wired".

## 5. Install, verify, roll back

```
sudo tools/install_emergency_mode.sh --dry-run   # checks sources and units, shows what would change
sudo tools/install_emergency_mode.sh             # install
sudo tools/install_emergency_mode.sh status
sudo tools/install_emergency_mode.sh rollback    # previous files back, units disabled; mode untouched
```

Install backs up what it replaces (`~/piratebox-backups/emergency-mode-<time>/`),
installs the program, the deploy script (it learned to leave the new live
files alone), `purge_uploads.sh` (it also removes hidden files), the three units and the inbox, **saves the mode in force right
now** (`adopt` - installing never switches the box), enables the boot restore
(it runs at the next start, not now) and starts the request watcher. It then
proves the admin route end to end with a request for the mode already in
force (changes nothing) and checks the mode is unchanged. Any failure rolls
back automatically. It never reboots, never restarts nginx/PHP/OLED/LCD,
never enters Emergency Mode.

## 5a. Backups

The saved choice (`/var/lib/piratebox-mode/state`) is in disaster recovery's
*settings* group and the three units in its system configuration, so a rebuilt
box comes back in the mode it was left in. The history log
(`mode-transitions.log`) is in both backups. The daily data backup and its
restore deliberately leave the mode alone: restoring posts must never switch
the box into or out of Emergency Mode. Requests in flight
(`data/mode-request/`) are never saved.

## 6. Tests

`tools/test_emergency_mode.py`, all in scratch folders as an ordinary user
(the program honours `PIRATEBOX_MODE_TEST_ROOT` only when not root):
switching saves and logs once in the Stats format; power loss comes back in
the saved mode; nothing saved or a damaged file starts Normal; no temp files
left; a failed save still switches and says so; adopt never changes the mode;
usage and sources; the three sudo lines still work; admin requests applied,
and old/future/junk/links/folders/oversize refused with link targets
untouched; the website, OLED and LCD readers agree on every content; the PHP
route's request format is the one the program accepts; the admin page enters
and leaves, needs confirmation and a fresh token, reports a missing service
honestly and refuses visitor Wi-Fi; the installer's dry run changes nothing,
install keeps Emergency/Normal as found and proves the route, failure and
rollback restore the previous files; the units verify and are hardened.
