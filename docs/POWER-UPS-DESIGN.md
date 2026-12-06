# Power / UPS Design Requirements (Stage 12)

**Status (2026-12-03): HARDWARE INSTALLED, MONITORING IMPLEMENTED,
BATTERY MONITOR NOT YET RESPONDING ON I2C.** A Waveshare **UPS HAT (D)**
with Samsung 53G 21700 cells is physically installed (§5-§6). Read-only
battery monitoring is implemented and integrated (§7), with debounced
warnings only - no automatic shutdown (§8). At install time the HAT's
INA219 (0x43) and MCU (0x2D) did **not** answer on the Pi's I2C bus, so
no real telemetry has been seen yet; §10 lists the physical checks. §1-§4
below are the original Stage 12 requirements, kept as written; §5 onward
evaluates the real hardware against them.

**For the current wall-power path's chronic undervoltage condition
(`0x50005`) - root-cause diagnosis, event timeline, failure-class
ranking, and the fan-stall question - see
`docs/POWER-INTEGRITY-DIAGNOSIS.md`.** That document is about *today's*
actual supply; this one is about *future* UPS/battery requirements. A
future UPS sits downstream of whatever supply issue that document
finds - it doesn't substitute for resolving one.

## 1. The two operating scenarios this hardware must support

**At home (stationary):**
```
wall power -> UPS/power-path hardware -> Raspberry Pi 3 B+ + external AP adapter
```
Battery stays charged and available. When mains fails: the Pi keeps
running, the AP keeps broadcasting, there is **no reboot and no
interruption to Wi-Fi clients already connected**, for as long as battery
capacity allows.

**Leaving home (portable):** the same *already-running* box gets
unplugged from mains and carried in a backpack or vehicle - power source
changes from wall to battery-only, but the Pi should **not** need to
reboot, and nothing about the transition should be disruptive to whatever
it was doing.

Both scenarios reduce to the same underlying requirement: **the load
(Pi + AP) must never see an power interruption when the source changes**,
whether that change is "mains failed" or "operator unplugged it
deliberately." This is why the requirements below focus heavily on true
seamless power-path behavior rather than treating "battery backup" as a
simple add-on.

## 2. Hard requirements for candidate hardware

### 2.1 True seamless power-path (UPS) behavior - not just "has a battery"

