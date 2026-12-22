# The touch panel and the onboard menus

A twelve-key capacitive keypad (MPR121) behind the enclosure's clear lid, menus on the
20x4 LCD, faces on the OLED, and a lock against accidental touches.

**State on 2026-12-21: software installed and tested on a simulated keypad; the keypad has
arrived and the operator is wiring it to bus 1 (the shared bus with clock, OLED and battery
monitor), a deliberate change from the bus 7 recommendation below - see "Bus 1: the
operator's choice (2026-12-21)" in section 4.** Not yet detected, not approved, not read;
`touch.conf` still says `bus=7` and `approved=no`. What only the real hardware can tell is
in sections 4 and 12. The old mechanical button keeps working until section 9.

The first design, five single TTP223 modules, stays available as an alternative
(`panel=ttp223`, section 13). Same menus, same filter, same lock.

Off three times over: `piratebox-touch.service` is not enabled, `/etc/piratebox/touch.conf`
says `approved=no`, and the switch on the admin page is off.

## 1. The keys

```
 1 BACK      2 ▲      3 MENU
 4 ◀         5 OK     6 ▶
 7 NO        8 ▼      9 YES
10 TALK     11 DISPLAY  12 LOCK
```

| Key | On a page | In a menu | In a list or detail | On a question |
|---|---|---|---|---|
| ▲ ▼ | less or more about the same thing | up, down | up, down | |
| ◀ ▶ | other page | back, open | other trip, voyage or medal; else up, down | |
| OK | what belongs to this page | open | next screen | nothing |
| BACK | one step back | one step back | one step back | leaves it |
| MENU | main menu; again: closes it | same | same | leaves it |
| NO | keep this page here; again: let pages turn | three up | | **no** |
| YES | animated picture of this page | three down | | **yes** |
| TALK, DISPLAY, LOCK | open that menu or question; again: close it | same | same | leaves it |

Labels to print at real size: `/admin/panel-labels.php`.

**Sideways is "another one", up and down is "more of it".** Below *Power* lie the battery's
details, below *Trip*, *Voyage* and *Navigation* the travel records, below *Health* services
and hardware, below *Captain's Log* orders, figures and character. Down stops at the end.

**YES on a page** plays that page's pictures from Flair (charge, 20 hours of voltage or air
pressure, compass, satellites, mesh traffic...), also in Normal. Any key ends it. While an
animation from the gallery runs, ◀ ▶ go to the previous or next one.

**The last row can be changed** on the admin page: talk, display, lock, animations, trips,
power, weather, mesh, time, or nothing. Everything stays in the menu too. The other nine are
fixed, because questions and the help name them.

No hidden functions: no long press, no double tap, no two keys at once. A tap counts when
the finger leaves.

### Asking and confirming never share a key

Questions are opened by OK, ▶ or LOCK and answered by YES only. YES never opens one. Pressing
the same key again, whichever it was, cannot confirm (tested for every key). OK does nothing
on a question, so an accidental double tap leaves it standing:

```
  Start a new trip?


NO  (tap one)    YES
```

## 2. What the display does

**Untouched**, the pages turn by themselves, as before. **Any key** stops that at once. For
2.5 seconds the last row shows `◀▶page ▲▼more OK:do` (can be switched off). After 30 seconds
without a touch (10 to 600, admin page) the pages turn again, an open question is dropped and
nothing is done.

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
| Display | keep one page, presentation (`docs/LCD-FLAIR.md`), page time, light off, the OLED: its presentation (`docs/OLED-FLAIR.md`), play one item, status |
| Lock controls | section 3 |
| How to use this | four screens of help |

**Trips** use the Voyage Computer's own commands; the panel can give four of them:
start, pause, resume, end. Every one asks first. Setting a trip to zero and deleting
history are refused by the supervisor if they come from the panel. Voyages go on by
themselves, whatever is done here. Units, and whether speed and trips may be shown,
follow the existing settings.

**Safe shutdown** (Power, "Shut down safely"): two questions, the second answered with two
different keys, then five seconds in which any touch stops it. `docs/SAFE-SHUTDOWN.md`.

**Not on the panel, on purpose:** restart, Emergency Mode, network, power protection,
deleting anything. The interface has no way to do any of them; they stay where they are
(SSH, `set_piratebox_mode.sh`).

