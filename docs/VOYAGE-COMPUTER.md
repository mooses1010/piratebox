# Voyage Computer

Status: live since 2026-12-18, tested with simulated journeys. **Not
yet checked against a real drive or walk** (see "Still to be proven").

An offline trip computer built from what was already there: the GNSS receiver
and BME280 on the ESP32 supervisor, the UPS HAT's readings, the mesh daemon's
node list and Progression's voyages. No new daemon, no firmware change, no new
dependency.

## Where things are

| Part | File |
|---|---|
| Movement filter, altitude | `piratebox_gnss.py`: `Odometer`, `Altimeter`, `Step` |
| Trip accounting, storage, commands, text for small displays | `piratebox_trip.py`, run inside `piratebox_esp32_supervisor.py` |
| Which voyage is under way | `piratebox_oled_daemon.py` writes `/run/piratebox-sensors/voyage.json` on change |
| Mesh stations per trip | `piratebox_progression.py` (root export): `trip_nodes`, a count per trip id |
| Web: permissions, text, section | `includes/trip.php`, `public/assets/trip.js` |
| Operator | `/admin/gnss.php`: start, pause, resume, end, back to zero, units, history, visibility |
| Visitors, if allowed | `/utility/navigation/`, Live Display "Voyage Computer", Captain's Log "Travels" |
| OLED | glance page `trip` (distance and time, only during a trip or voyage) |
| Install, undo | `tools/update_voyage_computer.sh` |

## One filter, several meters

The `Odometer` turns each receiver message into a `Step`: metres, climb,
descent, moving and stopped seconds, top speed, altitude. Everything that
counts travel adds up the same steps:

- **trip**: started and ended by the operator. Never creates XP.
- **voyage**: follows the voyage Progression has in progress. Progression alone
  decides when one begins, stops in port, ends, and gets its number. If its
  daemon is away the meter holds; a false start is discarded.
- **lifetime** and **records**: from all measured movement, once, whether or
  not a trip runs. Records are maxima, not sums.

Progression still reads only the odometer totals, as before. It cannot see
trips, so starting, resetting or repeating them earns nothing and nothing is
counted twice (`test_trip_and_voyage_are_separate_and_add_nothing_to_progression`).

## Accuracy rules

- Good fix: 3D, at least 5 satellites, HDOP up to 2.5, error estimate up to 15 m.
- Moving starts when 4 of 5 Doppler speeds are at least 1 m/s **and** the
  position has really shifted to match. Distance from the first seconds is then
  added. It stops after 3 readings under 0.7 m/s.
- Distance is measured between points at least 25 m apart (or twice the error
  estimate). A jump the speed cannot explain is dropped and counted under
  "jumps rejected".
- A gap over 30 s without a good fix is never bridged. The time counts as
  elapsed, neither moving nor stopped, and shows in "time with a good fix".
- Top speed is the lowest of three readings in a row, confirmed by position.
- Standing still shows speed 0 and no course. Course is never a heading.
- Averages divide by measured time, not by elapsed time.

**Altitude.** Pressure follows hills to within a metre but drifts with the
weather; satellite altitude wanders 5-15 m but is right on average. Pressure
supplies the quick changes and the satellites pull the result back over ten
minutes. A sudden pressure step of over 25 m is treated as a door or a fan.
Climb counts from turning points: 6 m with pressure, 20 m without, and only
while moving. It is always called an estimate. Progression's "metres climbed"
now uses the same figure.

Simulated against a known truth with realistic, slowly wandering errors:
parked 8 h counts nothing; walking, driving, town traffic and stop-and-go are
within 2 %; a 600 m mountain road within about 5 %; a storm falling 3 hPa/h
adds under 40 m. Tight bends read up to about 5 % short, because distance is
measured in 25 m chords. A slow stroll under 1 m/s is not counted.

**Energy.** The UPS HAT's calculated power, summed only while the source is
the battery and readings are fresh. Its current calibration is provisional, so
it is shown with "≈" and "estimate". Energy per km or mile appears only if at
least 95 % of the trip was on battery and it was at least 1 km long.

**Climate** extremes are measured inside the case.

## Keeping it

`/var/lib/piratebox-esp32/trips.json`, 0640, replaced atomically with a
`.previous` copy; a damaged file is set aside, not overwritten. Saved once a
minute while travelling, every ten minutes while a trip is open and nothing
moves, on every command, and on service stop. Nothing is written when nothing
runs. A power cut loses at most that long.

- Service restart: the missing time counts as elapsed without measurement.
- Powered off under 12 h: the trip continues; time switched off is not counted.
- Off longer: the trip is closed as of its last save.

Kept: 25 trips and 25 voyages with 40-point profiles, under 100 KB in all.
Included in the regular data backup as `progression/trips.json`.

## Privacy

No latitude, longitude, course history or place enters `piratebox_trip.py`.
Figures reach PHP in the existing private file (0640, www-data) and pass
`piratebox_trip_view()`, which leaves out what is not allowed:

| Switch on `/admin/gnss.php` | Visitors get |
|---|---|
| neither (default) | nothing about trips |
| Voyage Computer | distance and times, battery, mesh count, case climate |
| + Speed, course and altitude | also speeds, climb, heights, profile, air pressure |

Start times, finished manual trips and measurement details are for the operator
only, and not over the open visitor Wi-Fi, where only the buttons work. An
average speed can be worked out from distance and time; the switch says so. An
elevation profile could in principle be matched to a known road by someone
determined, which is why it needs the second switch. Nothing goes to the mesh.

## Units

`data/travel-units.json`: automatic (miles with °F, kilometres with °C),
metric, imperial or nautical. A Live Display's own unit setting wins there.

## A future 20x4 character display

The touch panel (`docs/TOUCH-PANEL.md`) may give four commands through
`/run/piratebox-lcd/trip-request.json`: start, pause, resume, end. Each counts once and only
for ten seconds; "reset" and "clear" from there are refused.

Since 2026-12-18 the optional LCD has its own program and pages
(`docs/LCD-20X4.md`); the hardware is not here yet. It reads the same figures with
`read_trips()`. The older one-screen form remains available:

```python
import piratebox_esp32_client, piratebox_trip
lines = piratebox_trip.lcd_lines(piratebox_esp32_client.read_trips(), piratebox_trip.units("F"))
```

gives four lines of exactly 20 ASCII characters, with no place in them. The
reader needs the `www-data` group or the `piratebox-gpio` user.

## Still to be proven

- Distance against a car's odometer or a measured route (expect 1-3 % short).
- Climb against a known hill; how doors and the heater affect case pressure.
- Walking with the box in a bag, where reception is worse.
- Whether the mesh count and the battery figures look sensible on a long trip.

## Tests

`test_trip.py` (journeys, restarts, voyages, privacy), `test_trip_daemon.py`
(the real supervisor on a simulated board), `test_trip_web.php` (every page at
every permission), `test_trip_js.py`. `journey_sim.py` makes the journeys. All
use temporary files; none touches live trips or progression.
