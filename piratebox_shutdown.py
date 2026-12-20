#!/usr/bin/env python3
"""Switching PirateBox off: what the parts of a shutdown tell each other.
Guide: docs/SAFE-SHUTDOWN.md.

There is one way down: `systemctl poweroff`. Three things ask for it: the old
button and the panel's menu, both through the button daemon, which alone has
the permission; and the low-battery protection (piratebox_ups_shutdown.py),
which asks by itself, depends on nothing here and is never made to wait.

    REQUEST  the LCD program -> the button daemon: "confirmed on the panel"
    RECORD   the button daemon -> displays and power journal: a person asked
    LIT      the LCD program -> the last stage: "I left a text and the light on"

All three are in /run: gone after a restart, worth nothing in another boot.

    piratebox_shutdown.py last poweroff     run by systemd at the very end, when
                                            no program runs and no file is open
"""
import json
import os
import secrets
import subprocess
import sys
import time

REQUEST = "/run/piratebox-lcd/shutdown-request.json"
RECORD = "/run/piratebox-button/shutdown.json"
LIT = "/run/piratebox-lcd/farewell.json"
STATUS = "/run/piratebox/status.json"
HOOK = "/usr/lib/systemd/system-shutdown/piratebox"
CONFIG = "/etc/piratebox/shutdown.conf"
LCD_CONF = "/etc/piratebox/lcd.conf"
BOOT_ID = "/proc/sys/kernel/random/boot_id"
MOUNTS = "/proc/mounts"
MODEL = "/proc/device-tree/model"
USB_PORT = "/sys/bus/usb/devices/1-1:1.0/1-1-port2/disable"     # Pi 3B+: switches all four sockets
REQUEST_AGE_S = 5.0          # a confirmation older than this is not "now" any more
RECORD_AGE_S = 600.0
READ_S = 8.0                 # the last text stays lit for so long
WAYS = ("button", "panel")

SAVED = ("ALL FILES ARE SAVED", "When this goes dark,", "wait 10 s, then set", "the UPS switch OFF")
NOT_YET = ("ALMOST DONE", "Wait one more minute", "in the dark, and set", "the UPS switch OFF")


