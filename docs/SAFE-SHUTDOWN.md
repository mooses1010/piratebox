# Switching PirateBox off

Status: software built and tested in simulation 2026-12-20; not yet seen at a real
shutdown. Install: section 8.

**The two things to know**

1. A safe shutdown protects the memory card. It does **not** stop the battery from
   draining: the UPS keeps feeding the fans, the USB devices and the Pi itself.
2. Only the **switch on the UPS** stops that, and only by hand. No command does it.
   Shut down first, then set the switch to OFF.

| | Safe shutdown | Complete power-off |
|---|---|---|
| What | Linux saves, stops, closes the card | the 5 V supply is gone |
| Who | panel menu, old button, low battery, `sudo systemctl poweroff` | your finger on the UPS switch |
| Possible by software here | yes | **no** (section 5) |

## 1. Ways to shut down

| Way | Steps |
|---|---|
| **Keypad** | MENU, Power, "Shut down safely". YES. Then ▲ and YES. Then 5 seconds pass |
| **Five buttons** | the same entry. 1. Then 3 and 1. Then 5 seconds pass |
| **Old button** | hold for 4 seconds (as before) |
| **Low battery** | by itself (as before, `docs/POWER-UPS-DESIGN.md` section 13) |
| **SSH** | `sudo systemctl poweroff` |

```
|Shut PirateBox down?|  | REALLY SHUT DOWN?  |  |SHUTTING DOWN IN 5  |
|Wi-Fi and site stop.|  |  Tap ▲, then YES   |  |                    |
|                    |  |                    |  |Any button stops it.|
|NO  (tap one)    YES|  |NO: stay up         |  |████████████████████|
```

- The second question needs two different keys from different rows, so neither one key
  pressed often nor a hand sliding over a row can answer it. One wrong key ends it.
- During the countdown **any** touch stops it, even one the filter would refuse.
- A question goes away after 20 seconds. Locked controls never get there.
- A new warning ends it. While the LCD is dark to save a low battery, or the battery is
  critical, the menu cannot be used: hold the old button.
- If nothing happens within 15 seconds, the LCD says so: "STILL RUNNING".
- `/admin/panel.php` can take the entry out of the menu. The preview there runs the same
  menus but cannot shut anything down: its actions only write a line on the page.

## 2. What you see

| Moment | LCD | OLED |
|---|---|---|
| Countdown | seconds and a bar | falls asleep (if it answers the buttons) |
| Programs are stopping | "SHUTTING DOWN. Saving everything. Keep the power on until I go dark." | the progress is saved **first**, then a goodbye of two seconds, then dark. With Flair the eyes close; in Normal one still picture |
| Files are closed | "ALL FILES ARE SAVED. When this goes dark, wait 10 s, then set the UPS switch OFF." for 8 seconds | dark |
| After that | light off, the text stays | dark |

**Why the third line can be believed.** It does not come from a running program. systemd
runs `/usr/lib/systemd/system-shutdown/piratebox` at the very end, when every program has
ended and the file systems are closed, and that script looks again whether anything on the
card is still writable. If so it says "ALMOST DONE. Wait one more minute" instead. The ten
seconds are for the last step, the halt itself, which nothing on the box can report.

**No LCD, or the light was off?** The last stage then says nothing. Wait two minutes after
the shutdown began, then use the UPS switch. Two minutes cover even a program that does
not want to stop (systemd ends it after 90 seconds).

**A low battery is never kept waiting.** No animation, no pause, the LCD's light goes off at
once and the last stage does nothing. The same for a shutdown over SSH. Only if a person
asked at the box *and* the battery is not low is there a goodbye.

**Restart:** the LCD says "Restarting. Back in a minute." and goes dark.

## 3. How it works

```
panel menu -> LCD program -> /run/piratebox-lcd/shutdown-request.json -\
old button, 4 s -----------------------------------------------> button daemon -> systemctl poweroff
low battery -> status check (root, every 30 s) ---------------------------------> systemctl poweroff
```

- **One way down for all**: systemd's normal poweroff. The LCD program has no permission to
  switch anything off. The button daemon had it already, for exactly this one command.
- A request counts once, for 5 seconds, only in this boot, by the clock nobody can set.
- The low-battery protection uses none of this. Its program, limits and rules are unchanged.
- `/run/piratebox-button/shutdown.json` notes who asked. It is only for displays and journal.
- The power journal now records the reason: `battery`, `button`, `panel` or `command`. The
  admin page shows it (`/admin/`, "Switching off").
- **The old button's service is needed by the menu.** If you take the button out, leave the
  service.

## 4. Is everything saved?

Read through on 2026-12-20. "Stop" means any orderly shutdown, whoever asked.

