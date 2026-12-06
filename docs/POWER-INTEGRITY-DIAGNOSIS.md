# Power Integrity Diagnosis

> **Update 2026-12-03, later (§15-§16):** undervoltage came back
> intermittently after the UPS HAT was handled (§15), then was **absent
> again** after the pogo pins were cleaned and reseated (§16, `0x0`, 0
> kernel events). Pogo-pin contact is the leading explanation; durability
> not yet shown.

> **Update 2026-12-03 (§14):** on a replacement Pi 3B+ fed only by a
> Waveshare UPS HAT (D), the chronic `0x50005` condition did **not**
> reproduce - `0x0` across ~45 min on battery, a battery-to-charger
> handover and a 5-min full CPU load (only the thermal soft-limit bit
> set). Board and power path changed together, so the cause is still
> unattributed. Everything below is the original diagnosis, unchanged.

**Status: DIAGNOSIS + FOUR COMPLETED CONTROLLED TESTS, ALL NEGATIVE,
PLUS A NEW DIRECT ANALOG MEASUREMENT NOT YET CORRELATED TO CAUSE.**
This round investigated the chronic `0x50005` undervoltage condition
and, across same-day follow-ups, tested and **ruled out the power
cable (§9a), the power brick (§9b), the AWUS036ACM (§9c), and the two
heatsink fans (§9d) as contributing loads**, each in isolation: old
Samsung phone cable → higher-quality cable showed no resolution; Apple
12W brick → UGREEN GaN brick showed no resolution; ALFA present → ALFA
physically removed showed no measurable change; both fans present →
both fans physically removed (again a genuine cold power-cycle, not a
software reboot) also showed no measurable change. Active under-
voltage was independently re-verified present in every configuration
tested so far. **§9d additionally records the first direct analog
(multimeter) measurement taken at the Pi's own 5V/GND header pins**:
a chronically marginal ~4.7V baseline (only ~70mV above this board's
own ~4.63V detection threshold) with brief, apparently periodic drops
to ~3.3-3.5V. A same-cadence candidate (`piratebox-status.timer`'s
30-second onboard-Wi-Fi poll) is identified but explicitly **not
established as cause** - correlation only, not tested by disabling or
changing anything, per operator instruction. This is the required
evidence gathering before the AWUS036ACM production migration's
power-aware gate (`docs/EXTERNAL-AP-ARCHITECTURE-DESIGN.md` §8) can be
considered met - it is **still not** that gate being met. Read
`docs/POWER-UPS-DESIGN.md` for the separate, forward-looking UPS/
battery requirements; this document is about the *current* wall-power
path.

**The goal was never to make `0x50005` disappear cosmetically.** It
hasn't disappeared, across four different cable/brick/load
combinations now. This document establishes what's actually known,
what's still genuinely uncertain, and what physical step should happen
next - all with the evidence that justifies it, not assumption. With
the cable, the first candidate brick, the ALFA, and now both heatsink
fans all ruled out individually as *static* loads, §9d's multimeter
finding reframes the remaining open question away from "which single
static load is responsible" and toward a marginal baseline compounded
by a *periodic transient* of a magnitude (~1.2-1.4V) large enough to
matter on its own - candidate source identified, not proven, and no
further physical or configuration step is recommended without the
operator's own direction.

---

## 1. What `0x50005` actually means on this Pi, verified locally

Bit meanings confirmed from this system's own `man vcgencmd` (not
copied from memory or prior documentation):

| Bit | Meaning | Kind |
|---|---|---|
| 0 | Under-voltage detected | **current** |
| 1 | Arm frequency capped | current |
| 2 | Currently throttled | **current** |
| 3 | Soft temperature limit active | current |
| 16 | Under-voltage has occurred | sticky (since boot) |
| 17 | Arm frequency capping has occurred | sticky |
| 18 | Throttling has occurred | sticky |
| 19 | Soft temperature limit has occurred | sticky |

`0x50005` = bits 0, 2, 16, 18 set. **Decoded precisely: this is not a
sticky/historical-only reading.** Bits 0 and 2 - the *current-condition*
bits - are set right now, alongside the historical bits. **This Pi is
reporting active under-voltage at the moment of every check performed
this round**, not merely remembering a past event.

**Not thermal:** `vcgencmd measure_temp` reads 40.8-41.3°C this round -
nowhere near this SoC's thermal limits. Bit 3/19 (soft temperature
limit) were never set. `dmesg` shows zero thermal-throttling or
frequency-capping messages this boot. CPU governor is `ondemand`, all
four cores at full 1400MHz throughout. **This is a voltage problem, not
a heat problem** - the operator's separate observation about the fans
sounding different after a power cycle is addressed on its own terms in
§10, not folded into this finding.

**Core voltage is not the input rail:** `vcgencmd measure_volts core`
reads a nominal 1.2000V, `sdram_c`/`sdram_i` read nominal 1.2500V,
`sdram_p` reads nominal 1.2250V - all in spec. These are the Pi's own
*regulated, downstream* rails, produced from the raw 5V input by the
board's own switching regulators. **A nominal core-voltage reading does
not prove the 5V input itself is healthy** - see §4 for why this
specific pattern (downstream nominal, input-side detector tripping) is
itself diagnostic.

---

## 2. Event timeline

### This boot (post-regulatory-domain-fix reboot, 2026-09-03 ~15:50 onward)

- **15:50:08** - `Undervoltage detected!` at boot. Stayed continuously
  asserted for the next ~19 minutes.
- **16:09:01 - 16:10:20** - **rapid oscillation**: `Voltage normalised`
  / `Undervoltage detected!` flipped four times within about 80 seconds
  (16:09:01 → 16:09:03 → 16:10:04 → 16:10:06 → 16:10:18 → 16:10:20),
  ending on `Undervoltage detected!` - still asserted at every
  subsequent check this round.
- **No correlated event found** in `dmesg` for the oscillation window -
  no USB activity, no thermal event, no frequency-capping. This
  session's own command history shows nothing running that would
  explain a load spike at that exact moment. **This specific
  oscillation's trigger is not established from available evidence** -
  recorded honestly as unexplained, not attributed to anything.
- Zero USB resets/disconnects this boot beyond the ALFA's single,
  expected enumeration sequence (no repeat of the original hot-plug
  disconnect/reconnect cycle from the Hardware Validation Round).
- Zero SD/MMC I/O errors, zero ext4 errors, zero read-only-filesystem
  transitions this boot (see §7).

**Pattern significance:** a long stable-bad period followed by rapid
flip-flopping is consistent with a rail sitting *very close* to the
firmware's detection threshold (commonly ~4.63V on this hardware
family) - close enough that small, ordinary fluctuations tip it either
side of the line repeatedly, rather than a hard, deep brownout.

### This project's own operational memory (`data/device-history.json`)

