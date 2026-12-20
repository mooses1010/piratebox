# The optional 20x4 LCD

A second display next to the OLED: a larger instrument panel to read in passing.
The OLED stays the display with the face, the pages you step through and the
button. Either works without the other.

**State on 2026-12-18: wired and working on the real 20x4 LCD, run entirely at
3.3 V.** Wiring and measurements: "As built" below. What is still open: section 10.

**Menus and a touch panel** (off until it is wired): `docs/TOUCH-PANEL.md`. The
twelve-key keypad (address 0x5A) is meant to share this LCD's bus 7.
Without the panel everything below is unchanged.

Nothing in PirateBox depends on the LCD. A new installation has it off three times
over: its service is not enabled, `/etc/piratebox/lcd.conf` says `approved=no`, and
the switch on the admin page is off.

### As built (2026-12-18)

A blue 2004A with a PCF8574T backpack, **without level shifter, everything at 3.3 V**:

| Wire | LCD backpack | Raspberry Pi |
|---|---|---|
| white | VCC | pin 17, **3.3 V** |
| black | GND | pin 20 |
| purple | SDA | pin 29, GPIO5 |
| grey | SCL | pin 31, GPIO6 |

With VCC at 3.3 V the backpack's pull-ups go to 3.3 V, so reasons 1 and 2 of
section 2 do not apply. Reason 3 did not hold for this panel: after setting the
contrast screw the operator found text and symbols clearly readable.
**3.3 V is the chosen configuration, not a stopgap** (operator, 2026-12-18):
brightness, contrast and readability are satisfactory, and no move to 5 V is planned.
**Never move VCC to 5 V while SDA and SCL go straight to the Pi.** Another panel may
need the 5 V wiring of section 2.

| Checked on the real one | Result |
|---|---|
| Address | 0x27, the only device on bus 7; pin pattern `common`, light `high` |
| Pull-ups | both wires stay high against the Pi's pull-down |
| Link | 1920 write-and-read pairs, 0 bus errors, all data bits right |
| Heart, 3 times | 116 pictures, 0 errors, slowest change 26 ms; **looks good on the real glass (operator, by eye)** |
| Pages with live values, then the service's own loop for a minute | 0 errors, no needless set-up |
| Light's pin | reads low whatever was sent; the check for a power dip ignores it |
| Undervoltage | two dips of 4 s while three test programs ran at once on battery; none during the display tests. Up to 195 a day were logged before the LCD existed, so its share is unknown |
| As a service, 50 s | under 1 % of one processor core, 17 MB, about 50 bytes a second, 0 errors |
| **Pending** | long-term electrical reliability; current of the LCD and its light, the 3.3 V rail under load, behaviour in heat and cold (contrast shifts with temperature) |

## 1. How it is connected, and why

**The Raspberry Pi drives it, over two wires of its own (GPIO5 and GPIO6, I2C
bus 7), through a level shifter.**

| Considered | Verdict |
|---|---|
| **Pi, separate software I2C bus** | **Chosen.** The reports, settings, progression and preview are all on the Pi. If the LCD, its cable or its backpack blocks these wires, nothing else is on them. Needs one line in `config.txt` and a reboot. |
| Pi, the existing bus 1 | Rejected. The battery monitor (0x43), the battery board's controller (0x2D), the hardware clock (0x68) and the OLED (0x3C) are on it. One stuck LCD would blind the low-battery shutdown. |
| ESP32 supervisor | Rejected. Needs new firmware and a longer protocol, and would put a 5 V device with a long cable on the bus of the light and climate sensors. Its USB link has failed once already, and the LCD should still work when it does: that is one of the things it reports. |

The bus number is fixed in the program and in the service's permissions
(`DeviceAllow=/dev/i2c-7`). The LCD service cannot open bus 1, whatever anyone
configures.

### Hardware it supports

A 20x4 character LCD with an HD44780-compatible controller (also ST7066U, KS0066)
and an I2C backpack with a **PCF8574** (addresses 0x20-0x27) or **PCF8574A**
(0x38-0x3F). Other backpacks (MCP23008, AiP31068, serial ones) are not supported.

## 2. Electrical rules

**Do not connect a 5 V backpack directly to the Pi.** Three separate reasons:

1. The backpack has pull-up resistors from SDA and SCL to its own supply. At 5 V
   they pull the Pi's pins to 5 V. The Pi's pins tolerate 3.3 V only.
2. At 5 V the PCF8574 needs 0.7 x 5 V = 3.5 V to see a "high". The Pi gives at
   most 3.3 V. It may seem to work and still fail at times.
3. Running everything from 3.3 V is no way out: most of these LCDs need 5 V for
   the glass (no contrast at 3.3 V), and the light would load the Pi's 3.3 V.

So: **a bidirectional I2C level shifter** (the common four-channel board with
BSS138 transistors) between them. It keeps 3.3 V on the Pi's side and 5 V on the
LCD's side, and its own 10 kOhm resistors provide the pull-ups on both sides.

A one-direction logic converter (74HC..., TXS/TXB "auto-direction" boards) is the
wrong part: I2C needs open-drain in both directions.

### Wiring

```text
 Raspberry Pi                 Level shifter (BSS138)          LCD backpack
 (pin = physical pin)          low side    high side

 pin 17   3.3 V ------------->  LV
 pin 29   GPIO5 (SDA) <------>  LV1  <----->  HV1 <---------->  SDA
 pin 31   GPIO6 (SCL) <------>  LV2  <----->  HV2 <---------->  SCL
 pin 30   GND  -------------->  GND           GND ----------->  GND
 5 V (see below) --------------------------->  HV ----------->  VCC
```

- GPIO5 and GPIO6 are free in `docs/HARDWARE-INTEGRATION-DESIGN.md` §2 and are
  pulled high from power-on, which is the idle state of I2C.
- Keep SDA/SCL under about 50 cm, away from the Wi-Fi adapter's antenna lead.
- **Always wire and unplug with the power off.** The Pi stays powered from the
  battery when the charger is out: shut down first, then switch the battery board off.

### Power: the open question

| | Figure | Basis |
|---|---|---|
| PirateBox on battery | 5.5 W on average | measured, discharge of 2026-12-05 (`POWER-UPS-DESIGN.md`) |
| LCD logic and backpack | a few mA | typical for this kind of module, **not measured** |
| LCD backlight | roughly 20-120 mA, by model | typical range, **not measured** |
| Assumed for planning | 100 mA at 5 V = 0.5 W | |
| Effect on battery life | about 9 % shorter with the light always on | calculated from the two figures above |

The battery board can supply this: on paper there is room. The problem is not the
amount but the path. **PirateBox logged 85 undervoltage warnings in 12 hours on
2026-12-18.** All current reaches the Pi through the battery board's spring
contacts, which are the main suspect, and the LCD would add to it.

Therefore:

1. Fix the undervoltage first (`POWER-INTEGRITY-DIAGNOSIS.md` §18).
2. Measure the LCD alone, before it goes near the Pi: a 5 V source, a meter in
   series, light on and off. Above 150 mA: stop and reconsider.
3. Take 5 V from a free 5 V pin (2 or 4) only if the Pi's 5 V stays above 4.9 V
   with the light on. If the measurement shows a loss at the spring contacts,
   feed the LCD from the battery board's own USB-A socket instead. It is the same
   5 V, but not through those contacts; ground must still be joined at the shifter.

The light can go out by itself in two cases, each with its own setting on the admin page.
The text is still updated in the dark, and the page says why it is dark and when the light returns.

- **Battery low:** for as long as it is low.
- **Weak 5 V supply:** below. Neither has anything to do with the automatic shutdown.

### Weak 5 V supply

| Mode | What it does |
|---|---|
| **Adaptive** (default) | short dips pass, also repeated ones: light, animations and menus go on |
| **Strict** | as it was until 2026-12-19: one low report switches the light off and ends animations |
| **Disabled** | never touches the LCD; the supply is watched and counted all the same |

**Adaptive steps in** when the supply

- stayed low for 12 seconds without a break (5 to 120 can be chosen), or
- was low for 40 of the last 60 seconds, or
- was low while the LCD lost its connection or its power, or a USB device lost its connection
  **and came back by itself** within 15 seconds. One that only leaves may have been unplugged: it
  is mentioned on the admin page and changes nothing.

**The light returns after 20 healthy seconds** (10 to 1800). A further dip takes its own length
off that count instead of starting it again. There is no growing wait: in a day of real dips the
light would have gone out three times, never twice within ten minutes. It is always dark for at least 20
seconds and then lit for at least about 12, so it cannot flicker; only a hardware fault may come sooner.

