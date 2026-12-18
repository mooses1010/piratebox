# Timekeeping

How PirateBox knows what time it is: network, satellites, RTC. Written
2026-12-18. Live state: `/admin/clock.php`, Field Tools → Time & Date, or
`chronyc sources` on the box.

## In short

One program, **chronyd**, sets the system clock. It listens to three things
and nothing else on the box may set the clock:

| Source | Path | Realistic accuracy | When it counts |
|---|---|---|---|
| Network (NTP) | `time.cloudflare.com`, two addresses | a few ms | preferred while it answers |
| Satellites (GNSS) | receiver → ESP32 → USB serial → supervisor → chronyd | tens of ms | compared all the time; takes over without network |
| RTC (DS3231) | kernel reads it at boot, writes it every 11 min | ±0.5 s at boot, plus its drift while off | power-on, until something better is there |

With none of them the clock coasts on its learned correction (**holdover**).

`systemd-timesyncd` was replaced because it knows network time only, and steps
the clock whenever it is more than 0.4 s off, at any moment. Debian does not
allow both packages. gpsd was not used: the supervisor owns the serial port and
already decodes the receiver.

## How satellite time reaches the Pi

Firmware 0.4.1 is unchanged. Every 2 s the ESP32 sends a `gnss` message with
the UTC second of the latest RMC sentence and its age, and the age of the
latest PPS edge (timer-stamped in an interrupt), both in whole milliseconds.

1. **Which second?** The sentence names the second of the pulse before it. If
   the pulse in the message is newer than the sentence, it is the next second.
   If the two are within 15 ms of each other the message is skipped.
2. **When was the message built?** Its arrival minus the time its bytes need on
   the 115200 baud line. The ESP32 queues all lines of one round at once, so
   lines that follow each other without a gap are traced back to the first.