```json
{"undervoltage_daily": [{"day_start": "2026-09-02 17:00 PDT (UTC-day boundary)", "count": 5}], ...}
```
5 undervoltage events recorded for the current UTC-day bucket as of
this file's last update (15:50:02 PDT - just before this boot's own
first detection at 15:50:08). **This boot's later 16:09-16:10
oscillation (4 further transitions) had not yet been reflected in this
counter as of this round's check** - the true same-day count is higher
than the file currently shows. `boot_events` is empty (this project's
existing device-memory mechanism does not currently populate that
array from real boot transitions - noted, not fixed this round, since
this is diagnosis-only).

### Prior documented episodes (from this project's own history, not
re-derived from memory)

- **Stage 29 (2026-09-02), first observation:** the Pi's shutdown
  button was tested on "standalone wall-brick power" for the first
  time. `0x50005` was observed on the very next boot - 4 separate
  `Undervoltage detected!` lines in the first ~4 minutes, the "-now"
  bits still set after 3 rechecks over the following 35 seconds (not a
  boot-time blip that cleared). Rail voltages (core, sdram) read
  nominal at the same time; CPU stayed at full 1400MHz - **the exact
  same signature reproduced by this round's own checks**, three weeks
  of project time earlier under a different actual boot. (See
  `docs/OPERATIONAL-DECISIONS.md` "Stage 29 Real-Hardware Confirmation"
  for the full original entry.)
- **OLED I2C bring-up session (2026-09-03), the severe episode:**
  **triggered by the operator physically reconnecting the OLED's I2C
  wiring while the Pi was powered on** - not by fan interaction. SSH
  became extremely slow, the GPIO25 hold-to-shutdown did not trigger,
  ending in a hard power cycle. Investigated on the next boot:
  `piratebox-button.service` came back up clean (no software defect in
  it - CPU starvation under throttling can stall any process's
  scheduling without indicating a bug in that process). No previous-
  boot journal was available then either (see §8 - this gap is
  pre-existing, not new). (See `docs/HARDWARE-INTEGRATION-DESIGN.md`
  and `docs/OPERATIONAL-DECISIONS.md`, both already recording this.)
- **AWUS036ACM insertion (Hardware Validation Round):** one disconnect/
  re-enumeration at first insertion, coincident with one SD-card I/O
  error and one USB host-controller timeout - self-resolved, never
  repeated across every subsequent ALFA test (2.4GHz AP, WPA2
  association x3, 5GHz AP, WPA2 association x2, this reboot).

**No persistent journal exists across any of these boots** -
`journalctl --list-boots` shows only the current boot every time this
has been checked, including during this round. `/var/log/journal`
still does not exist. This gap was already flagged as worth fixing
during the OLED bring-up session and remains unfixed - **still not
addressed this round**, since enabling it is a system-level config
change requiring an operator gate (see §14), not something to do
silently while investigating an unrelated problem.

---

## 3. Current power path, audited without physically touching anything

- **Board:** confirmed via `/proc/device-tree/model` - genuine
  Raspberry Pi 3 Model B Plus Rev 1.3 (not a different board than
  assumed).
- **Input connector:** the Pi 3B+'s standard micro-USB power input (no
  USB-C on this board revision).
- **USB topology** (`lsusb -t`): a single internal 4-port hub off the
  SoC's own USB controller, feeding a second internal 3-port hub, which
  in turn feeds both the onboard Ethernet chip (Microchip/SMSC
  `0424:7800`, `lan78xx` driver - confirmed via `ethtool`/sysfs to be
  the Pi's own internal chip, not a separate external dongle sharing
  the bus) and the AWUS036ACM. **Everything - Pi core, onboard
  Ethernet, and the ALFA - draws from the same single 5V input**, as
  expected for this board; there is no separate power injection point.
- **GPIO-powered loads, per the operator's own account this round**
  (not previously recorded in any project doc - noted as newly
  provided, same provenance convention as other operator-asserted
  facts in this project): two small heatsink fans wired directly to
  physical pin 4 (5V) and physical pin 6 (GND) - simple always-on
  fans, no PWM/software control exists with this wiring. The OLED is
  I2C (low current, a few mA per prior findings). The shutdown button
  is GPIO25, negligible current.
- **What could NOT be determined from existing project records or
  without physically reading a label:** the wall brick's exact make/
  model/rated output, and the power cable's exact gauge/length/
  connector quality. `docs/POWER-UPS-DESIGN.md` and
  `docs/OPERATIONAL-DECISIONS.md` both refer to "a standalone wall-
  brick power supply" as a category (distinguishing it from a shared
  USB-hub source) but record no specific rating. **This is not
  guessed here** - see §8 for exactly what the operator should read
  off the physical hardware.

---

## 4. Likely failure-class ranking

Evaluated against the instruction that a nominally adequate wattage/
current rating does not prove adequate *voltage* at the Pi under load:

**Strongest evidence: A (inadequate power brick) and/or B (excessive
cable voltage drop), acting together as a marginal supply path.**
The repeated, cross-session signature - the firmware's *input-side*
under-voltage detector trips while every *downstream, Pi-regulated*
rail (core, sdram) reads nominal and the CPU runs unthrottled at full
frequency - is the specific fingerprint of a raw 5V input that dips
below the ~4.63V detection threshold while the Pi's own onboard
switching regulators are still successfully holding their outputs in
spec. That points upstream of the Pi's own regulation, toward the
brick and/or the cable between it and the Pi, not at the Pi's internal
power path. This is consistent across every occasion this has been
checked - Stage 29, the OLED episode, and every check this round -
spanning weeks of project time and very different activity levels
(idle, GPIO reconnection, ALFA AP/association testing, reboots),
which argues for a **chronic headroom deficit**, not a one-off fault.

**Plausible, not ruled out: C (poor/loose connector/contact).** No
evidence for or against this specific mechanism exists from software
alone - a marginal connector often worsens under vibration or a
specific cable angle, neither of which is observable from here. Worth
a simple visual inspection (see §8), not assumed.

