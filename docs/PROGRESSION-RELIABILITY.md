# Progression reliability

Status: built and tested 2026-12-16. Live once the operator has run
`sudo bash tools/update_progression.sh` (the web parts deploy separately).
Covers how XP, achievements and history are kept, not what they contain.
Spoilers stay out of this file.

## What was wrong
- The daemon saved only at startup and on a level-up or achievement, and not
  on stop. Every restart threw away the uptime, XP and counters since then:
  4.1 days measured from the power journal for 6-10 December, up to 3.0 more
  before the unexpected stop of 13 December, and 3.2 held only in memory on 16
  December. Earlier losses cannot be measured and were not reconstructed.
- A damaged save was silently replaced by a new level 1 device.
- With no OLED attached nothing was recorded at all.
- Each tick counted as 3 s but took about 3.16 s.

## How it works now
| Event | Result |
|---|---|
| Normal running | Saved every 5 min; within 45 s of any XP, achievement, counter or log entry |
| Service stop, reboot, button or low-battery shutdown | Saved on SIGTERM |
| Power cut | Loses at most the last 5 min |
| Damaged main save | Set aside as `.damaged-*` (newest 3 kept); `.previous`, then `.daily`, is used |
| Every copy damaged | Nothing is earned or overwritten until the operator restores or resets; the OLED keeps working |
| OLED missing or unplugged | Progression carries on; the display is retried every 20 s |
| Second daemon | Refused by a lock (`writer.lock`); it shows pages but never writes |

- All files are in `/var/lib/piratebox-oled/`. The schema version is unchanged,
  so old code can read a new save (this is what rollback relies on).
- Uptime is measured with the monotonic clock; a clock correction changes nothing.
- "Voyages Begun" counts boots, not daemon restarts.
- `tools/backup_piratebox_data.sh` (6-hourly) includes the save and the Silly
  preference. `restore_piratebox_data.sh ARCHIVE --progression` restores only
  Progression; a normal restore never touches it.
- The web export carries `saved_at`, so figures from a stopped daemon show as
  stale. It lists earned achievements only: no date means "date not recorded".

## Corrected behaviour
- Ambient encounters use a rate per hour on screen instead of "whatever is
  eligible wins this tick". Secrets now average about 150-230 eligible hours,
  on top of their cooldowns.
- Content that could not appear now can: the waking reactions (a condition
  with the wrong signature raised on every roll), the two-day reunion, the
  light-sensor secret (readings were not passed in), and the low end of the
  sociability and vigilance traits with their mood and mannerism.
- Sociability and vigilance relax by elapsed time (half-life 14 and 30 days)
  instead of per tick. Existing values carry over and drift from there.
  "Untested" means no Emergency Mode exercise yet.

## Silly Mode
- `/tmp/piratebox/silly` is still the only switch, for the CLI and the button.
  The daemon remembers the last choice in `silly-mode.json` and restores "on"
  after a boot. Within a boot the switch always wins.
- Asleep, the face shows clock, battery and status in turn, 8 s every 80 s.
  Emergency Mode and faults still take the display first.

## The one-time memory rescue
`tools/progression_memory_rescue.py` reads the old daemon's state out of
`/proc/PID/mem`, read-only, with the process paused for about a second. It
accepts only a plausible continuation of the save on disk. The update script
runs it when the running daemon predates this change, and stops without
restarting anything if it fails. CPython 3.13 only.

## Tests
`tools/test_progression_reliability.py` runs the real daemon in a child process
on isolated data: stop, kill, 25 random kills during writes, damage at every
part of the file, display absent or unplugged, a second daemon, reboot, and
Emergency/fault priority.