3. The difference from the system clock goes to chronyd through
   `/run/chrony.gnss.sock` (writable by the supervisor's account only).

**PPS.** The pulse reaches the ESP32 (GPIO42), not the Pi. At the ESP32 it is
good to about a microsecond. What limits the Pi is the rest: 1 ms resolution in
the message, USB polling and Linux scheduling, all added after the pulse. So
this is ordinary satellite time with the uncertainty of the *sentence* (up to a
second) removed by the pulse. It is **not** PPS synchronization, no
`/dev/pps` exists, and no page says otherwise. The stated uncertainty is never
below ±25 ms, even if the scatter is smaller: a constant delay would not show
as scatter. Wiring PPS to a Pi GPIO would be the way to microseconds; it needs
hardware changes and nothing here needs it.

**Measured (2026-12-18, first minutes, against network time):** satellite time
read 5.6-8.4 ms behind the clock over one minute, always on the same side. That
fits uncounted USB and serial delay. It is not corrected for, because it is well
inside the stated ±25 ms and the network's own uncertainty here is about as large.

**Cost:** chronyd 3.4 MB and no measurable CPU; supervisor unchanged at 1.6 %
of one core; status helper about 0.1 s more CPU per 30 s run.

## What is never passed to chronyd

`piratebox_clock.SatelliteTime` holds a measurement back, and says why:

| State | Meaning |
|---|---|
| `searching` | no fix, or none yet since the receiver started |
| `no_pulse` | fix, but pulse missing, irregular or noisy |
| `no_time` | no valid time; also the second `:60` of a leap second |
| `bad_date` | before December 2026 or after 2045 (GPS week rollover, empty receiver) |
| `settling` | fewer than 5 of the last 8 measurements agree within 60 ms |
| `disagrees` | further off than the clock can have drifted since it was last known good in this boot: more than 1 s + 50 ppm of the time since |
| `no_receiver` | supervisor, USB or receiver silent for 8 s |
| `good` | passed on |

After power-on, before anything has confirmed the clock, the `disagrees` rule
does not apply: satellites may then correct a wrong RTC by any amount.

## How chronyd chooses (`etc/chrony/chrony.conf`)

- Network is `prefer`red. Satellites have a declared uncertainty and are used
  only if no preferred source is left.
- Two network addresses plus the satellites make three votes: one wrong source
  is outvoted and shown as rejected. (Both addresses belong to the same
  operator, so this does not protect against that operator being wrong.) With only two sources that contradict
  each other it follows neither and coasts.
- **Takeover** after a silent network loss takes up to about 20 minutes: eight
  unanswered polls of 128 s. Until then the state is holdover. If the network
  interface itself goes down, NetworkManager tells chronyd at once, and takeover
  should need at most about 9 minutes (not yet timed on the real network).
- **Steps:** only by one of the first three corrections after chronyd starts,
  and only beyond 0.5 s. Later it speeds the clock up or slows it down by at
  most 0.1 % (0.5 s takes about 8 minutes). Anything over 5 s off is then ignored and logged.
- **Leap seconds** are spread out (`leapsecmode slew`). Debian's leap-second
  table expires 2026-12-28 and is renewed with `tzdata`; without it only the
  advance notice from the network remains, and the result is the same one
  second, corrected gradually.
- **RTC:** `rtcsync` sets the kernel's "synchronized" flag; the kernel then
  writes the RTC every 11 minutes. The flag drops by itself some hours after
  the last correction, so a long-unconfirmed clock is not written.
- No time service for other devices (`port 0`). Monitoring from the box only.

A receiver that has just been powered for the first time in months may use an
old GPS-UTC leap offset for up to 12.5 minutes. That would be a whole-second
error; with a confirmed clock the `disagrees` rule or the vote catches it.

## What a clock correction does to the rest

Corrections after start-up are at most 0.1 %, so nothing sees time jump or run
backwards. A step can only happen in the first minutes after power-on.

- **Trips, XP, sea time, odometer:** count elapsed time from monotonic clocks.
  Tested with jumps of hours and days.
- **Voyages:** use the wall clock once, after a power cycle, to see how long
  PirateBox was off. A negative result continues the voyage.
- **Standing orders:** a waiting time set by a wrong clock is shortened.
- **History charts:** a sample older than the last one is dropped, so they
  stay in order.
- **FieldSync / alerts:** "still in effect?" is answered only with a trusted
  clock. Satellites and holdover count as trusted; an RTC without a usable
  time no longer does.
- **systemd timers:** most count from boot or from their last run. Certificates
  only need the right day.

## Status

`piratebox_clock.py --status` runs inside `piratebox_status_helper.sh` every
30 s and adds `time_source.clock` to `/run/piratebox/status.json`. `source` is
one of `network`, `satellite`, `holdover`, `rtc`, `unsynchronized`. The
supervisor adds the satellite measurement to its public export. Neither
contains a position. `ntp_synchronized` still means network time.

The web reads both through `includes/clock.php`. Satellite figures follow the
operator's GNSS "Receiver status" switch; if it is off, visitors are told only
that the clock is synchronized without the Internet.

Written to the SD card (`/var/lib/piratebox-clock/state.json`): the last
synchronizations, at most every 6 hours, and one line per power-on for the
RTC. A power cut can therefore lose up to 6 hours of "last synchronized".

## RTC health

Detection proves little, and so does a small difference while running: the
kernel keeps correcting the chip. Two things are recorded at each power-on:

- **Error at power-on.** chrony.service notes the time before the first
  correction (`--mark-boot`); after synchronization the total correction is the
  RTC's error. Resolution about 0.5 s, because the kernel reads whole seconds.
- **Oscillator-stop flag** (the driver's `SET TIME!`; it clears the flag, so
  later reads show nothing).

| Shown | Meaning |
|---|---|
| Healthy | runs, agrees, no flag recorded |
| Keeps time, power-loss flag seen | time was kept although the flag was set: see below |
| Lost time while off | more than 5 s wrong at the last power-on: replace the CR2032 |
| Differs / Wrong time | more than 2 s off while running; not being written, or no usable date |

**The recurring flag on this box.** It was set at every cold start on record
(2026-12-03 twice, 12-04, 12-17), and every time the clock was right to within
the RTC's resolution, once after 9 h 50 min without power. So the oscillator did
not really stop; its supply dipped when main power went away. A weak cell or a
poor holder contact fits; neither is proven. **Still to do by hand:** measure
the CR2032 (under about 2.8 V: replace) and check its seat
(`docs/RTC-TIME-READINESS-DESIGN.md` §13). Until then the pages say "Keeps
time, power-loss flag seen", not "healthy".

## Installing, updating, going back

```
sudo bash tools/update_timekeeping.sh          # checks and downloads first, asks before the package step
sudo bash tools/update_timekeeping.sh --undo /var/lib/piratebox-clock/update-<date>
```

It installs `chrony`, which removes `systemd-timesyncd`. The old package file is
kept, so going back works offline. `/etc/systemd/timesyncd.conf` is left alone.
The website and the OLED understand both states.

## Troubleshooting

| Question | Command |
|---|---|
| Who keeps the clock? | `chronyc sources` (`*` in use, `+` combined, `-` standing by, `x` rejected) |
| How far off? | `chronyc tracking` |
| Is satellite time passed on? | `python3 -m json.tool /run/piratebox-esp32/esp32-public.json \| grep -A5 '"clock"'` |
| Socket present and owned by `piratebox-gpio`? | `ls -l /run/chrony.gnss.sock` |
| What did chronyd decide? | `journalctl -u chrony -b` |
| Take a large correction now | `sudo systemctl restart chrony` (may step the clock) |

There is no control on the web: the web server has no right to the clock.

## Checks left for later

Deferred by the operator on 2026-12-18. Nothing needs to be started for them;
the normal diagnostics show the results.

| When this happens | Expect | Where to look |
|---|---|---|
| Ethernet is out for 15-20 minutes, satellites in view | holdover, then satellite time within about 10 minutes, no jump | `journalctl -u chrony -b` ("Selected source GNSS"), Time & Date |
| Ethernet comes back | network time again within a few minutes | same |
| Power-on without network, after 10 minutes or more off | RTC, then satellite time once there is a fix | same, and "Error at this power-on" on `/admin/clock.php` |
| Case is open anyway | coin cell about 3 V, firmly seated | multimeter |

chronyd's messages last as long as the journal does. The RTC's record of the
last 12 power-ons and the last synchronizations are kept on the SD card.

## Tests

`tools/test_clock.py` (measurement, gate, RTC, stores), `test_chrony_policy.py`
(the real chronyd with `-x`, which cannot touch the clock, against made-up
sources), `test_clock_web.php`, `test_clock_js.py`. None sets a clock.