**Weaker evidence: D (Pi's own input/power-path problem).** The
"downstream rails nominal, CPU unthrottled" signature argues against a
*failed* onboard regulator specifically (a failing regulator would
more likely show a downstream rail out of spec, not a clean pass-
through). A degraded input connector *on the Pi's own board* can't be
fully excluded without physical inspection, but nothing in the evidence
points there more than it points upstream.

**Real but insufficient alone: E (load/transient problem).** Genuinely
contributing (see §5 on fan-stall, and the ALFA's one insertion-time
event, itself best explained as a USB hot-plug inrush transient) - but
cannot be the *sole* explanation, since under-voltage was observed
continuously and then oscillating **with no known load-transient
event occurring** during large stretches of this round's own timeline
(including the unexplained 16:09-16:10 oscillation).

**Overall characterization: F, a combination** - a marginal-headroom
supply/cable path (A/B, chronic baseline) that ordinary load
fluctuations and occasional larger transients (E) are enough to tip
below threshold, sometimes briefly (the common case, self-recovering,
no further effect) and at least once severely enough to compound with
a *separate* physical event (live OLED reconnection) into a real stall
requiring a hard power cycle.

---

## 5. The fan-stall question - answered directly

**Could momentarily stopping/releasing one directly-powered 5V fan
contribute to an undervoltage event? Physically plausible, yes.** A
small DC fan's rotor draws elevated stall current while prevented from
turning, and a restart-from-stall current spike when released is a
real, well-understood mechanism for brushless DC motors - on an
already-marginal 5V rail with little headroom, a transient of even
this small magnitude could plausibly tip an already-close-to-threshold
rail across the line for a moment.

**Is it the explanation for the chronic condition? No - not
established, and the evidence argues against it being the primary or
sole cause.** Undervoltage was observed continuously for ~19 minutes
at this boot's start, and again during the unexplained 16:09-16:10
oscillation, with **no fan manipulation known to have occurred at
either time** (the operator's account describes occasional, brief,
past finger-stops - not an ongoing behavior during this round's
checks). **Undervoltage demonstrably occurs independent of fan
manipulation** on this Pi, both today and across every prior
documented episode (Stage 29's finding, in particular, involved no
mention of fan interaction at all).

**Conclusion: fan-stalling is a plausible contributing/aggravating
transient on an already-marginal rail, not the root cause.** The
underlying chronic headroom problem (§4) exists independent of it. Per
instruction, this was **not tested by deliberately stalling a fan** -
this conclusion rests entirely on the timeline evidence already
gathered.

---

## 6. Does the ALFA materially worsen power integrity?

**No, evidence does not support that.** `0x50005` is identical - same
exact hex value - in every check performed before the ALFA was ever
purchased, immediately after it was first connected, throughout every
subsequent AP/association test on both bands, after this round's
reboot, and during this round's own checks. The one ALFA-time-
correlated event on record (the original insertion disconnect/SD-error/
USB-timeout cluster) occurred exactly once, at the moment of USB
enumeration - consistent with an inrush-current transient at hot-plug,
not sustained stress - and never repeated across dozens of subsequent
minutes of real 2.4GHz and 5GHz AP operation and multiple real WPA2
associations. **The chronic condition predates the ALFA and continues
identically whether or not it's attached or active.**

---

## 7. Filesystem/SD health

- Root filesystem (`/dev/mmcblk0p2`, ext4) mounted `rw,noatime`,
  confirmed writable by a direct write test this round.
- Zero ext4 errors, zero `I/O error` lines, zero read-only-filesystem
  transitions in this boot's `dmesg` - only the normal, expected
  `orphan cleanup on readonly fs` → `re-mounted ... r/w` sequence every
  clean boot produces.
- 105G free of 115G (5% used) - ample headroom.
- No SD/eMMC-specific health telemetry is available on this card
  (`life_time`/`pre_eol_info` sysfs attributes, which some eMMC devices
  expose, don't exist for this consumer microSD card; `mmc-utils`/
  `smartctl` aren't installed - not installed this round, since a
  package install requires explicit operator go-ahead per this
  project's own rule, and wasn't necessary to reach a clean-storage
  conclusion here). **Honest limit, not filled in with a guess.**
- **No offline `fsck` was run** - the filesystem is currently mounted
  and shows no evidence warranting one. If ever warranted, that stops
  at an operator gate per instruction (unmounting the root filesystem
  live is itself a disruptive, gated action) - not applicable this
  round.

**Conclusion: storage is currently healthy.** The one prior SD-I/O
event remains isolated to the single original ALFA insertion moment,
not a sign of ongoing or worsening storage trouble.

---

## 8. What the operator needs to physically check - not guessed here

To narrow §4's ranking further, please read (no test/replacement
needed for this step, just reading labels):

1. **The wall brick itself:** its printed output rating - look for
   "Output: 5V⎓___A" (or similar) on the brick's own label. Note the
   exact number, and whether it's a generic/unbranded adapter or a
   name-brand/Raspberry-Pi-specific one.
2. **The cable:** its approximate length, and whether it's a cable that
   came bundled with a phone/generic charger (often thinner-gauge,
   sized for lower-current phone charging, not Pi-level sustained
   current) versus one sold/labeled specifically for Raspberry Pi use.
3. **The micro-USB connector on the Pi itself:** a visual check for
   any looseness, bent pins, or visible wear - no need to unplug/
   replug to check this, just look.

This is read-only information gathering, not a physical change - no
operator gate needed for this specific step, but the *next* step
(§9/§12) does need one.

---

## 9. Safest next physical step, if the operator wants to proceed

**The standard, most diagnostic control test: swap in a genuine
Raspberry-Pi-specific power supply and cable (rated 5.1V/2.5A official
supply, or equivalent well-reviewed Pi-specific supply) with nothing
else changed, and recheck `vcgencmd get_throttled` after normal
operation resumes.** This isolates the supply/cable variable cleanly
(A/B test), rather than changing the cable alone or the brick alone
first if only one replacement is available - though if the operator
already owns a known-good Pi-specific cable separately from a known-
good Pi-specific brick, replacing them **one at a time**, waiting
between each, would make the specific culprit (brick vs. cable)
interpretable, per instruction to change one controlled variable at a
time.

**This document does not perform this test or ask the operator to buy
anything** - per instruction, this is reported as the recommended next
step, gated on the operator's own decision to act on it. See §14 for
the exact operator actions this stops at.

**Do not treat "seems to be a name-brand fast charger" as sufficient**
- a phone-fast-charging brick's marketing claims (wattage, "fast
charge") do not guarantee steady 5.1V under the specific current draw
profile a Pi 3B+ plus an active USB Wi-Fi adapter plus GPIO loads
presents, which is a different load shape than phone charging.

---

## 9a. Cable A/B test - completed, negative result (2026-09-03)

**The power source was identified**: a genuine Apple iPad 12W wall
brick (well-regulated by reputation, an unlikely culprit on its own),
paired with an old, unknown-gauge Samsung phone micro-USB cable -
exactly the profile this document's own evidence pattern pointed
toward (phone-charging cables are commonly thinner-gauge than sustained
Pi-level current draw needs, and age/wear adds resistance). Per
operator instruction, the cable was isolated as the first controlled
variable: **replaced only the cable** (shortest, highest-quality,
lowest-resistance micro-USB cable available), same brick, same loads
(fans/OLED/ALFA) attached throughout, nothing else changed.

**Result, independently verified after reboot - not inferred from "it
booted":**

