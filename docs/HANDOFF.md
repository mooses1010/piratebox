# Handoff: end of session 2026-12-21

Written at the operator's request before they shut the box down to wire the
MPR121 touch keypad. The session that wrote this is gone. **Check every claim
here against the live state first** (`CLAUDE.md` section 1); where they disagree,
the live state wins. Replace this file at the end of the next handoff rather
than appending; history lives in `docs/CHECKPOINTS.md`.

## 1. State when the box was switched off

| | |
|---|---|
| Git | `main` = `origin/main` (pushed); no worktrees; nothing uncommitted except `docs/WEB-AUDIT.md` |
| `docs/WEB-AUDIT.md` | **local and untracked on purpose** - it describes unpatched weaknesses and the repository is public. Never `git add` it, never `git add -A`, no details from it in commits or pushed docs |
| Live web | `VERSION` = `0900ebe` (Phase 3 + weather fix; later commits are documentation only) |
| FieldSync | installed by the operator 2026-12-21 21:08, identical to the repo |
| Mode | **Normal**, saved (by admin, 2026-12-21 18:37). Travel Mode off |
| Services | all active, none failed; up since 2026-12-18 19:46 until the operator's shutdown |
| Touch keypad | software installed, `piratebox-touch` disabled, `/etc/piratebox/touch.conf`: `approved=no`, `panel=mpr121`, **`bus=7`**, `address=0x5a`; "Use the panel" off on `/admin/panel.php` (after the power cycle: wired to bus 1, found at 0x5a, operator set **`bus=1`** at 21:43) |
| Safe shutdown | **installed** (files dated 2026-12-20 04:16, identical to the repo) although `CHECKPOINTS.md` 2026-12-20 says "not installed" - that entry predates the install. **Never yet run for real**: the operator's shutdown for the keypad is the first |

## 2. Finished

- **Phase 1** (web security, HTTPS admin enforced), **Phase 2** (community boards,
  moderation, Emergency Mode saved across restarts), **Phase 3** (readability, phones,
  accessibility; weather observation reliability) - all complete and pushed. Details:
  `docs/CHECKPOINTS.md` (three 2026-12-21 entries), `docs/READABILITY.md`,
  `docs/FIELDSYNC-DESIGN.md` section 16.
- **Phase 3 acceptance:** desktop browser checks passed (operator). **Deferred, not
  manually verified:** phone, tablet and physical-keyboard checks; the operator accepted
  the automated results and will report problems found in normal use. Do not record
  them as verified.

## 3. First checks after the power-up (read-only)

**Done 2026-12-21 21:37-21:43** (details: `docs/CHECKPOINTS.md`, "After the power cycle"):
orderly stop recorded (reason `command`, 21:28:31), last stage and farewell not readable
back; RTC set the clock, chrony synced in 15 s, oscillator-stop flag seen again (known);
mode restore ran, Normal, saved, no transition; no failed units; `0x50000` with early
undervoltage messages (known supply condition). Keypad found: `bus 1, address 0x5a: an
MPR121`. Operator set `bus=1` in `touch.conf` at 21:43. The original list follows.

This power cycle exercises three things for the first time. Look, record, change nothing:

1. **Safe shutdown evidence** (`docs/SAFE-SHUTDOWN.md`): the power journal's record of
   the last shutdown (reason, last stage reached), the farewell texts the operator saw.
2. **Emergency Mode boot restore** (`docs/EMERGENCY-MODE.md`): `piratebox-mode-restore`
   ran at start-up, `sudo set_piratebox_mode.sh status` says Normal, saved, and no
   transition was logged. This is part of the deferred hardware acceptance test
   (persistence through a real power cycle) - record what was seen; it was a Normal ->
   Normal restart, so Emergency persistence itself remains untested.
3. **Clock after a full power loss** (the UPS was switched off): the RTC set the time at
   boot (`journalctl -k | grep rtc`), the oscillator-stop flag, chrony's state.

Then the usual: `systemctl --failed`, `/run/piratebox/status.json` (UPS block fresh),
`vcgencmd get_throttled`, `cat /var/www/html/includes/VERSION`.

## 4. Next: the touch keypad on bus 1

**Operator's revised plan (deliberate change from the bus 7 recommendation):**

| Wire | Contact | To |
|---|---|---|
| black | GND | 3.3 V breadboard expander, ground |
| white | VCC | 3.3 V breadboard expander, 3.3 V (**never 5 V**) |
| grey | SCL | expander SCL = bus 1 (GPIO3, pin 5) |
| purple | SDA | expander SDA = bus 1 (GPIO2, pin 3) |
| - | IRQ, ADD | not connected; expected address **0x5A** |

