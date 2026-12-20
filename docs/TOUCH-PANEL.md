# The five-button touch panel and the onboard menus

Five TTP223 touch modules behind the enclosure's clear lid, menus on the 20x4 LCD,
faces on the OLED, and a lock against accidental touches.

**State on 2026-12-18: software finished and tested without a panel. The buttons are
not wired, not approved and not read.** What only the real hardware can tell is
listed in section 4. The old mechanical button keeps working until section 9.

Off three times over, like the LCD: `piratebox-touch.service` is not enabled,
`/etc/piratebox/touch.conf` says `approved=no`, and the switch on the admin page is
off. Without a panel the LCD behaves exactly as before (a test compares them).

## 1. The buttons

| Button (top to bottom) | Label | Does |
|---|---|---|
| 1 | ▲ UP | previous entry or page; **YES** to a question |
| 2 | OK | select; **NO** to a question |
| 3 | ▼ DOWN | next entry or page |
| 4 | BACK | one step back; leaves a question without doing anything |
| 5 | MENU | main menu; again: closes it |

Labels for the lid, in this order: `▲` `OK` `▼` `BACK` `MENU`, with the small figures
1 to 5 beside them. The figures matter: questions and the unlock sequence use them.

There are no hidden functions: no long press, no double tap, no two buttons at once.
A tap counts when the finger leaves. The only place where a button means something
else is a question, and the display then says so:

```
 Start a new trip?

1:YES  2:NO   4:BACK
```

YES is deliberately not on OK. Tapping OK twice by accident opens a question and
answers it with NO.

## 2. What the display does

**Untouched**, the pages turn by themselves, as before. **Any touch** stops that at once:

- **Up / Down**: the page before or after. Longer pages go screen by screen.
- **OK**: what belongs to this page (keep it on screen, related pages, trip actions).
- **Back**: the short help; on a kept page, the pages turn again.
- **Menu**: the main menu.
- For 2.5 seconds the last row shows the key `▲▼page 2:more 5:menu` (can be switched off).

After 30 seconds without a touch (10 to 600, admin page) the pages turn again, an open
question is dropped and nothing is done.

```
MENU            2/10      title, position
 Trips & voyages          ▶ marks the entry OK will take
▶Power      est 83%       ▲ ▼ at the right edge: there is more
 Around me         ▼
```

| Main menu | Contents |
|---|---|
| !Weather alert, Trip or Voyage | only while there is one: straight to its page |
| Trips & voyages | start, show, pause, resume, end a trip; voyage under way; past trips and voyages; travel records; navigation |
| Power | charge and time left; battery in detail |
| Around me | climate and light, weather and alerts, navigation, temperature probes, time and date |
| Mesh & network | mesh radio; Wi-Fi and network |
| Ship's systems | overview, health, services, hardware |
| Captain's Log | rank and XP, standing orders, achievements, personality, latest entries, so far |
| Talk to me ♥ | section 5 |
| Display | keep one page, presentation (`docs/LCD-FLAIR.md`), page time, light off, status on the OLED |
| Lock controls | section 3 |
| How to use this | two screens of help |

**Trips** use the Voyage Computer's own commands; the panel can give four of them:
start, pause, resume, end. Every one asks first. Setting a trip to zero and deleting
history are refused by the supervisor if they come from the panel. Voyages go on by
themselves, whatever is done here. Units, and whether speed and trips may be shown,
follow the existing settings.

**Not on the panel, on purpose:** shutdown, restart, Emergency Mode, network, power
protection, deleting anything. The interface has no way to do any of them; they stay
where they are (SSH, `set_piratebox_mode.sh`).

### Why a touch cannot do the wrong thing

- A tap counts only if the finger came down **after** the present screen was on the glass.
- OK takes the entry that was drawn. If that has gone meanwhile, the list is drawn again.
- A warning throws an open question away.
- A command the Voyage Computer has not taken within ten seconds is void. The display
  says "No answer yet" instead of trying again.

## 3. The lock

For transport, rain, cleaning or leaving the box alone. **Menu, "Lock controls", 1 for
yes.** Or by itself after 1 to 240 minutes without a touch (admin page; off by default).

While locked, pages turn, the personality lives on and warnings appear as always. A tap
does nothing but show for ten seconds:

```
  CONTROLS LOCKED
 Tap in this order:
    5 1 4 2 5 3
    █ █ ▲
```