| | Old cable | New cable |
|---|---|---|
| `vcgencmd get_throttled` | `0x50005` | `0x50005` (unchanged) |
| Bits 0/2 (current under-voltage/throttling) | SET | **still SET** |
| Core voltage / temp | nominal | nominal (unchanged) |
| Timeline through a matched ~19-minute window | continuous assertion, then repeated rapid detect/normalise oscillation (multiple flips within seconds, recurred more than once) | continuous assertion since boot, **zero** oscillation observed through the same window |
| USB/mt76/SD/ext4 errors | none (beyond the one historical insertion event) | none |
| Production `wlan0`/services/regulatory domain | unaffected | unaffected |

**Active under-voltage was not resolved by the cable swap.** The one
genuine difference observed - no rapid oscillation on the new cable
through a matched window - is real and worth recording honestly, but
is not itself a fix: bits 0/2 stayed continuously set the entire time,
which is at least as serious as the old cable's pattern at the same
point (the old cable's own first ~19 minutes were also continuous
before its oscillation began - so this comparison point alone doesn't
yet distinguish "better" from "the same, just observed for a shorter
total window"). **Whether the new cable's steadier-but-still-active
pattern represents a real partial improvement or is within the range
of this system's normal variability is not established from one
reboot's worth of data.**

**Conclusion, per the operator's own pre-declared plan:** the cable is
no longer the leading unexamined variable - it has been tested and
ruled out as a *sufficient* fix (it may still be a *contributing*
factor; that's not established either way). **The next controlled
variable is the supply itself** (the Apple 12W brick), per the
operator's own instruction - not acted on without the operator's
explicit go-ahead, and not performed as part of this round.

---

## 9b. Power brick A/B test - completed, negative result (2026-09-03)

**Controlled variable:** the power brick, and only the brick. Operator
gracefully shut PirateBox down and changed the brick from the genuine
Apple 12W USB adapter (§9a's test) to a UGREEN GaN multi-port brick -
**same new/higher-quality cable** (unchanged from §9a), all downstream
hardware (ALFA, OLED, fans, Ethernet) unchanged, nothing plugged or
unplugged from any other port on the UGREEN brick during the
observation window (the operator noted this specific brick can
renegotiate/reset its USB outputs when another port's load changes,
so it was deliberately kept dedicated/stable for this test).

**Before/after configuration:**
- Before (§9a): Apple 12W brick + new cable.
- After (this test): UGREEN GaN brick + **same** new cable.

**Observation duration:** fresh boot to 21 minutes uptime - a window
comparable to §9a's ~19-minute mark, reached by waiting rather than by
any action that could itself disturb the measurement.

**Raw evidence, independently checked at the comparable window (not
inferred from "it booted"):**
- `vcgencmd get_throttled`: `0x50005` - identical hex value to every
  prior configuration tested.
- Bit decode: 0 (under-voltage NOW) **SET**, 2 (throttled NOW) **SET**,
  16/18 (historical) SET, all others clear - the *current*-condition
  bits are active at the 21-minute check, not just sticky/historical.
- Core voltage 1.2000V, temp 41.9°C - both nominal, matching every
  prior check on every prior configuration.
- `dmesg` timeline: **exactly one** `Undervoltage detected!` line, at
  boot (17:11:25), **zero** `Voltage normalised` lines, **zero**
  oscillation through the full 21-minute window - the same
  single-continuous-assertion character as §9a's new-cable result (not
  the old cable's rapid-oscillation pattern).
- USB/`mt76x2u`: the ALFA enumerated once, cleanly, at boot - zero
  resets, zero disconnects, zero warnings for the rest of the window.
  **No USB/mt76 instability accompanies this power behavior.**
- SD/MMC/ext4: zero errors.
- Production `wlan0` (SSID `PirateBox`, AP mode), all six services,
  and the regulatory domain (`country US: DFS-FCC`) all confirmed
  healthy and unaffected throughout.

**Current vs. historical interpretation, stated precisely:** this is
not a case of "sticky bits from an old event, currently healthy" - bit
0 was independently re-verified SET at the 21-minute mark, well past
any plausible startup transient. **Active under-voltage was present
for the observation window's entire duration on the UGREEN brick**,
exactly as it was on the Apple brick.

**Conclusion: the UGREEN GaN brick does not resolve the condition
either.** This is not framed as "no oscillation, therefore improved" -
the Apple-brick/new-cable test already showed that same
no-oscillation, single-continuous-assertion character, so it is not
something distinguishing this brick from the previous one. **The two
results are, for every measured purpose, the same outcome.**
Conclusion strength: **strong** for "this specific brick+cable
combination does not clear active under-voltage" (directly observed,
independently reverified, reproducible pattern) - **not** strong
enough to say anything definitive yet about *why*, beyond narrowing
the field (see below).

**What three consecutive negative results now shift the ranking
toward:** old cable + Apple brick, new cable + Apple brick, and new
cable + UGREEN brick have all now shown the identical active-
undervoltage signature. Two different bricks (one legacy-known
Apple adapter, one good-quality modern GaN unit) and two different
cables (the suspect old phone cable and a higher-quality replacement)
have all failed to clear it. This shifts weight in §4's ranking away
from "any one specific worn/cheap component" and toward either **a
connector/contact issue on the Pi's own micro-USB input jack** (not
yet inspected/tested), **the Pi's own power input path** (class D,
previously ranked weaker but now more plausible given two
independently-good supply chains both failing), or **a baseline
combined load (GPIO fans + OLED + the ALFA, all active in this exact
configuration) that draws more than what's actually reaching the Pi's
input pins under any of these tested supply chains** - none of these
three is proven over the others by this test; it only narrows what's
been ruled out.

**Next controlled variable - only if the operator wants to pursue
further, not decided here:** the remaining untested pieces are (a) a
close visual/physical inspection of the Pi's own micro-USB input
connector for wear or looseness (read-only, no swap needed - already
recommended in §8), and (b) if that shows nothing, a load-isolation
test would be the next thing to actually prove or disprove the "load
exceeds what's arriving under real conditions" hypothesis - not
proposed as a next action here, since it edges toward the kind of
controlled-experiment design that should be the operator's call, not
this document's default next step. **This document does not recommend
proceeding to any further physical change without the operator's own
direction**, per instruction to stop and wait after this result.

---

## 9c. Load-isolation test 1: AWUS036ACM physically removed - negative result (2026-09-03)

**Controlled variable:** the AWUS036ACM's physical presence, and only
that - a genuine, complete USB-level absence (not merely idle/managed
state, which was the only "ALFA present but inactive" condition
previously tested). Read-only audit performed first (interface/driver/
hostapd-binding/USB-topology confirmation - see the conversation
record; not duplicated in this doc since nothing about interface
identity changed as a result) before any physical action was taken.

**Before/after configuration:**
- Before (§9b): UGREEN GaN brick + new cable + ALFA physically present
  (idle, `wlan1`, `type managed`, not production) + both fans + OLED +
  Ethernet, `wlan0` production AP.
