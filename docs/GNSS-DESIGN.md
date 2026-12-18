# GNSS receiver (REYAX RYS352A) — design

**Status (2026-12-18): live.** Firmware `0.4.1`, Pi modules and web pages are installed; the receiver has a real fix. Code: `esp32-firmware/include/nmea.h`, `src/gnss.cpp`,
`piratebox_gnss.py`, `var/www/html/includes/gnss.php`. Tests: `tools/test_gnss.py`, `test_gnss_web.php`, `test_gnss_js.py`.

## 1. Wiring (replaces the earlier GPIO16/17/18 reservation)

| Module wire | Signal | To |
|---|---|---|
| Red | VCC | 3.3 V, sensor distribution board |
| Black | GND | ESP32 GND |
| Green | TXD | **GPIO1** (UART1 receive) |
| White | RXD | **GPIO2** (UART1 transmit) |
| Blue | PPS | **GPIO42** (input, internal pull-down) |
| Yellow | RESET_N | not connected |

None of these are strapping, flash/PSRAM, USB or I2C pins. GPIO1 and 2 are no longer free for touch; 16-18 are free again.

Sources: REYAX *RYS352x PAIR Command Guide* for commands and sentences. The RYS352A datasheet itself could not be
obtained, so its electrical limits were not checked here. 115200 baud is confirmed on the real module.

## 2. Firmware

- Own UART (Serial1, 4 KB buffer), read without blocking in the main loop. USB, I2C, 1-Wire and the watchdog are untouched.
- Finds the baud rate itself (115200 first). Sets up the receiver each time it appears: GGA, RMC, GSA, GST every
  second, GSV every two, PPS only during a fix. Nothing is saved in the module.
- A sentence needs a correct checksum and plausible fields. Estimated, manual and simulated positions are not fixes.
- A noisy PPS wire is cut off for 30 s at a time, so it cannot overload the CPU.

| State | Meaning |
|---|---|
| `disconnected` | nothing received for 10 s |
| `invalid` | bytes arrive, no valid sentences |
| `acquiring` | receiver works, no position yet (normal indoors) |
| `fix` | valid 2D/3D position from the last seconds |
| `stale` | had a fix within the last 5 minutes; the old position is not sent as current |

Messages (protocol stays 1; older daemons ignore them): `gnss` every 2 s, `gnss_sky` every 10 s.

## 3. Privacy

The daemon splits the data before writing anything:

| File (RAM only) | Readable by | Contents |
|---|---|---|
| `/run/piratebox-esp32/esp32-public.json` | everyone on the Pi | state, counts, signal, time, PPS, link quality |
| `/run/piratebox-esp32/gnss-private.json` | daemon account and `www-data` (0640) | position, speed, last fix, sky, distance total |

The service has the `www-data` supplementary group only so it can set that file's group. PHP must also be allowed to open
that path: `open_basedir` in PHP-FPM's `php.ini` lists this one file, not its folder (`tools/allow_gnss_position_file.sh`).
Without it the operator page says the position file cannot be read although its permissions are right.

Visitors see what `/admin/gnss.php` allows (`data/gnss-policy.json`, switches only):

| Switch | Default | Covers |
|---|---|---|
| Receiver status | on | fix state, satellite counts, signal, time, PPS |
| Speed, course, altitude | off | also on Live Display when on |
| Exact position | off, needs a confirmation | coordinates, last position, map, sky plot |

- The sky plot counts as position: satellite directions plus the time give away roughly where the box is.
- Live Display never receives coordinates or satellite directions, whatever the switches say.
- The operator page shows the position over HTTPS admin or the management network, not over plain HTTP on visitor Wi-Fi.
- A changed switch also deletes Live Display's cached answer.
- No track is recorded and nothing goes to Meshtastic, FieldSync or any service. The last position is lost at power-off.
- Satellite time is compared with the system clock and offered to chronyd, which decides (`TIMEKEEPING.md`, 2026-12-18). The firmware and the supervisor never set a clock.

## 4. Pages

`/utility/navigation/` (public), `/admin/gnss.php` (operator), a Live Display Navigation screen, a row in the admin
capability table, and an OLED page that appears only while the receiver talks and shows no coordinates. The map uses
the existing offline layers (`pb-geo.js`). Course over ground is labelled as travel direction, not a compass.

## 5. Distance and climb

**Superseded in part 2026-12-18:** the filter now also adds the distance of setting off, checks movement against the position
and takes climb from air pressure and satellites together. Current rules: `VOYAGE-COMPUTER.md`. It also adds a fourth
visibility switch, "Voyage Computer".

`Odometer` in `piratebox_gnss.py` counts only with a good 3D fix (HDOP 2.5 or better, 5 or more satellites) and measured speed of
at least 1 m/s in 4 of the last 5 readings. It drops jumps and gaps over 30 s; climb needs 15 m of change. A simulated
parked day with drifting fixes counts zero. Progression receives two totals, never a place. See `VOYAGES-AND-ORDERS.md`.

## 6. Measured on the real hardware (2026-12-17/18, indoors)

- 3D fix within 20 s of the ESP32 starting (the receiver itself had stayed powered). 11-13 satellites used, HDOP
  1.04-1.29, estimated error 4.7-16 m, signals weak (average 20-27 dB-Hz).
- GPS, GLONASS and BeiDou used. Galileo and QZSS are searched for; none seen yet.
- PPS once a second, 1,000,012-1,000,016 us by the ESP32's own clock.
- 7,298 sentences in the first 11.5 minutes: no bad checksums, none malformed.
- Supervisor about 1.3-1.5 % CPU (0.4 % before GNSS), 11-16 MB. No USB errors or undervoltage since flashing.
- **Simulated only:** fix loss, stale data, malformed input, unplugging and recovery, wrong baud rate, real movement.

## 7. "Partial" configuration after power-up

Firmware 0.4.0 reported `partial` 20 s after its first start and `ok` by 150 s, after a second pass started by the
receiver's own `$PAIR010`. It never retried by itself. `0.4.1` showed the same first pass live and named it: `062:-`, a
command that got no answer, so lost rather than refused or "busy". Its own retry then reached `ok` with nothing failed.
Why the first commands are lost is not known. All sentences arrive either way.

`0.4.1` also repeats a command when the receiver is busy, retries the whole setup up to three more times, and reports the
first failure as `config_failed` (`752:3` = command 752, reply 3; `752:-` = no answer).

`no_reply` for good means the receiver does not hear the ESP32: check the white wire. Reception still works.

## 8. Update and rollback

Update: `sudo bash tools/update_esp32_supervisor.sh`. It backs up firmware, modules and the service unit, and prints the
undo command. Web pages: `piratebox_deploy.sh`. An older web page or daemon works with newer firmware and the reverse.