| Data | On stop | If the power is just cut |
|---|---|---|
| XP, achievements, orders, Captain's Log | saved, before any goodbye | last 5 min (45 s after an event) |
| Trips and voyages | saved when the supervisor stops | last minute when moving, last 10 min when still |
| Mesh messages and state | saved when the mesh service stops | last save; messages are written as they come |
| Sensor and battery history | written every 5 min, whole file at a time | last sample |
| Power events, battery warnings | written at once | at worst the latest |
| Chat, boards, messages, uploads | written with each entry. An upload in progress is lost | the entry of the last seconds |
| Settings and admin choices | written when saved | at worst the change just made |
| Flair's memory, panel lock, Silly Mode | saved on stop, or at once | little |

All of these write a new file and then swap it in, so a stop in the middle leaves the old
one. Every stop so far that came from the low-battery protection (6, 7, 7 and 10 December)
was complete in the journal.

**Found on the way:** the last five starts (13, 16, 17 and twice on 18 December) followed a
run that ended **without** a shutdown. The journal program is unchanged since it recorded the
four good ones, and the battery was not low before any of them (lowest: 3.64 V). The most
likely reason is the UPS switch or a plug, without a shutdown first; a crash cannot be ruled
out. PirateBox survives this, but it is what wears out memory cards.

## 5. What the UPS can do