### Why a touch cannot do the wrong thing

- A tap counts only if the finger came down **after** the present screen was on the glass.
- OK takes the entry that was drawn. If that has gone meanwhile, the list is drawn again.
- A warning throws an open question away.
- A command the Voyage Computer has not taken within ten seconds is void. The display
  says "No answer yet" instead of trying again.

## 3. The lock

For transport, rain, cleaning or leaving the box alone. **LOCK, then YES.** Also Menu, "Lock
controls". Or by itself after 1 to 240 minutes without a touch (admin page; off by default).

While locked, pages turn, the personality lives on and warnings appear as always. A tap does
nothing but show for ten seconds where to tap. The picture at the right is the keypad:

```
CONTROLS       . . █
LOCKED         . . .
Tap MENU       . . .
3 of 6         . . .
```

Preset: BACK, LOCK, MENU, TALK, ▶, ◀: corner to corner, then right and left.

| Rule | Why |
|---|---|
| The first touch only shows the instructions | it is never part of the sequence |
| 6 single taps (5 to 8 can be set), at most 5 s apart | |
| Each key at least two rows or two columns from the last | drops, wiping and sleeves touch neighbours or one spot |
| At least four different keys | |
| Wrong key, overlap, unclear touch, waiting too long: from the beginning | half a sequence never waits for the rest |
| 6 failed starts in two minutes: deaf for 1 min, then 2, 4, 8, 10 | constant noise gets few tries, and the display rests |
| The tap that opens does nothing else, and the next one only clears the message | nothing happens by surprise after unlocking |
| Kept over restarts and reboots (`/var/lib/piratebox-panel/lock.json`) | an unreadable file counts as locked |

**Admin page:** "Lock the controls" / "Open the controls" on `/admin/panel.php` works also
when the keys do not. It needs the LCD service, not a working LCD. The sequence can be
changed there; weak ones are refused with the reason.

**This is no protection against people.** The display shows the sequence.

Simulated: an hour of drops and wiping over the lid never opened it. Perfectly clean random
taps on all keys, day and night without a pause, opened it once in 8,400 simulated days (the
five-button sequence: 3 in 120).

Holding and two fingers at once are not used, although the chip can report both: whether they
are reliable through this lid is not known, and water over two pads looks like two fingers.

## 4. Wiring and acceptance

### The board

Red, 48 x 79 mm, chip and connector holes on the back, the twelve pads on the flat front. It is
a copy of SparkFun's open keypad design (SEN-12017); its published drawings give the figures
marked (S). **The copy itself is to be checked on arrival.**