| Rule | Why |
|---|---|
| The first touch only shows the instructions | it is never part of the sequence |
| 6 single taps, at most 5 s apart | |
| Never the same or a neighbouring button twice in a row | drops, wiping and sleeves touch neighbours or one spot |
| Wrong button, overlap, unclear touch, waiting too long: from the beginning | half a sequence never waits for the rest |
| 6 failed starts in two minutes: deaf for 1 min, then 2, 4, 8, 10 | constant noise gets few tries, and the display rests |
| The tap that opens does nothing else | the next screen wants a new tap |
| Kept over restarts and reboots (`/var/lib/piratebox-panel/lock.json`) | an unreadable file counts as locked |

**Admin page:** "Lock the controls" / "Open the controls" on `/admin/panel.php` works
also when the buttons do not. It needs the LCD service, not a working LCD. The sequence
can be changed there (4 to 8 taps); weak ones are refused with the reason.

**This is no protection against people.** The display shows the sequence.

### Why not "hold 1 and 2, tap 3 ten times"

- **Holding is what a TTP223 is worst at.** It adjusts itself to what it feels; a resting
  finger slowly becomes the new "nothing", and the output drops by itself. Sources disagree
  on when (some seconds to over ten), and it varies with the module and the lid.
- **Two held buttons next to the third** are exactly the neighbour influence the filter has
  to refuse. The combination would only work with that protection removed.
- **Ten taps on one spot is what a dripping drop does**, and water over two pads is what a
  hold of two looks like. Rain could produce it.

A sequence of single clean taps needs none of this. Simulated: an hour of mixed noise never
opened it. The worst case, perfectly clean random taps on all five buttons day and night
without a pause, opened it on 3 of 120 simulated days. Real rain also produces overlaps,
which spoil a sequence.

## 4. Wiring and acceptance

**Never 5 V.** At 5 V the module's output would put 5 V on the Pi's pin and destroy it.

| Module | Output to | Physical pin |
|---|---|---|
| 1 (top) | GPIO13 | 33 |
| 2 | GPIO19 | 35 |
| 3 | GPIO26 | 37 |
| 4 | GPIO16 | 36 |
| 5 (bottom) | GPIO20 | 38 |
| all VCC | 3.3 V, spare contact of the breadboard that feeds OLED and clock | |
| all GND | ground of the same breadboard | |

Pads A and B of every module stay open: output high while touched, nothing stored. A
strip mounted upside down needs no new wiring: `order=reversed` in `touch.conf`.

**Keep the outputs away from pin 22 (GPIO25).** The old button's program would take a
steady signal there for a four-second press and switch PirateBox off.

Do these in order. Nothing before step 8 enables anything.

1. [ ] Software installed (section 7). Power off: `ssh`, then `sudo systemctl poweroff`.
2. [ ] Wire VCC and GND only. Power on. Multimeter: 3.3 V on every module's VCC (3.2 to 3.4).
3. [ ] Each output against ground: **below 0.3 V untouched, about 3.3 V while touched, back
       after letting go.** An output that is high untouched, or stays high, has its pads set
       differently: do not connect it.
4. [ ] OLED, clock and LCD work as before. Power off, connect the five outputs, power on.
5. [ ] `piratebox_touch.py watch --wired` (no sudo; passes nothing on). Wait four seconds:
       all five say `--`. Touch each: the right number, nothing else.
6. [ ] **Before gluing anything:** hold the strip against the inside of the lid as it will be
       mounted, then `piratebox_touch.py test --wired`. It asks for five taps on every button
       and reports reactions of neighbours. Wanted: five times GOOD.
7. [ ] `watch` again with the closed box: a wet cloth over the panel, a few drops, a palm, the
       box in a bag. Taps may be refused; they should hardly ever count. Note the totals.
8. [ ] `sudo nano /etc/piratebox/touch.conf`, `approved=yes`, then
       `sudo bash tools/install_touch.sh activate`, then "Use the buttons" on `/admin/panel.php`.
9. [ ] Use it for real: menus, a short trip from start to end, heart with the smile on the
       OLED, a warning (pull a commissioned sensor) over an open menu, lock, rain on the
       locked panel, open, restart with the lock on.
10. [ ] Some days of normal use before section 9. Look at the counters on the admin page.

Mounting: flat against the lid without an air gap (thin double-sided tape over the whole
module; an air gap costs far more sensitivity than plastic), wires leading away from the
pads, no metal or wires right behind them. If the lid proves too thick, the modules have a
pad for a small capacitor: bigger means *less* sensitive, so leave it empty.

## 5. Personality