- After (this test): **identical** configuration with the ALFA
  **physically unplugged** - genuinely absent from the USB bus
  (confirmed via `lsusb`/`iw dev` showing only the Pi's own internal
  USB devices - the 4-port hub, the 3-port hub, and the internal
  Ethernet chip; no MT7612U). Nothing else changed.

**Important procedural distinction, recorded honestly per operator
correction:** the transition between configurations was **not** a
software reboot (`sudo reboot`). The operator held the physical
shutdown button for a normal graceful-shutdown hold, waited for a full
shutdown, then physically disconnected and reconnected the USB-A power
input - a genuine cold power-cycle. This is a *more* rigorous reset
than a software reboot would have been (a soft reboot typically leaves
the 5V rail continuously energized and only restarts the OS; this
fully de-energized and re-energized the board), so if anything this
test's baseline is cleaner than the cable/brick tests' software
reboots, not less rigorous.

**Immediate post-unplug check (ALFA still present in the running OS,
before the power-cycle):** `usb 1-1.3: USB disconnect, device number
4` - a single, clean disconnect line, no warnings, no timeouts, no
errors (contrast with the original hot-plug *insertion* event, which
showed a disconnect/reconnect cycle plus a coincident SD error and USB
timeout). `vcgencmd get_throttled` immediately after the live unplug
still read `0x50005` with bit 0 set - no instant change, expected
since the bit was already active going in and instantaneous recovery
isn't guaranteed either way.

**Observation duration:** fresh cold-boot to 24 minutes uptime -
comparable to the cable test's ~19 minutes and the brick test's ~21
minutes.

**Raw evidence, independently checked at the comparable window:**
- `vcgencmd get_throttled`: `0x50005` - **identical hex value** to
  every prior configuration, ALFA present or absent.
- Bit decode: 0 (under-voltage NOW) **SET**, 2 (throttled NOW) **SET**,
  16/18 (historical) SET, all others clear.
- Core voltage 1.2000V, temp 41.9°C - both nominal.
- `dmesg` timeline: **exactly one** `Undervoltage detected!` line, at
  18:44:37 (within the first ~4 minutes of this fresh boot), **zero**
  `Voltage normalised` lines, **zero** oscillation through the full
  24-minute window - the same single-continuous-assertion character as
  every ALFA-present test on this cable (§9a, §9b).
- USB/SD/ext4: zero errors of any kind.
- Production `wlan0` (SSID `PirateBox`, AP mode), all six services, and
  the regulatory domain (`country US: DFS-FCC`) all confirmed healthy
  throughout - unaffected by the ALFA's absence, as expected (it was
  never carrying production traffic).

**Current vs. historical interpretation:** bit 0 was independently
re-verified SET at the 24-minute mark, on a boot that began with the
ALFA already absent from the very first power-up - not a case of
"historical bits inherited from a prior ALFA-present state." This is a
genuinely clean ALFA-absent measurement, not a mixed one.

**Conclusion: removing the AWUS036ACM entirely changed nothing
measurable about the undervoltage condition.** Same hex value, same
bit pattern, same single-continuous-assertion timeline character, same
zero-error USB/SD/service state, with or without the ALFA. Per the
operator's own framing (the Pi undervolted before the ALFA ever
existed, so this test was never about root cause - only about whether
it's a meaningful *contributing* load): **the evidence does not
support the ALFA as a meaningful contributing load to this condition,
even in complete physical absence.** Conclusion strength: **strong**
for this specific claim - a true (not merely idle) absence, a cleaner-
than-usual cold-power-cycle baseline, a comparable observation window,
and a result indistinguishable in every measured respect from the
immediately preceding ALFA-present test. This does not by itself
identify what *is* driving the condition - it closes off one candidate
cleanly.

**Next controlled variable:** not recommended in this entry, per
instruction - reported for the operator's own direction, not decided
here.

---

## 9d. Load-isolation test 2: heatsink fans physically removed - negative result, plus new direct voltage measurement (2026-09-03)

**Controlled variable:** the two heatsink fans' physical presence, and
only that. Wiring verified first against `docs/CHECKPOINTS.md` and
this document's own §3 (both independently record physical pin 4 (5V)
/ physical pin 6 (GND), no GPIO/software involvement, no conflict with
the OLED's pins 1/3/5/14 or the shutdown button's pins 22/9) before any
physical action was taken.

**Before/after configuration:**
- Before (§9c): UGREEN GaN brick + new cable + ALFA physically absent
  + both fans present + OLED + Ethernet, `wlan0` production AP.
- After (this test): **identical** configuration with both fans
  **physically disconnected** from pins 4/6. Nothing else changed.

**Procedural note - genuine cold power-cycle, matching §9c's rigor:**
the operator held the physical shutdown button for a graceful
`systemctl poweroff`, waited for a full halt, then fully removed and
reapplied the USB-A power input at the UGREEN brick - not a software
reboot. Fresh boot: `2026-09-03 19:42:54`.

**Uncontrolled preliminary data point, recorded honestly, not treated
as part of this test:** between §9c and this controlled test, the
operator had already physically disconnected both fans before/during
an unrelated documentation audit, with the Pi already running (not a
fresh boot for that condition). A ~20-minute snapshot taken during that
interval showed `0x50005` with bits 0/2 already set, single continuous
assertion, zero errors - directionally consistent with this section's
controlled result, but **not usable as a controlled measurement**:
the fans' exact state at that boot's own power-on moment (`19:18:43`)
was never established, so that boot's sticky bits 16/18 cannot be
attributed to a known before/after transition the way a genuine
cold-power-cycle's can.

**Observation window - closed early by operator instruction, recorded
honestly:** the plan was a ~22-minute window matching §9c's rigor. The
operator ended the test and physically restored both fans and the ALFA
partway through; the last data point confirmed to predate that
restoration is the **18-minute mark**. A further automated reading
arrived at the 23-minute mark, after the stop request reached this
session - **excluded from this record** since it cannot be confirmed
to predate the physical restoration, per the operator's own
contamination concern.

**Raw evidence, independently checked through the confirmed 18-minute
window:**
- `vcgencmd get_throttled`: `0x50005` at boot (~7 min), 13 min, and 18
  min - **identical hex value, unchanged**, matching every prior
  configuration.
- Bit decode: 0 (under-voltage NOW) **SET**, 2 (throttled NOW) **SET**
  at every check; 16/18 (historical) SET; all others clear throughout.
- `dmesg` timeline: **exactly one** `Undervoltage detected!` line, at
  `19:42:27`, **zero** `Voltage normalised` lines through the full
  confirmed window - the same single-continuous-assertion character as
  every prior test on this cable/brick (§9a-§9c).
- Temp: 47.8°C → 47.2°C → 44.0°C (7/13/18 min) - stable, nominal, no
  thermal-limit bits (3/19) ever set. ARM clock at idle-governor speed
  (600MHz), bit 1 (frequency capped) clear - not a forced cap.
