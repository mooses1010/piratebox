#!/usr/bin/env python3
#
# Pi-side daemon for the ESP32-S3 hardware/sensor supervisor
# commissioned 2026-09-07 (docs/OPERATIONAL-DECISIONS.md). This is the
# ONLY process that ever opens the serial link to that board - exactly
# the same "one owner of the real hardware" discipline
# piratebox_bh1750.py already established for I2C, applied here to a
# persistent serial connection instead of a polled bus. See
# docs/ESP32-SUPERVISOR-DESIGN.md for the full protocol/architecture
# writeup; this file is the concrete implementation of that design.
#
# WHY A SEPARATE DAEMON, NOT A MODULE IMPORTED INTO piratebox_oled_
# daemon.py (the way piratebox_bh1750.py is): a serial port can only be
# held open by one process, and this link needs continuous reading
# (heartbeats/sensor pushes arrive on their own schedule from the
# firmware) rather than the occasional on-demand poll BH1750 uses -
# blocking on that inside the OLED daemon's own 3-second tick loop
# would stall display redraws. So this owns the connection exclusively
# and publishes a small cached export
# (/run/piratebox-esp32/esp32-public.json) that everything else reads -
# the exact same "cached export, not direct hardware access" pattern
# sensors-public.json already established, and for the same reason
# (see that file's own header for the full precedent).
#
# DEGRADE, NEVER CRASH, NEVER BLOCK CORE: this daemon runs as its own
# independent systemd service (piratebox-esp32-supervisor.service),
# unrelated to and un-depended-upon by any Core PirateBox service. If
# the ESP32 is unplugged, powered off, mid-reset, or was never
# connected at all, this daemon simply keeps polling for the device to
# (re)appear and the export reports "connected": false - nothing here
# can affect hostapd/dnsmasq/nginx/php-fpm/the OLED/RTC/BH1750.
#
# STABLE DEVICE IDENTITY, NOT A HARDCODED /dev/ttyACM0: Linux already
# creates a stable udev symlink for this exact USB-serial bridge under
# /dev/serial/by-id/ (confirmed present without any custom rule -
# standard udev behavior for any USB CDC-ACM device with a real serial
# number). KNOWN_BRIDGE_SERIAL below records the WCH CH9102 bridge's
# own serial number (a property of that physical bridge chip, not of
# the ESP32 silicon itself) - if this exact board/bridge is ever
# swapped for a different unit, update this one constant. A safe
# single-candidate fallback (scan for any WCH "USB_Single_Serial"
# bridge if the exact serial isn't found) exists for that transition
# period; more than one match is treated as genuinely ambiguous and
# refused rather than guessed.

import glob
import json
import logging
import math
import os
import re
import signal
import sys
import time

try:
    import serial  # pyserial - already present system-wide (confirmed 2026-09-07)
except Exception:  # noqa: BLE001 - must never prevent the daemon from starting/logging why
    serial = None

try:
    import piratebox_ds18b20_roles as ds18b20_roles_module
except Exception:  # noqa: BLE001 - a broken roles module must never take down the whole supervisor
    ds18b20_roles_module = None

try:
    import piratebox_gnss as gnss_module
except Exception:  # noqa: BLE001 - same reason
    gnss_module = None

try:
    import piratebox_trip as trip_module
except Exception:  # noqa: BLE001 - same reason
    trip_module = None

try:
    import piratebox_clock as clock_module
except Exception:  # noqa: BLE001 - same reason
    clock_module = None

DEVICE_BY_ID_GLOB = "/dev/serial/by-id/*"

