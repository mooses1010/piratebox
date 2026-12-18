#!/usr/bin/env python3
"""PirateBox timekeeping helpers (docs/TIMEKEEPING.md).

Nothing in this file ever sets the clock. chronyd is the only program that
does. This file has two jobs:

  SatelliteTime   used by the ESP32 supervisor, which owns the serial link.
                  Works out how far the system clock is from satellite time
                  and, when the measurement is good, hands it to chronyd.
  --status        run by piratebox_status_helper.sh every 30 s. Prints what
                  currently keeps the clock, the RTC's health and the last
                  recorded synchronizations, as one line of JSON.
  --mark-boot     run once just before chronyd starts. Notes the time the RTC
                  gave at power-on, so its error can be told after the first
                  synchronization.

No position, speed or satellite direction is read or written here.
"""
import calendar
import collections
import ctypes
import json
import os
import re
import socket
import statistics
import struct
import subprocess
import sys
import time

CHRONY_SOCKET = "/run/chrony.gnss.sock"
STATUS_FILE = "/run/piratebox/status.json"
BOOT_FILE = "/run/piratebox/clock-boot.json"          # this boot only (RAM)
STATE_FILE = "/var/lib/piratebox-clock/state.json"    # survives power-off
TIMESYNCD_FLAG = "/run/systemd/timesync/synchronized"
RTC = "/sys/class/rtc/rtc0"

# A receiver whose week counter rolled over is 19.6 years behind; one without
# a date starts in 1980. Either falls outside this window.
EARLIEST = calendar.timegm((2026, 12, 1, 0, 0, 0))
LATEST = calendar.timegm((2046, 1, 1, 0, 0, 0))


# --- kernel clock state ------------------------------------------------

class _Timex(ctypes.Structure):
    _fields_ = [("modes", ctypes.c_uint), ("offset", ctypes.c_long), ("freq", ctypes.c_long),
                ("maxerror", ctypes.c_long), ("esterror", ctypes.c_long), ("status", ctypes.c_int),
                ("constant", ctypes.c_long), ("precision", ctypes.c_long), ("tolerance", ctypes.c_long),
                ("time", ctypes.c_long * 2), ("tick", ctypes.c_long), ("pps", ctypes.c_long * 8), ("rest", ctypes.c_int * 20)]


STA_UNSYNC = 0x0040


def kernel_synchronized():
    """True while the kernel considers its clock synchronized (it gives up by
    itself about 9 hours after the last correction). None if unreadable.
    Reading needs no privilege and changes nothing (modes = 0)."""
    tx = _Timex()
    try:
        if ctypes.CDLL(None, use_errno=True).adjtimex(ctypes.byref(tx)) < 0:
            return None
    except (OSError, AttributeError):
        return None
    return not tx.status & STA_UNSYNC


# --- satellite time ----------------------------------------------------

def parse_utc(text):
    """Unix time of "2026-12-18T04:29:47Z", or None. A leap second (:60) is
    left out on purpose: the next second is unambiguous again."""
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)Z", text) if isinstance(text, str) else None
    if not m:
        return None
    y, mo, d, h, mi, s = map(int, m.groups())
    if not (1 <= mo <= 12 and 1 <= d <= calendar.monthrange(y, mo)[1] and h < 24 and mi < 60 and s < 60):
        return None
    return calendar.timegm((y, mo, d, h, mi, s))


def _ms(v, hi):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= hi else None


def satellite_second(msg):
    """(unix time when the ESP32 built this message, None) or (None, why not).

    The pulse (PPS) marks the start of a second to within a microsecond, at the
    ESP32. The sentence naming that second follows up to a second later. So the
    time is the named second plus the age of the latest pulse, plus one if that
    pulse came after the sentence. The age has a resolution of 1 ms."""
    if msg.get("state") != "fix" or msg.get("utc_ok") is not True:
        return None, "searching"
    pps = msg.get("pps") if isinstance(msg.get("pps"), dict) else {}
    age, gap = _ms(pps.get("age_ms"), 1100), _ms(pps.get("int_us"), 2e6)
    if pps.get("noisy") is True or age is None or gap is None or abs(gap - 1_000_000) > 1000:
        return None, "no_pulse"
    named, since = parse_utc(msg.get("utc")), _ms(msg.get("utc_age_ms"), 1500)
    if named is None or since is None:
        return None, "no_time"
    if not EARLIEST <= named < LATEST:
        return None, "bad_date"
    # Pulse and sentence nearly together: cannot tell which second it names.
    if abs(since - age) < 15 or since - age > 1000:
        return None, "unclear"
    return named + (1 if since > age else 0) + age / 1000.0, None