"Talk to me" has: say hello, show your heart, how are you, tell me something, who are you,
toss a doubloon, pet the parrot, animations (`docs/LCD-FLAIR.md`), Silly Mode. Answers about its health come from real
readings and nothing else. Who says hello four times in three minutes is noticed.

**No XP, achievement or order counts any of it**, and the interface cannot write to the
progression. The heart still comes by itself as set on the LCD page.

**OLED and LCD** stay two independent displays:

| | OLED |
|---|---|
| heart on the LCD | smiles, with two hearts |
| trip started, paused, ended; locked, opened; talk | a fitting face and a word or two |
| page turned, menu opened | a short glance or blink, only in Silly Mode |
| level, achievement, order | its own pages as before; never covered by a face |
| Emergency Mode, fault | its serious pages; no faces |
| supply or sensor warning | face with the usual "!" |

Faces are a layer over the OLED's own page and last for seconds. If the OLED is missing,
nothing else notices.

**If the LCD is missing, switched off or kept dark by a protection**, the same buttons turn
the OLED's pages: 1 and 3 back and forth, 5 to the first, 4 (or 30 s) lets them turn by
themselves. No menus there: nothing may be started on a display that cannot show the
question. If the controls are locked the OLED shows the sequence instead.

## 6. Warnings, light, power

- **Critical battery and shutdown** take the LCD and keep it. No button removes them.
- **Other warnings** come at once over any menu, animation or message, for six seconds, and
  again every 30 seconds while somebody is using the buttons. Then the menu is back where it
  was, without the question.
- **Entering Emergency Mode** closes the menus and shows its page. The menus still open.
- **The light:** stealth, "always off", low battery and weak 5 V win over every touch,
  including the 60-second wait. Only in *night hours* does a touch switch the light on, for as
  long as the buttons are used; that first touch does nothing else. "Light off" in the menu
  holds until the next touch, and never hides a critical warning.
- No shutdown threshold or other power protection was changed.

## 7. Installing, undoing

```
cd ~/piratebox
sudo bash tools/install_touch.sh install
```

Installs the menus, the lock, the OLED's answers and the admin page, and restarts three
PirateBox services one after the other: hardware supervisor (a few seconds without
sensors), OLED (XP checked before and after), LCD. Each part that does not come back
healthy is put back by itself. **It reads no new pin and enables no new service.**

| Command | Does |
|---|---|
| `... install_touch.sh activate` | starts reading the buttons; refuses while `approved=no` |
| `... install_touch.sh deactivate` | stops that; everything else stays |
| `... install_touch.sh undo FOLDER` | LCD program and Voyage Computer as before (the folder is printed by `install`) |
| `... install_touch.sh retire-button --panel-accepted` | section 9 |
| `... install_touch.sh restore-button` | brings the old button back |

A new installation (`recovery/install.conf`, `touch = yes`) gets the software and
`approved=no`, never a running input service. The admin page's choices are in the backup.

## 8. Settings, preview, diagnostics

All on `/admin/panel.php`: use the buttons, timeout, trips at the panel, lock after, unlock
sequence, talk to me, OLED answers, night light, filter times. Kept in
`/var/www/html/data/touch.json`.

**Preview** ("Try it", also on `/admin/lcd.php`): five buttons, LCD and OLED, upright or
lying. It sends the presses with their times to the LCD program, which plays them through
the real filter, menus and display code and returns the dots. "Touch 2 and 3 together" and
"Brush over 1" show refusals, "Begin locked" the lock. It changes nothing: its actions are
other objects than the real ones.

**Live buttons** shows the five inputs, counts per button, what was refused and which
buttons were touched together. `piratebox_touch.py watch --wired` shows the same on the
command line while the service is stopped.

| The filter refuses | Setting |
|---|---|
| anything in the first 3 s, and a button touched since the start until it was free for 1 s | |
| two or more buttons at once, also if they only overlap | |
| shorter than 40 ms, longer than 1.2 s | admin page |
| sooner than 120 ms after the last tap | admin page |
| a button that stays on for 8 s ("stuck"), or changes 14 times in a second ("noisy"), until it was free for 1 s; the others go on working | |
| everything while two buttons are stuck or noisy ("panel wet or covered") | |
| everything for 5 s after 6 refusals within 10 s | |

## 9. Retiring the old mechanical button

| Old button (GPIO25, pin 22) | Now |
|---|---|
| one press: status on the OLED | Menu, Display, "Status on the OLED" |
| two presses: Silly Mode | Menu, Talk to me, "Silly Mode" |
| held for 4 s: shutdown | **not on the panel.** `ssh`, then `sudo systemctl poweroff` |

