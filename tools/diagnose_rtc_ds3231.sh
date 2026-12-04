#!/bin/bash
#
# READ-ONLY diagnostic for the DS3231 RTC. Captures evidence about its
# current state and this boot's kernel/driver history WITHOUT writing
# anything to the RTC, the system clock, or any config file. Run this
# BEFORE any recommissioning attempt whenever RTC behavior looks wrong
# (e.g. after a power-loss validation test), so evidence isn't
# overwritten before it's been reviewed.
#
# Run as root (needs /dev/rtc0 access):
#
#   sudo tools/diagnose_rtc_ds3231.sh
#
# WHY THIS EXISTS (2026-09-07): the first genuine total-power-loss
# validation test failed - after a real power-off with Ethernet
# disconnected, the Pi booted with the system clock stepped to
# ~2000-01-01, meaning the DS3231 did not retain time as expected from
# its CR2032. Diagnosing that properly requires reading the chip's
# current raw state and its boot-time kernel log BEFORE writing a
# fresh time into it (tools/configure_rtc_ds3231.sh, deliberately not
# invoked by this script) overwrites the very evidence being
# inspected. See docs/RTC-TIME-READINESS-DESIGN.md §9 for the full
# investigation this script's output feeds into.
#
# Every check below is independent and non-fatal (`|| true`) - one
# missing/unsupported piece of evidence must never stop the rest from
# being collected.

set -uo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "This must be run as root (sudo tools/diagnose_rtc_ds3231.sh)." >&2
    exit 1
fi

echo "=== System time (NTP-corrected already, if network is up) ==="
date -u
timedatectl status
echo

echo "=== Direct RTC read - ground truth, independent of system clock ==="
hwclock -f /dev/rtc0 -r || true
echo

echo "=== Oscillator-stop / voltage-low flag ==="
hwclock -f /dev/rtc0 --vl-read 2>&1 || true
# 2026-12-04: with the rtc-ds1307 driver (overlay i2c-rtc,ds3231) the
# ioctl above fails with "Inappropriate ioctl for device" - the driver
# does not implement RTC_VL_READ for the DS3231, so this section used
# to show nothing useful. The driver reads the DS3231's OSF bit exactly
# once, at probe: if set, it CLEARS it and logs "SET TIME!". That boot
# log line is therefore the only OSF evidence this kernel exposes, and
# reading the register now would show 0 regardless. Report it here.
# (Reading register 0x0f directly would need a forced i2cget on a bus
# address the driver owns - deliberately not done; see
# docs/RTC-TIME-READINESS-DESIGN.md §13a/§13b.)
if dmesg | grep -qE 'rtc-ds1307 [^:]*: SET TIME!'; then
    echo "OSF at this boot's driver probe: SET (driver logged 'SET TIME!' and cleared the flag)."
    echo "  -> the oscillator-stop flag latched while power was off. Compare the RTC"
    echo "     read above with NTP to see whether time was actually lost."
else
    echo "OSF at this boot's driver probe: not set (no 'SET TIME!' in this boot's kernel log)."
fi
echo

echo "=== Boot-time RTC/ds1307/ds3231 kernel log lines (this boot only) ==="
# Word-bounded: a bare 'rtc' also matched vc4-drm's "crtc" lines.
dmesg -T | grep -iE 'rtc-ds1307|ds3231|\brtc[0-9]*\b' || echo "(no matching dmesg lines found)"
echo

echo "=== Overlay/boot configuration ==="
grep -n 'i2c' /boot/firmware/config.txt || true
echo

echo "=== RTC device node ==="
ls -la /dev/rtc* 2>&1
echo

echo "=== I2C bus - confirms the OLED is unaffected and where the RTC sits ==="
i2cdetect -y 1 || true
echo

echo "=== OLED service ==="
systemctl is-active piratebox-oled.service 2>&1 || true
echo

echo "=== Uptime - is this the same boot as the event being diagnosed? ==="
uptime -s
uptime
echo

echo "This command only READ state above - nothing was written to the"
echo "RTC, the system clock, or any config file."
