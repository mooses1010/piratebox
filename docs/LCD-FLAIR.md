# Flair: the animated presentation of the 20x4 LCD

Big figures, moving instruments, page turns, full-screen animations. Optional, off
until chosen. Wiring, light and warnings: `docs/LCD-20X4.md`. Menus and buttons:
`docs/TOUCH-PANEL.md`.

**State on 2026-12-19: finished and tested in simulation, not yet installed and not
yet seen on the real glass.** Section 8 installs it, section 9 says what to look at.

## 1. Three levels

| Level | What it does |
|---|---|
| **Normal** (default) | exactly the LCD as it was |
| **Flair** | each page comes first as a picture, then as the familiar page; calm page turns; a full-screen animation every 15 to 30 minutes; events |
| **Maximum Flair** | more pictures per page, every kind of page turn, bars that fill, an animation every 2.5 to 7 minutes, longer and busier ones |

Silly Mode is separate: it belongs to the OLED. Both can be on or off in any
combination.

**Choose it** on `/admin/lcd.php` (Settings, Flair) or on the box: Menu, Display,
Flair. A choice on the box survives restarts and holds until the admin page is saved
again; the admin page shows the choice that is in force.

| Setting (`data/lcd.json`) | Default | |
|---|---|---|
| `flair` | `normal` | `normal`, `flair`, `max` |
| `fl_big` | on | pictures before the pages |
| `fl_turns` | on | animated page turns |
| `fl_shows`, `fl_often` | on, `sometimes` | full-screen animations: `rare`, `sometimes`, `often` |
| `fl_events` | on | animations for events |
| `fl_startup` | on | start-up sequence |
| `fl_oled` | on | the OLED plays along, also with Silly Mode off |
| `fl_speed` | `normal` | `slow`, `normal`, `fast` |
| `fl_still` | off | big figures, nothing moves |

## 2. What always goes first

Flair asks for permission at every single picture. It falls back to the Normal page,
mid-animation if need be, when there is a warning, low 5 V supply, a low or critical
battery, or Emergency Mode, and also when:

- the light is off for any reason (Stealth, night, protection, switched off);
- the battery is under 25 % and discharging, or the processor is at 78 °C or more.

If something in Flair itself fails, the LCD goes on in Normal until its service
restarts, and says so once in `journalctl -u piratebox-lcd`.

Flair has no way to switch the light. A test runs forty minutes of supply dips and
low battery through all three levels and compares the light minute by minute.

**Buttons:** one tap ends an animation that came by itself *and* does what the button
always does. One that was asked for is only ended. Pages opened by hand and menus are
never animated.

## 3. Pictures instead of pages

| Page | Pictures |
|---|---|
| Overview | name, time and charge over a sea with a small ship |
| Time | big clock with rolling digits, whole-glass clock, the sun's path with sunrise and sunset |
| Power | big charge with a bar that runs in or out, hours left, 20 hours of voltage |
| Climate | thermometer and big temperature, 20 hours of pressure, light |
| Probes | a bar for each probe |
| Navigation | big speed with a compass tape, smooth compass tape, satellite tally, search sweep |
| Voyage, trip | big distance, a ship that sails while PirateBox moves, height profile |
| Mesh | stations heard, the last hour's packets replayed in a minute, packets per hour |
| Network | shore, ship and crew, links drawn only where they exist |
| Health | gauges checked one after the other |
| Captain's Log | level, title, XP bar |
| Weather | big temperature with sun, moon, cloud, rain or snow as reported |

**Rules.** Every figure is true from the first picture on; only bars fill up. Curves
come from PirateBox's own records, and a gap stays a gap. Estimates say "est". The
familiar page with every figure always follows. A picture whose data is missing is
left out. The satellite row is a tally, not a sky map: the box does not know where
they stand. Speed, course, height and trips follow the LCD's privacy setting; sunrise
is computed from the place chosen for the weather, and only the two times leave that
function. Heights for the profile are kept in memory only.

## 4. Animations and page turns

56 animations in seven groups (at sea, sky, machines and games, heart, big words,
events, in season) and 22 page turns. The gallery on `/admin/lcd.php` plays each one
and can play it on the real LCD. On the box: Menu, Talk to me, Animations. They can be
picked in Normal, too.