- `status.json`: `undervoltage_now: true`, `undervoltage_since_boot:
  true` throughout, consistent with the direct reading.
- USB: `lsusb` confirmed the ALFA genuinely absent throughout (only the
  Pi's own internal hub/Ethernet chips visible).
- Services: all 6 core services (`hostapd`, `dnsmasq`, `nginx`,
  `php8.4-fpm`, button daemon, OLED daemon) active at every check;
  `systemctl --failed` empty every time; zero kernel errors, resets, or
  USB/SD faults.

**Conclusion: removing both heatsink fans, like removing the ALFA,
changed nothing measurable about the undervoltage condition** within
the confirmed 18-minute window. Same hex value, same bit pattern, same
single-continuous-assertion timeline character, same zero-error
USB/SD/service state, fans present or absent. Per the same framing as
§9c: **the evidence does not support the heatsink fans as a meaningful
contributing static load to this condition.** Conclusion strength:
**strong but slightly less complete than §9c's** - the confirmed
window (18 min) is shorter than the ~19-24 minute windows of every
prior test, since the operator closed it early once satisfied with the
direction of the result; nothing in the confirmed data suggests a
longer window would have differed.

**New evidence this same session - direct analog measurement, not
previously available in this document:** the operator took a live DC
multimeter reading directly across physical pin 4 (+5V) and pin 6
(GND) while the Pi ran in this exact ALFA-absent/fans-absent
configuration. Observed: **~4.7V baseline**, with brief, apparently
periodic drops to **~3.3-3.5V**, at a subjectively predictable/
repeating cadence. This is the first time this document has had a real
voltage magnitude rather than only the firmware's binary bit - and it
shows the baseline itself sits only **~70mV above this board's own
~4.63V under-voltage detection threshold** (§1), with a separate,
much larger (~1.2-1.4V) periodic transient riding on top of it.

**Correlation investigated, explicitly not established as cause, and
not tested by changing anything (per operator instruction):**
`piratebox-status.timer` fires on a fixed, tight cadence -
`OnUnitActiveSec=30s`, `AccuracySec=5s` - confirmed from live
`journalctl` timestamps this boot to land every 30-31 seconds without
drift. Each cycle, as root, it runs `piratebox_status_helper.sh`, which
calls `iw dev` and `iw dev wlan0 station dump` against the **onboard
`wlan0` production AP radio** - the same radio sharing this board's
single 5V input with the pins measured. No other periodic activity on
this system (all other timers/cron jobs are minutes-to-days apart) is
a comparable cadence match; the OLED daemon's I2C redraw
(`REFRESH_SECONDS = 3.0`) is a weaker secondary candidate, already
documented elsewhere in this project as low-current. **This is a
cadence-vs-cadence match only** - no exact-timestamp correlation
between the multimeter's own observed dip instants and the service's
log entries was performed, and the firmware's own bit-0 event log
cannot confirm or deny sub-30-second dynamics on its own, since bit 0
stayed continuously latched throughout this and every other test
(consistent with a baseline this close to threshold, with or without
a periodic transient added on top). **No configuration change was
made to test this correlation**, per explicit operator instruction not
to disable or alter the timer during this round.

**Operator-restored hardware state, as of the close of this test:** the
AWUS036ACM is physically reconnected; both heatsink fans are physically
reconnected to their original pin 4/6 connection; OLED, shutdown
button, and Ethernet were never disturbed. PirateBox is back to its
normal full-hardware configuration as of this entry. This restored
state is **not** part of the isolation dataset above - it is recorded
here only to mark where the controlled interval ends.

**Next controlled variable:** not decided here, per instruction. This
entry's own multimeter finding surfaces `piratebox-status.timer`'s
30-second onboard-Wi-Fi poll as a specific, testable next candidate -
categorically different from the static-load candidates already ruled
out (§9a-§9d) - but confirming or ruling it out requires a
configuration change explicitly deferred by the operator for this
round.

---

## 10. Fan noise observation - power vs. thermal vs. mechanical

The operator separately noticed the fans sounding louder after a power
cycle, and one briefly making an unusual noise. Addressed on its own
terms, not folded into the electrical finding above:

- **These fans have no software/PWM control with the current direct-
  to-5V/GND wiring** - confirmed from the operator's own account this
  round. Nothing PirateBox's software (OLED daemon, status helper, or
  anything else) does can command these fans faster, slower, or
  differently in any way. Any change in fan sound is not software-
  caused.
- **No system evidence suggests overheating** is driving fan behavior -
  temperature stayed at 40-41°C throughout this round, well below any
  throttling threshold, with zero thermal-limit kernel messages.
- A fan sounding different immediately after a power cycle (spin-up
  transient, or simply a different rotational starting position each
  time) is a normal, unremarkable thing for a simple always-on fan to
  do, and isn't itself evidence of a fault.
- **A genuine mechanical issue (bearing wear, blade rub, a rattle) is a
  separate concern from the 5V rail diagnosis in this document** -
  nothing gathered this round connects the two. If the unusual noise
  recurs or worsens, that's worth the operator's own physical
  inspection, independent of the power-path work here - not something
  this round investigated further, correctly out of scope for an
  electrical diagnosis.

---

## 11. Future enclosure power architecture - kept in mind, not implemented

This diagnosis deliberately avoids conclusions that would lock the
project into a bad future architecture:

- Whatever the current wall-brick/cable culprit turns out to be, **a
  clean, adequate 5V rail matters even more once a UPS/battery power
  path is added** (`docs/POWER-UPS-DESIGN.md`) - a marginal upstream
  supply feeding into seamless-switchover UPS hardware doesn't fix a
  headroom problem, it just relocates where the sag happens.
- Automatic battery failover, environmental/temperature monitoring,
  battery/power-bank temperature, safe shutdown-on-condition, and
  automatic restart-when-safe all remain **future** requirements
  documented in `docs/POWER-UPS-DESIGN.md` - nothing here implements
  any of them, and nothing here should be read as having decided their
  design.
- The AWUS036ACM's own future production power budget
  (`docs/POWER-UPS-DESIGN.md` §2.2) still needs to be sized against
  *whatever* supply eventually proves adequate for the Pi alone - this
  diagnosis doesn't change that requirement, it establishes whether
  today's supply even clears the Pi-alone bar first.

---

## 12. Power-aware ALFA migration gate - status

Restating `docs/EXTERNAL-AP-ARCHITECTURE-DESIGN.md` §8/§16's gate:
**still not met.** This round adds real diagnostic depth (the precise
bit semantics, the oscillation pattern, the ruling-out of fan-stall as
sole cause, the ALFA-independence confirmation) but does **not**
constitute the extended multi-hour, multiple-simultaneous-client,
sustained-ordinary-traffic soak with continuous monitoring that gate
requires - and, more fundamentally, **that soak shouldn't be run on a
supply already showing a chronic headroom deficit**, per this round's
own instruction not to run a heavy/sustained test on a known-
undervolting supply. **The logical next step before that soak is even
worth attempting is resolving what this document found** - not
proceeding to the soak on the current supply and hoping for the best.

