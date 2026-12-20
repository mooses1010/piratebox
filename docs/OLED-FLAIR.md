# Flair for the OLED

The character of the 128x64 OLED with more faces, things to do, full-screen scenes,
illustrated pages and page turns. Off until chosen. The LCD has its own:
`docs/LCD-FLAIR.md`.

**State on 2026-12-20: ready to install (section 8), tested in simulation.** How it
looks on the real glass is the operator's to judge (section 9).

## 1. Three modes

| Mode | What it does |
|---|---|
| **Normal** (default) | exactly the OLED as it was |
| **Flair** | a living character, calm page turns, illustrated pages, now and then an activity or a scene |
| **Maximum Flair** | something is nearly always going on; more kinds of eyes, clothes and turns |

Independent of the LCD's Flair and of Silly Mode. Silly Mode still decides whether the
character may joke and make rare finds. With it off, Flair shows the status pages and,
between them, a quiet character (can be switched off).

**Choose it** on `/admin/oled.php` or on the keypad: Menu, Display, OLED. A choice on
the keypad survives restarts and holds until the admin page is saved again.

| Setting (`data/oled.json`) | Default | |
|---|---|---|
| `level` | `normal` | `normal`, `flair`, `max` |
| `often` | `sometimes` | `rare`, `sometimes`, `often` |
| `speed` | `normal` | `slow`, `normal`, `fast`; pages with information are not affected |
| `light` | `auto` | by the light in the room as before; `soft`, `full`. Counts in Normal too |
| `acts` `scenes` `events` `props` `pages` `turns` `duet` `quiet` `calm` `saver` | on | what may appear; the admin page describes each |

## 2. What always goes first

The OLED program decides what the display is *for* by its old rules: Emergency Mode,
fault, warning, status, character. Flair only decides how that looks.

- **Emergency Mode, a fault, a battery alert, or under 25 % and discharging:** the plain
  pages of Normal, at once. Also at 80 °C processor temperature.
- **A warning** ends what is playing, shows the health page with the warning for seven
  seconds (not again within ten minutes), then a "!" stays in the corner.
- This is checked every 0.4 s, also in the middle of an animation. The status report
  itself is written every half minute, as before.
- **If a drawing fails,** that one item is left out until the next restart and the
  ordinary page is shown. `/admin/oled.php` and the journal name it.
- **If a Flair file is missing,** the OLED runs as it did before.

## 3. The character

| | Number |
|---|---|
| Expressions | 58, in 9 kinds of eyes; every change flows |
| Things to wear and hold | 31 |
| Little activities | 53 |
| Full-screen scenes | 29 |
| For events | 16 |
| Asleep | 6 |
| Page turns | 13 |
| Parts of its own in LCD animations | 35 |
| Rare finds | animated versions of those the OLED already knew |

It blinks, looks around and breathes at all times. An activity or scene does not return
while others are waiting. It looks different after a few minutes, and it changes with
the day: mornings, evenings, and a real sleep when it is late, dark and nobody is
connected.

## 4. What it knows

Only real reports, the same ones the LCD reads. What is missing or old is not shown and
not guessed.

| Source | Use |
|---|---|
| time, sunrise, sunset, moon | parts of the day, night scenes, sun and moon pages |
| weather report, temperature | rain, snow, wind, fog, heat or cold only while reported |
| light in the room | brightness, sleep |
| charging, battery | plug, unplug, full |
| satellites, movement, trips, voyages | fix, departure, arrival, ship under way |
| mesh | now and then, by the number of packets; never for each one |
| guests | arrival and goodbye, at most every few minutes |
| XP, orders, achievements | the true figures, when something is reached |

The place is used for sunrise and sunset only and is never handed on.

**Both displays.** When the LCD plays one of its animations the OLED takes a part in it.
The LCD program sends only the name; if one of them is missing, nothing happens.