def _json(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def boot():
    try:
        with open(BOOT_ID) as f:
            return f.read().strip()
    except OSError:
        return "unknown"


def _now(d, age):
    """Was this written in this boot, at most `age` seconds ago? By the clock
    that nobody can set."""
    m = d.get("mono") if d else None
    return (d is not None and d.get("boot") == boot() and isinstance(m, (int, float)) and not isinstance(m, bool)
            and 0 <= time.monotonic() - m <= age)


# --- Asking ---------------------------------------------------------------------

def ask():
    """The LCD program, after both questions and the countdown -> id or None."""
    rid = secrets.token_hex(8)
    try:
        _write(REQUEST, {"id": rid, "ask": "switch-off", "mono": time.monotonic(), "boot": boot()})
    except OSError:
        return None
    return rid


class Requests:
    """For the button daemon: each fresh confirmation once."""

    def __init__(self):
        self.seen = (_json(REQUEST) or {}).get("id")        # from before this daemon: not for it

    def take(self):
        d = _json(REQUEST)
        if d is None or not isinstance(d.get("id"), str) or d["id"] == self.seen:
            return False
        self.seen = d["id"]
        return d.get("ask") == "switch-off" and _now(d, REQUEST_AGE_S)


def record(way):
    """A person asked. Only helps the displays and the journal, so it may fail."""
    try:
        _write(RECORD, {"by": way, "mono": time.monotonic(), "at": time.time(), "boot": boot()})
    except OSError:
        pass


# --- Why, and what for -----------------------------------------------------------

def asked_by():
    """"button" or "panel" if a person asked for this shutdown, else None."""
    d = _json(RECORD)
    return d.get("by") if _now(d, RECORD_AGE_S) and d.get("by") in WAYS else None


def battery_low(status=None):
    """Is the low-battery protection about to act, or has it acted?"""
    d = status if isinstance(status, dict) else _json(STATUS) or {}
    ups = d.get("ups")
    auto = ups.get("autoshutdown") if isinstance(ups, dict) else None
    return isinstance(auto, dict) and auto.get("state") in ("pending", "triggered")


def reason():
    by = asked_by()
    return "battery" if by is None and battery_low() else by or "command"


def unhurried():
    """May a display take a moment to say goodbye? Only if a person asked and
    the battery is not the one in a hurry."""
    return asked_by() is not None and not battery_low()


def target():
    """"poweroff", "reboot" ... if the whole system is going down, else None. If
    systemd does not answer (it is busy stopping things), a shutdown that was
    asked for counts as one."""
    try:
        r = subprocess.run(["systemctl", "list-jobs", "--no-legend", "--no-pager"], capture_output=True, text=True, timeout=3)
        out = r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        out = None
    if out is None:
        return "poweroff" if reason() != "command" else None
    return next((n for n in ("poweroff", "reboot", "halt", "kexec") if f" {n}.target " in f" {out} "), None)


# --- The last stage ----------------------------------------------------------------

def settings(text):
    """/etc/piratebox/shutdown.conf -> {"usb_power_off": bool}. Anything odd means no."""
    on = False
    for line in text.splitlines():
        k, _, v = line.split("#")[0].partition("=")
        if k.strip() == "usb_power_off":
            on = v.strip() == "yes"
    return {"usb_power_off": on}


def still_writable(mounts):
    """Places on the SD card (or another disk) that could still be written to."""
    out = []
    for line in mounts.splitlines():
        p = line.split()
        if len(p) >= 4 and p[0].startswith("/dev/") and "rw" in p[3].split(","):
            out.append(p[1])
    return out


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def last(how, sleep=time.sleep, port=None, say=print):
    """Every program has ended and systemd has closed the file systems. A text
    for whoever stands in front of the box, then the light off. Writes no file."""
    if how not in ("poweroff", "halt"):
        return "nothing to do"
    did = []
    mounts = _read(MOUNTS)
    lit = _json(LIT)
    if lit is not None and lit.get("boot") == boot() and unhurried():
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from piratebox_lcd_panel import Screen, lines, open_bus, pinmap
            hw = {k.strip(): v.strip() for k, eq, v in (x.split("#")[0].partition("=") for x in _read(LCD_CONF).splitlines()) if eq}
            address = int(hw.get("address", "0x27"), 16)
            if hw.get("approved") == "yes" and (0x20 <= address <= 0x27 or 0x38 <= address <= 0x3F):
                bus = port or open_bus(7, address)           # the LCD's own wires, as in piratebox_lcd.py
                screen = Screen(bus, pinmap(hw.get("pinmap", "common")), hw.get("backlight_active", "high") == "high", sleep=sleep)
                screen.start(light=True)
                screen.show(lines(*(SAVED if mounts and not still_writable(mounts) else NOT_YET)))
                sleep(READ_S)
                screen.backlight(False)
                did.append("told on the LCD")
        except Exception as exc:  # noqa: BLE001 - nothing here may keep the box from switching off
            did.append(f"LCD: {exc}")
    if settings(_read(CONFIG))["usb_power_off"] and _read(MODEL).startswith("Raspberry Pi 3 Model B Plus"):
        try:
            with open(USB_PORT, "w") as f:
                f.write("1")
            did.append("USB sockets told to switch off")
        except OSError as exc:
            did.append(f"USB: {exc}")
    say("PirateBox: " + (", ".join(did) or "nothing to do"))
    return did


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "last":
        if os.environ.get("PIRATEBOX_LAST") != "1":
            print("Only systemd runs this, at the end of a shutdown.", file=sys.stderr)
            return 2
        last(argv[1])
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