---

## 13. What remains genuinely uncertain

Recorded honestly, not converted into false certainty:

- **Both the cable and the first candidate brick have been ruled out as
  *sufficient* fixes individually (§9a, §9b)** - active under-voltage
  remained after each was replaced, in isolation. Neither test isolated
  whether either was a *contributing* factor (i.e. whether the original
  cable+Apple-brick combination together would have been even worse
  than either single-variable swap) - each test compared one-variable-
  changed data against the immediately preceding configuration, not a
  fully orthogonal 2x2 comparison of all four cable/brick combinations.
- **The remaining candidates - a connector/contact issue on the Pi's
  own micro-USB input jack, the Pi's own power input path, or a
  baseline combined load exceeding what any tested supply chain
  delivers under real conditions** - are ranked by elimination (§9b),
  not proven. None has direct, dedicated evidence for it yet.
- **Whether either "new cable" test's steadier (non-oscillating) but
  still continuously-active pattern is a real signal or normal
  run-to-run variability** is not established from single-boot data on
  each configuration - would need multiple comparable boots per
  configuration to say with confidence. Notably, this same
  no-oscillation character appeared identically on both the Apple and
  UGREEN bricks (both paired with the new cable) - consistent with it
  being a cable-related characteristic rather than a per-brick one, but
  not proven as such.
- **The 16:09-16:10 oscillation's specific trigger** on the *original*
  cable remains unexplained - no correlated dmesg event, no known
  operator action at that exact moment. It has not recurred on either
  brick tested with the new cable.
- **Whether the SD card itself has any latent wear** from repeated
  power-sag exposure over the project's history is not measurable with
  the tools available on this system.
- **Whether any physical intervention would resolve this** remains
  unproven - three real, independently-verified negative results now
  exist (old cable, new cable+Apple, new cable+UGREEN); the field has
  narrowed, but nothing tested so far has cleared the condition.

## 14. 2026-12-03: replacement Pi 3B+ + Waveshare UPS HAT (D) - chronic `0x50005` not reproduced