Waveshare UPS HAT (D), from the maker's
[manual](https://www.waveshare.com/wiki/UPS_HAT_(D)) and circuit diagram.

| Question | Answer | How sure |
|---|---|---|
| Can software cut the 5 V? | **No.** The converter is always enabled when it has power. The small controller (0x2D) has no wire to it, to the switch or to the charger: its lines to the charger are not fitted | circuit diagram |
| A delayed cut after shutdown? | No, same reason | circuit diagram |
| What is the command `0x55` in the maker's example? | Only: *after 30 s, if a charger is there, pull GPIO3 low to start the Pi.* It is an alarm clock, not a switch. (Our older notes took it for a cut-off; that was wrong. The **HAT (E)** does have one) | manual |
| What does the switch do? | It opens two transistors between battery and converter: everything on 5 V is off. Charging still works | circuit diagram |
| Over-discharge protection? | A chip on the cells (S-8261) disconnects them. At which voltage depends on the version fitted, which is not stated; typical is 2.3 to 3.0 V. Do not rely on it: it is the last resort, below what is good for the cells | voltage unknown |
| Drain after it has cut? | Almost none: 0.1 µA in the chip's [data sheet](https://www.ablic.com/en/doc/datasheet/battery_protection/S8261_E.pdf) if this version has the power-down function. Until then everything keeps draining | not measured |
| Drain with the switch OFF? | Only the charger chip, very little | not measured |
| Start when the charger returns? | Switch left ON, Pi halted: **no**, set the switch OFF and ON. Protection had cut: the 5 V come back with the charger, so the Pi should start | first: manual; second: diagram, not tried |
| Could it start and stop again and again? | Not while halted. After a protection cut it starts once per charger. With `0x55` it could: it looks at the charger, not at how full the cells are | reasoning |

**Why `0x55` stays unused.** The controller's transistor pulls on SCL, which is GPIO3 *and* the
clock wire of I2C bus 1. The battery monitor is on that bus. If Linux was still running or had
started again, the low-battery protection would be blind for that time. It would also start
the Pi with nearly empty cells. Nothing in PirateBox writes to 0x2D, and a test checks that.

For the same reason **no button may go on GPIO3**: pulled low it wakes a halted Pi, but on a
running one it stops the bus.

## 6. What stays on after a shutdown

| Part | After shutdown, UPS ON | Can software switch it off? |
|---|---|---|
| Two fans | **on** (observed; wired to 5 V) | no, there is nothing to control them with |
| ESP32 supervisor and its sensors | **on** (observed 3 December; perhaps the USB hub had its own supply then) | perhaps, through the USB sockets |
| Mesh radio (Heltec), Wi-Fi adapter, USB hub | probably on; they lose their driver, not their power | perhaps, the same way |
| Raspberry Pi 3B+ | halted, but its supply chips stay on | no |
| UPS converter and monitor | on | no |
| OLED | dark, very little | already done: it is switched to sleep |
| LCD | light off, the controller stays on (1 to 2 mA) | already done: the light is its main consumer |
| RTC | on its own coin cell | not needed |

**Estimate, not a measurement:** together 1 to 2.5 W. A full pack (about 38 Wh) would last some
15 to 40 hours. After a low-battery shutdown only a few percent are left: half an hour to a few
hours, then the cells' own protection has to step in. That fits fans that still turned in the
morning, and is exactly what should not happen often. **UPS switch OFF after every shutdown.**

**The USB sockets.** The Pi 3B+ has one power switch for all four sockets, and
[uhubctl](https://github.com/mvp/uhubctl) lists the model as supported. Reports differ on whether
they stay off in a halted Pi. So this is prepared but **off**: with `usb_power_off=yes` in
`/etc/piratebox/shutdown.conf` the last stage switches them off, after all files are closed and
never on a restart. They should come back with the next start. Try it once next to the box, with
the measurement below. Never do it on the running system: Ethernet, Wi-Fi, mesh and ESP32 hang
on the same chip. It does nothing for the fans.

## 7. Measuring it later

**A. With a USB-C power meter (best: nothing is opened).** When the battery is full, the charger
feeds everything directly. What it delivers is then the consumption plus some loss.

1. Charge until the current has settled near its lowest for 30 minutes. PirateBox running: note the watts.
2. Shut down. Wait two minutes. Note the watts again: that is the drain after a shutdown.
3. UPS switch OFF: note again. Should be close to zero.
4. UPS switch ON. Set `usb_power_off=yes`, shut down, compare with step 2. Start, and check that
   `lsusb`, mesh, Wi-Fi and ESP32 are all back. If not, or if it saved nothing: set it to `no`.
5. Unplug one fan at its connector while the box is off and repeat step 2 to see its share.

**B. Without tools.** Note the voltage on the admin page on battery, shut down, leave it for a
fixed time with the UPS ON, start on battery, compare with the curve in
`docs/POWER-UPS-DESIGN.md` section 14b. Rough, but real. Start with at least half a charge and
stay under four hours.

**C. The INA226 we own.** Look at the little resistor first. `R100` (0.1 Ω): measures up to 0.8 A
only and takes 0.1 V per ampere away, so it is fine in one fan's or one USB device's 5 V wire but
**not** in the supply of the whole box. `R010` or `R002`: suitable for the whole box. Feed it with
3.3 V and read it with a spare board, not with the Pi that is being switched off, and not on bus 1.

## 8. Installing, undoing

```
cd ~/piratebox && sudo bash tools/install_safe_shutdown.sh install
```

Restarts the old button's service, the LCD and the OLED, then updates the website. Nothing is shut
down. If a service does not come back, the previous programs return by themselves; the line to undo
it later is printed at the end. Undo newer updates before older ones.

**At the next real shutdown** (no need to do one for this), watch:

- [ ] "Keep the power on", then "ALL FILES ARE SAVED" for 8 seconds, then dark
- [ ] OLED: goodbye, then dark
- [ ] After the start: admin page, "Switching off" names the right reason

## 9. A real power-off, later (design only)

Goal: ask, Linux saves and halts, **hardware** waits until that is so, then Pi, fans and everything
else lose power, and only a deliberate action starts it again.

| Idea | For | Against |
|---|---|---|
| **1. A small latch on the UPS's own switch** (recommended) | Switches what the switch switches: everything. Carries no load current, a few parts, no drain when off | two thin wires soldered to the UPS |
| 2. A finished latching power switch board between UPS and Pi | nothing to design | the UPS feeds the Pi through spring contacts underneath: these would have to be insulated and the 5 V led another way; must carry 4 A with hardly any loss, given our weak 5 V |
| 3. The ESP32 decides when to cut | can wait, check and log | new firmware; a resetting ESP32 must not cut by mistake; loses its own power too |
| 4. Another UPS with a documented cut-off, e.g. Waveshare [HAT (E)](https://www.waveshare.com/wiki/UPS_HAT_(E)) | no electronics | new hardware, four cells, new monitoring software |

**Idea 1 in more detail.** The UPS's switch carries almost no current: it pulls the gates of two
transistors to ground, and a 1 MΩ resistor pulls them back. A small transistor across the switch
contacts can do the same while the switch itself stays OFF:

- **On:** a push button closes it for a moment. The 5 V that appear then hold the transistor on.
- **Off:** a signal takes that hold away. All is off, and the latch itself draws nothing.
- **The signal** comes from the kernel: `dtoverlay=gpio-poweroff` raises a chosen pin as the very last
  act of a shutdown. Its description says: "It is safe to remove the power at any point after the initial
  activation of the GPIO." That is the missing proof that Linux has really finished. Use it active high;
  active low would also cut at a restart. A short delay in hardware (resistor and capacitor) keeps
  pulses at start from cutting. **Do not switch the overlay on without the circuit:** the same description
  warns of a kernel error and *higher* consumption if nobody cuts the power.
- **If the Pi hangs:** hold the push button for 10 seconds to cut, or use the old switch: ON still works
  by itself.
- **Charger returns:** optional, and only together with a check of the battery voltage, or it would start
  and stop in circles on empty cells.

To settle before building: which contact is which on the real board (with a meter), the pin's level
from power-on until Linux takes it over, free GPIO (not 2, 3, 5, 6, 13, 16, 17, 19, 20, 25 or 26), and
a trial on the bench with a spare Pi and SD card. Our INA226 can then watch the 5 V line.

## 10. Tested, and not tested

**In simulation:** every wrong key at every step for both panels, repeated keys, touches during the
countdown, lock, timeouts, warnings, an LCD that vanishes; stale, doubled and damaged requests; the old
button unchanged, also when the new parts are missing; low battery at the same moment; the order "saved,
then goodbye" with the real OLED program; every last text; the last stage with open and closed files,
no LCD, wrong settings; the installer with four kinds of failure. `tools/test_safe_shutdown.py`,
`tools/test_power_off_web.php`.

**Not tested:** a real shutdown with all this; what the LCD looks like at the end; the USB sockets; any
current; the keypad itself, which is not wired.