def hardware_setting(key, default, path="/etc/piratebox/hardware.conf"):
    """Optional `key=value` file for replaced hardware; without it nothing changes."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                k, _, v = line.partition("=")
                if k.strip() == key and re.fullmatch(r"[A-Za-z0-9_-]+", v.strip()):
                    return v.strip()
    except (OSError, ValueError):
        pass
    return default


# WCH CH9102 bridge, commissioned 2026-09-07 - see docs/OPERATIONAL-DECISIONS.md.
# A replacement board is named in /etc/piratebox/hardware.conf (docs/DISASTER-RECOVERY.md).
KNOWN_BRIDGE_SERIAL = hardware_setting("esp32_bridge_serial", "5CBB028993")
BAUD = 115200
SERIAL_READ_TIMEOUT_S = 1.0

PROTOCOL_VERSION = 1

EXPORT_DIR = "/run/piratebox-esp32"
EXPORT_FILE = EXPORT_DIR + "/esp32-public.json"
EXPORT_PUBLISH_INTERVAL_S = 5.0

# ~4x the firmware's own 2s heartbeat interval (protocol.h /
# HEARTBEAT_INTERVAL_MS) - tolerates a couple of missed/delayed
# heartbeats before declaring the link stale, without taking many
# seconds to notice a real drop.
HEARTBEAT_TIMEOUT_S = 8.0

# The firmware sends "sensors" every 5 s. If heartbeats keep coming but no
# readings do, the last values must not go on looking current.
SENSORS_TIMEOUT_S = 20.0

# External I2C sensors this device has ever really had (2026-12-17), so one
# that is unplugged when the ESP32 boots is reported as disconnected instead
# of vanishing as if it had never existed. DS18B20 probes have their own,
# richer record (piratebox_ds18b20_roles.py). To retire a sensor for good,
# remove it from this file and restart the service.
KNOWN_SENSORS_FILE = "/var/lib/piratebox-esp32/known-sensors.json"
REMEMBERED_CAPABILITIES = ("bh1750", "bme280", "gnss")

RECONNECT_POLL_S = 2.0
RECONNECT_MAX_BACKOFF_S = 10.0

# get_info retry (2026-12-03). The daemon sends one get_info right after
# opening the port. With the UPS HAT (D) the ESP32 now keeps running
# while the Pi halts and reboots, so its own boot-time hello is never
# seen. On the 23:42:50 boot that single request got no answer, and
# fw/board/caps stayed empty for the whole boot: every sensor showed
# NOT_INSTALLED while readings still arrived. Until a hello arrives,
# repeat the request: every GET_INFO_RETRY_S for the first
# GET_INFO_FAST_ATTEMPTS sends, then every GET_INFO_SLOW_RETRY_S. A
# get_info costs the firmware one hello line and changes nothing else.
GET_INFO_RETRY_S = 5.0
GET_INFO_FAST_ATTEMPTS = 6
GET_INFO_SLOW_RETRY_S = 60.0

MAX_LINE_BYTES = 4096  # generous vs. the firmware's own 512-char cap; just a sanity ceiling

log = logging.getLogger("piratebox_esp32_supervisor")


# --- Device discovery --------------------------------------------------

def _select_device_path(known_serial, exists_fn, glob_fn):
    """Pure selection logic - testable without touching /dev. Returns a
    dict: {"path": str|None, "fallback": False, "ambiguous": [],
    "others": [str, ...]}.

    Only the ONE known bridge (its by-id name embeds the bridge's own USB
    serial number) is ever used. 2026-12-05: the old "only other WCH
    USB_Single_Serial bridge" fallback was removed - LoRa mesh radios
    (LilyGO T-Beam etc.) use the same WCH CH9102 chip, so with the
    supervisor unplugged it could have opened a visitor's/operator's radio
    and written NDJSON to it (docs/MESH-DESIGN.md §5). If the known bridge
    is absent the supervisor is simply disconnected; `others` lists any
    other WCH bridges present, for the log only - they are never opened.
    `fallback`/`ambiguous` are kept (always False/[]) for callers/tests that
    still read them."""
    exact = f"/dev/serial/by-id/usb-1a86_USB_Single_Serial_{known_serial}-if00"
    others = sorted(p for p in glob_fn(DEVICE_BY_ID_GLOB)
                    if "1a86_USB_Single_Serial" in p and p != exact)
    if exists_fn(exact):
        return {"path": exact, "fallback": False, "ambiguous": [], "others": others}
    return {"path": None, "fallback": False, "ambiguous": [], "others": others}


def bridge_on_usb(known_serial: str, sys_root: str = "/sys") -> bool:
    """True if our bridge answers on USB, whether or not Linux gave it a
    serial port. Reads sysfs only; opens no device."""
    for path in glob.glob(sys_root + "/bus/usb/devices/*/serial"):
        try:
            with open(path) as f:
                if f.read().strip() != known_serial:
                    continue
            with open(os.path.join(os.path.dirname(path), "idVendor")) as f:
                if f.read().strip().lower() == "1a86":
                    return True
        except (OSError, ValueError):
            continue  # unplugged while reading
    return False


class BridgeWatch:
    """Notices a bridge that is on USB but has no serial port. Seen
    2026-12-18 after a loose connector: the chip came back in a wrong mode,
    and neither a USB reset nor switching the port off helped, only
    unplugging it (docs/ESP32-SUPERVISOR-DESIGN.md "On USB but unusable").
    So this only reports; it never resets anything. A normal replug also
    looks like this for a moment, hence the wait."""

    CONFIRM_S = 8.0

    def __init__(self, on_usb=bridge_on_usb):
        self.on_usb, self.since, self.unusable = on_usb, None, False

    def check(self, now: float, path) -> bool:
        if path or not self.on_usb(KNOWN_BRIDGE_SERIAL):
            self.since, unusable = None, False
        else:
            self.since = now if self.since is None else self.since
            unusable = now - self.since >= self.CONFIRM_S
        if unusable and not self.unusable:
            log.warning("ESP32 supervisor bridge %s is on USB but has no serial port. "
                        "Unplug its USB cable for 10 seconds; software cannot repair this.", KNOWN_BRIDGE_SERIAL)
        self.unusable = unusable
        return unusable


_last_absent_log = {"key": None}


def find_device_path():
    """Real (non-test) device discovery. Logs (once per change) when the
    known bridge is absent, and names any other WCH bridge that is
    present but deliberately NOT used."""
    result = _select_device_path(KNOWN_BRIDGE_SERIAL, os.path.exists, glob.glob)
    if result["path"] is None:
        key = tuple(result["others"])
        if _last_absent_log["key"] != key:
            _last_absent_log["key"] = key
            if result["others"]:
                log.warning(
                    "ESP32 supervisor bridge %s not present - staying disconnected. "
                    "Other WCH USB-serial device(s) present are NOT used (they may be "
                    "mesh radios): %s. If the supervisor board/bridge was intentionally "
                    "swapped, set esp32_bridge_serial= in /etc/piratebox/hardware.conf.",
                    KNOWN_BRIDGE_SERIAL, result["others"])
            else:
                log.info("ESP32 supervisor bridge %s not present - waiting for it.", KNOWN_BRIDGE_SERIAL)
    else:
        _last_absent_log["key"] = None
    return result["path"]


# --- State -----------------------------------------------------------

def fresh_state() -> dict:
    """A brand-new view of the supervisor - used at daemon startup and
    again every time a (re)connection is established, since a fresh
    connection means we know nothing about the other side yet until it
    tells us (a get_info request is sent immediately on connect - see
    run())."""
    return {
        "connected": False,
        "stale": False,
        "usb_unusable": False,
        "fw": None,
        "board": None,
        "mac": None,
        "reset_reason": None,
        "protocol_version": None,
        "uptime_ms": None,
        "caps": [],
        "i2c": None,
        "sensors": {},
        "gnss_inbox": [],  # GNSS messages not yet handed to the tracker
        "reboot_count": 0,
        "malformed_lines": 0,
        "last_remote_error": None,
        "last_heartbeat_monotonic": None,
        "last_hb_seq": None,
        "last_sensors_monotonic": None,
        "last_hello_monotonic": None,
        "last_seen_monotonic": None,
        "_warned_version": False,
    }


def handle_line(state: dict, raw: bytes, now: float) -> None:
    """Parses one line already read from the serial port (bytes,
    WITHOUT requiring a trailing newline - callers pass exactly what
    pyserial's readline() returned, newline included or not, either is
    fine since we strip it). Mutates `state` in place. Never raises -
    every failure mode (bad bytes, bad JSON, wrong shape, unknown
    fields) increments a counter and returns, exactly mirroring the
    firmware's own 'malformed input never crashes the loop' contract
    on the other end of this same link."""
    if not raw or len(raw) > MAX_LINE_BYTES:
        state["malformed_lines"] += 1
        return
    try:
        line = raw.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        state["malformed_lines"] += 1
        return
    if not line:
        return
    try:
        msg = json.loads(line)
    except ValueError:
        state["malformed_lines"] += 1
        return
    if not isinstance(msg, dict):
        state["malformed_lines"] += 1
        return

    t = msg.get("t")
    if not isinstance(t, str):
        state["malformed_lines"] += 1
        return

    v = msg.get("v")
    if isinstance(v, int) and v > PROTOCOL_VERSION and not state["_warned_version"]:
        log.warning(
            "ESP32 supervisor speaks protocol v%s, newer than this daemon's v%s - "
            "reading known fields best-effort.", v, PROTOCOL_VERSION,
        )
        state["_warned_version"] = True

    state["connected"] = True
    state["stale"] = False
    state["last_seen_monotonic"] = now

    if t == "hello":
        new_uptime = msg.get("uptime_ms")
        prev_uptime = state.get("uptime_ms")
        rebooted = (
            state.get("board") is not None
            and isinstance(new_uptime, (int, float))
            and isinstance(prev_uptime, (int, float))
            and new_uptime < prev_uptime
        )
        if rebooted:
            state["reboot_count"] += 1
            log.warning(
                "ESP32 supervisor rebooted (uptime reset) - reset_reason=%s",
                msg.get("reset_reason"),
            )
        state["fw"] = msg.get("fw")
        state["board"] = msg.get("board")
        state["mac"] = msg.get("mac")
        state["reset_reason"] = msg.get("reset_reason")
        state["uptime_ms"] = new_uptime
        state["protocol_version"] = v
        caps = msg.get("caps")
        state["caps"] = caps if isinstance(caps, list) else []
        i2c = msg.get("i2c")  # firmware 0.3.0+; diagnostics only
        state["i2c"] = [a for a in i2c if isinstance(a, str)] if isinstance(i2c, list) else None
        state["last_hello_monotonic"] = now
    elif t == "hb":
        state["last_heartbeat_monotonic"] = now
        seq = msg.get("seq")
        if isinstance(seq, (int, float)):
            state["last_hb_seq"] = seq
        up = msg.get("uptime_ms")
        if isinstance(up, (int, float)):
            state["uptime_ms"] = up
    elif t == "sensors":
        readings = msg.get("readings")
        if isinstance(readings, dict):
            state["sensors"] = readings
            state["last_sensors_monotonic"] = now
    elif t in ("gnss", "gnss_sky"):
        # May hold a position: goes to the GNSS tracker only, never into
        # "sensors", the public export or a log line.
        state["gnss_inbox"] = (state["gnss_inbox"] + [msg])[-10:]
    elif t == "pong":
        pass  # reserved for a future latency/liveness check - not consumed yet
    elif t == "err":
        state["last_remote_error"] = msg.get("reason")
        log.debug("ESP32 supervisor reported a protocol error: %s", msg.get("reason"))
    # else: an unrecognized type from newer firmware - ignored per the
    # protocol's own extensibility contract (docs/ESP32-SUPERVISOR-
    # DESIGN.md), not treated as malformed.


def get_info_due(state: dict, now: float, last_sent, sent_count: int) -> bool:
    """Pure. True when another get_info should go out: no hello since
    this connection opened, and the retry interval since the last
    request has passed (last_sent None = never sent)."""
    if state.get("last_hello_monotonic") is not None:
        return False
    if last_sent is None:
        return True
    interval = GET_INFO_RETRY_S if sent_count < GET_INFO_FAST_ATTEMPTS else GET_INFO_SLOW_RETRY_S
    return now - last_sent >= interval


def check_staleness(state: dict, now: float) -> None:
    """Call every loop iteration regardless of whether a line was just
    read. A supervisor that stops sending heartbeats (crashed without
    resetting cleanly, or a comms fault) is 'stale' - still logically
    the last-known device, but its readings must no longer be presented
    as current."""
    if not state["connected"]:
        return
    last = state.get("last_heartbeat_monotonic")
    if last is None:
        return
    if now - last > HEARTBEAT_TIMEOUT_S and not state["stale"]:
        log.warning("No heartbeat from ESP32 supervisor in %.1fs - marking stale.", now - last)
        state["stale"] = True
    last_sensors = state.get("last_sensors_monotonic")
    if last_sensors is not None and now - last_sensors > SENSORS_TIMEOUT_S and not state["stale"]:
        log.warning("No sensor readings from ESP32 supervisor in %.1fs - marking stale.", now - last_sensors)
        state["stale"] = True


def dew_point_c(temp_c, humidity_pct):
    """Magnus formula (Sonntag 1990 constants, -45..60 degC, about 0.35 degC
    error). The one place dew point is computed; everything else reads the
    exported value. None if an input is missing or out of range."""
    for v in (temp_c, humidity_pct):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
    if not -45.0 <= temp_c <= 85.0 or not 1.0 <= humidity_pct <= 100.0:
        return None
    gamma = math.log(humidity_pct / 100.0) + 17.62 * temp_c / (243.12 + temp_c)
    return round(243.12 * gamma / (17.62 - gamma), 2)


def _enrich_bme280(sensors: dict) -> dict:
    """COPY of `sensors` with the derived dew point added to a good BME280
    reading. Never mutates the input."""
    reading = sensors.get("bme280")
    if not isinstance(reading, dict) or reading.get("ok") is not True:
        return sensors
    return {**sensors, "bme280": {
        **reading, "dew_point_c": dew_point_c(reading.get("temp_c"), reading.get("humidity_pct"))}}


def load_known_sensors(path: str = None) -> dict:
    """{capability: first_seen}. Missing or corrupt file -> nothing known yet."""
    try:
        with open(path or KNOWN_SENSORS_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if k in REMEMBERED_CAPABILITIES} if isinstance(data, dict) else {}


def remember_sensors(known: dict, caps: list, now_wall: float, path: str = None) -> dict:
    """Adds newly seen sensors to `known`, writing the file only when there
    is something new. A failed write costs nothing but the memory."""
    new = [c for c in REMEMBERED_CAPABILITIES if c in caps and c not in known]
    if not new:
        return known
    known = {**known, **{c: int(now_wall) for c in new}}
    path = path or KNOWN_SENSORS_FILE
    try:
        tmp_path = f"{path}.tmp.{os.getpid()}"
        with open(tmp_path, "w") as f:
            json.dump(known, f, indent=1, sort_keys=True)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except OSError as exc:
        log.warning("Could not save %s: %s", path, exc)
    return known


def _enrich_ds18b20_with_names(sensors: dict, ds18b20_roles: dict) -> dict:
    """Returns a COPY of `sensors` with each CURRENTLY-REPORTING ds18b20
    probe's configured friendly name and physical_index merged in
    ("name"/"physical_index", None if not set) - never mutates the
    input. Also adds a top-level "commissioned" map alongside "probes":
    {rom: {"name", "physical_index"}} for EVERY ROM this device has
    ever physically commissioned (piratebox_ds18b20_roles.py), whether
    or not it happens to be reporting THIS cycle - the only way a
    consumer can tell "an expected, known probe is currently missing"
    apart from "nothing was ever expected here" (a probe absent from
    `probes` simply isn't in `probes` at all, so this can't be derived
    from `probes` alone). `ds18b20_roles` is the {rom: {...}} mapping
    from piratebox_ds18b20_roles.load_roles(); None/empty means no
    probe has ever been commissioned yet - a normal, expected state
    during initial bring-up, never an error.

    2026-12-17: the firmware sends no ds18b20 block at all until it has
    found a probe since ITS boot. When probes are commissioned the block
    (bus_ok None = unknown) is supplied here anyway; otherwise a whole
    disconnected harness silently disappeared after any ESP32 restart."""
    ds18b20 = sensors.get("ds18b20")
    if ds18b20 is None and any(isinstance(r, dict) and r.get("commissioned")
                               for r in (ds18b20_roles or {}).values()):
        ds18b20 = {"bus_ok": None, "probes": {}}
    if not isinstance(ds18b20, dict):
        return sensors
    probes = ds18b20.get("probes")
    if not isinstance(probes, dict):
        return sensors

    roles = ds18b20_roles or {}
    new_probes = {}
    for rom, reading in probes.items():
        if not isinstance(reading, dict):
            new_probes[rom] = reading
            continue
        entry = dict(reading)
        role = roles.get(rom)
        entry["name"] = role["name"] if isinstance(role, dict) else None
        entry["physical_index"] = role.get("physical_index") if isinstance(role, dict) else None
        new_probes[rom] = entry

    commissioned = {
        rom: {"name": role.get("name"), "physical_index": role.get("physical_index")}
        for rom, role in roles.items()
        if isinstance(role, dict) and role.get("commissioned")
    }

    new_sensors = dict(sensors)
    new_sensors["ds18b20"] = dict(ds18b20)
    new_sensors["ds18b20"]["probes"] = new_probes
    new_sensors["ds18b20"]["commissioned"] = commissioned
    return new_sensors


def build_export(state: dict, now_wall: float, ds18b20_roles: dict = None, known_sensors: dict = None,
                 gnss: dict = None, clock: dict = None) -> dict:
    sensors = _enrich_ds18b20_with_names(_enrich_bme280(state.get("sensors", {})), ds18b20_roles)
    # `gnss` is the position-free block (piratebox_gnss.public_block). Shown
    # once a receiver has ever been seen, or while something unreadable
    # arrives on its port.
    if gnss is not None and ("gnss" in state.get("caps", []) or "gnss" in (known_sensors or {}) or gnss["state"] != "disconnected"):
        sensors = {**sensors, "gnss": gnss if clock is None else {**gnss, "clock": clock}}
    return {
        "generated_at": int(now_wall),
        "connected": bool(state["connected"]),
        "stale": bool(state["stale"]),
        "usb_unusable": bool(state.get("usb_unusable")) and not state["connected"],
        "fw_version": state.get("fw"),
        "protocol_version": state.get("protocol_version"),
        "board": state.get("board"),
        "mac": state.get("mac"),
        "reset_reason": state.get("reset_reason"),
        "uptime_ms": state.get("uptime_ms"),
        "reboot_count": state.get("reboot_count", 0),
        "capabilities": state.get("caps", []),
        "known_capabilities": sorted(known_sensors or {}),
        "i2c_devices": state.get("i2c"),
        "sensors": sensors,
        "malformed_lines": state.get("malformed_lines", 0),
    }


def publish_export(state: dict, last_publish: float, now: float, now_wall: float = None,
                    ds18b20_roles: dict = None, known_sensors: dict = None, tracker=None, trips=None, satellite_time=None) -> float:
    """Coalesced write, same throttle pattern as piratebox_oled_daemon.
    publish_sensors_export(). `now` is monotonic (throttle bookkeeping),
    `now_wall` is wall-clock for the generated_at field (defaults to
    time.time(), injectable for tests)."""
    if now - last_publish < EXPORT_PUBLISH_INTERVAL_S:
        return last_publish
    if now_wall is None:
        now_wall = time.time()

    link_ok = state["connected"] and not state["stale"]
    export = build_export(state, now_wall, ds18b20_roles, known_sensors,
                          tracker.public(now, link_ok) if tracker is not None else None,
                          satellite_time.public(now, link_ok) if satellite_time is not None else None)
    try:
        os.makedirs(EXPORT_DIR, exist_ok=True)
        tmp_path = f"{EXPORT_FILE}.tmp.{os.getpid()}"
        with open(tmp_path, "w") as f:
            json.dump(export, f)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, EXPORT_FILE)
        if tracker is not None:
            gnss_module.write_private(EXPORT_DIR, tracker.private(now, now_wall, link_ok, trips.view() if trips is not None else None),
                                      trips.log_json() if trips is not None else None)
    except OSError:
        pass  # optional export - never worth crashing the daemon over

    return now


# --- Main loop ---------------------------------------------------------

def disconnected_idle_s(now: float, next_reconnect_attempt: float) -> float:
    """How long the main loop waits when no port is open. Connected, the
    loop is paced by ser.readline()'s timeout; disconnected, nothing blocks,
    so without this wait the loop spun at 100% of a CPU core for as long as
    the supervisor was unplugged (found 2026-12-13, supervisor intentionally
    disconnected). Waits until the next reconnect attempt, but never longer
    than one read timeout, so export publishing and DS18B20 name requests
    keep the same cadence as when connected."""
    return max(0.0, min(next_reconnect_attempt - now, SERIAL_READ_TIMEOUT_S))


def read_boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return None


def run() -> None:
    if serial is None:
        log.error("pyserial is not importable - this daemon cannot function. "
                   "Exiting cleanly (systemd Restart= will retry).")
        sys.exit(1)

    state = fresh_state()
    ser = None
    current_path = None
    last_export_publish = 0.0
    next_reconnect_attempt = 0.0
    backoff = RECONNECT_POLL_S
    info_last_sent = None
    info_sent_count = 0

    # DS18B20 probe naming (2026-09-07) - see piratebox_ds18b20_roles.py's
    # own header for the full request/apply design. Loaded once here;
    # check_name_request() below re-reads only when the request file's
    # mtime actually changes, so this costs one cheap stat() per loop
    # iteration the rest of the time.
    ds18b20_roles = ds18b20_roles_module.load_roles() if ds18b20_roles_module is not None else {}
    ds18b20_role_markers = {}
    known_sensors = load_known_sensors()
    tracker = gnss_module.Tracker(int(time.time())) if gnss_module is not None else None

    # Timekeeping (docs/TIMEKEEPING.md): measures satellite time against the
    # system clock and offers it to chronyd. Never sets the clock itself.
    satellite_time, line_timer = None, None
    if clock_module is not None:
        satellite_time = clock_module.SatelliteTime(verified=clock_module.last_verified())

    trips, trips_error = None, None
    if tracker is not None and trip_module is not None:
        try:
            trips = trip_module.Computer(read_boot_id(), time.monotonic(), time.time())
        except Exception as exc:  # noqa: BLE001 - never worth the sensors
            log.warning("Voyage Computer not available: %s", exc)

    bridge_watch = BridgeWatch()
    log.info("ESP32 supervisor daemon starting.")
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(True))

    while not stopping:
        now = time.monotonic()

        if ser is None:
            if now >= next_reconnect_attempt:
                path = find_device_path()
                state["usb_unusable"] = bridge_watch.check(now, path)
                if path:
                    try:
                        # exclusive=True: an advisory lock shared with the mesh
                        # daemon, so neither can open a port the other holds.
                        ser = serial.Serial(path, BAUD, timeout=SERIAL_READ_TIMEOUT_S, exclusive=True)
                        current_path = path
                        state = fresh_state()
                        line_timer = clock_module.LineTimer(BAUD) if clock_module is not None else None
                        log.info("Connected to ESP32 supervisor at %s.", path)
                        # A fresh connection knows nothing yet - ask
                        # right away (below, via get_info_due) rather
                        # than waiting for the firmware's own boot-time
                        # hello, which we may have missed if the ESP32
                        # was already running before this daemon
                        # started/restarted. Repeated until a hello
                        # arrives - see GET_INFO_RETRY_S.
                        info_last_sent = None
                        info_sent_count = 0
                        backoff = RECONNECT_POLL_S
                    except (OSError, serial.SerialException) as exc:
                        log.warning("Failed to open %s: %s", path, exc)
                        ser = None
                if ser is None:
                    backoff = min(backoff * 1.5, RECONNECT_MAX_BACKOFF_S)
                    next_reconnect_attempt = now + backoff
        else:
            if current_path and not os.path.exists(current_path):
                log.warning("Serial device %s disappeared - disconnecting.", current_path)
                try:
                    ser.close()
                except Exception:  # noqa: BLE001
                    pass
                ser = None
                current_path = None
                state["connected"] = False
                next_reconnect_attempt = now
            else:
                try:
                    raw = ser.readline()
                except (OSError, serial.SerialException) as exc:
                    log.warning("Serial error (%s) - disconnecting.", exc)
                    try:
                        ser.close()
                    except Exception:  # noqa: BLE001
                        pass
                    ser = None
                    current_path = None
                    state["connected"] = False
                    next_reconnect_attempt = now
                else:
                    if raw:
                        arrived, wall = time.monotonic(), time.time()
                        built = line_timer.built(len(raw), arrived) if line_timer is not None else None
                        queued = len(state["gnss_inbox"])
                        handle_line(state, raw, now)
                        if satellite_time is not None and len(state["gnss_inbox"]) > queued and state["gnss_inbox"][-1]["t"] == "gnss":
                            satellite_time.message(state["gnss_inbox"][-1], built, wall, arrived)

        if ser is not None and get_info_due(state, now, info_last_sent, info_sent_count):
            try:
                ser.write(json.dumps({"v": PROTOCOL_VERSION, "t": "get_info"}).encode("utf-8") + b"\n")
            except (OSError, serial.SerialException) as exc:
                log.warning("get_info write failed (%s) - will retry.", exc)
            else:
                if info_sent_count > 0:
                    log.info("No hello yet - get_info resent (attempt %d).", info_sent_count + 1)
            info_last_sent = now
            info_sent_count += 1

        check_staleness(state, now)
        inbox, state["gnss_inbox"] = state["gnss_inbox"], []
        steps = []
        if inbox and tracker is not None and not state["stale"]:
            tracker.climate(state["sensors"].get("bme280"), state["last_sensors_monotonic"])
        for msg in inbox if tracker is not None else ():
            if msg["t"] == "gnss":
                steps.append(tracker.message(msg, now, time.time()))
            else:
                tracker.sky_message(msg, now)
        if ds18b20_roles_module is not None:
            ds18b20_roles = ds18b20_roles_module.check_name_request(ds18b20_roles, ds18b20_role_markers, log)
        known_sensors = remember_sensors(known_sensors, state["caps"], time.time())
        if trips is not None:
            live = state["connected"] and not state["stale"]
            try:
                if trips.tick(now, time.time(), steps, state["sensors"].get("bme280") if live else None):
                    last_export_publish = 0.0      # the operator is waiting for the answer
            except Exception as exc:  # noqa: BLE001 - never worth the sensors
                if repr(exc) != trips_error:
                    trips_error = repr(exc)
                    log.warning("Voyage Computer: %s", trips_error)
        last_export_publish = publish_export(state, last_export_publish, now, ds18b20_roles=ds18b20_roles,
                                             known_sensors=known_sensors, tracker=tracker, trips=trips, satellite_time=satellite_time)

        if ser is None:
            time.sleep(disconnected_idle_s(time.monotonic(), next_reconnect_attempt))

    if trips is not None:
        trips.save(time.monotonic(), time.time())
    if ser is not None:
        ser.close()
    log.info("ESP32 supervisor daemon stopped.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    run()