**What changed, all at once (operator, before measurement):** a
different Pi 3B+ board (Rev 1.3, same SD card and fans), and a
completely different power path - the Pi is now fed **only** by the
Waveshare UPS HAT (D) through its GPIO-header 5V pogo pins (operator-
confirmed: nothing in the Pi's micro-USB). The HAT's TPS61088 boost
regulates to **~5.18 V nominal** (calculated from the schematic's
feedback divider, not measured), versus the ~4.7 V baseline measured
at the old Pi's header in §9d. Details: `docs/POWER-UPS-DESIGN.md` §5.

**Measured, 10 s sampling of `vcgencmd get_throttled` / temp / clocks /
core volts, plus the sticky bits which cover every instant since boot:**

| Window | Power source | Samples | `get_throttled` |
|---|---|---|---|
| 21:06 boot - 21:46 (logger from 21:22) | **battery only** (no charger anywhere) | 142 | `0x0` throughout |
| ~21:48-21:50 | operator plugged a charger into the HAT's USB-C | - | `0x0` - sticky bit 16 never latched across the handover |
| 21:50:42-21:55:45 | charger; **4-core 100% CPU load**, 5 min | 31 | `0x80008`/`0x80000` - **bit 3/19 soft temperature limit only** (60 °C reached in ~50 s; firmware dropped ARM 1400 -> 1200 MHz); no undervoltage, no capping/throttle bits |
| through 21:56 | charger | 54 | sticky `0x80000` only |

Kernel log for the whole boot: zero undervoltage messages, zero USB
disconnect/reset events after enumeration. Idle: 42.9-48.3 °C, load1
≤ 2.05. The ESP32 stayed connected throughout even with the USB hub's
own adapter unplugged (the hub ran bus-powered from the Pi - a first on
this project, see `docs/ESP32-SUPERVISOR-DESIGN.md` §13).

**Attribution - deliberately not made.** The two leading untested
candidates from §13 - "the Pi's own micro-USB input jack" and "the Pi's
own power input path" - are both *bypassed* by the new path, and the
board itself also changed. This round cannot say which of those mattered,
or whether the higher supply voltage alone would have fixed the old
board. To isolate: run the old board on the UPS HAT (board vs. path),
or this board from the old wall brick via micro-USB (path vs. board).
Neither is needed for operation; both are optional curiosity tests.

**Not yet covered:** no Wi-Fi clients were associated during any
sample (0 throughout), and the run is ~50 min, not the multi-hour,
multi-client soak `docs/EXTERNAL-AP-ARCHITECTURE-DESIGN.md` §8 asks
for. The thermal finding (soft limit at sustained full load) is a
cooling margin note for the enclosure, not a power problem.

## 15. 2026-12-03 (boot of 22:13 PST): undervoltage back, intermittent and load-correlated

**Context:** same replacement Pi 3B+ and UPS HAT (D) as §14, after an
operator reseat of the HAT and with the OLED/RTC fully disconnected
(`docs/POWER-UPS-DESIGN.md` §10a). HAT USB-C charger connected, blue
charge LED on.

**Result:** `get_throttled` = **`0x50005` intermittently**, sticky
`0x50000` in between - undervoltage is *occurring repeatedly now*, not
just historical. §14's boot was `0x0` even under 5 min of 4-core 100%
load; this boot undervolts at light load.

| Measurement | Value |
|---|---|
| Kernel `Undervoltage detected!` events | first at boot +4 s (22:13:54, during ALFA driver load); **18 in the first ~16 min** |
| 2-min monitor (2 s sampling, 22:28:31-22:30:32, 60 samples) | **5 samples** with bit 0 set (`0x50005`), 55 at `0x50000`; ARM clock below 1400 MHz in 17 samples, down to **600 MHz**; core volts 1.20 V during events vs 1.35 V normal |
| CPU busy (all cores) | **45 % average (max 85 %) during undervoltage samples vs 13 % (max 58 %) otherwise** - events coincide with modest load steps (this diagnostic session's own commands), and are sparse when the box idles |
| Temperature | 45.6-47.8 °C - not thermal |
| USB | no disconnect/reset/re-enumeration after boot enumeration; ESP32 and ALFA stayed up throughout |
| Wi-Fi clients | 0 |

**Reading:** the same hardware that took full load cleanly in §14 now
browns out on load *steps* of a few hundred mA. That points at added
series resistance in the 5 V path, not supply capacity. The Pi's only
5 V input is a single 5 V pogo pin and a single GND pogo pin
(`docs/POWER-UPS-DESIGN.md` §5), the same interface whose SDA/SCL pins
stopped answering after the HAT was handled. **Working hypothesis (not
yet measured):** one mechanical contact problem - standoff height, tilt
or pin/stub contamination - degrading the 5 V/GND pogo contacts and
breaking the SDA/SCL ones. A tilt across the header's short axis would
affect the inner row (pins 3/5: SDA/SCL) differently from the outer row
(pins 2/4/6: 5 V, GND), which fits "power marginal, I2C gone".
Alternatives still open: boost-converter or battery-side fault on the
HAT. The decisive measurement is the HAT-side vs Pi-side 5 V difference
under load (round-2 entry in `docs/OPERATIONAL-DECISIONS.md`).

## 16. 2026-12-03 (boot of ~22:40:47 PST): after pogo-pin cleaning + reseat - undervoltage absent

**Context:** same Pi/HAT as §14-§15. Operator inspected and cleaned the
pogo pins and contact points, reattached the Pi, reassembled. HAT
charger still connected (battery charging). OLED/RTC still disconnected.
No 5 V multimeter measurement was taken, so §15's hypothesis is
supported by the outcome, not by a direct measurement.

| Measurement | §15 (before cleaning) | §16 (after cleaning) |
|---|---|---|
| `get_throttled` | `0x50005` intermittently, sticky `0x50000` | **`0x0`** at boot +2.5 min and in all 188 samples (76 s partial + 5 min full run) and after; sticky bits never set |
| Kernel `Undervoltage detected!` | first at boot +4 s (ALFA driver load), 18 in ~16 min | **0** since boot (~11 min at end of run), including the ALFA driver load |
| Core volts | 1.20 V during events vs 1.35 V | 1.24-1.35 V, tracks the clock (DVFS) |
| ARM clock | down to 600 MHz during events | 600-1400 MHz, **`ondemand` governor idle scaling** (min 600 MHz): 69 low-clock samples were no busier (avg 3.4 %) than the 81 at 1400 MHz (4.1 %), all `0x0` |
| CPU busy (5-min run) | 13 % avg (45 % during events) | 3.8 % avg, max 17.3 % |
| Temperature | 45.6-47.8 °C | 44.0-47.2 °C |
| USB | stable | `lsusb` identical in every sample; only the boot-time `usb 1-1.2: reset` (MT7612U driver load, same as previous boots) |

**Caveat - load is not equal.** This run's load was lighter than §15's
(no diagnostic command bursts). The strongest like-for-like evidence is
the boot sequence: §15 undervolted at boot +4 s during the ALFA driver
load, this boot did not. No stress test was run (none permitted while
power was suspect); a load-step check is the next step (see
OPERATIONAL-DECISIONS.md "UPS HAT (D) round 3").

## 17. 2026-12-03 (boot of 22:58:34 PST): OLED/RTC reconnected - full hardware, undervoltage still absent

**Context:** same Pi/HAT as §16, untouched. The operator powered down,
reconnected only the four OLED/RTC distribution-board wires (VCC, GND,
SDA, SCL), and booted. HAT charger connected (charging). No Wi-Fi
clients. Run with `tools/monitor_power_stability.py` (new, read-only),
23:01:55-23:06:55, 150 samples at 2 s.

| Measurement | §16 (OLED/RTC disconnected) | §17 (full hardware) |
|---|---|---|
| `get_throttled` | `0x0` in all 188 samples | **`0x0` at boot +1.5 min, in all 150 samples, and at +9 min** - sticky bits never set |
| Kernel `Undervoltage detected!` | 0 | **0** since boot, including the ALFA driver load |
| INA219 direct reads | 188/188 ok | **150/150 ok**, no problems flagged |
| `status.json` `ups.monitor` | `AVAILABLE` | **`AVAILABLE` 150/150**; no `ups_monitor_lost`/`restored` events this boot |
| Core volts / ARM clock | 1.24-1.35 V, 600-1400 MHz (`ondemand`) | 1.24-1.35 V, 600-1400 MHz (`ondemand`) |
| CPU busy | 3.8 % avg, max 17.3 % | 6.9 % avg, max 27.8 % (verification commands ran alongside) |
| Temperature | 44.0-47.2 °C | 44.0-46.2 °C |
| USB | `lsusb` identical | **identical in all 150 samples**; only the boot-time `usb 1-1.2: reset` (MT7612U driver load, as before) |
| OLED / RTC on the shared bus | absent | OLED daemon 0 errors; RTC read 150/150 via sysfs, no kernel I2C errors |

**Reading:** adding the OLED and RTC back onto I2C1 changed nothing
measurable on the power side or for the UPS monitor. The HAT MCU's Q1
on SCL did not hang the shared bus. The contact hypothesis (§15) is
still supported by outcome only, not by a 5 V measurement. Still not
covered: Wi-Fi client load and multi-hour soak (next tests:
`docs/POWER-UPS-DESIGN.md` §10c).

## 18. 2026-12-06: undervoltage returned and is rising (closeout review, read-only)

**Context:** boot of 2026-12-04 14:13 PST (uptime 2 days at review). Since
then the backpack radio was plugged and unplugged several times, cables were
moved during the mesh tests, and the operator reported the Pi leaning under the
weight of the USB and Ethernet cables. The charger stayed connected. Nothing was
changed for this review; the counts come from `journalctl -k`.

| Hour (PST) | Kernel `Undervoltage detected!` | Activity |
|---|---|---|
| 12-05 00:00-06:00 | 1-7 per hour | idle, overnight |
| 12-05 07:00-10:00 | 18-26 per hour | development and tests |
| 12-06 02:00-07:00 | 18-25 per hour | idle overnight (FieldSync checks only) |
| 12-06 08:00-11:00 | **51-66 per hour** | heavy development: test suites, deploys |
| 12-06 11:00-14:00 | 14-19 per hour | lighter development |

There were 362 events in the 24 hours to 14:16 on 12-06. `get_throttled`
reads `0x50000` (sticky since boot, not active at the moment of reading). The
sampler's `undervoltage_daily` records 35 episodes for 12-06, because it
debounces where the kernel counts each event.

**Reading:**
- The pattern is the load-correlated one from §15: events rise with CPU work.
- The idle overnight rate is now about 20 per hour. On 12-05 it was about 5,
  and after the §16/§17 reseat it was 0.
- That trend fits a contact or mechanical cause getting worse (the pogo pins
  and the leaning stack) better than a software cause. It is not proven:
  there is still no 5 V measurement.
- No resets, file-system errors or UPS telemetry losses came with it during
  this boot. The ESP32 bridge dropped once (12-05 17:53, during radio cable
  handling) and reconnected in 8 s.

**Next:** the planned remount (separating the Pi and HAT, supporting the
cables, cleaning and reseating the pogo pins), then repeat the §17 run with
`tools/monitor_power_stability.py` and compare the idle rate. Until then, treat
undervoltage as an open physical issue, not a software one.