**Think about the last row first.** After this step there is no way to switch PirateBox
off properly at the box itself; that needs a phone or computer with SSH. The automatic
shutdown at low battery is separate and unchanged. If that is a concern, keep the button:
it and the panel do not disturb each other.

Once section 4 is complete:

```
sudo bash tools/install_touch.sh retire-button --panel-accepted
```

It refuses unless the panel is running. It removes the service, its program and the
permission of the `piratebox-gpio` account to power off, and keeps copies in
`/var/lib/piratebox-touch/old-button`. Then, with the power off, remove the two wires
(pins 22 and 9).

To be changed in the project afterwards, not before: `buttons = no` in
`recovery/install.conf.example`; the rows of GPIO22, 23, 24, 25 and 27 in
`docs/HARDWARE-INTEGRATION-DESIGN.md` section 2 and `data/gpio-wiring.json` (and its test);
`shutdown_button` in `includes/capability_state.php`, which always says "available"; the
button rows in `docs/CAPABILITY-REGISTRY.md` and `CLAUDE.md` section 2. The program, its
tests and `setup_piratebox_button.sh` can stay in the project as a way back.

The Emergency toggle's pin (GPIO17) is not touched by any of this.

## 10. If something is wrong

| What you see | Look at |
|---|---|
| Nothing reacts | `/admin/panel.php`, "State". Locked? Switched off? Then "Live buttons" |
| A button says `stuck` | let go, dry the lid; if it stays, its pads or its wire |
| `panel wet or covered` | dry it; taps count again one second later |
| Many `overlap`, always the same pair ("Together") | those modules are too close or share a wire bundle; more distance, shorter wires |
| Many `too short` | lid too thick or an air gap; last resort: shortest tap 20 ms |
| The wrong button reacts | order of the wires; upside down: `order=reversed` |
| Taps while nobody is there | `watch` beside the radio sending and the charger plugged in; keep the wires away from antennas |
| "No answer yet" on starting a trip | hardware supervisor: `systemctl status piratebox-esp32-supervisor` |
| "Trips are started and ended on the admin page here" | switched off on the admin page, or the supervisor is an older version |
| Locked and the buttons do not work | "Open the controls" on `/admin/panel.php` |
| Emergency brake | `sudo bash tools/install_touch.sh deactivate` |

## 11. How it is built

```
5 x TTP223 -> piratebox_touch.py -> /run/piratebox-lcd/touch.sock -> piratebox_lcd.py
              (filter, no rights)                                     + piratebox_lcd_ui.py (menus, lock)
                     |                                                     |            |
                     | if the LCD program is not running                   |            +-> /run/piratebox-lcd/trip-request.json
                     v                                                     v                -> hardware supervisor (4 commands)
              /run/piratebox-sensors/touch.sock -> piratebox_oled_daemon.py + piratebox_oled_panel.py
```

- **The input service may do next to nothing.** An account that exists only while it runs,
  no capabilities, no network, one device file. It is deliberately *not* `piratebox-gpio`:
  that account may switch the box off for the old button. It sends button numbers; it knows
  no commands.
- **The LCD program knows five actions**: the four trip commands and Silly Mode. The panel
  adds no shell command and no administrative right to it.
- **The menus are pure logic** (buttons, data and time in; four rows out), so the service,
  the preview and the tests run the same code.
- Special characters: never more than the display's eight at once, checked by the tests for
  every screen. The heart still has all eight for itself while it plays.

**Cost, measured on this Pi 3B+:** filter 0.07 ms per tap; one round of menus or pages
about 1 ms plus 2 ms for reading reports, once or twice a second. LCD program 20 MB.
Input service: 12 MB with the GPIO library loaded; next to no processor time is expected,
as it sleeps until a line changes and looks once a second, but it has not run on real lines yet.

## 12. What was tested, and what was not

**Automatic, all passing:** `tools/test_touch.py` (filter, lock, every screen in four
situations and two unit systems, questions, random walks, warnings, light, missing LCD or
services, trips, preview), `tools/test_touch_web.php` (admin page over HTTP, rights, the
same rules in PHP and Python), `tools/test_touch_js.py` (the page's script), and a run of
the real OLED program in `tools/test_progression_reliability.py`.

**Simulated only.** Everything in section 4: how the modules behave electrically, through
this lid, beside each other, wet, beside the radios; the GPIO library with real lines; how
quick and readable it feels; how it looks in a browser on a phone.

**Found on the way:** the OLED's "smiling" mouths had been drawn upside down since the
expressions were made. Fixed with this work, so all its happy faces now smile.