Without an installation: open `docs/lcd-preview.html` in a browser (2023 or later).

Animations that come by themselves are drawn from a shuffled bag, so none repeats
until the bag is empty. Some come more at night, in rain or in season, some rarely,
and several have a rare ending. They earn no XP.

| Event | Shown | Not again for |
|---|---|---|
| charger connected | plug, then the charge | 15 min |
| satellite fix after at least a minute without | fix and satellite count | 30 min |
| trip started or ended | at once; "Saved" only if it was kept | |
| voyage, level, achievement, order | bigger versions of the known scenes | |
| FieldSync brought 100 kB or more | crates from shore | 4 h |
| sunrise, sunset | within 15 minutes | 1 h |
| first guest | nobody's name | 20 min |
| 1, 7, 30, 50, 100... days without a restart | the number | |
| buttons locked or opened | padlock, with how to open it | |
| start | the state of the box, as an old computer would print it | |

Mesh packets never interrupt; at most they choose the next page turn (a wave from a
mast).

## 5. The OLED

With most animations the LCD program sends the OLED a face and a short line over the
socket the touch panel uses: it watches the ship, is startled at the chest, sleeps
under the stars. The OLED program is unchanged and decides for itself: warnings,
level-ups and achievements are never covered, and if it does not listen, nothing
happens.

## 6. What the glass can and cannot do

- **Eight characters of our own at a time**, 5x8 dots; the rest is the ROM. All big
  letters and figures are built from half blocks, which costs three.
- A character is changed where it stands, so a wave or a coin moves dot by dot for a
  few bytes. A character that gets a new meaning first leaves the glass: no wrong
  shape is ever visible, not even for a moment (tested).
- **0.12 to 0.16 s per picture.** The liquid needs 0.1 to 0.3 s to turn; faster would
  only blur. In the cold everything smears: choose "Slow".
- There is always a gap of one dot between characters.
- The light is on or off. Nothing flashes it, on purpose.

## 7. How it works, and what it costs

| File | Task |
|---|---|
| `piratebox_lcd_flair.py` | cells, sharing out the eight characters, big text, page turns, events, when what comes |
| `piratebox_lcd_gauges.py` | the pictures, sunrise, records |
| `piratebox_lcd_shows.py` | the animations |

An animation is a generator of (80 cells, seconds, perhaps a face). A new one needs a
function and a line in `SHOWS`; menu, gallery and tests find it there. Nothing waits
or loops: the service asks for one picture, sends the differences and sleeps.

Measured on this Pi with the real reports and a **simulated** panel, 45 s each,
animations set to "often":

| | Normal | Flair | Maximum |
|---|---|---|---|
| pictures per second | 1.2 | 5.0 | 6.2 |
| program, one core | 0.8 % | 2.6 % | 2.7 % |
| bytes per second | 112 | 238 | 246 |
| bus and waiting for it (calculated) | 1.0 % | 2.1 % | 2.2 % |
| memory | 19 MB | 20 MB | 20 MB |

The largest single picture is 668 bytes, 60 ms. The service's limits (40 % of a
core, 48 MB) are unchanged.

Tests, two at a time on the Pi:

```bash
python3 tools/test_flair.py Shows      # also: Pictures, Course, Rules, Moments, Service
python3 tools/test_touch_js.py
php tools/test_lcd_web.php
```

## 8. Installing and undoing

```bash
cd ~/piratebox
sudo bash tools/install_flair.sh install
```

Restarts only `piratebox-lcd`. If the LCD does not come back within 40 seconds, the
script puts the previous version back by itself. The presentation stays Normal.

- **Less of it:** Normal on `/admin/lcd.php` or on the box. No command needed.
- **Undo:** `sudo bash tools/install_flair.sh undo FOLDER` (the script prints the folder,
  under `/var/lib/piratebox-lcd/`). The older program ignores the new settings.

## 9. To look at on the real LCD

1. Normal: as before.
2. Flair for ten minutes: are the half blocks even, do moving parts smear?
3. Gallery, "Play this one on the real LCD": waves (A ship sails by), Plasma (the most
   dots at once), Bubbles, HELLO. If they smear, choose "Slow".
4. Does the OLED look along?
5. `systemctl status piratebox-lcd`: processor time and memory against section 7.