| | |
|---|---|
| Pads | 12.7 mm, 15.24 mm from middle to middle, so 2.5 mm apart (S). A fingertip can reach two: aim for the middle |
| Electrode numbers, pad side, connector below | 3 7 11 / 2 6 10 / 1 5 9 / 0 4 8 (S, and as seen in the listing) |
| Contacts | GND, SDA, SCL, IRQ, ADD, VCC (listing; the original has no ADD contact) |
| Supply | 3.3 V; the chip allows 2.0 to 3.6 V. **Never 5 V, on no contact** |
| Current | about 0.1 mA |
| Pull-ups on SDA, SCL | none on the original (S). None are needed: the bus has them |
| Address | 0x5A with ADD on ground. VCC gives 0x5B, SDA 0x5C, SCL 0x5D. (One table of datasheet Rev 4 swaps the first two; its pin description, NXP's AN3895 and every library say 0x5A for ground. `find` shows it) |
| ADD on the board | the original ties it to ground through a solder jumper (S). If the copy leaves it open, wire it to GND: an open ADD has no defined address |
| IRQ | **not needed, leave it open.** It only says "look"; the program looks 40 times a second anyway, and IRQ would cost a GPIO and a fifth wire |

### Which bus: the LCD's (bus 7) - the original recommendation, now the fallback

| Contact | Wire | To |
|---|---|---|
| VCC | white | 3.3 V: spare contact of the breadboard that feeds OLED and clock |
| GND | black | ground of the same breadboard |
| SDA | purple | the LCD's SDA wire: **GPIO5, physical pin 29** |
| SCL | grey | the LCD's SCL wire: **GPIO6, physical pin 31** |
| ADD | | GND, only if the board does not do it |
| IRQ | | nothing |

The whole spare breadboard contact (bus 1: SDA pin 3, SCL pin 5) **also works**, with one line,
`bus=1`, and no joint to make. Electrically and in load both are fine. Two things speak against it:

1. **The automatic shutdown at low battery reads the voltage over bus 1 and nothing else.** A wire
   pinched in the lid or a chip that holds the line would silence battery monitor, clock and OLED
   together, and without readings there is no safe shutdown. This is why the LCD already has a bus
   of its own. On bus 7 the same fault costs the LCD, without which the keypad has no menus anyway.
2. **The OLED sends every picture in one piece, about 92 ms on bus 1**, and it draws one when it
   answers a key. A short tap that falls into that time is not seen. IRQ would not help: the chip
   does not remember what was touched. The LCD program sends in pieces of at most 25 ms.

The chip has only these four addresses; none is in use on either bus.

**Permissions follow the choice:** the input service may open the LCD's bus. `activate` gives it
bus 1 instead only if `touch.conf` says so.

### Bus 1: the operator's choice (2026-12-21)

The operator decided to start on **bus 1**, through the existing 3.3 V breadboard expander that
already carries the clock, the OLED and the UPS's battery monitor, and to move to bus 7 only if
bus 1 proves unreliable (a spare distribution board is ready for that).

| Contact | Wire | To |
|---|---|---|
| GND | black | ground of the 3.3 V breadboard expander |
| VCC | white | 3.3 V of the same expander. **Never 5 V** |
| SCL | grey | the expander's SCL (bus 1: GPIO3, physical pin 5) |
| SDA | purple | the expander's SDA (bus 1: GPIO2, physical pin 3) |
| IRQ | | nothing |
| ADD | | not connected: expected address 0x5A (see "ADD on the board" above: if the copy leaves ADD open, the address is undefined, and `find` shows it) |

Devices already on bus 1: UPS controller 0x2D (**never written to**), OLED 0x3C, battery monitor
0x43, clock EEPROM 0x57, clock 0x68. The keypad's four possible addresses (0x5A-0x5D) collide with none.

The two concerns written above stay true and are what the acceptance below must measure:
the low-battery shutdown depends on bus 1 alone, and the OLED's transfers share the bus with the
keypad's 40 reads a second.

**Status 2026-12-21: bus 1 approved by the operator for continued use; panel activated 23:17
(checklist step 8); final hardware acceptance pending** (through the lid, thresholds, steps 7-11). Bare-board results: 0 transfer
errors in about 55 minutes of polling, no missed taps with Maximum Flair, UPS, clock and OLED
unaffected (`docs/data/keypad-bus1-2026-12-21.md`). **If a larger OLED is ever installed on bus 1, repeat
step 5 (coexistence) then** (it would send more bytes). The 2.42" purchase is deferred indefinitely
(2026-12-21), so this is not a prerequisite for accepting the current hardware.
**Only one keypad program at a time:** `watch`, `test` and the service each set the chip up when
they start, which the one already running reports as "restarted by itself".

**Acceptance on bus 1** (in addition to the checklist below, steps 3-7 read `bus 1` for `bus 7`):

1. **Detection without disturbing anyone:** `piratebox_touch.py find --wired` (reads three registers
   at 0x5A-0x5D only, writes nothing, never touches 0x2D). Do not run `i2cdetect` on bus 1.
2. **Everyone else still works:** battery monitor reads (`/run/piratebox/status.json` `ups` block,
   fresh, plausible voltage), clock (`timedatectl`, RTC readable, `/admin/clock.php`), OLED drawing,
   `vcgencmd get_throttled`. Before and after connecting, and again after steps 3-5.
3. **Pull-ups and bus loading:** each module may bring its own pull-ups (the Pi has 1.8 kOhm on
   GPIO2/3; OLED, RTC and UPS modules often add 4.7-10 kOhm). Note what the keypad board adds (the
   original has none). Many in parallel make the low level harder to pull down; watch for transfer
   errors rather than guessing.
4. **Stability:** a long `watch --wired` run (service stopped) while the battery monitor keeps
   reading; count transfer errors and lost connections on both sides; nothing in `journalctl` for
   `piratebox-oled`, the UPS reader or the clock.
5. **OLED at Maximum Flair with the keypad polling:** both at once for at least 30 minutes; taps
   while pictures are sent; how many short taps are missed; OLED frame times; battery monitor
   reads complete. Check how the OLED actually sends now (Flair sends changed pieces of at most 129
   bytes; a whole picture takes about 148 ms at the measured 98 kbit/s), since that decides how
   long the keypad waits.
6. **Polling cost:** CPU of the input program and bus time at 40 reads a second (OLED-FLAIR.md
   measured bus 1 at 15 % busy for Maximum Flair alone).
7. **Electrodes, sensitivity, calibration** (checklist steps 5-7), **through the closed lid.**
8. **Menu actions stay off** until the operator accepts the hardware: no `approved=yes`, no
   `activate`, "Use the panel" stays off.
9. **Fallback to bus 7** (table above) if any of 2, 4 or 5 shows trouble: power off, move the four
   wires to the spare distribution board on the LCD's bus, `bus=7` in `touch.conf`.

Changing `touch.conf` to `bus=1` (root, `sudo nano /etc/piratebox/touch.conf`) is needed before
`watch --wired` and `test --wired` look at bus 1; `find --wired` looks at both buses anyway.
`install_touch.sh activate` gives the input service bus 1 only when `touch.conf` says `bus=1`.

### Before it goes behind the lid

- **Solder from the back, and keep the front flat.** The holes go through the board: a normal pin
  header leaves solder points on the pad side, about 1 mm high, and an air gap between board and lid.
  Cut them flush, or leave the tape out there. An air gap weakens the signal far more than plastic does.
- Tape (3M 300LSE) over the whole face, pressed on without bubbles. It is hard to remove: **only after step 7.**
- Nothing metallic and no wires right behind the board; about 10 mm of air. Wires leave at the connector.
- **Installation requirement - wire routing (measured 2026-12-21):** the four wires must leave the
  connector straight away from the board and must never run behind the pads, not even for a short
  stretch, and must not be folded back under the board when the lid closes. With the bare board
  lying on its own wires, key 2 read as touched with nobody near (strength 10-14 over a threshold
  of 8) and reacted to taps on keys 10-12; it cleared the moment the board was lifted. Behind the
  lid the same coupling would show as a stuck key or wrong taps. Fix the wires to the lid or case
  near the connector so they cannot slide behind the board, and check with `watch --wired`
  (all twelve `free`) after closing the box. Figures: `docs/data/keypad-bus1-2026-12-21.md`.
- A thin lid is better. From NXP's guide, 12 mm pads: 1 mm of plastic gives about 54 counts, 2 mm
  about 21, at 1.8 V. Below about 8 it becomes unreliable; then the lid is too thick.

### Checklist

Nothing before step 8 enables anything.

1. [ ] Software installed (section 7). The board beside this page: numbers, contacts, jumper. **No
       power:** measure ADD to GND (near 0 ohm: tied; open: wire it), and VCC to GND (no short).
2. [ ] `ssh`, `sudo systemctl poweroff`, unplug. Wire VCC, GND, SDA, SCL as above. Nothing on IRQ.
3. [ ] Power on. Multimeter at the board: 3.2 to 3.4 V between VCC and GND. LCD, OLED, clock and
       battery monitor work as before (`/admin/`). If not: power off, take the four wires away.
4. [ ] `piratebox_touch.py find --wired` (no sudo; reads only). Wanted: `bus 7, address 0x5a: an MPR121`
       (on bus 1, the operator's 2026-12-21 choice: `bus 1, address 0x5a`).
       Anything else goes into `touch.conf` (`bus`, `address`).
5. [ ] Hands away, then `piratebox_touch.py watch --wired`: all twelve `free`. Touch each bare pad:
       the right line reacts, and only that. Another order: `electrodes=` in `touch.conf`.
6. [ ] **Held against the inside of the lid, as it will be mounted:** `piratebox_touch.py test --wired`.
       It asks for five taps on each key, shows strength, noise and what neighbours feel, and ends
       with twelve thresholds, or says which keys are not good. Keep the numbers.
7. [ ] Enter them on `/admin/panel.php`, "Thresholds", save. `watch` again with the closed box: wet
       cloth, drops, a palm, a bag, the radios sending, charger in and out. Taps may be refused;
       they should hardly ever count. Then glue, and repeat step 6.
8. [ ] `sudo nano /etc/piratebox/touch.conf`, `approved=yes`, then
       `sudo bash tools/install_touch.sh activate`. Look at "Live keys" on `/admin/panel.php`, then
       switch on "Use the panel" there.
9. [ ] Use it for real: menus, a short trip from start to end, pictures, gallery, heart with the
       smile on the OLED, a warning over an open menu, lock, rain on the locked panel, open, restart
       with the lock on.
10. [ ] Print the labels, put them on, repeat step 6: they are part of the thickness.
11. [ ] Some days of normal use before section 9. Look at the counters on the admin page.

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

**If the LCD is missing, switched off or kept dark by a protection**, the same keys turn
the OLED's pages: ◀ ▲ and ▶ ▼ back and forth, MENU to the first, BACK (or 30 s) lets them
turn by themselves (five buttons: 1 and 3, 5, 4). No menus there:
nothing may be started on a display that cannot show the question. If the controls are locked the OLED shows the sequence instead.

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
sudo bash tools/update_lcd.sh install
```

Installs the keypad program (off), the menus for twelve keys, the admin page and the labels.
Restarts one service, `piratebox-lcd`; if the LCD does not come back within 40 seconds the
previous programs return by themselves. **It opens no bus for the keypad and enables nothing.**
It needs the LCD, the touch panel software and Flair, which are on this box since 2026-12-19.

| Command | Does |
|---|---|
| `sudo bash tools/update_lcd.sh undo FOLDER` | the programs before the keypad (the folder is printed by `install`) |
| `sudo bash tools/install_touch.sh activate` | starts reading the panel; refuses while `approved=no` |
| `... install_touch.sh deactivate` | stops that; everything else stays |
| `... install_touch.sh install` | first installation of menus, lock, trips and OLED answers (done 2026-12-18) |
| `... install_touch.sh retire-button --panel-accepted` | section 9 |
| `... install_touch.sh restore-button` | brings the old button back |

To take the keypad out: `deactivate`, power off, four wires away. Nothing else depends on it.

A new installation (`recovery/install.conf`, `touch = yes`) gets the software and
`approved=no`, never a running input service. The admin page's choices are in the backup.

## 8. Settings, sensitivity, preview

`/etc/piratebox/touch.conf` (root only) says what is wired: `approved`, `panel`, `bus`, `address`,
`electrodes`, `order=reversed` for a panel mounted upside down. Everything else is on
`/admin/panel.php`, kept in `/var/www/html/data/touch.json`: use the panel, timeout, trips at the
panel, lock after, sequences, last row, thresholds, talk to me, OLED answers, night light, filter times.

**Thresholds:** how many counts a reading must fall below its baseline to be a touch, one for all or
one per electrode 0 to 11. Letting go counts at 60 % of it. 8 is a start, not a measured value.
Two ways to measure: `test --wired` before approval, or afterwards "Live keys" on the admin page,
which suggests all twelve once every key was tapped three times. A suggestion lies above the noise and
above what neighbours cause, at about half of the weakest tap; if there is no such value it says so.

**Live keys** shows for every key: place, electrode, state, reading, baseline, difference, thresholds,
noise, weakest tap, taps accepted and refused; and transfer errors, lost connections, restarts of the
chip. `watch --wired` shows the same on the command line while the service is stopped, once a second
and four times a second during a touch.

**Preview** ("Try it", also on `/admin/lcd.php`): keypad or five buttons, with LCD and OLED. It sends
the presses with their times to the LCD program, which plays them through the real filter, menus and
display code. It changes nothing: its actions are other objects than the real ones.

| The filter refuses | Setting |
|---|---|
| anything in the first 3 s after a start, and a key touched since then until it was free for 1 s | |
| two or more keys at once, also if they only overlap; it does not guess the stronger one | |
| shorter than 40 ms, longer than 1.2 s | admin page |
| sooner than 120 ms after the last tap | admin page |
| a key that stays on for 8 s ("stuck"), or changes 14 times in a second ("noisy"), until it was free for 1 s; the others go on working | |
| a key whose reading is outside the chip's range | |
| everything while two keys are stuck or noisy ("panel wet or covered") | |
| everything for 5 s after 6 refusals within 10 s | |

## 9. Retiring the old mechanical button

| Old button (GPIO25, pin 22) | Now |
|---|---|
| one press: status on the OLED | DISPLAY, "Status on the OLED" |
| two presses: Silly Mode | TALK, "Silly Mode" |
| held for 4 s: shutdown | MENU, Power, "Shut down safely" |

**The button's service stays installed** (changed 2026-12-20): it also carries out the panel's
"Shut down safely". Without its wires it does no harm. And think about keeping the button:
it works when the LCD is dark or the panel is locked or broken, and the two do not disturb
each other.

If you still want to take it out, once section 4 is complete: shut down, UPS switch OFF, and
remove its two wires (pins 22 and 9). `sudo bash tools/install_touch.sh retire-button` says the
same and changes nothing. Then correct the row of GPIO25 in `docs/HARDWARE-INTEGRATION-DESIGN.md`
section 2 and in `data/gpio-wiring.json`.

The Emergency toggle's pin (GPIO17) is not touched by any of this.

## 10. If something is wrong

| What you see | Look at |
|---|---|
| Nothing reacts | `/admin/panel.php`, "State". Locked? Switched off? Then "Live keys" |
| `no answer` | supply at the board, SDA and SCL swapped, `bus` and `address`; `find --wired` with the service stopped. It is tried again after 2, 5, 15, 60 s, then every 5 minutes |
| `not an MPR121` | another device at that address, or another program set it up: power off and on |
| `the keypad restarted by itself` | supply: loose wire, 3.3 V dipping. Nothing that was touched then counts |
| Keys feel nothing or little | air gap, thick lid, threshold too high |
| A key reacts with its neighbour (`overlap`, "Together") | aim for the middle; thresholds measured through the lid? "From neighbours" close to "Weakest tap" means too much plastic for this pad size |
| A key says `stuck` | let go, dry the lid. After five minutes without any movement the chip gets a new baseline by itself, at most every ten minutes, then more rarely |
| `panel wet or covered` | dry it; taps count again one second later |
| `out of range` | that pad touches metal or is shorted |
| Wrong key reacts | `electrodes=` or `order=reversed` in `touch.conf` |
| Taps while nobody is there | measure again beside the radios and with the charger in; wires away from antennas; higher thresholds |
| LCD dark or garbled since the keypad is connected | power off, unplug the keypad: the fault is in its wires |
| "No answer yet" on starting a trip | hardware supervisor: `systemctl status piratebox-esp32-supervisor` |
| "Trips are started and ended on the admin page here" | switched off on the admin page, or the supervisor is an older version |
| Locked and the keys do not work | "Open the controls" on `/admin/panel.php` |
| Emergency brake | `sudo bash tools/install_touch.sh deactivate` |

## 11. How it is built

```
MPR121 -> piratebox_mpr121.py --+-> filter -> /run/piratebox-lcd/touch.sock -> piratebox_lcd.py
5 GPIO -> lgpio ----------------+   (piratebox_touch.py, no rights)            + piratebox_lcd_ui.py (menus, lock)
                                     |                                           |            |
                                     | if the LCD program is not running         |            +-> trip-request.json -> hardware supervisor
                                     v                                           v
                              /run/piratebox-sensors/touch.sock -> piratebox_oled_daemon.py + piratebox_oled_panel.py
```

**The keypad driver** (`piratebox_mpr121.py`):

- **Looks before it writes.** Three registers must read as an MPR121 has them, else the device is left alone.
- **The chip does the measuring:** charge found by its own search at the start, readings averaged (a new
  one every 16 ms), thresholds with hysteresis, two equal results in a row before a key changes.
- **Baseline:** rises quickly, falls slowly, stands still during a touch. The chip's automatic
  readjustment is off, so nothing moves under a finger or a wet lid. Only a key that was stuck and
  completely still for five minutes, with no other key touched, makes the program take new baselines.
- **Polling:** 40 times a second, 80 during a touch; every second the settings and all readings.
- **A restart of the chip looks like fingers leaving.** Before any change is believed, the program asks
  whether the chip is still set up. The same for a lost wire: nothing half-done becomes a tap.
- **Errors:** two failed transfers are ignored, the third is a loss; then the waiting times of section 10.
  A missing keypad costs 16 tries in the first hour. A wrong device is asked every five minutes.

Linux has its own driver for this chip. Not used: it needs the boot configuration, and gives neither
readings nor baselines, which calibration and diagnostics live from.

- **The input service may do next to nothing.** An account that exists only while it runs, no
  capabilities, no network, two device files. Deliberately *not* `piratebox-gpio`: that account may
  switch the box off for the old button. It sends key numbers; it knows no commands.
- **What the LCD program can change**: the four trip commands, Silly Mode, how things look, and a *request* for the safe shutdown. It has no permission to carry that out; the old button's service does.
- **The menus are pure logic**, so the service, the preview and the tests run the same code. They learn
  from each tap whether it came from twelve keys or five.
- If the LCD cannot be used, ◀ ▲ and ▶ ▼ turn the OLED's pages, MENU goes to the first, BACK lets them
  turn. The OLED program did not have to be changed.

**Cost** (this Pi 3B+, real time, 50 s each, simulated chip):

| | Nobody touches | 1.5 taps a second |
|---|---|---|
| Program, share of one core | 1.0 % | 1.6 % |
| Transfers, bytes per second | 42, 246 | 58, 469 |
| Time on the bus at 100 kHz, calculated | 2.2 % | 4.2 % |
| Memory, without the I2C library | 12 MB | 12 MB |

On bus 7 the Pi makes the clock itself, so the bus time is added to the processor's: expected 3 to 6 %
of one core. To be measured on the real one.

## 12. What was tested, and what was not

**Automatic:** `tools/test_keypad.py` (driver and filter on a simulated MPR121 written from the
datasheet: every key, missing, wrong device, wire off, restarts, garbled answers, overcurrent, water,
palm, drift, dead pad, guided measurement; all screens, questions, lock, random walks, service),
`tools/test_touch.py` (five buttons, as before), `tools/test_touch_web.php`, `tools/test_touch_js.py`.
The five-button interface gave exactly the pictures of the version before in 48 random sessions.

**Simulated only:** everything electrical. Open until the board is here:

- whether the copy follows the original: contact order, ADD jumper, pull-ups, electrode order;
- signal strength through this lid, this tape and the labels, and from that the thresholds;
- how much neighbours feel through the plastic, where the field spreads;
- water, cold, the radios nearby, dips of the supply (the datasheet wants less than 0.1 V of ripple);
- processor time with the real library and bus; `update_lcd.sh` and the service as root;
- how it looks in a browser and on paper.

## 13. The alternative: five single buttons (TTP223)

`panel=ttp223` in `touch.conf`; everything else in this guide applies, with these differences.

| Button (top to bottom) | Label | Does |
|---|---|---|
| 1 | ▲ UP | previous entry or page; **YES** to a question |
| 2 | OK | select; **NO** to a question |
| 3 | ▼ DOWN | next entry or page |
| 4 | BACK | one step back; leaves a question without doing anything |
| 5 | MENU | main menu; again: closes it |

Lock: Menu, "Lock controls", 1. Opens with 5 1 4 2 5 3 (4 to 8 taps, at least three buttons, never
the same or a neighbour twice in a row).

### Five buttons: why not "hold 1 and 2, tap 3 ten times"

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

### Five buttons: wiring and acceptance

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
       `sudo bash tools/install_touch.sh activate`, then "Use the panel" on `/admin/panel.php`.
9. [ ] Use it for real: menus, a short trip from start to end, heart with the smile on the
       OLED, a warning (pull a commissioned sensor) over an open menu, lock, rain on the
       locked panel, open, restart with the lock on.
10. [ ] Some days of normal use before section 9. Look at the counters on the admin page.

Mounting: flat against the lid without an air gap (thin double-sided tape over the whole
module; an air gap costs far more sensitivity than plastic), wires leading away from the
pads, no metal or wires right behind them. If the lid proves too thick, the modules have a
pad for a small capacitor: bigger means *less* sensitive, so leave it empty.