Shared with: UPS controller 0x2D (**never write to it**), OLED 0x3C, battery monitor
0x43, RTC EEPROM 0x57, RTC 0x68. A spare distribution board is ready for moving the
keypad to the LCD's bus 7.

**The full acceptance list is in `docs/TOUCH-PANEL.md` section 4, "Bus 1: the operator's
choice (2026-12-21)", followed by the checklist.** In short:

1. Detect without disturbing: `piratebox_touch.py find --wired` (installed in
   `/usr/local/bin`; no sudo; reads
   three registers at 0x5A-0x5D only). **No `i2cdetect` on bus 1.**
2. UPS readings, RTC and OLED all still work - before, after, and during the tests.
3. Pull-ups, bus stability (long `watch --wired` runs, error counters, journals),
   polling overhead.
4. OLED at **Maximum Flair** together with keypad polling: missed taps, frame times,
   complete battery readings.
5. Electrode map, sensitivity, calibration (`watch --wired`, `test --wired`), then
   **through the enclosure lid**.
6. **Fallback to bus 7** if bus 1 is unreliable.

**Progress 2026-12-21 22:46 (bare board, details in `docs/CHECKPOINTS.md`):** steps 1, 2,
4 (33 min with Maximum Flair) and the bare-board part of 5 passed on bus 1: no transfer
errors, losses or restarts, no missed taps, UPS/RTC/OLED unaffected, undervoltage rate
unchanged (existing supply condition). Electrode map correct. Keep wires away from the back
of the pads (they make key 2 read as touched). Bare-board `test` suggested 60 for all keys:
not entered. **Next:** `test --wired` through the lid, then thresholds (operator's decision),
step 3's pull-up note, and a short run with the OLED in Normal. Only one keypad program at
a time (a `test` started during a `watch` resets the chip).

**Update 2026-12-21 23:25: the panel is ACTIVATED** (operator: `approved=yes`, `activate`, "Use the
panel" on). The hard limits below are superseded by that; see `docs/CHECKPOINTS.md` "Keypad panel
activated". Open: permanent mounting (wire routing requirement), final sensitivity (key 1, BACK), the 3.3 V
measurement at the board, printed labels, one deliberate panel-initiated shutdown. No further
extended keypad tests; ordinary interface issues are refined through normal use.

**Hard limits until the operator accepts the hardware (superseded 23:17, kept for history):** no `approved=yes`, no
`install_touch.sh activate`, "Use the panel" stays off, no menu actions. `watch` and
`test` on bus 1 need `bus=1` in `touch.conf` - a root file the **operator** edits
(`sudo nano /etc/piratebox/touch.conf`); this session's sudo covers only the web deploy
and the mode switch. Do not change live configuration without the operator.

## 5. Also pending

- **Larger OLED: deferred indefinitely** (operator, 2026-12-21). The 2.42" SSD1309 is not
  arriving; `docs/OLED-FLAIR.md` "Other displays" stays prepared. It is not a prerequisite for
  accepting the current hardware. If one is ever fitted to bus 1, repeat the keypad coexistence run.
- **Phase 4 (The Bridge): prototypes only.** Started 2026-12-21 on branch `phase4-bridge` (worktree
  `../piratebox-bridge`), nothing deployed, nothing merged until the operator has reviewed it.
  Implementation is not approved. Phase 5 (Quarterdeck) is preliminary exploration only.
- **Safe shutdown follow-ups** (`docs/IMPLEMENTATION-ROADMAP.md`): review the first real
  shutdown (section 3 above), measure the drain, decide on a real power-off.
- **Emergency Mode persistence through a real power cycle** - deferred hardware test
  (section 3 gives a first Normal -> Normal data point).
- Older scripts using `| grep -q` under `pipefail` - open, for later review.

## 6. Standing rules worth repeating

- Push only to `origin`; `upstream` stays push-disabled.
- No package installs, reboots, shutdowns, firmware, power-threshold or GPIO changes
  without the operator. The operator does the physical work and the power cycles.
- Never write to the UPS controller (0x2D); never print or log the GNSS position or the
  home location.
- Leave the box in Normal Mode; test Emergency Mode only with `PIRATEBOX_MODE_TEST_ROOT`.
- Work on a branch in a worktree; preview, verify live, record.