**Where the figure comes from.** The kernel asks the firmware every two seconds whether the supply
was low since its last question, and keeps the answer in a file (`in0_lcrit_alarm` of the `rpi_volt`
sensor). The LCD program reads that once a second: no dip is missed, and the firmware is not asked
once more. Three things follow:

- It says **low or not low**, below about 4.63 V, and never how low.
- It lasts two to four seconds longer than the dip. Compared on this box: 3.3 s of low supply, 6 s in
  the kernel's log. That is why the default is 12 and not 10.
- "Low since boot" in `vcgencmd get_throttled` (`0x50000`) is history and decides nothing.

Without that file the half-minute report is used; two reports in a row must then say low. Without any
report nothing new is switched off, and a light that is off returns after two minutes.

**Strict** keeps its old rules: the half-minute report, every low report starts the wait again, and a dip
within two minutes of the light coming back doubles it, up to five minutes. The half-minute report is why it
seemed so touchy: a dip of four seconds that fell on a report counted for half a minute and more.

**Why not stricter by default** (24 hours to 2026-12-19, 410 dips in the kernel's log): 390 were shorter than
10 seconds there, the longest 26. No USB device was lost near any of them. Strict would have
switched the light off about 70 times, for about an hour or more together; Adaptive 3 times, for under
four minutes. Many of these dips came while test programs ran. And at 3.3 V the light is a small
load: switching it off is a precaution, not a cure. The cure is the supply (`POWER-INTEGRITY-DIAGNOSIS.md`).

**On the admin page:** whether the supply is low now, whether the protection is stepping in and
why, and since the service started how many dips there were, how many were tolerated and how often it
stepped in. A lasting record is the kernel's log: `journalctl -k | grep -i voltage`. The daily counts of
`device-history.json`, the OLED, the Live Display and the half-minute report are unchanged.

**From before the modes:** light off at low supply switched on becomes Adaptive, switched off becomes
Disabled, and the chosen seconds stay. If the previous program is put back, it still understands the file.

Cost: 0.07 % of one processor core, no program started, nothing written to the card.

## 3. What it shows

One page at a time, 8 seconds each by default. A page with nothing to report is
skipped. Climate, health, time and power count double while PirateBox stands
still; voyage, trip and navigation count double while it moves and for three
minutes after. No page is ever left out for long. A page with several screens
shows the next one at each visit.

**In port (invented example data)**

```text
overview                time                    power
+--------------------+  +--------------------+  +--------------------+
|  ♥ Example Gull ♥  |  |17:16:42         PST|  |POWER       charging|
|Fri 18 Dec     17:16|  |Fri 18 Dec 2026     |  |████████▏▁   est 83%|
|⚡est 83%    2 aboard|  |UTC 01:16     Sat 19|  |4.05V    est 3.1W in|
|All's well    Normal|  |Network time, synced|  |Not using battery   |
+--------------------+  +--------------------+  +--------------------+

power (2)               environment             probes
+--------------------+  +--------------------+  +--------------------+
|BATTERY GUARD  armed|  |CLIMATE  in the case|  |PROBES           1/2|
|Shuts down safely   |  |81.7°F     52% humid|  |Intake air    76.1°F|
|below 3.40V         |  |1013 hPa    dew 62°F|  |Exhaust air   87.8°F|
|5V supply: steady   |  |Light        120 lux|  |Battery      100.8°F|
+--------------------+  +--------------------+  +--------------------+

probes (2)              navigation              mesh
+--------------------+  +--------------------+  +--------------------+
|PROBES           2/2|  |NAV 3D fix   13 sats|  |MESH       connected|
|Probe 4       71.8°F|  |Speed        at rest|  |Seen 1h 12    24h 99|
|Probe 5       82.2°F|  |Course            --|  |Packets in 1h     67|
|                    |  |Alt 322ft    +/-14ft|  |Channel in use   12%|
+--------------------+  +--------------------+  +--------------------+

network                 health                  captain
+--------------------+  +--------------------+  +--------------------+
|NETWORK    PirateBox|  |SYSTEM      up 2d 4h|  |⚓Quartermaster Lv 12|
|Wi-Fi     up, in use|  |CPU 126°F    RAM 48%|  |████████▊▁▁▁     74%|
|Aboard 2      peak 3|  |Storage free   91 GB|  |3101 XP     96 to go|
|Ethernet    internet|  |All hardware present|  |Achievements      21|
+--------------------+  +--------------------+  +--------------------+

captain (2)             weather                 weather (2)
+--------------------+  +--------------------+  +--------------------+
|⚓The Long Haul      |  |Weather notice      |  |WEATHER             |
|Put in 120 healthy  |  |Wind Advisory       |  |52°F        at 16:51|
|hours.              |  |                    |  |Mostly Cloudy       |
|████▁▁▁▁▁▁▁▁ 40/120h|  |until Sat 02:16     |  |Tonight 42°F 70% wet|
+--------------------+  +--------------------+  +--------------------+
```

**Under way**

```text
power                   power (2)               navigation
+--------------------+  +--------------------+  +--------------------+
|POWER     on battery|  |BATTERY GUARD  armed|  |NAV 3D fix   13 sats|
|██████▎▁▁▁   est 64%|  |Shuts down safely   |  |Speed         54 mph|
|3.82V   est 3.4W out|  |below 3.40V         |  |Course       NE 047°|
|Left: est 4.5-6.5h  |  |5V supply: steady   |  |Alt 1234ft   +/-14ft|
+--------------------+  +--------------------+  +--------------------+

voyage                  voyage (2)              trip
+--------------------+  +--------------------+  +--------------------+
|⚓VOYAGE 13    moving|  |⚓VOYAGE 13    41.8mi|  |TRIP          moving|
|Distance      41.8mi|  |▲1352ft      ▼1273ft|  |Distance      11.3mi|
|Time 2:06   mov 1:26|  |High 2005 low 39ft  |  |Time 0:25   mov 0:23|
|Avg 29    top 65 mph|  |est 6.8Wh   41 heard|  |Avg 29    top 65 mph|
+--------------------+  +--------------------+  +--------------------+

trip (2)                time                    network
+--------------------+  +--------------------+  +--------------------+
|TRIP          11.3mi|  |17:16:42         PST|  |NETWORK    PirateBox|
|▲1352ft      ▼1273ft|  |Fri 18 Dec 2026     |  |Wi-Fi     up, in use|
|High 2005 low 39ft  |  |UTC 01:16     Sat 19|  |Aboard 2      peak 3|
|est 1.4Wh    9 heard|  |Satellite time      |  |Ethernet   unplugged|
+--------------------+  +--------------------+  +--------------------+
```

**Emergency Mode, and with nothing available**

```text
emergency
+--------------------+
|** EMERGENCY MODE **|
|Fri 18 Dec     17:16|
|Battery est 83%     |
|Wi-Fi: PirateBox    |
+--------------------+
```

```text
overview                health                  network
+--------------------+  +--------------------+  +--------------------+
|   ♥ PirateBox ♥    |  |SYSTEM         up --|  |NETWORK             |
|Fri 18 Dec     17:16|  |CPU --        RAM --|  |Wi-Fi             --|
|           -- aboard|  |Storage free      --|  |Aboard --           |
|No status     Normal|  |Sensors: no data    |  |Ethernet          --|
+--------------------+  +--------------------+  +--------------------+
```

Rules for every page:

- Figures come from the reports PirateBox already writes. The LCD measures
  nothing, and adds no polling of any sensor.
- Old or missing values become `--` or "no data". Estimates say `est`.
- "no alerts" appears only if the alert service was asked within two hours.
- A row that is too long ends in `..` and is never cut inside a number.
- °C/°F and km/miles/nautical miles follow the existing settings.
- No coordinates, messages, station names, addresses or visitor details. The
  position is dropped while reading, before any page sees it.
- Speed, course, height and trips are shown as on the OLED. The admin page can
  limit them to what website visitors may see, or hide them.

## 4. Warnings

| Level | Behaviour |
|---|---|
| Shutting down, battery critical | alone on the screen until it is over |
| Emergency Mode | only emergency, power, weather, network and time |
| Battery low, service down, ESP32, probes, no reports, severe weather for this place | at once, then every other page; after ten minutes every fourth |

Wording and order follow the OLED; a test compares both programs. All of them end
a running heart or greeting within one to two seconds of the report that carries
them. (Emergency Mode is seen at once; battery and services are reported every 30
seconds, sensors every 5, as for the OLED.)

```text
shutdown                critical                battery low
+--------------------+  +--------------------+  +--------------------+
|   SHUTTING DOWN    |  |   !! BATTERY !!    |  |  ! BATTERY LOW !   |
|                    |  |   CRITICALLY LOW   |  |                    |
|  Battery too low   |  |   3.42V  est 7%    |  |   3.55V  est 18%   |
| Connect a charger  |  | Connect a charger  |  | Connect a charger  |
+--------------------+  +--------------------+  +--------------------+

ESP32 stuck on USB      probes lost             severe weather
+--------------------+  +--------------------+  +--------------------+
|  ! SENSOR BOARD !  |  |  ! TEMP PROBES !   |  |!! WEATHER ALERT !! |
|Unplug its USB cable|  |                    |  | Ice Storm Warning  |
|for 10 seconds, then|  |   4 of 5 answer    |  |                    |
| push it in firmly  |  |  Check the wiring  |  |  until Sat 02:16   |
+--------------------+  +--------------------+  +--------------------+

no reports              service
+--------------------+  +--------------------+
| ! STATUS UNKNOWN ! |  |  ! SERVICE DOWN !  |
|                    |  |                    |
|  No system report  |  |       nginx        |
|   for 5 minutes    |  |                    |
+--------------------+  +--------------------+
```

## 5. The heart

Six characters wide and all four rows high: 35 by 35 dots counting the gaps, so it
is about as wide as it is high. The controller has room for eight characters of
our own; the heart uses exactly eight for its 18 cells, by using one lobe shape
twice and the long diagonal twice.

`small`

```text

    ▄  ▄▄▄  ▄         ▄  ▄▄▄  ▄
  ▄██ █████ ██▄     ▄██ █████ ██▄
 ████ █████ ████   ████ █████ ████
 ▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄
 ████ █████ █████ █████ █████ ████
 ▀███ █████ █████ █████ █████ ███▀
  ▀██ █████ █████ █████ █████ ██▀
    ▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀
       ▀███ █████ █████ ███▀
        ▀██ █████ █████ ██▀
         ▀█ █████ █████ █▀
          ▀ █████ █████ ▀
             ▄▄▄▄ ▄▄▄▄
              ███ ███
               ██ ██
                █ █
```

`half`

```text
    ▄  ▄▄▄  ▄         ▄  ▄▄▄  ▄
  ▄██ █████ ██▄     ▄██ █████ ██▄
 ████ █████ ████   ████ █████ ████
█████ █████ █████ █████ █████ █████
▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄
█████ █████ █████ █████ █████ █████
 ████ █████ █████ █████ █████ ████
  ███ █████ █████ █████ █████ ███
   ▀▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀▀
       ████ █████ █████ ████
        ███ █████ █████ ███
         ██ █████ █████ ██
          █ █████ █████ █
             ▄▄▄▄ ▄▄▄▄
             ▀███ ███▀
              ▀██ ██▀
               ▀█ █▀
                ▀ ▀
```

`full`

```text
   ▄█ ▄███▄ █▄       ▄█ ▄███▄ █▄
 ▄███ █████ ███▄   ▄███ █████ ███▄
▄████ █████ ████▄ ▄████ █████ ████▄
█████ █████ █████ █████ █████ █████
▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄ ▄▄▄▄▄
█████ █████ █████ █████ █████ █████
▀████ █████ █████ █████ █████ ████▀
 ▀███ █████ █████ █████ █████ ███▀
   ▀▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀▀▀▀▀ ▀▀
      ▀████ █████ █████ ████▀
       ▀███ █████ █████ ███▀
        ▀██ █████ █████ ██▀
         ▀█ █████ █████ █▀
            ▄▄▄▄▄ ▄▄▄▄▄
             ████ ████
              ███ ███
               ██ ██
                ▀ ▀
```

A beat is full - half - full - half - small: 0.17, 0.14, 0.17, 0.11 and 0.48 s, a
double beat and a rest, 56 a minute. All three poses use the same cells. Only the
dots inside the characters change, so nothing is erased and nothing can flicker;
a step takes less than 35 ms on the wires. A real LCD needs 0.1 to 0.3 s to turn
dots on and off, more when cold, which softens the steps. If the double beat blurs
on the real one, `BEAT` in `piratebox_lcd_scenes.py` is the one line to change.

It appears by itself every 45 to 100 minutes ("Sometimes"; the admin page also
offers rarely, often and only at milestones), seven beats long, between two pages
and only while all is well. A shorter one follows greetings and milestones. It
earns no XP.

The eight characters:

```text
pose    A       T       a       E       e       D       d       F       
small   .....   .....   .....   .####   ####.   .####   ####.   #####
        .....   .....   .....   .####   ####.   ..###   ###..   #####
        .....   .....   .....   .####   ####.   ..###   ###..   #####
        ....#   .###.   #....   .####   ####.   ...##   ##...   #####
        ...##   #####   ##...   ..###   ###..   ...##   ##...   #####
        ..###   #####   ###..   ..###   ###..   ....#   #....   #####
        .####   #####   ####.   ...##   ##...   ....#   #....   #####
        .####   #####   ####.   ....#   #....   .....   .....   #####

half    .....   .....   .....   #####   #####   .####   ####.   #####
        ....#   .###.   #....   #####   #####   .####   ####.   #####
        ...##   #####   ##...   #####   #####   ..###   ###..   #####
        ..###   #####   ###..   .####   ####.   ..###   ###..   #####
        .####   #####   ####.   .####   ####.   ...##   ##...   #####
        .####   #####   ####.   ..###   ###..   ...##   ##...   #####
        #####   #####   #####   ..###   ###..   ....#   #....   #####
        #####   #####   #####   ...##   ##...   ....#   #....   #####

full    ....#   .###.   #....   #####   #####   #####   #####   #####
        ...##   #####   ##...   #####   #####   .####   ####.   #####
        ..###   #####   ###..   #####   #####   .####   ####.   #####
        .####   #####   ####.   #####   #####   ..###   ###..   #####
        .####   #####   ####.   .####   ####.   ..###   ###..   #####
        #####   #####   #####   .####   ####.   ...##   ##...   #####
        #####   #####   #####   ..###   ###..   ...##   ##...   #####
        #####   #####   #####   ...##   ##...   ....#   #....   #####
```

### Other moments

```text
hello                   voyage-begins           voyage-ends
+--------------------+  +--------------------+  +--------------------+
|  ♥ Example Gull ♥  |  |  ⚓ CASTING OFF ⚓   |  |   ⚓ MADE PORT ⚓    |
|                    |  |                    |  |                    |
|  Good afternoon,   |  |     Voyage 13      |  | Voyage 13 is over  |
|      Captain.      |  |    Fair winds!     |  |   Welcome back.    |
+--------------------+  +--------------------+  +--------------------+

level-up                achievement             shutting down
+--------------------+  +--------------------+  +--------------------+
|    ♪ LEVEL UP ♪    |  |  ♪ ACHIEVEMENT ♪   |  |SHUTTING DOWN       |
|                    |  |                    |  |Saving everything.  |
|      Level 12      |  |    Small Crowd     |  |Keep the power on   |
|   Quartermaster    |  |                    |  |until I go dark.    |
+--------------------+  +--------------------+  +--------------------+

quip
+--------------------+
|                    |
|  Tied up. Reading  |
|       mail.        |
|   - Example Gull   |
+--------------------+
```

New levels, achievements, finished orders and voyages are taken from the Captain's
Log as it already exists; the LCD keeps no progression of its own. Short messages
come from the OLED's collection, every 35 to 80 minutes.

**To see it now on the LCD:** the button "Show the heart on the LCD now" on
`/admin/lcd.php`, or `sudo python3 /usr/local/bin/piratebox_lcd.py heart`. It works
whatever the personality setting says; a warning still goes first.

## 6. Preview and settings

**Now, without installing anything:** open `docs/lcd-preview.html` in any browser
(copy it to your computer or phone). It holds every page and the heart with
invented data. Or in a terminal, with PirateBox's current values:

```bash
cd ~/piratebox
python3 piratebox_lcd.py show all               # every page as text
python3 piratebox_lcd.py show heart --dots      # the heart, dot by dot
python3 piratebox_lcd.py show all --demo voyage
```

**On the admin site** (after section 8, step 1): `/admin/lcd.php` shows the same
with current values, the settings and the connection state.

The preview is not a drawing of what the LCD should look like. The program encodes
the bytes for the backpack, a simulated controller decodes them, and the page draws
the resulting dots, with the real limits: eight own characters, 5x8 dots, gaps.
The letters are those of the usual ROM; a panel with another ROM has slightly
different ones.

Settings (`data/lcd.json`): on/off, rotation or one page, choice, order and time of
each page, personality, how often the heart comes, backlight, night hours, light
off at low supply, stealth, and privacy for speed and trips.

- **The usual backpack can only switch the light on and off, not dim it.**
- **Stealth** means no light at all, not even for warnings. PirateBox has no
  general stealth mode; this is a switch for the LCD alone. Without its light, a
  white-on-blue LCD cannot be read; a black-on-green one can.
- Night hours: light off, but Emergency Mode and a critical battery switch it on.

## 7. How it works

| File | Task |
|---|---|
| `piratebox_lcd_panel.py` | the panel: frames, bytes, differences, simulated controller |
| `piratebox_lcd_pages.py` | reading the reports, the pages, the warnings |
| `piratebox_lcd_power.py` | is the 5 V supply low, and should the light go off for it |
| `piratebox_lcd_scenes.py` | the heart and the greetings |
| `piratebox_lcd_flair.py`, `_gauges.py`, `_shows.py` | optional animated presentation, `docs/LCD-FLAIR.md` |
| `piratebox_lcd.py` | choosing what to show, the service, preview, commands |
| `includes/lcd.php`, `public/admin/lcd.php`, `public/assets/lcd/` | admin page |
| `piratebox-lcd.service` | the display (not enabled) |
| `piratebox-lcd-preview.socket` | answers the admin page; no memory used while nobody asks |
| `/etc/piratebox/lcd.conf` | approval, address, pin pattern; only root can change it |

- **Only differences are sent.** A second on the clock page costs under 14 bytes.
- **Missing LCD:** asked again after 5, 10, 30, 60, 120, then every 300 seconds. One
  log line, no bus resets, no restarts.
- **Short power dip:** the backpack would go on answering while the LCD shows
  nonsense. Before every change the last byte is read back; if it is gone, the LCD is
  set up afresh. Every 10 minutes it is put back in step without blanking.
- **Shutdown:** what is left to do (the UPS switch), then dark; the text stays for as long as
  there is power. `docs/SAFE-SHUTDOWN.md` section 2. Stopping only the service: empty and dark.
- **Future shared buttons:** `Director.next_page()` is ready; nothing calls it, and no
  button assignment was changed.

Measured on this Pi with the real reports and a simulated LCD (50 s): 0.5 % of one
processor core, 14 MB of memory, about 54 bytes a second, bus busy 0.5 % of the
time. Limits in the service: 15 % and 48 MB.

## 8. Installing, step by step

Step 1 can be done at any time. Steps 2 to 6 need the LCD and the checklist below.

1. **Software, admin page, preview** - no display, no I2C, no other service
   restarted:
   `sudo bash tools/install_lcd.sh preview`
   This also puts in a new `piratebox_progression.py`, whose half-minute report gains
   three mesh figures for the LCD. The running OLED service is not restarted.
2. *To test first without a reboot:* `sudo bash tools/install_lcd.sh bus-now` (until the
   next restart, only for an LCD wired with the power off). **The LCD's own bus**, then a reboot at a moment that suits you:
   `sudo bash tools/install_lcd.sh bus`, later `sudo reboot`
   It adds `dtoverlay=i2c-gpio,bus=7,i2c_gpio_sda=5,i2c_gpio_scl=6,i2c_gpio_delay_us=2`
   to `/boot/firmware/config.txt`, after keeping a copy.
3. **Shut down, power off, wire** as in section 2, power on.
4. **Find it:** `sudo python3 /usr/local/bin/piratebox_lcd.py identify --wired`
   reads one byte from the 16 possible addresses on bus 7, nothing else.
5. **Try it:** `sudo python3 /usr/local/bin/piratebox_lcd.py trial --wired --address 0x27`
   (with the address found). Four rows of text, light off and on, the heart.
   Nothing readable: turn the contrast screw on the backpack first, then try
   `--pinmap mjkdz`, `--pinmap lcdxxxx`, `--backlight-active low`.
6. **Approve and start:** write what worked into `/etc/piratebox/lcd.conf`, with
   `approved=yes`; then `sudo bash tools/install_lcd.sh activate`, and tick "Use the
   LCD" on `/admin/lcd.php`.

**Off again:** the tick on the admin page (dark at once), or
`sudo bash tools/install_lcd.sh deactivate`, or `... remove` for everything. Unplug the
LCD only with the power off. Nothing else needs a restart.

### Acceptance checklist

Before connecting:

- [ ] Undervoltage solved: no new warnings in a day (`journalctl -k --since -24h | grep -c Undervoltage`)
- [ ] 5 V at the Pi measured under load: ____ V (at least 4.9)
- [ ] Chip on the backpack read: PCF8574 / PCF8574T / PCF8574A
- [ ] LCD marked 5 V; pins labelled GND, VCC, SDA, SCL (the order differs between boards)
- [ ] LCD alone on 5 V: light on ____ mA, light off ____ mA (stop above 150 mA)
- [ ] Level shifter is the BSS138 kind; powered without the Pi's data wires: LV side 3.3 V, HV side 5 V
- [ ] **SDA and SCL on the Pi's side measured with everything powered but GPIO5/6 not
      connected: at most 3.3 V**

Connected:

- [ ] `identify` finds exactly one address: 0x____
- [ ] `trial` (`--hold 120` while turning the contrast screw): four rows in the right order, `° heart anchor arrows` readable, light switches, heart beats
- [ ] 5 V at the Pi with the light on: ____ V; no new undervoltage warning in an hour
- [ ] Battery voltage, clock, OLED, sensors and GNSS as before (`/admin/`, Environment)

After activating:

- [ ] Every page readable from where you normally stand
- [ ] The heart: round, not blurred, the double beat visible
- [ ] Emergency Mode on and off: shown at once, then back to normal
- [ ] Only the SDA wire pulled at the LCD for a minute (not power): PirateBox unaffected, the LCD returns by itself within about a minute
- [ ] Night hours, stealth and "Use the LCD" off: dark
- [ ] Shutdown: the texts of `docs/SAFE-SHUTDOWN.md` section 2, then dark; after start the greeting
- [ ] `systemctl status piratebox-lcd`: no repeated errors after a day

## 9. If something is wrong

| What you see | Likely cause |
|---|---|
| Light on, nothing else | contrast screw; then the pin pattern |
| One or two rows of solid blocks | not set up: address, pin pattern or SDA/SCL |
| Nonsense characters | supply dips, or a loose wire; it recovers within seconds, look at the 5 V |
| Dark, "backlight off: 5 V supply was low" on the admin page | the supply stayed low; the line "5 V supply" there says why. Section 2, "Weak 5 V supply" |
| "The LCD does not answer" | power, ground, SDA/SCL swapped, shifter's LV or HV missing |
| `/dev/i2c-7` missing | step 2 or its reboot is missing |
| Anything else in PirateBox behaves oddly | `sudo bash tools/install_lcd.sh deactivate`, shut down, power off, unplug the LCD |

If PirateBox does not start after step 2: put the card in another computer and
delete the `dtoverlay=i2c-gpio` line at the end of `config.txt`.

## 10. What was tested, and what was not

**Simulated (2026-12-18):** every page in 20x4, with extreme, missing and malformed
values, both unit systems, midnight, year change and the end of summer time;
hundreds of random changes between pictures compared dot by dot; no wrong character
visible even between two bytes; controller timing; three pin patterns; the heart's
shape, symmetry and timing; every warning against a running heart; unplugging,
returning, short power dips; settings, privacy and the admin page under the real
web server's restrictions; the preview at 1280 and 360 pixels. `tools/test_lcd.py`,
`tools/test_lcd_web.php`.

**Tested on the real LCD:** see "As built" at the top.

**Still open:** current and the 3.3 V rail under load (needs a meter), long-term
electrical reliability, the LCD's effect on undervoltage, heat and cold, real
unplugging. At the next natural restart or shutdown, not on purpose (operator,
2026-12-18): the bus and service coming back by themselves, the farewell at a real shutdown.

Sources: PCF8574 data sheet (TI SCPS068: V_IH = 0.7 x V_CC);
`/boot/firmware/overlays/README` (i2c-gpio). Dot and character sizes (0.55 mm,
2.95 x 4.75 mm) from the data sheet of a common module (RC2004A).