This is the single most important requirement and deserves explicit
evaluation, not an assumption. Many cheap "UPS HAT" products for the Pi
use a simple relay/MOSFET switchover between mains and battery that takes
measurable time (anywhere from a few milliseconds to noticeably longer) -
during that gap, the Pi sees a voltage dip. A Raspberry Pi has **no
internal battery or supercapacitor buffering** and is known to brown out
or reset from even brief undervoltage - this project's own operational
history (see `OPERATIONAL-DECISIONS.md`'s Wi-Fi/power notes) already
treats undervoltage as a real, observed failure mode on this hardware
family, not a theoretical concern.

**Evaluation criterion:** look specifically for hardware described as
"true UPS," "seamless switchover," or using genuine **power-path
management (PPM)** - a charging/power IC that blends battery and mains
output continuously rather than switching between two discrete sources.
Several Pi UPS HAT products on the market explicitly advertise a
near-zero switchover time using this kind of chip; others don't and
shouldn't be assumed equivalent. This needs to be verified against each
candidate product's actual specification, not inferred from marketing
language like "UPS" alone, which gets applied loosely across very
different real designs.

### 2.2 Sufficient output current for BOTH the Pi and the external AP

Most Pi-focused UPS HATs are sized for the Pi alone (typically rated
somewhere around 2-2.5A combined output). This project's external AP
adapter (the ordered ALFA AWUS036ACM, MediaTek MT7612U) is a separate USB
load on top of the Pi's own draw, and higher-power USB Wi-Fi adapters -
especially under active transmit load - can draw meaningfully more
current than casual USB peripherals. **Total system budget (Pi + AP,
combined, under real load) needs to be sized generously above whatever a
"Pi-only" UPS HAT is rated for** - check the AP adapter's actual
datasheet/spec for its real current draw when evaluating hardware, rather
than assuming a Pi-sized UPS HAT is automatically adequate. Undersizing
this is a likely, easy-to-miss failure mode if a Pi-only UPS product is
picked without checking this specifically.

### 2.3 No output interruption when AC appears or disappears

Restated explicitly as its own testable requirement (not just implied by
2.1): plugging mains power back in after a battery-only period must be
**exactly as seamless** as losing it was. Some designs handle
battery-to-mains cleanly but introduce a glitch on the reverse transition
(mains returning) - both directions need to be evaluated, not just the
"power loss" direction, when real hardware is tested.

### 2.4 Safe battery charging

Whatever cell chemistry is chosen (most Pi UPS HATs use Li-ion or LiPo)
needs a proper charge-management IC providing: correct CV/CC charge
profile for that chemistry, over-voltage/over-current/over-temperature
protection, and cell balancing if the pack uses more than one cell in
series. This is a baseline safety requirement for any lithium battery
product, not something specific to this project - flagged here so it's
an explicit item checked against a candidate product's spec sheet, not
assumed.

### 2.5 Thermal considerations

The eventual rugged/portable enclosure (mentioned as this project's
long-term physical goal) will hold the Pi, the AP adapter, and a battery
pack together in a smaller, less-ventilated space than an open desk
setup. Two things compound here: (a) the AP adapter itself can run warm
under sustained transmit load, and (b) a power-path IC generates the most
heat *while simultaneously charging the battery and powering the load* -
the exact "at home, plugged in" scenario this design centers on, meaning
this isn't a rare edge case to size for, it's close to the default
operating condition. **Enclosure ventilation/thermal design is an
explicit requirement for whenever the physical enclosure is built**, not
solved by this document - flagged here so it isn't discovered late.

### 2.6 AC-present / battery-state detection, if practically available

Not a hard requirement (many simple UPS HATs don't expose this), but
**worth actively favoring** when comparing candidates: some Pi UPS HAT
products expose battery percentage, voltage, and/or an AC-present signal
over I2C (commonly via a fuel-gauge IC) or a GPIO pin. If chosen hardware
provides this, it plugs directly into the OLED design already documented
in Stage 11 (`HARDWARE-INTEGRATION-DESIGN.md` §5) - the OLED daemon there
was already scoped to read "battery/mains status" as a future data
source, specifically anticipating this. If chosen hardware does *not*
expose this, the OLED simply omits that line - never a blocker, per
Stage 11's "OLED is informational only, never required" principle
carrying forward here too.

### 2.7 Portable operation

Physical requirements for the backpack/vehicle scenario: connectors
(USB, power) should be secure enough not to work loose from vibration or
incidental snags during transport; overall weight/size should stay
reasonable for backpack carry; nothing should depend on being on a flat,
stationary surface to function (e.g., no reliance on gravity-fed
connectors or components that could shift internally). Detailed physical
integration is an enclosure-design question for later, not resolved here
- listed as a requirement candidate hardware shouldn't actively work
against.

### 2.8 Safe shutdown considerations

Two related but distinct needs:
- **Manual, deliberate shutdown** - already covered by the hold-to-
  shutdown button concept in Stage 11 (`HARDWARE-INTEGRATION-DESIGN.md`
  §4), unaffected by whatever power hardware is chosen.
- **Automatic low-battery shutdown** - worth actively favoring in
  candidate hardware: some UPS HATs provide a low-battery signal (I2C or
  GPIO) the Pi can watch and use to trigger a clean `shutdown -h now`
  before the battery is fully depleted. This matters specifically for
  this project because an uncontrolled power loss mid-write risks SD-card
  filesystem corruption - the same category of concern this project
  already takes seriously elsewhere (e.g. the atomic temp-file-then-
  `rename()` pattern used for every JSON write throughout the Utility
  Library, and for `/tmp/piratebox/mode` itself). A battery genuinely
  running out is a slower, more predictable event than a wall-power
  failure and is exactly the case where a clean automatic shutdown is
  both possible and worth having, if the hardware supports signaling it.

## 3. Explicit design principle: Internet loss is NOT emergency

**This document formalizes something already true of the existing system
and states it as a standing requirement for anything built on top of it
going forward, including any future power/battery automation:**

Loss of Internet access, by itself, must **never** automatically trigger
Emergency Mode. The current mode system (`includes/mode.php`,
`piratebox_get_mode()`) already only ever changes via a trusted, explicit,
out-of-band actor - a human running `set_piratebox_mode.sh`, or (per
Stage 11's design) a future GPIO daemon reading a physical switch someone
deliberately flipped. Nothing about network state, Internet reachability,
or (per this stage) power/battery state should be added as an automatic
mode trigger. This isn't a gap to close later - it's a deliberate,
permanent boundary, because this PirateBox is *intentionally* offline
under completely ordinary circumstances (no Internet is the normal,
everyday state of this device, not a signal of anything going wrong) -
see the project's own Help page copy, which already makes this exact
point to visitors.

**The one acceptable future automatic behavior, if ever built:** a
**notification or suggestion**, never a forced mode change. Concretely,
if future power hardware exposes AC-present detection (§2.6), a
plausible future feature is the OLED showing something like "Running on
battery - consider Emergency Mode" as an advisory line, or an admin-page
notice to the same effect - informational only, requiring the same
human decision (physical switch, or a future software toggle) to actually
act on it. This mirrors exactly how the OLED itself is designed to be
informational-only and never load-bearing (Stage 11 §5) - the same
principle extended to power state.

## 4. What Stage 12 deliberately did not do (historical - see §5 onward for current state)

- No specific UPS HAT, battery, or power-path product has been evaluated,
  selected, or purchased.
- No wiring, no code, no systemd service for power monitoring exists.
- No decision on battery chemistry/capacity has been made - that follows
  from picking real hardware against the requirements above, not the
  reverse.
- No automatic mode-switching behavior of any kind has been built, and
  §3 above states the boundary that will keep it that way even once real
  power-state telemetry exists.

## 5. Selected hardware: Waveshare UPS HAT (D) (installed 2026-12-03)

Chosen over the UPS HAT (E) because the E did not physically fit the
enclosure. **Nothing about the E (its MCU register map, battery
configuration, or telemetry) is assumed to apply to the D** - they are
different boards.

**Sources actually used** (Waveshare's wiki/product pages returned HTTP
403 to automated fetches; nothing was worked around):
- Official schematic: `files.waveshare.com/wiki/UPS-HAT-D/UPS_HAT_(D)_Schematic.pdf`
- Official demo code: `files.waveshare.com/wiki/UPS-HAT-D/UPS_HAT_D.7z`
  (`INA219.py`, `batteryTray.py`)
- Search-indexed text of the Waveshare wiki/product page (I2C addresses,
  "21700 Li battery x 2 (in parallel)", Type-C 5V charging)

**What the schematic shows:**

| Block | Part | Role |
|---|---|---|
| Charger / power path | ETA6953 (U1) | Switch-mode single-cell charger with a SYS power-path output. Input from the USB-C port (5.1k CC pull-downs: plain 5V sink). Its I2C pins go to the onboard MCU's *private* bus (SDA1/SCL1), not to the Pi. |
| Boost | TPS61088 (U2) | SYS (battery/charger, ~3-4.2V) -> 5V rail. Feedback divider R9 360k / R12 110k -> **~5.18V nominal** with the TPS61088's 1.212V reference (calculated from the schematic, not measured). |
| Output switch | 2x AO4407 P-FET (M1/M2) + slide switch | Gates SYS into the boost - the HAT's on/off switch. |
| Cell protection | S-8261 (U6) + 6x AO4402 | Single-cell over-charge / over-discharge / over-current protection. Exact trip voltages depend on the S-8261 suffix, which the schematic doesn't give - **not known**. Key1 sits on the protection circuit (likely a wake/reset after an over-discharge trip; not verified). |
| Cells | 2 holders, **in parallel (1S2P)** | Each holder behind its own 3A 1812 PTC fuse (R22/R23), with an LED + 10k across it. |
| Battery monitor | INA219 (INA1) | Shunt R20 \|\| R21, each **0.1 ohm 1% 2512** -> **0.05 ohm**. Bus input on the battery node. Powered from the 3.3V LDO. |
| MCU | STC8H1K08 (U4) | On the Pi's I2C bus (P1.4/P1.5) and the charger's private bus. Senses DC_5V through a diode. Drives an S8050 transistor (Q1) whose collector is on the **Pi's SCL line**. UART on a 4-pin header (programming). |
| 3.3V | RT9193-33 (U3) | Fed from the 5V rail; powers the INA219 and MCU. |
| Pi connection | **Pogo pins P2-P5: 5V, SDA, SCL, GND only** | Power enters the Pi through its GPIO-header 5V pins (bypassing the micro-USB input). No GPIO signal lines. |
| Extra output | USB-A (H1) | Same 5V rail. |

**Against the §2 requirements:**
- **§2.1 seamless switchover:** architecturally favourable - the Pi is
  *always* fed by the boost converter; only the boost's input (SYS)
  changes source, inside the charger's power path. No relay, no
  switchover between two 5V sources. **Still unverified on this unit**
  until the operator test in §10.
- **§2.2 output current:** search-indexed Waveshare text gives 5V up to
  2.5A; some resellers claim 4-5A. Not independently verified. Pi 3B+
  (~0.5-1.2A) + AWUS036ACM (up to ~0.5A transmitting) fits within 2.5A
  with margin, but not lavishly.
- **§2.3 both directions seamless:** same as §2.1 - to be tested.
- **§2.4 safe charging:** proper charger IC + dedicated protection IC +
  per-cell PTC. No balancing needed (parallel cells).
- **§2.6 telemetry:** partial - see §9.
- **§2.8 low-battery shutdown:** no hardware low-battery *signal* to the
  Pi; must be derived from the INA219 voltage (§8).

## 6. Batteries: Samsung INR21700-53G, actual supported configuration

**The D holds exactly two cells, in parallel. Four were purchased; only
two can be installed at a time - the other two are spares.** Parallel
means capacity adds (2 x 5.3Ah), voltage stays single-cell (2.5-4.2V).

From Samsung SDI's own spec sheet (INR21700-53G1, version 1.2):

| Parameter | Value |
|---|---|
| Nominal / rated capacity | 5,300 mAh (1C = 5,300 mA) |
| Nominal voltage | 3.63 V |
| Max charge voltage | 4.20 V (4.15 V for cycle life) |
| Standard charge | CC-CV, 0.33C = 1,749 mA, 4.2V, 133 mA cut-off |
| Discharge cut-off | 2.5 V (3.0 V for cycle life) |
| Operating temp (cell surface) | Charge 0-50 °C; discharge -30 to 60 °C |
| Charge derating | <0 °C not permitted; 0-5 °C 0.15C/4.00V; 5-10 °C 0.20C/4.05V; 10-20 °C 0.25C/4.10V; 20-40 °C 0.33C/4.15V; 40-50 °C 0.33C/4.125V; >50 °C not permitted |
| Weight | 70.5 g ± 1.5 g |
| Max continuous discharge | 10.6 A per cell (2C) - operator-supplied 2026-12-04; matches retailer listings (nkon.nl, imrbatteries.com), not re-checked against the Samsung PDF |
| Cell chemistry / protection | Li-ion, **unprotected** cells - protection comes only from the UPS HAT circuitry, whose cutoff behaviour is unverified (§8) |

Operator re-confirmed these values 2026-12-04 (5300 mAh, 3.63 V, 4.20 V,
2.50 V, 10.6 A). They are **cell** limits, not the HAT's operating limits.
PirateBox's own thresholds stay well above the cell cutoff and are
unchanged: 3.50 V low warning / supervised-test stop, 3.40 V automatic
safe-shutdown threshold (dry-run), 3.30 V critical warning.

The earlier, non-"G1" 53G spec gives **0-45 °C** for charging; this
project uses the stricter 0-45 °C until the exact variant is confirmed
from the cell wrapper.

**Pack (2P):** 10,600 mAh, 38.48 Wh nominal (2 x 5.3 Ah x 3.63 V). Rough expectation at a 3-4W
system draw: on the order of 8-10 hours - **a planning figure, not a
measurement**, and not displayed anywhere until §8's calibration check.

**Safety notes the operator should act on:**
1. **Never mix cells.** Samsung's own warnings: don't combine old and
   new cells, or cells from different makers/models. Install a matched
   pair (same purchase, similar history) and keep the pair together.
2. **Match voltages before inserting.** Parallel cells at different
   voltages equalise through each other the moment both are seated
   (limited only by the 3A PTCs). Check both cells with a multimeter
   and insert only if within ~0.1 V of each other; otherwise charge the
   lower one separately first.
3. **Charging temperature.** The charger's actual current is set by the
   onboard MCU and is not documented. Each cell carries half the pack
   current, so even a 3A charge is 1.5A/cell (within 0.33C) at room
   temperature - but below ~10 °C the cell spec allows only 0.15-0.25C.
   **Don't charge in a cold vehicle/backpack** until the real charge
   current is measured (§10) and a cell-temperature probe exists (§8).
4. Spare cells: store at ~30-50% charge, cool, in insulating cases.

## 7. Monitoring architecture (implemented 2026-12-03)

```
INA219 @0x43 (i2c-1) --read-only--> piratebox_ups.py --status
    (3 register reads per 30s tick,        |  inside the existing root
     zero writes)                          |  piratebox-status.timer
                                           v
             /run/piratebox/status.json  "ups": {...}     (tmpfs)
             /run/piratebox/ups-state.json  debounce state (tmpfs)
             var/www/html/data/device-history.json "power_events" (SD,
                                     edge-triggered only, last 200)
                                           |
   +-------------------+-------------------+----------------------+
   | OLED daemon       | history sampler   | PHP (includes/ups.php)
   | Health line,      | (5 min) records   | admin Battery panel +
   | glance BATTERY,   | ups_battery_      | capability row, Stats
   | LOW/CRITICAL in   | voltage/current/  | page + JSON/CSV export,
   | warning box       | power             | Environment graphs,
   |                   |                   | operational history
```

- **One reader.** `piratebox_ups.py` is the only code that touches the
  UPS on I2C; everything else reads its published block. No new
  service/timer/user/permission.
- **Read-only.** Only registers 0x00 (config), 0x01 (shunt voltage),
  0x02 (bus voltage). Their LSBs are fixed by the INA219 datasheet
  (10 µV, 4 mV) and valid at power-on defaults, so no calibration write
  is needed. A saturated shunt ADC (e.g. if another tool reconfigured
  the PGA) is detected and invalidates current only. The vendor demo's
  calibration write is deliberately not used.
- **Fails safe.** No smbus2 -> `UNKNOWN`; no ACK/I/O error ->
  `UNAVAILABLE`; implausible registers (config 0x0000/0xFFFF, voltage
  outside 2.0-4.4 V) -> `DEGRADED` and the bad value is not published.
  The status helper publishes `"ups": null` if the module is missing,
  crashes, or exceeds a 10 s timeout - `status.json` itself can't be
  corrupted by a UPS problem.
- **Overhead:** one ~0.1 s Python start per 30 s tick; a few hundred
  bytes of tmpfs; SD writes only when a power event actually occurs.

## 8. Warnings, protection strategy, and what is deliberately not enabled

**Implemented (warning only):**

| Level | Condition | Debounce | Clears |
|---|---|---|---|
| `low` | battery ≤ 3.50 V, not on confirmed external power | 3 consecutive 30 s polls (~90 s) | ≥ 3.60 V, or external power confirmed |
| `critical` | battery ≤ 3.30 V, same | same | ≥ 3.40 V, or external power |

Rationale: 3.30 V leaves margin above the vendor demo's own 3.15 V
shutdown point, Samsung's 3.0 V cycle-life floor, and an S-8261 trip of
unknown exact value. Under a ~1 A pack draw, voltage sags only tens of
mV, so these are conservative. Debouncing means one transient dip never
alerts; hysteresis means a reading hovering at a threshold can't flap.
A low battery that is **charging** never alerts.

Alerts surface as: OLED warning box + warning tier (Silly Mode yields,
same as the chronic-undervoltage precedent), admin capability row
`DEGRADED`, admin Battery panel, Stats page, and `battery_low` /
`battery_critical` events in the operational history. Power-source
changes produce `on_battery` / `external_power_restored` events (2-poll
debounce); battery-monitor loss/recovery produces `ups_monitor_lost` /
`ups_monitor_restored`. Per §3, none of these ever change the
operating mode.

**Automatic shutdown - split into two separate things (2026-12-03):**

- **Graceful Linux shutdown on low battery voltage - IMPLEMENTED, ships
  DISABLED** (§13). Of the four original prerequisites, only these
  apply: (1) monitor answering - met; (3) a supervised on-battery
  observation - reduced to a short dry-run check plus a real test of
  the shutdown path (§13 procedure). (2) shunt scale/sign does **not**
  apply: the decision uses the measured voltage only, and the current
  direction may only *stand protection down*, never trigger it, and
  only when the voltage agrees. (4) the MCU write does **not** apply:
  it is about hardware cutoff, not about a clean Linux halt.
- **Hardware output cutoff + automatic restart when power returns -
  NOT implemented, separate later phase.** Needs (4) - an operator
  decision on the vendor demo's undocumented `0x55 -> 0x2D reg 0x01`
  write - and its own validation. Until then, after a battery shutdown
  the HAT keeps powering the halted Pi until the protection IC trips or
  the HAT is switched off, and the Pi does **not** restart by itself
  when external power returns (switch the HAT off and on).

The earlier proposal here ("`critical` sustained ≥ 5 min, uptime > 10
min, own sudoers grant") was superseded by §13: 3.30 V + 5 min left too
little assessed margin, and no sudoers grant is needed because the
decision runs in the already-root status tick.

**ESP32 supervisor:** responsibilities unchanged (no power-monitoring
role). **Its power is NOT UPS-backed today:** it hangs off the
externally powered VIA Labs USB hub, which has its own wall adapter
(`docs/ESP32-SUPERVISOR-DESIGN.md` §13 - added because the *old* Pi's
USB power was too marginal for a direct connection). In a real outage
that adapter dies too, and whether the ESP32 stays up then depends on
whether this hub falls back to bus power from the Pi - unknown, and
exactly what the §10 test should observe. The existing supervisor
staleness handling already degrades it honestly if it drops. With the
new Pi + the HAT's ~5.2V feed, retesting a direct Pi-to-ESP32
connection (removing the hub's adapter dependency) is worth doing - see
§11. The separate INA226 idea in its design doc is now largely redundant
on the battery side.

**Battery/enclosure temperature:** the five DS18B20 probes have no
physical roles yet. To get a charging-temperature advisory (0-45 °C
charge window, §6), the operator would place one probe against a cell
holder and name it; a role-aware rule can then compare against §6's
limits. Not implemented until a probe is really there.

## 9. Supported vs unsupported telemetry (UPS HAT (D))

| Quantity | Status | Basis |
|---|---|---|
| Battery voltage | **Measured** | INA219 bus voltage, 4 mV/bit |
| Shunt voltage | **Measured** | INA219, 10 µV/bit |
| Battery current | **Derived** - scale unverified | shunt mV / 0.05 Ω (schematic). The vendor demo assumes 0.01 Ω - a 5x disagreement, settled by §10 step 2 |
| Battery power (W) | **Derived** | \|current\| x voltage |
| Charging / discharging / idle | **Inferred** | current direction, ±50/150 mA thresholds; sign per vendor demo, unverified |
| External power present | **Inferred** | no documented signal reaches the Pi. "Idle" (≈0 A) counts as external, since the Pi + ALFA can't run on battery at ~0 A |
| Battery percentage | **Estimate** | generic Li-ion resting-voltage curve; reads high while charging, low under load. Always shown with "~" |
| Remaining runtime | **Estimate, withheld** | energy above the critical floor / present draw; not computed until current scale is verified |
| Low / critical warning | **Implemented** | debounced voltage thresholds, §8 |
| Battery health / cycle count / true capacity | **Not available** | no fuel gauge on the D |
| Cell temperature | **Not available** from the HAT | needs a DS18B20 placed on the cells, §8 |
| Charger status / faults | **Not available** | ETA6953 is on the MCU's private bus |
| MCU registers (0x2D) | **Not used** | undocumented for the D beyond the one vendor-demo write |
| Controlled cutoff / auto power-on | **Probably** via MCU (vendor demo) - **unverified, unused** | §8 item 4 |

## 10. Bring-up status and physical checks needed

**At install (2026-12-03):** `i2cdetect -y 1` showed only the existing
devices (OLED 0x3c, RTC EEPROM 0x57, RTC 0x68). Targeted read-only
probes of 0x43 and 0x2D got no ACK (`[Errno 5]`). Per the schematic the
INA219 and MCU are powered by the HAT's own 3.3V LDO, which is fed from
the same 5V net that the 5V pogo pin connects to the Pi. So "neither
chip answers" means one of:
1. **SDA/SCL pogo pins not touching** pins 3/5 (most likely if the Pi
   is in fact running from the HAT's 5V), or
2. **The HAT isn't electrically connected to the Pi's 5V at all** (Pi
   powered by its own micro-USB, HAT seated off its pogo contacts or
   switched off), or
3. A faulty HAT.

**Narrowed by the operator (2026-12-03): the Pi is running from the UPS
HAT alone** - nothing in the Pi's own micro-USB. So the 5V and GND pogo
pins are demonstrably making contact, the HAT's 5V net is live, and the
3.3V LDO feeding the INA219/MCU should be powered. That leaves cause 1
(SDA/SCL pogo pins, header pins 3/5, not touching) as by far the most
likely, with cause 3 (faulty HAT) behind it. The OLED and RTC on the
same SDA/SCL lines work fine, so the Pi side of the bus is healthy.

**Operator checks (1-2 can be done with the Pi running):**
1. Which connector is the wall power plugged into - the HAT's USB-C, or
   the Pi's own micro-USB? (Both at once back-feeds two 5V supplies
   into each other through the GPIO 5V pins - avoid.)
2. Is the HAT's slide switch on? Do its LEDs indicate charging?
3. With the Pi powered **down**, check the pogo pins line up with header
   pins 2/4 (5V), 3 (SDA), 5 (SCL), 6 (GND) and actually press against
   them; check standoff height.
4. Afterwards: `python3 /usr/local/bin/piratebox_ups.py` (read-only) -
   it prints the raw registers and decoded values, or why it can't.

**Operator-assisted power test (once the monitor answers):** see
`docs/CHECKPOINTS.md`'s 2026-12-03 entry ("Operator-assisted test procedure") for the step-by-step script.
Its readings settle the two calibration flags: on battery with Wi-Fi
up, the battery-side draw should be roughly 2.5-5 W (~0.7-1.3 A at
3.7-3.9 V). A reading near 1/5 of that means the shunt is really
0.01 Ω; a reading with the wrong sign means the sign convention is
inverted. Either way it's a one-constant change in `piratebox_ups.py`.

### 10a. Troubleshooting round 2 (2026-12-03, boot of 22:13 PST) - still not answering

**Tried, did not restore I2C:**
1. **Operator reseat of the HAT** (after the install session; details of
   the reseat itself not captured here).
2. **Fully isolated bus.** Operator shut down, disconnected all four
   wires (VCC, GND, SDA, SCL) of the OLED/RTC I2C distribution board,
   rebooted. The UPS is then the only device that should be on I2C1.
   - `i2cdetect -y -r 1` and `i2cdetect -y 1`: **completely empty**
     (no 0x43, no 0x2D; OLED/RTC absent as expected).
   - `pinctrl get 2,3`: both `a0` (I2C function) and **idle high** - the
     Pi side of the bus is healthy and nothing (including the HAT's Q1
     on SCL) holds a line low.
   - `piratebox_ups.py`: `UNAVAILABLE`, `[Errno 5] Input/output error`.
   - **This rules out the OLED/RTC (address, loading, contention) as the
     cause.** What remains is entirely on the HAT side of pins 3/5.
3. **Charger connected** to the HAT's USB-C, blue charge LED on
   (operator: a ~60-80 W USB-C fast charger, 5 V rating unconfirmed;
   the D has plain 5.1k CC pull-downs, so it negotiates nothing and
   gets the charger's default 5 V): **no change** - bus still empty on
   a repeat scan, monitor still `UNAVAILABLE`.

**The INA219 has answered at least once.** `device-history.json`
`power_events` (written only by the root `piratebox_ups.py` poller)
holds `ups_monitor_restored` at **22:01:56** and `ups_monitor_lost` at
**22:03:04** on the *previous* boot. `restored` is emitted only when the
INA219 returns registers whose voltage *and* current decode as valid,
so for ~70 s (2-3 status ticks) the chip was powered and its SDA/SCL
path was connected. The values themselves were not kept (status.json is
tmpfs). Strong evidence the INA219 and its 3.3 V supply work and the
contact is **intermittent**, not absent - i.e. a mechanical/contact
problem rather than a dead HAT. (What was physically happening at
22:02 - handling, pressing, the reseat - is worth recording if the
operator remembers.)

**Undervoltage returned on the same boot** - see
`docs/POWER-INTEGRITY-DIAGNOSIS.md` §15. The Pi's only 5 V feed is the
same pogo-pin interface, which makes one shared mechanical cause the
leading hypothesis for both symptoms.

**Official documentation status:** Waveshare's wiki and product pages
still return HTTP 403 to automated fetches (not worked around). Search-
engine snippets of the D's wiki (not the page itself, so treat as
unverified wording) say poor pogo-pin contact is a known cause of the
board not being detected, with remedies "lock the mounting screws" and
"solder a pin header for better contact". The UPS HAT **(B)**'s wiki
(different board, same kind of contact) suggests pressing the pogo pins
to free them and scraping the oxide layer off the header pins. No
Waveshare-documented no-solder alternative for the I2C connection was
found.

**Next physical steps (simplest/safest first):** see the 2026-12-03
round-2 entry in `docs/OPERATIONAL-DECISIONS.md` (kept in one place).

### 10b. Round 3 (2026-12-03, boot of ~22:40:47 PST): pogo pins cleaned + reseated - I2C answering

**Physical work (operator, before boot):** inspected each pogo pin,
cleaned the contact points (pogo tips / Pi header stubs), reattached
the Pi to the HAT, reassembled. Not done this round: the multimeter
5 V comparison (round-2 step 3) and the continuity checks (step 5).
OLED/RTC still disconnected (round-2 isolation state, unchanged).

**Result - I2C restored:**
- `i2cdetect -y -r 1` and `i2cdetect -y 1`: **0x43 (INA219) and 0x2D
  (MCU) both present** - the first time 0x2D has ever answered. Nothing
  else on the bus (OLED 0x3c / RTC 0x68 absent, expected).
  `pinctrl get 2,3`: `a0`, idle high.
- `piratebox_ups.py`: `AVAILABLE`; config `0x399f` (power-on default,
  never written), battery 3.60 V, shunt -10.4 mV, flow `charging`,
  source `external`, ~22 % (voltage-curve estimate, reads high while
  charging).
- **Stability:** 76 s partial run (38 samples) + a full 5-min run
  (22:46:55-22:51:53, 150 samples at 2 s): **every** direct INA219 read
  `ok` and valid, `status.json` `ups.monitor` `AVAILABLE` throughout
  (published every ~30 s, max gap 35 s), battery 3.584-3.628 V, shunt
  -5.1 to -11.2 mV (derived current 0.10-0.22 A charging, **unverified
  scale**), no `ups_monitor_lost`/`restored` event (none expected - the
  poller's tmpfs state starts fresh each boot and only logs transitions).
  Compare round 2: the monitor's only success was ~70 s
  (22:01:56-22:03:04) before `ups_monitor_lost`; this boot has held for
  >11 min continuously at the time of writing.

**Downstream verification (live, read-only):** `/utility/status/`
page ("Battery (UPS) 3.58 V (measured), ~19% (estimate), external
power, charging (inferred)"), its `?format=json` (`ups.state
AVAILABLE`, `calibration_verified: false`, `runtime_hours_estimate:
null`) and `?format=csv`; history sampler recorded
`ups_battery_voltage/current/power` (0 skipped) into
`/var/lib/piratebox-history/` and the Environment page's
`?history=1&group=ups_voltage|ups_current` API returns those points.
(The history API's `unit_symbol` field says `°C` for the UPS groups,
but the panels override it via `data-history-unit=" V"/" A"` - no
visible effect; cosmetic only, not changed.) Admin panel requires
auth (401) and was not checked.

**Not changed, deliberately:** `SHUNT_SCALE_VERIFIED` /
`SIGN_CONVENTION_VERIFIED` stay `False`, no runtime estimate, no
automatic shutdown, no register writes. Those wait for the on-battery
test (CHECKPOINTS.md 2026-12-03) and §8's prerequisites.

**Reading:** consistent with the round-2 hypothesis - contamination or
poor seating at the pogo-pin/header-stub contacts, not a defective HAT.
Not yet proven durable: round 1's reseat also looked fine until the HAT
was handled again. See OPERATIONAL-DECISIONS.md "UPS HAT (D) round 3"
for next steps.

### 10c. Round 4 (2026-12-03, boot of 22:58:34 PST): OLED/RTC reconnected - full hardware configuration validated

**Physical work (operator):** safe shutdown; the four OLED/RTC wires
(VCC, GND, SDA, SCL) reconnected; boot. The HAT, its mounting and the
pogo pins were not touched.

**Detection:** `i2cdetect -y 1` shows all five expected addresses
together - **0x2d** (HAT MCU), **0x3c** (OLED), **0x43** (INA219),
**0x57** (RTC EEPROM), **0x68** (`UU`, RTC bound to `rtc-ds1307`).

**Stability (5-min run, `tools/monitor_power_stability.py`, 150
samples at 2 s; full table in `docs/POWER-INTEGRITY-DIAGNOSIS.md`
§17):** `get_throttled` `0x0` throughout, 0 kernel undervoltage events;
INA219 150/150 reads ok; `status.json` `AVAILABLE` 150/150; battery
3.592-3.648 V; shunt -4.8 to -10.6 mV (derived 0.10-0.21 A charging,
**unverified scale**); estimate 21-30 % (voltage curve, moves with the
charge current - expected); RTC read 150/150; USB tree unchanged. Equal
to round 3 (§10b) with the extra bus traffic.

**Downstream (live, read-only):** status page "Battery (UPS) 3.64 V
(measured), ~29% (estimate), external power, charging (inferred)";
`?format=json` `state AVAILABLE`, `calibration_verified: false`,
`runtime_hours_estimate: null`; `?format=csv` row present; history
sampler recording `ups_battery_*` (0 skipped) and the Environment
`?history=1&group=ups_voltage|ups_current` API returning them (the
current series is labelled "derived"); admin data source
(`piratebox_get_ups_status()`) returns the same block and the panel
marks the current "scale unverified" (page itself auth-gated, 401, not
viewed); OLED Health line `UPS 3.58V ~19% CHG` and BATTERY glance page
`~19%` (eligible, weight 6) rendered from live data with the deployed
code - the physical panel was not looked at by Claude. OLED daemon,
ESP32 supervisor (5/5 probes) and HTTP smoke test (45/45) healthy; no
failed units. Power events: none this boot (the last are round 2's
`ups_monitor_restored`/`lost` at 22:01:56/22:03:04).

**Still withheld, correctly:** calibrated current, runtime, automatic
shutdown. No register write, no config change.

**Side observation (RTC, not UPS):** the kernel logged `rtc-ds1307:
SET TIME!` at boot again, though the time it supplied was correct - see
`docs/RTC-TIME-READINESS-DESIGN.md` §13.

### 10d. Next operator-assisted tests (prepared 2026-12-03, not yet run)

Run in this order; each needs the operator present. Use
`tools/monitor_power_stability.py` in its own SSH window (on `eth0`)
for every one - it prints a line the moment `get_throttled` leaves
`0x0` or a UPS read fails, and summarizes at the end:

```
python3 ~/piratebox/tools/monitor_power_stability.py --samples 450 --out ~/run-<name>.jsonl   # 15 min
```

1. **Realistic Wi-Fi client activity (external power).** Phone (and a
   laptop if available) joined to `PirateBox`: captive portal, browse
   several pages, download the large library PDF, upload a small test
   file. Pass: `0x0` throughout, every UPS read ok, SSH and
   AP unaffected. This is the load-step class that undervolted in
   round 2 (POWER-INTEGRITY-DIAGNOSIS.md §15). The test upload becomes
   real community content - remove it afterwards through the normal
   admin UI, not by hand-editing data files.
2. **External -> battery transition, then 3. calibration, then 4. back
   to external, then 5. stability on external:** follow the
   operator-assisted procedure in `docs/CHECKPOINTS.md` (2026-12-03
   entry) steps 0-6; it is not repeated here. One change to its
   calibration check - **use a defensible reference rather than the
   "expected 2.5-5 W" plausibility band.** Recommended, without touching
   the HAT's board: while on battery, plug a USB **constant-current
   load tester** (with its own display) set to **0.5 A** into the HAT's
   USB-A output (H1, same 5 V rail as the Pi; hold the HAT so the pogo
   contacts don't take the insertion force). Record the INA219-derived
   battery current for 60 s before, 60 s with, and 60 s after. The step
   in battery current should be ≈ 5.2 V x 0.5 A / (η ≈ 0.85-0.92) /
   battery V ≈ **0.75-0.85 A** if the shunt really is 0.05 Ω, or
   ≈ **0.15-0.17 A** if it is the vendor demo's 0.01 Ω. The 5x gap is
   far larger than the efficiency uncertainty, so the result is
   unambiguous; the baseline load cancels out. Sign: on battery the
   derived current must be **negative** (raw shunt positive). Keep the
   load at 0.5 A (the 5 V output budget is ~2.5 A shared with Pi +
   ALFA), and stop if the battery drops below 3.5 V. Only after a clear
   result may an operator-approved code change set `SHUNT_OHMS` /
   `SHUNT_SCALE_VERIFIED` / `SIGN_CONVENTION_VERIFIED` - not before.
   Then run the realistic outage variant (hub adapter unplugged too)
   as that entry describes.
6. **Extended battery endurance (supervised).** On battery with normal
   load and a phone connected, 30-60 min minimum (§8 prerequisite 3),
   monitor running (`--samples 1800` = 1 h). Stop and restore external
   power at the first debounced `low` alert or 3.5 V, whichever is
   first - this is a non-destructive run, not a full discharge. Record
   voltage-vs-time to replace the generic curve later (§11).
7. **Safe automatic shutdown and recovery - not ready to test.** Needs
   all four §8 prerequisites, including an operator decision on the
   undocumented MCU auto-restore write and a new narrow sudoers grant.
   Nothing to run until then; listed here only so the order is clear.

### 10e. First supervised battery run (2026-12-04 16:42:22-16:53:23)

Normal load (AP up, 1 phone associated, Ethernet connected, no stress,
no syncs). Recorder `tools/battery_test_logger.py` (read-only INA219
reads every 2 s); log `~/piratebox-field-tests/battery-20261204-164109.log`.

| | Value |
|---|---|
| Charging voltage before unplug | 4.177 V (max 4.180) at shunt -6.0 to -7.0 mV |
| First sample on battery (16:42:23) | 4.008 V - sag 0.17 V |
| Stabilised (1-2 min) | 4.008 V median |
| 5 min / 9-10 min | 4.000 V / 3.996 V (lowest single sample 3.964 V on a load spike) |
| Discharge trend | ~0.002 V/min over 10 min at ~4.0 V (flat part of the curve) |
| Raw shunt on battery | +13.48 mV mean (12.2-19.4) - **sign as expected: positive raw shunt, negative derived current** |
| Current / power if 0.05 Ω (configured) | 0.270 A -> **1.08 W** |
| Current / power if 0.01 Ω (vendor demo) | 1.348 A -> **5.39 W** |
| Voltage-based % shown | 98 % (charging) -> 84 % on unplug -> 80 % after 10 min |
| Temperatures | SoC 44.5 -> 45.1 °C; DS18B20 enclosure probes 25.4-26.6 °C, all within ±0.2 °C; ESP32 internal 38.5 -> 36.5 °C |

**Shunt evidence (not a verification):** 1.08 W is below what a Pi 3 B+
alone draws at idle, before the ALFA AP, Ethernet, ESP32, OLED and boost
losses; 5.4 W fits that load. The unplug sag gives the same answer: a
0.17 V step over a current swing of 1.98 A (0.01 Ω) is ~0.09 Ω of pack +
HAT path resistance, plausible; over 0.40 A (0.05 Ω) it would be 0.43 Ω,
implausible for a 2P 21700 pack. Together with the 2026-12-04 charge
integration (1.07 Ah at 0.05 Ω could not raise 3.60 V to 4.14 V), the
evidence consistently says **0.01 Ω**. Per §10d this is still a
plausibility argument; the constant-current load-tester step remains the
defensible check before `SHUNT_OHMS` / `*_VERIFIED` change (operator
decision; calibration untouched). The sign convention behaved as
predicted.

**Stability:** all 10 core services up, 7 USB devices constant, ESP32
connected and fresh throughout, memory >= 336 MB available, swap
unchanged. Autoshutdown stayed dry-run (`armed` -> `monitoring` on
battery, `low_now` 0, never pending).

**Findings:**
1. **Undervoltage on the Pi's 5 V input while on battery:** 7 kernel
   events in 10 min (16:43:22, 16:46:23, 16:46:42, 16:47:26, 16:47:48,
   16:49:43, 16:50:58), 4-6 s each, current bits always cleared. On
   external power earlier the same day: 8 events in 27 min (15:49-16:16).
   Battery voltage was steady at ~4.0 V, so this is the HAT's 5 V output
   / pogo-pin path sagging under load steps, not the cells. No service,
   USB or ESP32 disruption. Continues POWER-INTEGRITY-DIAGNOSIS.md.
2. **I2C read failures:** one recorder read (16:49:31) and two status
   polls (~16:49:31 and ~16:53:23, the moment the charger was
   reconnected) got EIO/no-ACK from the INA219. Each status failure shows
   on the homepage as "Power status unavailable · Battery monitor not
   responding" for one 30 s poll, then recovers - a likely explanation
   for the operator's earlier "Power status unavailable" sighting (the
   "Not updating" variant means the page's own fetch failed instead).
3. Homepage switched to "Running on battery ~84%" within 17 s of unplug
   and back to "External power · Battery charging" within ~36 s of
   replug (one failed poll in between). OLED showed "on battery"
   (operator).

**Rough runtime (not displayed, not verified):** if 0.01 Ω is right,
~5.4 W from a 38.5 Wh pack is ~6-7 h to the 3.40 V threshold at this
load, not the 8-10 h planning figure in §6.

### 10f. Charge termination observed (2026-12-04 evening, read-only)

From the 5-minute history (`/var/lib/piratebox-history/ups_battery_*.json`)
after run 1's recharge (16:53):

| Time | Battery V | Reported A (0.05 Ω scale) |
|---|---|---|
| 17:01 | 4.148 | +0.111 |
| 18:49 | 4.172 | +0.057 |
| 19:34 | 4.200 | +0.045 |
| 19:49 | 4.204 | +0.043 |
| 19:54 | - | +0.024 |
| 19:59-20:19 | 4.192 → 4.184 | -0.009 … +0.002 (≈ 0) |

**Reading:** a constant-voltage taper to ~4.20 V, then the current falls to
zero and the voltage relaxes. That is the signature of the charger
terminating, and it holds **whichever shunt value is right** (0 A is 0 A at
either scale; only the taper's magnitude differs: 0.043 A vs 0.22 A).
It is still evidence, not proof - the HAT's charger status is not readable
over I2C - and the percentage remains a voltage estimate.

**Undervoltage after termination:** kernel undervoltage dips since boot by
10-minute bucket: 15:4x 1, 16:0x 4, 16:1x 3, 16:4x 6 (battery run), 16:5x 1,
17:0x 1, 17:4x 1, 18:2x 2, 18:5x 1, 19:5x 1, **20:0x 4, 20:1x 1, 20:2x 1**.
The rate rose after the charger stopped (6 in ~25 min, all on external
power). Hypothesis only: once charging ends the HAT changes how it feeds
the 5 V boost. It joins the undervoltage investigation (POWER-INTEGRITY-
DIAGNOSIS.md); no change made.

**Readiness for run 2:** the pack is full and charge has terminated, so a
second supervised run is appropriate whenever the operator is present.
Proposed run 2: **30 minutes** of ordinary operation (no load added), same
stop rules (3.55 V early warning, 3.50 V stop, > 0.03 V/min drop,
temperatures, services, USB), recorder `tools/battery_test_logger.py
battery2 2400 2 5` in its own tmux session and watcher
`tools/battery_test_watch.py <log> 7`. Run 1 dropped 4.008 → ~3.99 V in 10
min at ~5 W (0.01 Ω reading); 30 min should stay above ~3.93 V. Its value:
a longer slope to compare against the 53G discharge curve, which bounds
the shunt question without opening the case. Definitive calibration still
needs an inline USB-C power meter or a multimeter in series (hardware).

### 10g. Undervoltage after charge termination (2026-12-04 night, read-only)

Kernel undervoltage events this boot: 33. By hour: 15 h 1, 16 h 14 (Ethernet
and service work, then battery run 1), 17 h 2, 18 h 3, 19 h 1, **20 h 10**
(after charging stopped at ~19:57), 21 h 2 so far. Each lasts 4-6 s.

**15-minute 1 Hz correlation run** (`tools/undervoltage_watch.py`,
21:07-21:22, on the charger, charge terminated, battery 4.18-4.19 V, flow
"idle"; log `~/piratebox-field-tests/uv-20261204-postterm.jsonl`):

| Measure | Result |
|---|---|
| Samples | 895 |
| Undervoltage onsets | 2 (21:15:27, 21:16:06), 6 s in total |
| CPU busy, whole run | median 5.9 %, 95th pct 35.5 %, max 80.6 % |
| Highest CPU in the 5 s before each onset | 38.9 % (deploy + backup just before), **8.7 %** |
| Seconds at ≥ 38.9 % CPU **without** undervoltage | 29 |
| CPU clock at onset | 1400 MHz (not yet throttled) |

Also from the history recorder for the 10 post-termination events between
19:57 and 21:00: 1-minute load 0.22-0.73 (median for the period 0.4),
battery current within ±0.02 A at the 0.05 Ω scale.

**Reading.** The dips are **not driven by Pi CPU load**: the busiest seconds
passed without one, and one began at under 9 % CPU. They do not need the
battery to be supplying current either (current near zero). What they
share is that the HAT is on the charger with charging terminated. Two
explanations fit and cannot be separated by software: (a) the HAT's 5 V
output/power-path stage briefly sagging when its charger re-evaluates or
tops up after termination, or (b) the intermittent pogo-pin 5 V contact
already suspected in POWER-INTEGRITY-DIAGNOSIS.md §15, which would show
regardless of load. The battery cells themselves are not implicated
(steady 4.18-4.19 V).

**Not done (needs hardware or the operator):** measuring the Pi's 5 V rail
at the GPIO header with a meter or scope during a dip; an inline USB-C
meter on the charger input; comparing a run with the charger unplugged
(battery run 2 will provide that: 5 events in 10 min during run 1).
Impact so far: none observed - no service failure, no I2C or USB loss, no
filesystem errors. The SD-card corruption risk from repeated dips is small
but real, which keeps this on the list.

### 10h. Unplanned full-day battery run (2026-12-05 07:16:40-13:59, auto-shutdown dry-run)

External power was lost at **07:16:40** (`on_battery` event; cause not
yet known - not a planned test) and the box ran on battery, normal idle
load, unattended, until the operator plugged the charger back in at
~13:59 at **3.268 V** after the critical warning. Automatic shutdown did
not act because it is in dry-run (by design).

| Time | Event | Voltage |
|---|---|---|
| 07:14 | last reading on the charger | 4.18 V |
| 07:16:40 | `on_battery` | - |
| 12:47:07 | `battery_low` (3.50 V warning) | 3.50 V |
| 13:27:57 / 13:29:02 | `autoshutdown_pending` / `autoshutdown_dry_run` (would have shut down here) | 3.396 / 3.392 V |
| 13:53:32 | `battery_critical` | ~3.30 V |
| ~13:59 | charger reconnected | 3.268 V |

**Runtime:** 6 h 42 min from full to 3.27 V; 6 h 12 min to the 3.39 V
point where a live auto-shutdown would have powered off.

**Calibration evidence (strongest so far):** at 3.27 V the shunt read
18.67 mV. At the configured 0.05 Ω that is 0.37 A (≈1.2 W); over 6.7 h
that would be ≈8 Wh, only ~21 % of the 38.5 Wh pack - inconsistent with
going from full to below 3.3 V. At 0.01 Ω it is 1.87 A (≈6.1 W), which
over 6.7 h matches most of the pack's energy. Together with run 1 (5.3 W
at 0.01 Ω) this strongly supports **0.01 Ω**. Calibration is still
unchanged (operator decision; an inline meter would settle it).

**Undervoltage:** 71 kernel events after 07:00 (07 h 18, 08 h 22, 09 h 26,
10 h 5, none after ~10:30) - while on battery at 4.1-3.8 V, not at the
low end. No service failures were seen.

**Auto-shutdown dry-run behaved as designed:** pending at 3.396 V,
triggered (dry-run) after the 5-of-6 sustain check 65 s later, events
logged to device-history.json. This is the first real end-to-end exercise
of its decision path on a genuinely discharging pack.

## 11. Future improvements (not started)

- Flip `SHUNT_SCALE_VERIFIED` / `SIGN_CONVENTION_VERIFIED` after §10;
  runtime estimate then appears automatically (Stats/admin). The
  homepage additionally needs `PIRATEBOX_HOME_POWER_SHOW_RUNTIME` set
  after the endurance run (§12).
- Supervised partial discharge to replace the generic voltage curve
  with one measured on these cells under this load.
- Hardware output cutoff / automatic restart after a battery shutdown
  (§8 second bullet) - needs the MCU decision.
- Refine the §13 threshold from the endurance run's measured
  voltage-vs-time curve.
- Cell-temperature probe + charging-temperature advisory (§8).
- Retest the ESP32 without the hub's own adapter (direct to the Pi, or
  hub bus-powered) now that both the Pi board and its supply have
  changed, so the whole box - not just the Pi - runs from the UPS.
- Ask Waveshare for the D's MCU register map (charge current, charger
  status, cutoff/restore semantics).

## 12. Homepage power indicator (implemented 2026-12-03)

A compact, visitor-facing power line on the public homepage, in both
Normal and Emergency Mode. It sits **inline in the existing status
line** under the navbar, next to the "N connected · N connections in
24h" indicator. That row is a centred flex row: on desktop it is one
line, and on phones it wraps to two short lines. There is no new panel,
and the navbar and hero don't move apart from that one wrapped line on
narrow screens. The indicator links to `/utility/status/` for detail.

**Files:** `includes/home_power.php` (pure view function + inline SVG
icon + escaped HTML), `public/index.php` (render + `?fetch=power`
JSON, answered before the session/upload scan), `public/assets/
scripts.js` (refresh), `public/assets/styles.css` (`.home-status-line`,
`.power-status*`, `.visually-hidden`). Tests:
`tools/test_home_power.php`.

**States** (decided server-side, the only place telemetry is
interpreted; the poll returns the finished HTML):

| State | Shown when | Text (examples) |
|---|---|---|
| `charging` | flow `charging` | External power · Battery charging · ~30% |
| `battery` | flow `discharging` | Running on battery · ~76% remaining |
| `low` / `critical` | debounced voltage alert (§8) | Running on battery · Low battery · ~15% remaining / Running on battery · Critically low · ~4% remaining (warning / danger colour + bold) |
| `full` | flow `idle` **and** calibration verified **and** ≥ 4.10 V | External power · Battery fully charged |
| `uncertain` | flow `idle` while calibration unverified, or unknown flow | Battery · ~95% · power source not confirmed |
| `unreliable` | implausible reading (§9 problems) or no voltage | Power status uncertain · Battery reading looks unreliable |
| `unavailable` | monitor `UNAVAILABLE` / no `ups` block | Power status unavailable · Battery monitor not responding / not reporting |
| `stale` | status helper stale, or `ups.read_at` > 120 s old (or in the future) | Power status unavailable · Reading out of date (or: Status data is out of date) |
| `unreachable` (client) | two failed polls in a row | Power status unavailable · Not updating |

**Accuracy safeguards:**
- No volts, amps or watts on the homepage (tests enforce it).
- Percentage always `~N%`, with the tooltip "Estimated from battery
  voltage", and screen readers hear "about N percent". The icon's fill is
  quantised to quarters so it never looks more precise than the
  estimate.
- **Idle is never shown as "external power" or "fully charged" while
  calibration is unverified.** If the shunt really were 0.01 Ω, a real
  ~0.7 A on-battery draw would read ~0.14 A, under the 0.15 A discharge
  threshold, so "idle" cannot rule out battery operation. Charging and
  discharging *are* shown: a reading above the thresholds still has the
  right direction at either scale. The sign is corroborated, not
  formally verified: the monitor read "charging" while the voltage rose
  3.60 → 3.64 V on known external power (rounds 3-4). The on-battery
  test (§10d) confirms the sign formally.
- Stale or missing data replaces the whole line. No old percentage
  stays on screen. The homepage threshold (120 s = 4 missed 30 s polls)
  is tighter than the helper's general 300 s.
- **Runtime:** rendering is ready (`about N h left`) but gated by
  `PIRATEBOX_HOME_POWER_SHOW_RUNTIME` (false) **and** verified
  calibration. Set it only after the endurance run (§10d step 6)
  validates the estimate.

**Refresh:** server-rendered on load. `scripts.js` re-fetches
`/?fetch=power` every 30 s (the status helper's own cadence), stops
while the tab is hidden, and refreshes immediately when it becomes
visible again. There is no new service and no faster polling. The
3 s badge polling is unchanged. Updates are applied only when the
state, tone or visible text changes. A separate visually-hidden
`aria-live` region announces **state changes only** (e.g. "Running on
battery"), so a percentage drifting while charging stays quiet.

**Responsive check (estimated, not rendered):** text widths were
measured with DejaVu Sans at the 0.8rem line size, icon included.
DejaVu runs wider than phone system fonts, so these are conservative:
connection part ~245 px; power part ~275-300 px for the common states
(charging / on battery) and up to ~410 px for the longest rare ones.
Usable width (viewport minus body padding and margins) is ~272 px at a
320 px viewport, ~312 at 360, ~342 at 390 and ~720 at 768. So: on
phones the row is two lines, connection then power, with only the rare
long states wrapping inside the power half on the narrowest phones. At
768 px and up it is one line in every state. The two longest rare
texts were shortened for this ("Critically low", "Reading out of
date").

**Not verified visually by Claude:** no browser or HTML renderer is
installed on the Pi (and none was installed - package rule). Layout
was reviewed by markup/CSS and width estimates and verified live over
HTTP, not by screenshot.

## 13. Low-battery graceful shutdown (implemented 2026-12-03, ships disabled; **ENABLED by the operator 2026-12-05**)

> 2026-12-05: `sudo set_piratebox_ups_autoshutdown.sh enabled` run by the
> operator after the unplanned full discharge (§10h) exercised the dry-run
> decision path on a real pack. Verified live: mode enabled, state armed,
> dry_run false, threshold 3.40 V / floor 3.25 V, sustain 5 of 6, no stale
> pending/triggered state (the dry-run trigger was cleared by the charging
> recovery rule). The 65 s between `autoshutdown_pending` and the dry-run
> trigger is the intended policy, not a shortcut - see §14d.

**Goal:** a clean `systemctl poweroff` well before the pack reaches the
HAT's protection cutoff, so the microSD card and live data are never
cut mid-write. Hardware cutoff and auto-restart are out of scope (§8).

**Where it runs:** `piratebox_ups_shutdown.py`, called from
`piratebox_ups.py poll()` inside the existing 30 s root status tick
(`piratebox-status.timer` -> `piratebox_status_helper.sh`). No new
service, timer or sudoers rule: that process is already root, and it
already talks to systemd over the same socket (`systemctl is-active`)
that `systemctl --no-block poweroff` uses. If the module is missing or
throws, UPS monitoring is published exactly as before, with
`autoshutdown.state = "error"`.

**Modes** - `/etc/piratebox/ups-autoshutdown.conf`, changed with `sudo
set_piratebox_ups_autoshutdown.sh {status|disabled|dry-run|enabled|test-shutdown}`:
`disabled` (default; installed only if the file is absent, never
overwritten), `dry-run` (full evaluation and event logging, never powers
off), `enabled`.

**Threshold - 3.40 V under load, sustained:**

| Parameter | Value | Why |
|---|---|---|
| Threshold | **3.40 V** (bounds 3.30-3.60) | Read under ~1 A pack load (Pi + ALFA, ~3-4 W). By the module's generic NMC curve, ~3.45 V resting ≈ 8 % and 3.30 V ≈ 3 %. With ~50 mV load sag, 3.40 V loaded is roughly **5-8 % of 38.5 Wh ≈ 2-3 Wh ≈ 30-50 min** at 3.5 W. Detection plus shutdown needs ~3 min. The margin covers an unknown S-8261 trip point (2.5-3.0 V class), INA219 gain error (±0.5 %, ±17 mV), and the steep end-of-discharge knee. Estimated, not measured on these cells - the endurance run (§10d step 6) should confirm it. |
| Not the 3.30 V critical warning | - | At 3.30 V loaded only ~1-3 % is left by the same curve, and the knee is where voltage falls fastest: too little margin for a 2-3 min confirmation. 3.40 V sits between LOW (3.50) and CRITICAL (3.30), so the order is LOW warning → shutdown pending → shutdown. |
| Measurement bias | safe direction | The INA219 measures bus voltage on the load side of its shunt. While discharging it reads slightly *below* the cell (shunt + holder + PTC drop), so it shuts down slightly earlier than the true cell voltage would say. |
| Sustained | **5 of the last 6 readings** (30 s apart) below threshold, window spanning ≥ 120 s | Load spikes (ALFA TX, CPU bursts) sag tens of mV for moments; a single reading can never trigger. |
| Pending shown | 2 consecutive readings below threshold | A single dip doesn't even show "pending". |
| Floor (fast path) | **2 consecutive readings ≤ 3.25 V** | The knee can fall faster than the 2-minute window. |
| Recovery / cancel | 2 consecutive readings ≥ threshold + 0.05 V (3.45 V), **or** charging with non-falling voltage | Hysteresis: hovering near 3.40 V doesn't flap. |
| Boot grace | no trigger in the first 5 min of uptime | Lets an operator who boots onto a low pack log in and act. No boot loop is possible anyway: nothing restarts the Pi after a halt. |

**Expected response:** from the first reading below 3.40 V, it shows
pending at +30 s and triggers at **+120 s** (+ up to 30 s tick
alignment). systemd then halts in ~15-30 s, so the box is off **≤ ~3
min** after the voltage first crosses. That uses ~0.2 Wh, about 0.5 %
of the pack. On the floor path it triggers 30-60 s after reaching 3.25 V.

**Safeguards:**
- **Fresh, valid telemetry only:** a decision uses only this tick's own
  INA219 read, only when the voltage is in the valid range. No reading
  = `no_data`, which never counts as low. A gap > 90 s between valid
  readings (I2C loss, status timer stopped) clears the window and
  cancels pending: detection restarts from scratch.
- **Implausible readings:** a jump > 0.25 V from the previous raw
  reading within 90 s is held back. Two consistent readings in a row
  are accepted.
- **Ambiguous power source:** "idle"/"unknown" current never stands
  protection down (a real battery draw can read as idle while the shunt
  scale is unverified). "Charging" stands it down only while the voltage
  is not falling, so a wrong current sign can't mask a real discharge.
- **Duplicates:** once triggered, it never re-requests while the box
  shuts down. One retry is allowed after 10 min if Linux is somehow
  still running, then none. Each tick is a separate process (systemd
  never runs two at once), and state is written atomically.
- **Restarts and reboots:** state lives in `/run/piratebox/ups-state.json`
  (tmpfs) and survives every tick and service restart. A reboot clears
  it, by design.
- **Event log first, then poweroff:** `autoshutdown_pending`,
  `_cancelled`, `_triggered`, `_retry`, `_poweroff_failed`, `_dry_run`
  and `_test` are written to `data/device-history.json` (with the
  voltage) before the poweroff request. `os.sync()` runs just before it.
- **Operator test path:** `test-shutdown` drops a one-shot request in
  `/run/piratebox/`. The next tick deletes it *before* acting (it can
  never loop) and fires the real path from inside the real service
  sandbox. Requests older than 2 min are ignored. A test is never
  retried.
- No MCU/register write anywhere, and no change to calibration flags.

**User-facing:**
- Homepage (§12): "Low battery · Preparing to shut down safely" while
  pending, and "Shutting down safely · Low battery" once triggered. Only
  in `enabled` mode, never for dry-run.
- OLED: warning channel `LOW BATT: SHUTDOWN` / `SHUTTING DOWN`, which
  outranks BATTERY LOW/CRITICAL.
- Stats page: a "Low-battery shutdown" row, and the same in its JSON.
- Admin: a "Low-battery shutdown" card showing DISABLED / ARMED /
  MONITORING / PENDING / TRIGGERED / NO DATA (+ DRY RUN), the
  threshold, notes and config errors. It is also shown when there is no
  battery reading. Labelled events with voltage appear in "Recent UPS
  power events".

**Tests:** `tools/test_ups_shutdown.py` (41 tests: normal battery,
charging/external, sustained low, timing, floor, oscillation, single
dips, sag + cancel, recovery margin, charging cancel, falsely-claimed
charging, missing/stale/gap telemetry, implausible jumps, ambiguous
idle/unknown flow, duplicates, retry limit, tmpfs round-trip, corrupt
state, boot grace, dry-run, mode changes, operator test, and `poll()`
end-to-end with a fake I2C bus and a fake poweroff runner; a guard fails
the suite if the real command is ever reached). Plus OLED
(`test_silly_mode.py`), PHP (`test_ups_web.php`, `test_home_power.php`,
`test_device_memory.php`).

### 13a. Shortest safe operator procedure to validate and enable (≈ 25 min)

On external power, SSH over `eth0`, phone optional.

1. **Install (root side, mode stays disabled):**
   `cd ~/piratebox && sudo ./setup_piratebox_ups.sh` - expect
   `installed /etc/piratebox/ups-autoshutdown.conf (mode=disabled)` and
   `autoshutdown = {... 'state': 'disabled' ...}`.
2. **Dry-run:** `sudo set_piratebox_ups_autoshutdown.sh dry-run` →
   `state=armed` (charging) or `monitoring`.
3. **Real shutdown path, end to end (~3 min):**
   `sudo set_piratebox_ups_autoshutdown.sh test-shutdown`, type
   `shutdown`. Expect the SSH session to drop within seconds and the
   OLED to go blank as its service stops. (`SHUTTING DOWN` appears only
   if a refresh lands in the few seconds before that - not guaranteed.)
   Then the green ACT LED stops.
   Wait 20 s after the ACT LED stops, then switch the **HAT off, then
   on** - the Pi boots (this is also the recovery procedure). After
   boot: `python3 -c "import json;print(json.load(open('/var/www/html/data/device-history.json'))['power_events'][-3:])"`
   shows `autoshutdown_test`, and
   `dmesg | grep -iE 'EXT4-fs.*(recover|error)'` is empty (clean
   unmount). The mode is still `dry-run` (the config persists).
   **If the Pi did not power off:** `journalctl -u piratebox-status -n 30`
   and `sudo set_piratebox_ups_autoshutdown.sh status` - stop here and
   don't enable.
4. **Short on-battery observation (~10 min, dry-run still on):** unplug
   the HAT's USB-C only. Watch
   `watch -n 30 sudo set_piratebox_ups_autoshutdown.sh status`. Expect
   flow `discharging`, state `monitoring`, no `pending`, voltage
   readings every tick (no `no_data`). Note the loaded voltage.
   Reconnect: `armed` within ~1 min.
5. **Enable:** `sudo set_piratebox_ups_autoshutdown.sh enabled` →
   `mode=enabled state=armed`. Admin card says ARMED.

**Before leaving it unattended on battery:** charge first. The voltage
estimate reads ~30 % while charging (~3.69 V), so the pack is far from
full. From ~30 % the box would run ~3 h and then shut itself down.
After an automatic shutdown, PirateBox stays off until the HAT is
switched off and on, even after the cable is reconnected, and the
halted Pi keeps slowly draining the pack. Recharge promptly.

### 13b. §13a progress (2026-12-03, boot of 23:42:50 PST)

**Steps 1-3 done. Step 4 stopped early. Step 5 (enable) not done: mode stays `dry-run`.**

**Step 3, real shutdown path: passed, as far as retained evidence can show.**
The journal is volatile on this image
(`/usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf`:
`Storage=volatile`) and there is no syslog, so the previous boot's
per-service stop log no longer exists. What survives:
- `device-history.json`: `autoshutdown_test` at 23:41:04 (3.708 V), and
  no `autoshutdown_poweroff_failed` after it. The code writes that event
  when `systemctl --no-block poweroff` returns non-zero.
- `/var/lib/systemd/timesync/clock` was stamped 23:41:08, 4 s after the
  request. `systemd-timesyncd` writes it when it is stopped. This boot
  restored "System time advanced to timestamp on .../clock: 23:41:08",
  so the orderly stop sequence was running.
- Filesystems: no ext4 journal replay at mount (`recovering journal`
  absent), only the routine `orphan cleanup on readonly fs` every boot
  prints (POWER-INTEGRITY-DIAGNOSIS.md §7). `/sys/fs/ext4/mmcblk0p2/errors_count`
  = 0. `fsck.fat` on the boot partition: clean (434 files, no dirty bit).
- No leftovers: `ups-state.json` `phase: idle`, 0 attempts, no pending or
  triggered time. The one-shot request lives in tmpfs, so a reboot clears it.
- **Not provable:** the per-service stop order and the final unmount
  lines. The clean filesystem is strong indirect evidence, not a log.
- The real power-off lasted about 1.7 min (23:41:08 → boot 23:42:50).
- The fans and the ESP32 stayed powered through the halt. ESP32
  `uptime_ms` continued from the 22:58 boot, so the HAT's 5 V output (or
  the USB hub's own supply) kept it running. This exposed a supervisor
  gap, now fixed: see ESP32-SUPERVISOR-DESIGN.md §25.

**Post-reboot health: passed.**
- I2C 0x2d/0x3c/0x43/0x57/0x68 `UU`; UPS `AVAILABLE`, autoshutdown
  `dry-run`/`armed`.
- `get_throttled` `0x0`, 0 undervoltage events, `systemctl --failed` empty.
- HTTP smoke test 45/45; ALFA `pb-ap` AP up on channel 6; OLED active.
- ESP32 connected with all 5 DS18B20 probes + BH1750 fresh (identity
  missing, see above).
- RTC: `SET TIME!` recurred, time correct (RTC-TIME-READINESS-DESIGN.md §13a).

**Step 4, on battery: stopped after ~68 s, at the low-warning threshold.**
Unplugged 23:49:24, reconnected 23:50:32. Results:
- Transition clean. Loaded voltage dropped at once from 3.73 V (charging)
  to **3.50-3.54 V**: raw 2 s samples went as low as 3.48 V, status ticks
  read 3.512 and 3.528 V.
- `flow` `discharging` / source `battery` within one sample, current
  −0.28 to −0.42 A on the unverified scale.
- Autoshutdown `dry-run` `monitoring`, `low_now` 0, never `pending`.
  Debounced alert stayed `normal`.
- Homepage indicator: "Running on battery · ~12 %" / "~13 %".
  The load-voltage curve reads low under load, so the true charge is
  probably somewhat higher, but well below the charging estimate.
- `0x0` throughout, every UPS read ok, USB tree and I2C unchanged,
  no failed units.
- On reconnect: `charging` within one 2 s sample; published state
  `armed`/`external` by 23:51:13.

This was stopped deliberately: the stop rule was "approaching the
existing 3.50 V low warning", and it was there within a minute.
**Finding: the pack is much less charged than the indicator implies.**
"~43-45 %" was estimated from the charging voltage, which reads high
(§12, as documented). Loaded on battery the same pack sits at ~3.52 V,
about 10-15 % on the same generic curve, only ~0.12 V above the 3.40 V
shutdown threshold. On this pack, a real outage today would raise the
LOW warning within minutes and approach the shutdown threshold soon after.

**Before repeating step 4:** charge until the charge current tapers
(several hours or overnight; the charge rate is unknown while the shunt
scale is unverified), then rerun the 10-min observation. Whole run (958 s,
480 samples at 2 s: ~2 min external, 68 s battery, ~13 min back on
external): `get_throttled` `0x0` 480/480, UPS reads ok 480/480,
`AVAILABLE` 480/480, 1 USB tree variant, 0 RTC errors, voltage range
3.48-3.756 V. 30 s sampler (34 samples): I2C 5/5 every sample, 6/6
watched services active, AP up, 0 failed units, 0 kernel undervoltage
lines, debounced alert `normal`, `low_now` max 0, never pending or
triggered. Files: 2 s run `~/run-battery-dryrun-20261203.jsonl`, 30 s sampler:
`~/run-battery-dryrun-20261203-companion.jsonl` (both outside the repo).

### 13c. Morning assessment + charging investigation (2026-12-04, boot of 10:07:33 PST)

**The box did not run, and the pack did not charge, overnight.** The
evidence comes from retained files only. The journal is volatile, so it
holds nothing from the previous boot.
- History store (5-min tier): last sample of the previous boot **00:14:54**,
  next sample 10:09:24. Nothing in between.
- `wtmp.db`: an SSH session from the operator's workstation opened
  00:17:03 and closed 00:17:05, the same second every other session
  logged out. `timesyncd`'s clock file was stamped 00:17:08. This is
  the same signature as the 23:41 `test-shutdown`: **an orderly
  shutdown at ~00:17:05**, not a power loss (no `on_battery` event, no
  `autoshutdown_*` event). **Operator-confirmed (2026-12-04):**
  PirateBox was shut down deliberately and charging power was
  disconnected overnight. **The flat overnight voltage is expected,
  not a charging fault.**
- This boot started 10:07:33 (RTC). The ESP32 reports `reset_reason:
  poweron` with uptime matching this boot, so the USB hub's own supply
  was also off overnight. During the 23:41 halt the ESP32 had stayed
  up.
- Battery 3.748 V (charging, 00:14:54) → 3.756 V (charging, 10:09:24).
  Ten hours of charging at any of the candidate rates would have raised
  this far more. Charging time since last night's checkpoint is
  therefore ~1.5 h last night (22:42-00:17, minus 68 s on battery)
  plus this boot. **There was no overnight charge, because the charger
  was deliberately disconnected (operator-confirmed). This does not
  indicate a fault.**

**Morning health (all confirmed):** `0x0`, no kernel undervoltage
lines; I2C 0x2d/0x3c/0x43/0x57/0x68 `UU`; USB 7 devices, same tree as
last night; ESP32 CONNECTED, fw 0.2.0, identity + caps present, BH1750
+ 5/5 DS18B20 AVAILABLE (25.8-26.1 °C), die 38.5 °C; Pi SoC 45 °C;
OLED initialized, no errors; `pb-ap` AP on ch 6; HTTP 45/45; homepage
`/?fetch=power` "External power · Battery charging · ~51 %"; 0 failed
units; autoshutdown `dry-run`/`armed`; NTP synced. RTC `SET TIME!`
recurred, time kept (RTC-TIME-READINESS-DESIGN.md §13b).

**Charging investigation.** *Measured:* INA219 bus voltage and shunt
voltage. *Derived:* current, using the unverified 0.05 Ω scale. *Everything else
below is an estimate or inference.*

1. **PirateBox's own load comes straight out of the charge current
   (measured, 2026-12-04 10:16).** A 60 s 4-core CPU load on external
   power (`python3` busy loops; `~/run-loadstep-external-20261204.jsonl`):

   | | derived current | battery V | CPU busy |
   |---|---|---|---|
   | before (60 s) | +0.178 A | 3.763 | 8 % |
   | under load | **+0.056 A** | 3.714 | 100 % |
   | after | +0.175 A | 3.762 | 8 % |

   The charger is input/power-limited, not running at a fixed charge
   current: extra system load is taken from the battery's share. At
   heavier load (ALFA transmitting, many clients) the pack would barely
   charge, or could discharge slowly while still on external power. The
   reading returned to baseline afterwards, so the input source is
   steady. `0x0` throughout.
2. **The 0.01 vs 0.05 Ω question: the evidence leans toward 0.01 Ω.
   Not settled, and calibration is unchanged.** Three consistency
   checks, none of them a calibrated reference:
   - *Power balance on battery* (last night's 2 s log): −0.324 A mean at
     3.52 V = **1.1 W from the pack** at 0.05 Ω, i.e. ~1.0 W delivered
     at 5 V. That is less than a bare Pi 3B+ at idle, before the ALFA,
     Ethernet and OLED are counted. At 0.01 Ω it is ~5.7 W from the
     pack (~5 W delivered), high but physically plausible. *Confound:*
     if the USB hub back-feeds 5 V into the Pi from its own adapter,
     part of the load bypasses the battery. Not checked.
   - *Path resistance:* the charging→battery step (+0.196 → −0.324 A
     derived, 3.726 → 3.523 V) and this morning's load step (−0.122 A,
     −49 mV) both imply **~0.40 Ω** at the 0.05 Ω scale, or **~0.08 Ω**
     at 0.01 Ω. Two 53G cells in parallel, plus holders, PTCs and shunt,
     are on the order of 0.05-0.1 Ω. 0.4 Ω would need a poor contact
     somewhere. Both steps give the same ratio, so the measurement
     chain is self-consistent.
   - *Charging voltage rise:* 23:00 → 23:40 last night rose +84 mV in
     40 min (3.624 → 3.708 V). At 0.19 A that is ~1 % of the pack, too
     little to move a 21700's voltage that far in this range. At ~0.95 A
     it is ~6 %, which fits much better.
   - So **probably ~0.8-1 A actually flows into the pack at idle**, and
     every displayed current is ~5x low. But this rests on assumed
     loads and cell curves. The user brief and §10d both require a
     defensible reference before changing `SHUNT_OHMS` or the verified
     flags. The §10d step 2 differential 0.5 A USB load-tester test
     remains that reference. A faster physical check, if visible
     without disturbing the HAT: read the marking on R20/R21 (2512
     resistors), `R100` = 0.1 Ω (the schematic) vs `R020` = 0.02 Ω
     (2x 0.02 in parallel = 0.01 Ω).
3. **Expected charge current (unknown, not documented).** The ETA6953's
   charge current and input limit are set by the onboard MCU over its
   private bus. Waveshare doesn't document them, and the Pi can't read
   them (§9). The USB-C input is a plain 5 V sink (5.1k CC pull-downs),
   so a PD charger's 60-80 W rating is irrelevant: it delivers 5 V at
   up to 3 A at most (or whatever its default Type-C current
   advertisement allows). The observation that system load reduces
   charge current is consistent with an input limit somewhere around
   5-10 W, but that's an inference.
4. **Is charging normal?** No fault signature: smooth rise while
   charging, no read errors, no undervoltage, current steady at a given
   load, recovers after load steps. **Has it terminated? No, clearly
   not.** 3.76 V is far from the ~4.1-4.2 V constant-voltage region,
   and the current hasn't tapered. It only changes with system load.
5. **Physical verification worth doing (not urgent, nothing is
   wrong):** an inline USB-C power meter between the charger and the
   HAT would show the input V and A directly. That is the cheapest way
   to confirm whether the adapter/cable path is the limit, with no
   change to the HAT.
6. **How long to charge:** if ~0.9 A (0.01 Ω case), roughly 8-10 h
   from here to termination at idle. If 0.19 A, about 2 days. Today's
   5-min voltage history will discriminate: at ~0.9 A the charging
   voltage should climb noticeably (tens of mV per hour) through the
   afternoon. At 0.19 A it should barely move.

**§13a step 4 (10 min on battery): deferred.** At 3.76 V charging the
pack is at about the same state as last night's 68 s attempt (3.73 V).
That attempt sagged to 3.50-3.54 V under load within seconds and hit
the 3.50 V stop rule. A 10-minute run now would most likely stop early
again. That gives no new information and drains the little charge we
have. **Rerun when the charging voltage reaches ≥ ~3.95 V** (expected
loaded ≈ 3.75 V, about 0.25 V of headroom above the stop rule).

**Shutdown readiness, as of this morning:** the trigger is voltage-only
(3.40 V, 5 of 6 readings, §13), so it **does not depend on the shunt
question.** It is validated in parts: 41 simulated tests, the real
poweroff path (`test-shutdown`), and the on-battery transition and
monitoring (68 s). What the 10-min run adds is evidence that a
sustained, ordinary battery load produces no false `pending`. That is
the remaining operator decision; see CHECKPOINTS.md 2026-12-04.

## 14. Provisional shunt calibration, discharge analysis, percentage and runtime (2026-12-05)

Data: §10h, full series preserved in `docs/data/battery-discharge-2026-12-05.csv`
(83 five-minute samples, 07:09-13:59; raw shunt voltage reconstructed
exactly from the recorded current).

### 14a. Energy balance - why 0.01 ohm

| Integrated 07:16:40-13:59 (from full to 3.27 V loaded) | at 0.05 ohm (schematic) | at 0.01 ohm (vendor demo) |
|---|---|---|
| Charge drawn | 1.96 Ah | **9.81 Ah** |
| Energy drawn | 7.33 Wh | **36.65 Wh** |
| Share of the pack's nominal 10.6 Ah / 38.48 Wh | 18-19 % | **93-95 %** |
| Mean power over 6.7 h | 1.1 W | **5.5 W** (range 4.9-7.4 W) |

A Pi 3 B+ with the ALFA AP, OLED, ESP32 and sensors cannot run on 1.1 W,
and a pack does not fall from 4.18 V to 3.27 V under load after giving up
a fifth of its capacity. At 0.01 ohm both the power and the energy are
physically consistent; battery run 1 (§10e: 5.3 W) and the 2026-12-04
charge integral (5.35 Ah from 3.60 V to 4.14 V) agree. **0.01 ohm is now
the provisional calibration (operator-approved 2026-12-05).** It is not
independently verified: an inline USB meter or a measured R20/R21 value
would settle it. `SHUNT_SCALE_VERIFIED` stays False; every surface labels
current/power "calculated, provisional calibration".

**Reversible:** `/etc/piratebox/ups-calibration.conf` with
`shunt_ohms=0.05` (or any value 0.005-0.2) overrides it at the next 30 s
tick; deleting the file returns to 0.01. The raw shunt voltage stays in
the published "measured" block either way.

**Unchanged by design:** flow classification is now expressed in shunt
millivolts (charging <= -2.5 mV, discharging >= +7.5 mV) - exactly the
thresholds used since 2026-12-03, so the autoshutdown's "stand down while
charging" input behaves identically. On battery the shunt read 12-19 mV
for the whole run, never near 7.5 mV, so "idle" reliably means external
power; the homepage may therefore say "Battery charged" when idle near
the charge ceiling.

**History:** derived current/power were recorded at 0.05 ohm until today.
The sampler now records the raw shunt voltage (`ups_shunt_mv`) instead;
the Environment chart converts both old and new data with the active
calibration (`piratebox_history_ups_current()`), so it never mixes scales.

### 14b. The discharge curve (loaded voltage)

Energy used from full when each loaded voltage was first reached (0.01 ohm):

| V | 4.10 | 4.05 | 4.00 | 3.95 | 3.90 | 3.85 | 3.80 | 3.75 | 3.70 | 3.65 | 3.60 | 3.55 | 3.50 | 3.45 | **3.40** | 3.35 | 3.30 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Wh used | 0 | 0.9 | 5.1 | 10.6 | 12.4 | 13.8 | 16.4 | 19.1 | 21.9 | 24.1 | 25.9 | 28.2 | 30.2 | 32.0 | **33.9** | 35.3 | 36.2 |
| Generic resting curve says | 93 % | 88 | 83 | 76 | 70 | 64 | 56 | 48 | 39 | 30 | 22 | 15 | 12 | 8 | 6 | 5 | 3 |
| Usable above 3.40 V | 100 % | 97 | 85 | 69 | 63 | 59 | 52 | 43 | 35 | 29 | 23 | 17 | 11 | 6 | 0 | - | - |

Observations: a long plateau at 3.95-4.00 V (5.6 Wh, ~1 h) where voltage
says little; the generic resting curve reads 5-15 points low under this
load in the 3.5-3.8 V range; 3.40 V (the shutdown threshold) leaves ~2.3 Wh
(~25 min at 5.5 W) above 3.30 V and more below - the margin intended in §13.

### 14c. What is published now

- **Percent while discharging** = *usable charge before the automatic
  shutdown point* from this curve (`percent_kind: usable_before_shutdown`;
  0 % = 3.40 V). Otherwise unchanged: the generic resting-voltage curve,
  which reads high while charging (`state_of_charge`).
- **Runtime** - only as a RANGE to 3.40 V, only when: discharging for at
  least 10 min (sag settles), calibration = the one the curve was measured
  with (0.01), smoothed power (EMA, ~2.5 min) within the observed 3.5-9 W,
  and voltage above 3.40 V. Range = energy left at V +- 20 mV (so it widens
  on the plateau), x0.85 / x1.10 for temperature, ageing and the one-cycle
  basis, rounded outward to 0.5 h; "under 1 h" at the end. Check against
  the reference run itself: 4.15 V -> 5-7 h (actual 6.2), 4.00 -> 4-6.5
  (5.25), 3.80 -> 2.5-4 (3.2), 3.60 -> 1-2 (1.4), 3.50 -> under 1 h (0.7).
  This is in-sample; a second discharge is the real test.
- **Limitations stated with it:** one cycle, ~27 C enclosure, idle-ish
  load; colder conditions or more load shorten it; cell temperature is
  not measured. No single precise number is shown anywhere.
- **Where:** homepage chip ("Running on battery · ~52% remaining · about
  2.5-4 h left"), Stats (summary line + JSON `runtime_range_hours_estimate`,
  `calibration_provisional`, `shunt_ohms`, `percent_kind`), admin Battery
  panel (calculated current/power with the calibration basis; runtime
  range), Environment current chart, Live Display System Health (Draw
  "≈5.5 W · calculated · provisional calibration", Runtime range, explicit
  "auto-shutdown ENABLED"), OLED (new RUNTIME glance page, on battery
  only, "2.5-4H" / "<1H").

### 14d. Autoshutdown timeline audit

`autoshutdown_pending` 13:27:57 (3.396 V) -> dry-run trigger 13:29:02
(3.392 V), 65 s. The policy: "pending" appears after 2 *consecutive* low
readings; the decision needs 5 of the last 6 readings low over >= 120 s.
Readings that were low *before* "pending" count. With the voltage
hovering at the threshold (13:24 3.404 V, 13:29 3.392 V), the pattern
L H L L | L L gives pending at the 4th reading and the trigger two ticks
(~65 s) later with 5/6 lows over ~160 s - the intended policy.
Reproduced exactly in `tools/test_ups_shutdown.py`
(RealDischarge20261205). The per-tick window was not persisted, so this
is a consistent explanation, not a replay; to make the next one
auditable, trigger events now carry `lows`, `of`, `span_s` and `basis`.

## 15. Undervoltage: what the 2026-12-04/05 data shows (read-only)

139 kernel "Undervoltage detected" events this boot (each 4-6 s; none
caused a service, I2C, USB or filesystem failure). Rate by state, from
the 5-min history (state at the nearest sample):

| State | Hours observed | Events | Rate |
|---|---|---|---|
| On charger, charge terminated, ~4.18 V (21:20-07:16) | 10.3 | 42 | ~4 / h |
| On battery, 4.05-4.15 V | 0.2 | 2 | - |
| On battery, 3.95-4.05 V | 1.75 | 36 | ~21 / h |
| On battery, 3.85-3.95 V | 0.6 | 21 | ~36 / h |
| On battery, 3.75-3.85 V | 1.0 | 7 | ~7 / h |
| On battery, 3.25-3.75 V | 3.25 | **0** | 0 |
| Charging from 3.27 V (14:00-) | short so far | 0 | - |

Earlier: 14 in the 16:00 hour of 2026-12-04 while charging (Ethernet
tests, service restarts, battery run 1: 5 events in 10 min on battery at
~4.0 V).

**Not correlated:** CPU load and temperature (flat hour to hour; the
1 Hz run in §10g found no CPU link), enclosure and ESP32 temperatures
(26-28 C, flat), ambient light, FieldSync (only two sessions in the window, 10:05 and
10:06, none within 3 min of an event),
the 5-min history sampler (12 events within 30 s after it vs ~11 by
chance), cron/apt.

**Weakly correlated:** the 30 s status poll. 38 of 108 events began 0-5 s
after a poll started (20 expected by chance; peak at +4 s). The poll is
~1.3 s of CPU, an I2C read of the INA219, `iw` queries to the ALFA and
`vcgencmd`; the kernel's hwmon driver reports with up to ~2 s delay. So
about one event in six is plausibly triggered by that activity burst;
the rest are not.

**Strongly state-dependent:** most frequent while running from a battery
at 3.85-4.05 V, absent below ~3.75 V for four hours, moderate on the
charger with a full pack. That pattern is hard to explain with a purely
mechanical pogo-pin contact (which should not care about battery
voltage) or with Pi load (which was steady), and points at the HAT's
5 V conversion behaving differently with battery voltage/state - for
example its boost stage's regulation or mode changes near the top of the
battery range. **Not a root cause:** distinguishing the regulator from
the contacts needs the 5 V rail measured at the Pi's GPIO header (pins
2/4 to 6) with a min-hold meter or scope during a high-rate period (on
battery at ~3.9-4.0 V), and if possible at the HAT's own output. Software
cannot separate them.

## 16. Persistent power journal (2026-12-05; needs `sudo ./setup_piratebox_ups.sh`)

The system journal is volatile; after a power loss nothing recorded how
the previous boot ended. `piratebox_power_journal.py` +
`piratebox-power-journal.service` (oneshot, RemainAfterExit; ExecStart =
boot record, ExecStop = stop record, ordered after local-fs so it runs
before unmount) write two fsync'd lines per boot to
`/var/lib/piratebox-power/journal.jsonl` (bounded to 400 lines, torn last
lines tolerated). At each boot:

| Journal shows for the previous boot | Recorded verdict | power_events |
|---|---|---|
| boot + stop | orderly shutdown/reboot **began** (services stopped; final halt not provable) | `previous_boot_orderly` |
| boot, no stop | **unexpected end**: power loss, hardware cutoff, crash or reset (indistinguishable in software) | `previous_boot_unexpected` |
| + `autoshutdown_triggered` during that boot | requested automatic shutdown, then the above | `autoshutdown_completed_orderly` / `autoshutdown_no_orderly_stop` |

The stop record also keeps battery voltage, flow, autoshutdown state,
uptime and the target (poweroff/reboot). Two small writes per boot - no
meaningful SD wear. Today's discharge baseline is kept in
`docs/data/battery-discharge-2026-12-05.csv` independent of the 7-day
raw-history retention.

## 17. Hardware output cutoff and automatic restart - plan (nothing written to the MCU)

Goal: low battery -> event recorded (§16) -> clean Linux halt (§13) ->
HAT output off after the halt -> no further drain -> automatic boot when
real external power returns -> no boot/shutdown loops.

**What the hardware is documented to do (D):** Waveshare's UPS HAT (D)
wiki and Spotpear's guide for the same board describe
`i2cset -y 1 0x2d 0x01 0x55` as enabling "boot when power is applied",
with the warning that the Pi must be turned off immediately afterwards;
the vendor demo writes it right before `poweroff`. Read together: the MCU
cuts the output after a delay and restores it when the charger is
connected. The (E) board's register documentation instead puts
auto-start in a separate register (0x40 bit 0) and treats 0x55 as a
one-shot cut after ~30 s - the boards differ and the D has no published
register map. **Unknowns:** the cut delay on the D; whether the MCU
restores output if the charger is *already* connected when 0x55 is
written; whether it re-cuts if the pack is still low after restart;
whether any other register is involved.

**Implementation design (not built):**
1. A `/usr/lib/systemd/system-shutdown/piratebox-ups-cutoff` hook (runs
   after filesystems are remounted read-only - the safest moment) writes
   0x55 only if a root-only marker `/run/piratebox/ups-cutoff-armed` exists.
2. The marker is created by `request_poweroff()` only for a real
   autoshutdown trigger (never for manual shutdowns or reboots), and only
   when a config switch `hardware_cutoff=enabled` is set.
3. Loop protection: at boot, `piratebox_power_journal.py` counts
   `autoshutdown_triggered` in the last 6 h; at >= 2 it refuses to arm the
   cutoff (the box then stays up on the charger instead of cycling), and
   the existing 300 s boot grace plus "charging stands protection down"
   already prevent an immediate re-trigger while the charger is present.
4. Every write logged as a power event before it is issued.

**Supervised validation plan (operator present, charger available,
battery >= 3.9 V, Ethernet + console reachable, never on a low pack):**
1. Read-only: dump 0x2D registers 0x00-0x10 (reads only) to see whether
   anything looks like status - decide whether reads are safe at all.
2. On battery (charger unplugged), with the hook armed manually:
   `sudo systemctl poweroff`; time from halt to output off (OLED/ESP32
   LEDs go dark; ESP32 sees USB power drop).
3. Plug the charger in: does the Pi boot by itself? How long?
4. Repeat with the charger connected *before* shutdown (does it cut and
   restore, or never cut?).
5. Repeat 2-3 once more to check consistency; check the journal shows
   `previous_boot_orderly` each time.
6. Only then: enable `hardware_cutoff` for real low-battery events.
Abort: the HAT's own power switch restores normal behaviour; the hook is
inert without its marker.


## 18. Blinking charge LED and supervised charger replug (2026-12-05 evening, read-only)

**Operator observation:** at about 21:56 the HAT's blue charge LED was
blinking. Waveshare's wiki only says it blinks when the product is "out of
work"; for the related UPS Module Mini, Waveshare says blinking means an
abnormal or missing battery. Neither page gives an exact definition for the
HAT (D).

**Confirmed from retained history** (5-minute samples, provisional
0.01 ohm):
- Charging restarted at about 13:40 from 3.36 V, after the full discharge
  (§10h).
- It then climbed steadily at a nearly constant 4-8 mV shunt (about
  0.4-0.8 A). This was not a constant-voltage taper.
- It then stopped abruptly:
  `21:44 4.088 V -5.96 mV`, `21:49 4.076 V -7.05 mV`, `21:54 4.040 V -0.01 mV`.
- The voltage relaxed to 4.04 V and the current went to zero, so the HAT
  was idle on external power. The earlier full charge (12-04) reached
  4.18-4.20 V and plateaued instead.
- This was about **8 h 10 min after charging resumed**.
- No undervoltage after 10:45 and no USB events except the radio replug
  at 20:10.
- No I2C errors in the last 3 h.
- Enclosure probes 26-27 C, flat. There is no battery-cell probe.
- The UPS telemetry gap 17:09-19:04 was the earlier pogo-pin/handling
  outage.

**Supervised charger replug** (recorder
`~/piratebox-field-tests/chargerreplug-20261205-220103.log`, 2 s reads;
nothing written to the MCU, no settings changed):

| Time | Event |
|---|---|
| 22:01:33 | 4.040 V, shunt 0.00 mV (idle on external) |
| 22:01:35 | charger unplugged: 3.916 V, +15.4 mV (discharging, about 1.5 A provisional, includes the USB-powered radio) |
| 22:01:39-22:03:53 | **UPS INA219 stopped acknowledging on I2C** (68 samples of `no_ack`, Errno 5). Status showed UPS UNAVAILABLE and autoshutdown `no_data`. |
| about 22:02 | charger reconnected; the operator saw a **solid blue LED** (blinking cleared) |
| 22:03:55 | I2C back: 4.108 V, -6.74 mV, **charging about 0.67 A** |

During the replug the Pi stayed up, with no new undervoltage events
(still 139 since boot) and no USB changes.

**Interpretation (not confirmed):**
- The charger chip (ETA6953) stopped charging without tapering. A replug
  restarted the charge and cleared the blink.
- This fits a fast-charge **safety-timer expiry**: chargers in this class
  report it with a blinking STAT pin, and an input replug resets the timer.
- The ETA6953 timer length was not verified against its datasheet. Its
  status is on the MCU's private bus, so PirateBox cannot read the fault
  directly.
- A charge from empty at about 0.5-0.8 A into 10.6 Ah needs more than 8 h,
  so a long recharge from deep discharge can be expected to hit the timer.
  Mitigation: a charger replug, done by the operator when convenient.
- The I2C dropout at the moment of unplugging is a **separate finding**. It
  repeats the pattern of the earlier pogo-pin outages: a power-path
  transient or mechanical stress on the leaning stack interrupts the
  INA219 link. It recovered on its own within about 2 minutes.
- While the link is down, autoshutdown has no data and cannot protect the
  battery. On external power this is harmless; during a real outage it is
  a gap.
- To do at the planned remount: reseat the stack and inspect the pogo pins
  and the cell holder contacts.