**Progression.** Flair earns no XP and has no access to the progression's files. The
dice for rare finds fall as often as in Normal, although the character is seen longer.
Most things are free from the start: 44 of 53 activities, 19 of 29 scenes. The rest
opens with level, days on watch, orders, voyages or stations heard, from what PirateBox
has already done. The gallery says what each takes. Finds not met yet are only counted.

## 5. Pages

The four status pages, the fourteen short ones and six extra ones (rank, orders, sun,
moon, weather, mesh) have pictures: battery, clock, compass tape, gauges. A test
compares them with the plain pages: every figure and every warning is there from the
first picture on. Decoration never covers text.

## 6. Admin page

`/admin/oled.php`: settings, what the service reports, the picture on the real display
about once a second, a preview of the character and a gallery with every item.

The preview gets the same 1024 bytes a display would get and paints them dot for dot.
"Play on the real OLED" plays one item, also in Normal; a warning goes first. The
preview service has no access to the bus and runs only while somebody asks.

## 7. How it works, and what it costs

| File | Task |
|---|---|
| `piratebox_oled_flair.py` | settings, reports, what plays when, page turns, preview |
| `piratebox_oled_acts.py` | activities, scenes, events |
| `piratebox_oled_pages.py` | pages |
| `piratebox_oled_art.py` | face, clothes, ships and other drawings |
| `piratebox_oled_screen.py` | sends only what changed, in pieces of at most 129 bytes |

A new activity needs a function and a line in `ACTS`; gallery, menu and tests find it.

**Other displays.** Everything draws a 128x64 picture and knows neither size nor chip.
The sending part is tested against simulated SSD1306 and SSD1309 chips. The service
still starts the SSD1306 as before; a 2.42" SSD1309 needs its own start-up in
`init_device()` and a real test. Nothing has been switched.

Half an hour by day with one guest, **simulated**, on this Pi 3B+ with the bus speed
measured on the real OLED (98 kbit/s, 12 ms for 128 bytes, 148 ms for a whole picture):

| | Normal | Flair | Maximum |
|---|---|---|---|
| pictures per second, average | 0.5 | 6.6 | 9.7 |
| aimed at | 1 every 3 s | 8 | 12 |
| program, one core (with the simulated chip) | 0.6 % | 3.5 % | 4.7 % |
| bus 1 busy | 7 % | 10 % | 15 % |
| dots lit, average | 15 % | 8 % | 9 % |
| dots lit, most | 29 % | 25 % | 26 % |
| memory | 22 MB | 23 MB | 23 MB |

- The bus is never used more than 35 % of the time, and battery monitor and clock on
  the same bus wait 12 ms at most instead of 92 to 148 ms.
- Fewer pictures on battery (setting), at low supply, above 74 °C and asleep.
- **Burn-in:** no bright full-screen pictures, nothing stands still for long, the face
  moves a little, asleep it is nearly dark.

Tests and figures:

```bash
python3 tools/test_oled_flair.py Drawing     # also: Glass, Pages, Rules, Daemon
python3 tools/test_oled_js.py
php tools/test_oled_web.php
python3 tools/oled_sim.py max 0.5            # half an hour of the real program, simulated
```

## 8. Installing and undoing

```bash
cd ~/piratebox
sudo bash tools/install_oled_flair.sh install
```

Restarts `piratebox-oled` and `piratebox-lcd`. The progress is saved, copied and
compared. If a display does not come back, the script restores the previous programs by
itself. The OLED stays in Normal.

- **Less of it:** Normal on `/admin/oled.php` or on the keypad.
- **Undo:** `sudo bash tools/install_oled_flair.sh undo FOLDER` (the script prints the
  folder, under `/var/lib/piratebox-oled/`). XP earned since then stays.

## 9. To look at on the real OLED

1. Normal: as before.
2. Maximum Flair for ten minutes: is it smooth, is anything torn or too small?
3. Gallery, a few scenes with "Play on the real OLED"; does the LCD's animation bring
   the OLED along?
4. Pages: is everything readable from where you usually stand?
5. `/admin/oled.php`: pictures per second and bus against section 7;
   `systemctl status piratebox-oled`: processor time and memory.