class LineTimer:
    """When did the ESP32 build a line? It queues the lines of one round at
    once and the wire carries 11520 bytes a second, so a line arrives later
    the longer it is and the more went out just before it. Walking back over
    lines that followed each other without a gap gives the start of the round."""
    GAP_S = 0.005

    def __init__(self, baud=115200):
        self.byte_s = 10.0 / baud
        self._end = self._start = None

    def built(self, length, arrived):
        """`length` with the newline, `arrived` just after the last byte."""
        start = arrived - length * self.byte_s
        if self._end is not None and -0.5 < start - self._end <= self.GAP_S:
            start = min(start, self._start)
        self._start, self._end = start, arrived
        return start


class SatelliteTime:
    """Measures satellite time minus system time, decides whether the result
    may steer the clock, and passes it to chronyd.

    Held back, never passed on: no fix, no clean pulse, implausible date,
    measurements that do not agree with each other, and - once the clock was
    known good in this boot - anything further off than the clock could have
    drifted since. A wrong receiver can therefore not drag a good clock away;
    while the network is there, chronyd also outvotes it."""
    KEEP, NEED = 8, 5
    SPREAD_S = 0.060
    # Transmission, USB and scheduling delays vary; see docs/TIMEKEEPING.md.
    FLOOR_S = 0.025
    DRIFT = 50e-6
    MARGIN_S = 1.0
    FRESH_S = 8.0
    JUMP_S = 0.2

    def __init__(self, path=CHRONY_SOCKET, verified=None, synced=kernel_synchronized):
        self.path, self._synced = path, synced
        self.verified = verified            # monotonic time the clock was last known good
        self.state, self.offset, self.uncertainty, self.at = "no_receiver", None, None, None
        self.feeding = False
        self._samples = collections.deque(maxlen=self.KEEP)
        self._skew = None

    def message(self, msg, built, wall, mono):
        """`built`: monotonic time the ESP32 built it. `wall`, `mono`: read together now."""
        self.at = mono
        skew = wall - mono
        if self._skew is not None and abs(skew - self._skew) > self.JUMP_S:
            self._samples.clear()           # the system clock was just stepped
        self._skew = skew
        if self._synced():
            self.verified = mono
        sat, why = satellite_second(msg)
        if sat is None:
            if why != "unclear":
                self._samples.clear()
                self.offset = self.uncertainty = None
                self.state, self.feeding = why, False
            return
        system = built + skew
        self._samples.append(sat - system)
        self.offset = statistics.median(self._samples)
        spread = max(abs(x - self.offset) for x in self._samples)
        self.uncertainty = max(self.FLOOR_S, spread)
        if len(self._samples) < self.NEED or sorted(abs(x - self.offset) for x in self._samples)[self.NEED - 1] > self.SPREAD_S:
            self.state, self.feeding = "settling", False
        elif self.verified is not None and abs(self.offset) > self.MARGIN_S + (mono - self.verified) * self.DRIFT:
            self.state, self.feeding = "disagrees", False
        else:
            self.state = "good"
            self.feeding = abs(sat - system - self.offset) <= self.SPREAD_S and self._send(system, sat - system)

    def _send(self, system, offset):
        """One sample in the format of chrony's refclock_sock.c."""
        sec = int(system // 1)
        packet = struct.pack("@qqdiiii", sec, int((system - sec) * 1e6), offset, 0, 0, 0, 0x534F434B)
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.setblocking(False)
                s.sendto(packet, self.path)
            return True
        except OSError:                     # chronyd not installed, or restarting
            return False

    def public(self, mono, connected):
        """Position-free block for the supervisor's public export."""
        if not connected or self.at is None or mono - self.at > self.FRESH_S:
            return {"state": "no_receiver", "offset_ms": None, "uncertainty_ms": None, "feeding": False}
        known = self.offset is not None
        return {"state": self.state, "feeding": self.feeding,
                "offset_ms": round(self.offset * 1000, 1) if known else None,
                "uncertainty_ms": round(self.uncertainty * 1000, 1) if known else None}


def last_verified(path=STATUS_FILE):
    """Monotonic time this clock was last known good, from the status file (it
    lives in RAM, so it is always about this boot). For a supervisor that has
    just been restarted."""
    try:
        with open(path) as f:
            v = json.load(f)["time_source"]["clock"]["verified_at_uptime"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return float(v) if isinstance(v, (int, float)) and 0 <= v <= time.monotonic() else None


# --- status ------------------------------------------------------------

def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _load(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path, data):
    tmp = f"{path}.tmp.{os.getpid()}"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        pass


def _run(*cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=4)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def chronyc(command):
    return _run("chronyc", "-n", "-c", "-h", "127.0.0.1", command)


def _num(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def parse_sources(text):
    """chronyc's source list as dicts. `offset_s`: source time minus system time."""
    out = []
    for line in (text or "").splitlines():
        f = line.split(",")
        if len(f) < 10 or f[0] not in "^=#" or not f[0]:
            continue
        reach, last = int(f[5], 8) if re.fullmatch(r"[0-7]+", f[5]) else 0, _num(f[6])
        poll = _num(f[4]) or 0
        heard = reach > 0 and last is not None and last < 4.5 * 2 ** poll + 10
        sample = _num(f[7])                 # system minus source, after corrections made since
        out.append({"kind": "satellite" if f[0] == "#" else "network", "name": f[2],
                    "use": {"*": "selected", "+": "combined", "-": "standby", "x": "rejected", "~": "unstable"}.get(f[1], "unusable"),
                    "reachable": heard, "last_s": int(last) if reach and last is not None else None,
                    "offset_ms": round(-sample * 1000, 3) if reach and sample is not None else None,
                    "error_ms": round((_num(f[9]) or 0) * 1000, 3) if reach else None})
    return out


def parse_tracking(text):
    f = (text or "").strip().split(",")
    if len(f) < 14:
        return None
    n = [_num(x) for x in f[3:13]]
    if None in n or f[0] == "00000000" or n[0] <= 0:
        return {"ever": False}
    # offset: what is still to be added to the system clock. freq: above 0, the
    # crystal runs fast.
    return {"ever": True, "kind": "satellite" if f[1] == "GNSS" else "network", "ref_time": n[0],
            "offset_ms": round(n[1] * 1000, 3), "freq_ppm": round(n[4], 3), "skew_ppm": round(n[6], 3),
            "error_ms": round((n[7] / 2 + n[8]) * 1000, 1), "leap": f[13]}


def service_state():
    """(service, sources, tracking) of whichever time service is running."""
    tracking = parse_tracking(chronyc("tracking"))
    if tracking is not None:
        sources = parse_sources(chronyc("sources"))
        for s in sources:                   # chronyd compares with the time it is steering towards
            if s["offset_ms"] is not None:
                s["offset_ms"] = round(s["offset_ms"] + (tracking.get("offset_ms") or 0), 3)
        return "chrony", sources, tracking
    try:
        at = os.stat(TIMESYNCD_FLAG).st_mtime
    except OSError:
        return (None if _run("pidof", "systemd-timesyncd") is None else "timesyncd"), [], {"ever": False}
    return "timesyncd", [], {"ever": True, "kind": "network", "ref_time": at, "offset_ms": None,
                             "freq_ppm": None, "skew_ppm": None, "error_ms": None, "leap": None}


def decide(service, sources, tracking, kernel_ok, rtc_ok):
    """What keeps the clock now:
      network / satellite   synchronized to it
      holdover              was synchronized since power-on, now coasting
      rtc                   never synchronized since power-on; the RTC set it
      unsynchronized        none of these"""
    if service == "timesyncd":
        if tracking["ever"]:
            return "network" if kernel_ok is not False else "holdover"
    elif any(s["use"] == "selected" and s["reachable"] for s in sources) and tracking["ever"]:
        return next(s["kind"] for s in sources if s["use"] == "selected")
    if tracking["ever"]:
        return "holdover"
    return "rtc" if rtc_ok else "unsynchronized"


def measure_rtc(path=RTC, now=time.time, sleep=time.sleep):
    """RTC minus system time in seconds, found by watching the RTC's second
    change (it can only be read in whole seconds). Good to about 10 ms, takes
    up to 1.1 s. None if the RTC does not tick or cannot be read."""
    first = _read(path + "/since_epoch")
    if first is None or not first.isdigit():
        return None
    before = now()
    for _ in range(150):
        sleep(0.008)
        t0 = now()
        value = _read(path + "/since_epoch")
        if value is None or not value.isdigit():
            return None
        if value != first:
            # A busy or stepped clock would make this meaningless.
            return int(value) - (before + now()) / 2 if 0 <= now() - before < 0.1 else None
        before = t0
    return None


def boot_id():
    return _read("/proc/sys/kernel/random/boot_id")


def mark_boot(path=BOOT_FILE):
    """Wall clock against the kernel's uncorrected counter, before any
    correction. Kept as is when chronyd is restarted later in the same boot."""
    if _load(path).get("boot") == boot_id() or kernel_synchronized():
        return
    try:
        os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    except OSError:
        return
    _save(path, {"boot": boot_id(), "start": time.time() - time.clock_gettime(time.CLOCK_MONOTONIC_RAW)})


def power_flag(log):
    """The RTC chip latches a flag when its oscillator stopped, or it lost main
    power in a way that might have stopped it. The driver clears it at boot
    and says "SET TIME!". None: this boot's log no longer reaches back."""
    lines = [x for x in (log or "").splitlines() if "rtc-ds1307" in x]
    if not any("registered as rtc" in x for x in lines):
        return None
    return any("SET TIME" in x or "oscillator failed" in x.lower() for x in lines)


BOOTS_KEPT = 12
SAVE_EVERY_S = 6 * 3600
RTC_EVERY_S = 900


def status(boot_path=BOOT_FILE, state_path=STATE_FILE):
    wall, up = time.time(), time.monotonic()
    raw = time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
    boot, live, saved = boot_id(), _load(boot_path), _load(state_path)
    if live.get("boot") != boot:
        live = {"boot": boot}
    service, sources, tracking = service_state()
    kernel_ok = kernel_synchronized()
    dirty = False

    present = os.path.isdir(RTC)
    rtc_time = _read(RTC + "/since_epoch") if present else None
    rtc_time = int(rtc_time) if rtc_time and rtc_time.isdigit() else None
    plausible = rtc_time is not None and EARLIEST <= rtc_time < LATEST
    set_clock = _read(RTC + "/hctosys") == "1"
    source = decide(service, sources, tracking, kernel_ok, plausible and set_clock)

    boots = [b for b in saved.get("boots", []) if isinstance(b, dict)][-BOOTS_KEPT:]
    mine = next((b for b in boots if b.get("id") == (boot or "")[:8]), None)
    if present and mine is None and "flag" not in live:
        live["flag"] = power_flag(_run("dmesg"))
    if present and mine is None:
        # "t": corrected below once the clock has been verified.
        mine = {"id": (boot or "")[:8], "t": int(wall), "flag": live.get("flag"), "error_s": None}
        boots, dirty = (boots + [mine])[-BOOTS_KEPT:], True

    if source in ("network", "satellite"):
        live["verified"] = round(up, 1)
        live[source] = int(tracking["ref_time"] if source == tracking.get("kind") else wall)
        # The RTC's error at power-on: how far the clock has been moved since,
        # once the correction is complete. The kernel reads the RTC in whole
        # seconds, so half a second is the best this can tell.
        settled = service == "timesyncd" or abs(tracking.get("offset_ms") or 0) < 50
        if mine and mine.get("error_s") is None and isinstance(live.get("start"), (int, float)) and settled and raw < 7200:
            mine["error_s"], mine["t"] = round(live["start"] - (wall - raw), 1), int(wall)
            dirty = True

    if rtc_time is not None and (not isinstance(live.get("rtc_at"), (int, float)) or up - live["rtc_at"] >= RTC_EVERY_S or live.get("rtc_ms") is None):
        diff = measure_rtc()
        live["rtc_ms"], live["rtc_at"] = None if diff is None else round(diff * 1000), round(up, 1)

    last = {k: max((v for v in (live.get(k), (saved.get("last") or {}).get(k)) if isinstance(v, int) and v <= wall + 60), default=None)
            for k in ("network", "satellite")}
    old = saved.get("last") or {}
    if any(v is not None and (old.get(k) is None or v - old[k] >= SAVE_EVERY_S) for k, v in last.items()):
        dirty = True
    if dirty:
        _save(state_path, {"last": last, "boots": boots})
    _save(boot_path, live)

    flags, errors = [b.get("flag") for b in boots if b.get("flag") is not None], [b["error_s"] for b in boots if b.get("error_s") is not None]
    diff = live.get("rtc_ms")
    if not present:
        health = "absent"
    elif not plausible or diff is None and rtc_time is not None and abs(rtc_time - wall) > 5:
        health = "wrong"
    elif diff is not None and abs(diff) > 2000:
        health = "wrong" if source in ("network", "satellite") else "differs"
    elif diff is None:
        health = "unknown"
    elif errors and abs(errors[-1]) > 5:
        health = "poor"            # runs now, but did not keep time while switched off
    elif any(flags):
        health = "watch"
    else:
        health = "good"
    return {
        "service": service, "source": source, "synchronized": source in ("network", "satellite"),
        "verified_at_uptime": live.get("verified"),
        "since_verified_s": None if live.get("verified") is None else round(up - live["verified"]),
        "offset_ms": tracking.get("offset_ms"), "error_ms": tracking.get("error_ms"),
        "freq_ppm": tracking.get("freq_ppm"), "leap": tracking.get("leap"),
        "sources": sources, "last_sync": last,
        "conflict": any(s["use"] == "rejected" for s in sources),
        "rtc": {"present": present, "time": rtc_time, "minus_system_ms": diff,
                "measured_s_ago": None if live.get("rtc_at") is None else round(up - live["rtc_at"]),
                "set_clock_at_boot": set_clock, "health": health,
                "flag_this_boot": mine.get("flag") if mine else None, "flagged_boots": sum(flags), "boots": len(flags),
                "boot_error_s": mine.get("error_s") if mine else None, "worst_boot_error_s": max(errors, key=abs, default=None),
                "boot_errors": len(errors)},
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--mark-boot"]:
        mark_boot()
    elif sys.argv[1:] == ["--status"]:
        print(json.dumps(status()))
    else:
        sys.exit(__doc__)
