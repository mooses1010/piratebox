#!/usr/bin/env python3
"""The touch panel -> clean taps. docs/TOUCH-PANEL.md.

  panel=mpr121   twelve keys on one I2C board (piratebox_mpr121.py); intended
  panel=ttp223   five single modules on five GPIO inputs; the alternative

This program does one thing: it watches the keys, throws away everything that
is not one deliberate tap on one of them, and passes the number of that key on.
What a tap means is decided by the LCD program (piratebox_lcd_ui.py). Nothing
here can run a command, change a setting or write anything but its own report.

OFF BY DEFAULT: piratebox-touch.service is not enabled, /etc/piratebox/touch.conf
says approved=no, and the admin page's switch is off.

  piratebox_touch.py find --wired     where is the keypad? Reads only
  piratebox_touch.py watch --wired    show every key live; passes nothing on
  piratebox_touch.py test --wired     guided check of every key and its neighbours;
                                      for the keypad also measures its thresholds
  piratebox_touch.py check            is the hardware file valid?
  piratebox_touch.py daemon           used by systemd
"""
import argparse
import collections
import json
import logging
import os
import queue
import re
import select
import signal
import socket
import sys
import time

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:      # the service runs isolated (-I)
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))

log = logging.getLogger("piratebox-touch")
PINS = (13, 19, 26, 16, 20)         # button 1 (top) to 5; physical pins 33 35 37 36 38. Not a setting.
HARDWARE = "/etc/piratebox/touch.conf"
SETTINGS = "/var/www/html/data/touch.json"
STATE = "/run/piratebox-touch/state.json"
LCD_SOCKET = "/run/piratebox-lcd/touch.sock"
OLED_SOCKET = "/run/piratebox-sensors/touch.sock"
LOCK_FILE = "/var/lib/piratebox-panel/lock.json"
UNLOCK = "514253"

# --- The twelve keys: numbered by row from the top left, like a telephone ----------
# number: (name for settings and code, words on the label, one character for the OLED)
KEYS = {1: ("back", "BACK", "↩"), 2: ("up", "UP", "▲"), 3: ("menu", "MENU", "≡"),
        4: ("left", "LEFT", "◀"), 5: ("ok", "OK", "●"), 6: ("right", "RIGHT", "▶"),
        7: ("no", "NO", "✗"), 8: ("down", "DOWN", "▼"), 9: ("yes", "YES", "✓"),
        10: ("key10", "", "♥"), 11: ("key11", "", "☀"), 12: ("key12", "", "L")}
# What the three keys of the last row can be. The label on the lid follows.
CHOICES = {"talk": "TALK", "display": "DISPLAY", "lock": "LOCK", "shows": "SHOWS", "trips": "TRIPS", "power": "POWER", "weather": "WEATHER", "mesh": "MESH", "time": "TIME", "none": ""}
CHOSEN = {"key10": "talk", "key11": "display", "key12": "lock"}
UNLOCK12 = "1 12 3 10 6 4"                  # corner to corner, then right and left
OLED_KEY = {2: 1, 4: 1, 5: 2, 6: 3, 8: 3, 1: 4, 3: 5}     # for the OLED's own pages, which know five buttons


def far(a, b):
    """Not the same key and no neighbour, not even diagonally."""
    (ra, ca), (rb, cb) = divmod(a - 1, 3), divmod(b - 1, 3)
    return max(abs(ra - rb), abs(ca - cb)) >= 2


def good_unlock12(code):
    """5-8 taps on at least four different keys, every one far from the last."""
    if not isinstance(code, str) or re.fullmatch(r"(1[0-2]|[1-9])( (1[0-2]|[1-9])){4,7}", code) is None:
        return False
    keys = [int(k) for k in code.split(" ")]
    return len(set(keys)) >= 4 and all(far(a, b) for a, b in zip(keys, keys[1:]))


def thresholds(v):
    """'' (not measured yet), one number for all, or twelve by electrode 0-11 -> twelve, or None."""
    if not isinstance(v, str) or re.fullmatch(r"(\d{1,2}( \d{1,2}){11}|\d{1,2})?", v) is None:
        return None
    n = [int(x) for x in v.split()] or [8]
    return (n * 12)[:12] if all(3 <= x <= 60 for x in n) else None


# --- Settings (admin page), shared with the LCD program ---------------------------

NUMBERS = {                         # name: (default, least, most)
    "timeout": (30, 10, 600),       # seconds without a touch until the pages rotate again
    "min_ms": (40, 20, 200), "max_ms": (1200, 400, 3000), "gap_ms": (120, 50, 500),
    "lock_after": (0, 0, 240),      # minutes without a touch until the controls lock; 0 = never
}
SWITCHES = {"enabled": False, "reply": True, "play": True, "trips": True, "off": True, "night_wake": True, "hints": True}


def good_unlock(code):
    """4-8 taps, never the same or a neighbouring button twice in a row (a wipe,
    a drop running down or a finger on two buttons cannot produce that), and at
    least three different buttons."""
    return (isinstance(code, str) and re.fullmatch(r"[1-5]{4,8}", code) is not None and len(set(code)) >= 3
            and all(abs(int(a) - int(b)) >= 2 for a, b in zip(code, code[1:])))


def settings(raw):
    """The admin page's file, every value checked again; odd values become the default."""
    raw = raw if isinstance(raw, dict) else {}
    s = {k: raw[k] if isinstance(raw.get(k), bool) else v for k, v in SWITCHES.items()}
    for k, (default, least, most) in NUMBERS.items():
        v = raw.get(k)
        s[k] = v if isinstance(v, int) and not isinstance(v, bool) and least <= v <= most else default
    s["unlock"] = raw["unlock"] if good_unlock(raw.get("unlock")) else UNLOCK
    s["unlock12"] = raw["unlock12"] if good_unlock12(raw.get("unlock12")) else UNLOCK12
    s["thresholds"] = raw["thresholds"] if thresholds(raw.get("thresholds")) else ""
    for k, default in CHOSEN.items():
        s[k] = raw[k] if isinstance(raw.get(k), str) and raw[k] in CHOICES else default
    return s


def read_json(path, limit=65536):
    try:
        with open(path, "rb") as f:
            d = json.loads(f.read(limit))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def write_json(path, data, mode=0o644):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


class Hardware:
    """/etc/piratebox/touch.conf, owned by root. The GPIO pins are fixed in the program."""

    def __init__(self, text):
        v = {"approved": "no", "order": "normal", "panel": None, "bus": "7", "address": "0x5a", "electrodes": ""}
        for line in text.splitlines():
            line = line.split("#")[0].strip()
            if not line:
                continue
            k, eq, val = (p.strip() for p in line.partition("="))
            if not eq or k not in v:
                raise ValueError(f"touch.conf: cannot use '{line}'")
            v[k] = val
        if v["approved"] not in ("yes", "no") or v["order"] not in ("normal", "reversed"):
            raise ValueError("touch.conf: approved is yes or no, order is normal or reversed")
        self.approved, self.order = v["approved"] == "yes", v["order"]
        # A file from before the keypad that says approved=yes was about the five modules.
        self.panel = v["panel"] or ("ttp223" if self.approved else "mpr121")
        if self.panel not in ("mpr121", "ttp223"):
            raise ValueError("touch.conf: panel is mpr121 or ttp223")
        self.keys = 12 if self.panel == "mpr121" else 5
        self.pins = PINS if self.order == "normal" else PINS[::-1]
        if v["bus"] not in ("7", "1"):
            raise ValueError("touch.conf: bus is 7 (the LCD's) or 1 (OLED, clock and battery monitor)")
        self.bus = int(v["bus"])
        try:
            self.address = int(v["address"], 16)
        except ValueError:
            self.address = 0
        if not 0x5A <= self.address <= 0x5D:
            raise ValueError("touch.conf: the address is 0x5a, 0x5b, 0x5c or 0x5d")
        e = v["electrodes"].split() or ["3", "7", "11", "2", "6", "10", "1", "5", "9", "0", "4", "8"]
        if sorted(e, key=lambda x: x.zfill(2)) != [str(i) for i in range(12)]:
            raise ValueError("touch.conf: electrodes are the numbers 0 to 11, each once, row by row from the top left")
        self.electrodes = tuple(int(x) for x in e)[::1 if self.order == "normal" else -1]

    def device(self):
        return f"/dev/i2c-{self.bus}" if self.panel == "mpr121" else "/dev/gpiochip0"


def read_hardware(path=None):
    try:
        with open(path or HARDWARE) as f:
            return Hardware(f.read())
    except FileNotFoundError:
        return Hardware("")


# --- The filter --------------------------------------------------------------------

class Filter:
    """Raw level changes in, taps and refusals out. Pure: the caller's clock only.

    A tap is one button, alone, pressed and let go again within the allowed
    time, after a short silence. It is reported when the finger leaves. With any
    doubt nothing is reported but the reason."""
    RISE_S, FALL_S = 0.015, 0.030        # a level counts once it has held this long
    SETTLE_S = 3.0                       # after the start: the modules calibrate themselves
    QUIET_S = 1.0                        # a line must be low this long before it (again) counts
    STUCK_S = 8.0
    NOISE_EDGES = 14                     # changes of one line within a second
    AFTER_REFUSAL_S = 0.3
    UNSETTLED = (6, 10.0, 5.0)           # this many refusals in so many seconds: pause so long

    def __init__(self, now, opts=None, keys=5):
        self.configure(opts or settings(None))
        self.keys = keys
        self.raw, self.raw_at = [0] * keys, [now] * keys
        self.level = [0] * keys
        self.out = ["starting"] * keys   # why a line does not count, or None
        self.edges = [collections.deque(maxlen=self.NOISE_EDGES) for _ in range(keys)]
        self.started = now
        self.group, self.group_at, self.spoiled = set(), now, None
        self.free_at = now               # no tap may begin before this
        self.refusals = collections.deque(maxlen=self.UNSETTLED[0])
        self.paused_until = now

    def configure(self, opts):
        self.min_s, self.max_s, self.gap_s = opts["min_ms"] / 1000, opts["max_ms"] / 1000, opts["gap_ms"] / 1000

    def edge(self, i, level, t):
        if level == self.raw[i]:
            return []
        events = self.tick(t)            # what was due before this change
        self.raw[i], self.raw_at[i] = level, t
        e = self.edges[i]
        e.append(t)
        if len(e) == self.NOISE_EDGES and e[-1] - e[0] < 1.0 and self.out[i] != "noisy":
            events += self._take_out(i, "noisy", t)
        return events

    def _take_out(self, i, why, t):
        self.out[i] = why
        if i in self.group:
            self.spoiled = why
        return self._settle_group(t)

    def bar(self, i, why, t):
        """This key cannot be judged now. It stays out until it was quiet for a while after the last call."""
        self.raw_at[i] = max(self.raw_at[i], t + 0.5)
        return [] if self.out[i] == why else self._take_out(i, why, t)

    def restart(self, t, why):
        """The keys were out of sight: nothing that was begun may become a tap."""
        group, self.group, self.spoiled = sorted(self.group), set(), None
        n = self.keys
        self.raw, self.raw_at, self.level, self.out, self.started = [0] * n, [t] * n, [0] * n, ["starting"] * n, t
        for e in self.edges:
            e.clear()
        return [{"refused": why, "buttons": [i + 1 for i in group], "t0": self.group_at, "t1": t}] if group else []

    def tick(self, t):
        events = []
        for i in sorted(range(self.keys), key=lambda n: self.raw_at[n]):
            if self.raw[i] != self.level[i] and t - self.raw_at[i] >= (self.RISE_S if self.raw[i] else self.FALL_S):
                self.level[i] = self.raw[i]
                events += self._changed(i, self.raw_at[i])
            if self.out[i]:
                if not self.raw[i] and not self.level[i] and t - self.raw_at[i] >= self.QUIET_S and t - self.started >= self.SETTLE_S:
                    self.out[i] = None
                    self.edges[i].clear()
            elif self.level[i] and t - self.raw_at[i] >= self.STUCK_S:
                events += self._take_out(i, "stuck", t)
        return events

    def _changed(self, i, t):
        if self.out[i]:
            return []
        if self.level[i]:
            if not self.group:
                self.group_at = t
                self.spoiled = "too soon" if t < self.free_at else "paused" if t < self.paused_until else None
            else:
                self.spoiled = "overlap"
            if sum(o in ("stuck", "noisy") for o in self.out) >= 2:
                self.spoiled = "panel wet or covered"
            self.group.add(i)
            return []
        return self._settle_group(t)

    def _settle_group(self, t):
        """The last finger has left: decide."""
        if not self.group or any(self.level[i] and not self.out[i] for i in range(self.keys)):
            return []
        group, self.group = sorted(self.group), set()
        held = t - self.group_at
        why = self.spoiled or ("too short" if held < self.min_s else "too long" if held > self.max_s else None)
        self.spoiled = None
        if why is None:
            self.free_at = t + self.gap_s
            self.refusals.clear()
            return [{"tap": group[0] + 1, "t0": self.group_at, "t1": t}]
        # somebody tapping fast must not be shut out by one tap that came too soon
        self.free_at = t + (self.gap_s if why == "too soon" else self.AFTER_REFUSAL_S)
        if why != "paused":
            self.refusals.append(t)
            n, within, pause = self.UNSETTLED
            if len(self.refusals) == n and t - self.refusals[0] < within:
                self.paused_until = t + pause
                self.refusals.clear()
        return [{"refused": why, "buttons": [i + 1 for i in group], "t0": self.group_at, "t1": t}]

    def busy(self):
        """Something is going on: look again soon."""
        return any(self.raw) or any(self.level) or any(self.out)


# --- The report ----------------------------------------------------------------------

class Report:
    """What the admin page and `watch` show. Counts and button numbers only."""

    def __init__(self, path=None, wall=time.time, keys=5):
        self.path, self.wall = path, wall
        self.taps, self.refused = [0] * keys, collections.Counter()
        self.spoilt = [0] * keys                 # refused touches this key had a part in
        self.pairs = collections.Counter()
        self.last = collections.deque(maxlen=12)
        self.sent_to = None
        self.written, self.key = -1e9, None

    def add(self, event):
        strength = {"peak": event["peak"]} if "peak" in event else {}
        if "tap" in event:
            self.taps[event["tap"] - 1] += 1
            self.last.append({"at": self.wall(), "button": event["tap"], "ms": round((event["t1"] - event["t0"]) * 1000)} | strength)
        else:
            self.refused[event["refused"]] += 1
            for b in event["buttons"]:
                self.spoilt[b - 1] += 1
            if event["refused"] == "overlap":
                self.pairs["+".join(map(str, event["buttons"]))] += 1
            self.last.append({"at": self.wall(), "buttons": event["buttons"], "refused": event["refused"],
                              "ms": round((event["t1"] - event["t0"]) * 1000)} | strength)

    def data(self, f, now):
        return {"at": self.wall(), "levels": list(f.raw), "out": list(f.out), "paused": now < f.paused_until, "taps": list(self.taps), "spoilt": list(self.spoilt),
                "refused": dict(self.refused), "pairs": dict(self.pairs), "last": list(self.last), "sent_to": self.sent_to}

    def write(self, f, now, extra):
        """At most four times a second, and every ten seconds if nothing happens (RAM only)."""
        key = (tuple(f.raw), tuple(f.out), sum(self.taps), sum(self.refused.values()), self.sent_to, repr(extra))
        if now - self.written < (0.25 if key != self.key else 10):
            return
        self.written, self.key = now, key
        try:
            write_json(self.path, self.data(f, now) | extra)
        except OSError as exc:
            log.warning("No report: %s", exc)


# --- Passing it on ---------------------------------------------------------------------

class Sender:
    """One datagram per event. To the LCD program; if that is not running, the
    OLED gets the plain button number for its own pages, unless the controls
    are locked."""

    def __init__(self, lcd=LCD_SOCKET, oled=OLED_SOCKET, lock=LOCK_FILE):
        self.lcd, self.oled, self.lock = lcd, oled, lock
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.setblocking(False)

    def _send(self, path, message):
        try:
            self.sock.sendto(json.dumps(message).encode(), path)
            return True
        except OSError:
            return False

    def __call__(self, event):
        if self._send(self.lcd, event):
            return "LCD"
        if "tap" not in event:
            return None
        locked = (read_json(self.lock) or {}).get("locked") is True
        nav = OLED_KEY.get(event["tap"]) if event.get("keys") == 12 else event["tap"]
        if nav is None and not locked:
            return None
        return "OLED" if self._send(self.oled, {"locked": True} if locked else {"nav": nav}) else None


class Inbox:
    """The receiving end of Sender: a waiting loop that a message or a signal
    ends at once. Only the gpio group can write to it; anything odd is dropped."""

    def __init__(self, path):
        self.path = path
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        before = os.umask(0o117)                     # 0660 from the first moment
        try:
            self.sock.bind(path)
        finally:
            os.umask(before)
        self.wake_r, self.wake_w = os.pipe()
        os.set_blocking(self.wake_r, False)
        os.set_blocking(self.wake_w, False)

    def wake(self, *_):
        try:
            os.write(self.wake_w, b"x")
        except OSError:
            pass

    def take(self, seconds=0.0):
        """Waits at most `seconds` -> the messages that have come (a list of dicts)."""
        select.select([self.sock, self.wake_r], [], [], max(0.0, seconds))
        try:
            os.read(self.wake_r, 64)
        except OSError:
            pass
        out = []
        while len(out) < 32:
            try:
                d = json.loads(self.sock.recv(2048))
            except BlockingIOError:
                break
            except (OSError, ValueError):
                continue
            if isinstance(d, dict):
                out.append(d)
        return out

    def close(self):
        self.sock.close()
        os.close(self.wake_r)
        os.close(self.wake_w)
        try:
            os.unlink(self.path)
        except OSError:
            pass


class Inputs:
    """The five lines through lgpio: inputs with pull-down, never outputs."""

    def __init__(self, pins):
        import lgpio
        self.g, self.pins, self.changes = lgpio, pins, queue.SimpleQueue()
        self.h = lgpio.gpiochip_open(0)
        self.callbacks = []
        for i, pin in enumerate(pins):
            lgpio.gpio_claim_alert(self.h, pin, lgpio.BOTH_EDGES, lgpio.SET_PULL_DOWN)
            lgpio.gpio_set_debounce_micros(self.h, pin, 2000)
            self.callbacks.append(lgpio.callback(self.h, pin, lgpio.BOTH_EDGES,
                                                 lambda chip, gpio, level, tick, i=i: level in (0, 1) and self.changes.put((i, level, time.monotonic()))))

    def levels(self):
        return [1 if self.g.gpio_read(self.h, p) == 1 else 0 for p in self.pins]

    def close(self):
        for c in self.callbacks:
            c.cancel()
        self.g.gpiochip_close(self.h)


def rounds(inputs, f, stop, clock=time.monotonic):
    """Feeds the filter for ever; yields (now, events) after every round."""
    if hasattr(inputs, "rounds"):                     # the keypad is asked, the GPIO lines call
        yield from inputs.rounds(f, stop, clock)
        return
    looked = 0.0
    while not stop():
        events = []
        try:
            i, level, t = inputs.changes.get(timeout=0.01 if any(f.raw) or any(f.level) else 0.25 if f.busy() else 1.0)
            events += f.edge(i, level, t)
            while True:
                i, level, t = inputs.changes.get_nowait()
                events += f.edge(i, level, t)
        except queue.Empty:
            pass
        now = clock()
        if now - looked >= 1.0:                       # a lost change must not last
            looked = now
            for i, level in enumerate(inputs.levels()):
                events += f.edge(i, level, now)
        events += f.tick(now)
        yield now, events


def open_inputs(hw, s):
    """What touch.conf says is wired."""
    if hw.panel == "ttp223":
        try:
            return Inputs(hw.pins)
        except Exception as exc:  # noqa: BLE001 - lgpio has its own error class
            raise OSError(f"the GPIO inputs cannot be used ({exc}). Is piratebox-touch.service already running?") from None
    import piratebox_mpr121 as mpr121
    return mpr121.Keypad(lambda: mpr121.Port(hw.bus, hw.address), hw.electrodes, thresholds(s["thresholds"]))


def daemon(stop, inputs, clock=time.monotonic, send=None, report=None, settings_path=None, hw=None):
    hw = hw or Hardware("panel=ttp223")
    send, report = send or Sender(), report or Report(STATE, keys=hw.keys)
    f = Filter(clock(), keys=hw.keys)
    s, seen = settings(None), -1e9
    pad = hasattr(inputs, "report")
    for now, events in rounds(inputs, f, stop, clock):
        if now - seen >= 2.0:
            s, seen = settings(read_json(settings_path or SETTINGS)), now
            f.configure(s)
            if pad:
                inputs.configure(thresholds(s["thresholds"]))
        for e in events:
            report.add(e)
            if s["enabled"]:
                report.sent_to = send(e | {"keys": hw.keys})
        report.write(f, now, {"enabled": s["enabled"], "order": hw.order, "panel": hw.panel}
                     | ({"bus": hw.bus, "address": f"0x{hw.address:02x}", "pad": inputs.report(now)} if pad else {}))


# --- By hand ----------------------------------------------------------------------------

def name(b, keys, s=None):
    """What a person calls key b."""
    if keys == 5:
        return f"button {b}"
    return f"key {b} ({KEYS[b][1] or CHOICES[(s or CHOSEN)[KEYS[b][0]]] or 'unused'})"


def table(f, report, pad):
    """Every key of the keypad, one line each, in the order of the board."""
    out = ["key  electrode  state         reading  baseline  diff  on/off   taps  refused"]
    blank = [None] * 12
    for i in range(12):
        r, b = (pad["readings"] or blank)[i], (pad["baselines"] or blank)[i]
        state = f.out[i] or ("TOUCHED" if f.raw[i] else "free")
        out.append(f"{i + 1:>3}  {'E' + str(pad['electrodes'][i]):<9}  {state:<12}  {'--' if r is None else r:>7}  {'--' if b is None else b:>8}  {'--' if r is None else b - r:>4}"
                   f"  {pad['touch'][i]:>2}/{pad['release'][i]:<2}    {report.taps[i]:>4}  {report.spoilt[i]:>7}")
    return out + [f"keypad: {pad['word']}; errors {pad['errors']}, losses {pad['losses']}, restarts {pad['resets']}"]


def watch(inputs, stop, seconds, out=print, keys=5, live=False):
    """`live`: a terminal, where the keypad's table stays in place."""
    f, report, end, before = Filter(time.monotonic(), keys=keys), Report(keys=keys), time.monotonic() + seconds, None
    out("Keep your fingers away for three seconds. Nothing is passed on. End with Ctrl+C.")
    pad, drawn = hasattr(inputs, "report"), 0
    for now, events in rounds(inputs, f, lambda: stop() or time.monotonic() > end):
        if events and drawn:
            out(f"\x1b[{drawn}A\x1b[J", end="")              # messages go above the table
            drawn = 0
        for e in events:
            report.add(e)
            ms, hard = round((e["t1"] - e["t0"]) * 1000), f", strength {e['peak']}" if "peak" in e else ""
            out(f"  TAP {name(e['tap'], keys)}  ({ms} ms{hard})" if "tap" in e else f"  refused: {e['refused']}, {'button' if keys == 5 else 'key'}(s) {'+'.join(map(str, e['buttons']))}  ({ms} ms{hard})")
        if pad and live:
            rows = table(f, report, inputs.report(now))
            out((f"\x1b[{drawn}A" if drawn else "") + "\n".join("\x1b[K" + r for r in rows))
            drawn = len(rows)
            continue
        now_is = " ".join(f"{i + 1}:{'ON ' if v else '-- '}{'(' + o + ')' if o else ''}" for i, (v, o) in enumerate(zip(f.raw, f.out)))
        if pad:
            now_is += f"  [{inputs.report(now)['word']}]"
        if now_is != before:
            out(now_is)
            before = now_is
    if pad and not live:
        for row in table(f, report, inputs.report(time.monotonic())):
            out(row)
    out(f"Taps per {'button' if keys == 5 else 'key'}: {report.taps}   refused: {dict(report.refused) or 'none'}   together: {dict(report.pairs) or 'none'}")
    return report


def guided(inputs, stop, out=print, taps=5, patience=25.0):
    """Every button five times; counts what else reacted."""
    f, bad = Filter(time.monotonic()), []
    out("Fingers away for four seconds, please.")
    quiet = time.monotonic() + 4.0
    stray = 0
    for now, events in rounds(inputs, f, lambda: stop() or time.monotonic() > quiet):
        stray += sum(f.raw)
    if any(f.out) or stray:
        out("NOT QUIET: " + ", ".join(f"button {i + 1} {o or 'is on'}" for i, o in enumerate(f.out) if o or f.raw[i]) + ". Check wiring and solder pads first.")
        return 1
    for b in range(1, 6):
        out(f"Tap button {b} {taps} times, as you normally would.")
        right, wrong, refused, end = 0, collections.Counter(), collections.Counter(), time.monotonic() + patience
        for now, events in rounds(inputs, f, lambda: stop() or right >= taps or time.monotonic() > end):
            for e in events:
                if e.get("tap") == b:
                    right += 1
                    out(f"  {right}")
                elif "tap" in e:
                    wrong[e["tap"]] += 1
                else:
                    refused[f"{e['refused']} {'+'.join(map(str, e['buttons']))}"] += 1
        ok = right >= taps and not wrong and sum(refused.values()) <= 1
        out(f"  button {b}: {'GOOD' if ok else 'LOOK AT THIS'}; right {right}, other buttons {dict(wrong) or 'none'}, refused {dict(refused) or 'none'}")
        if not ok:
            bad.append(b)
        if stop():
            return 1
    out("All five buttons are good." if not bad else f"Not good yet: {bad}. See docs/TOUCH-PANEL.md, 'If something is wrong'.")
    return 1 if bad else 0


def measure(inputs, stop, out=print, taps=5, patience=25.0, clock=time.monotonic, quiet_s=5.0):
    """The keypad's guided test. Works on the bare readings, so it also helps when
    the thresholds are still wrong: noise, every key's own strength, what its
    neighbours feel. Ends with thresholds for the admin page."""
    import piratebox_mpr121 as mpr121
    f, n = Filter(clock(), keys=12), 12
    look = lambda: (inputs.look(f, clock()), inputs.sleep(inputs.ACTIVE_S))  # noqa: E731

    def sample():
        """One fresh set of differences, or None while there is no keypad."""
        look()
        if inputs.chip is None:
            return None
        try:
            inputs._measure(f, clock())
        except OSError:
            return None
        return inputs.differences()
    out(f"Fingers away for {quiet_s:.0f} seconds, please.")
    end, rest = clock() + quiet_s, []
    while not stop() and clock() < end:
        d = sample()
        if d is not None:
            rest.append(d)
    if inputs.chip is None or len(rest) < 20:
        out(f"NO KEYPAD: {inputs.word}. Try: piratebox_touch.py find --wired")
        return 1
    rest = rest[len(rest) // 4:]                                # the baseline has settled
    noise = [max(r[i] for r in rest) - min(r[i] for r in rest) for i in range(n)]
    zero = [sorted(r[i] for r in rest)[len(rest) // 2] for i in range(n)]
    if any(inputs.oor) or max(noise) > 20:
        out("NOT QUIET: " + ", ".join(f"{name(i + 1, 12)} " + ("is out of range" if inputs.oor[i] else f"swings by {noise[i]}") for i in range(n) if inputs.oor[i] or noise[i] > 20)
            + ". Nothing may touch the board; keep metal and wires away from its back.")
        return 1
    own, stray, wrong = [None] * n, [0] * n, []
    for b in range(1, n + 1):
        i, peaks, moved = b - 1, [], [0] * n
        start = max(5, 2 * noise[i] + 1)
        out(f"Tap {name(b, 12)}, row {i // 3 + 1}, {('left', 'middle', 'right')[i % 3]}, {taps} times, as you normally would.")
        end, top, other = clock() + patience, 0, 0
        while not stop() and len(peaks) < taps and clock() < end:
            d = sample()
            if d is None:
                continue
            d = [v - z for v, z in zip(d, zero)]
            strongest = max(range(n), key=lambda k: d[k])
            if d[strongest] >= max(5, 2 * noise[strongest] + 1) and strongest != i and top == 0:
                other = max(other, d[strongest])
            if d[i] >= start and strongest == i:
                top = max(top, d[i])
                moved = [max(m, v) for m, v in zip(moved, d)]
            elif top and d[i] < top / 2:
                peaks.append(top)
                out(f"  {len(peaks)}: strength {top}")
                top = 0
        if stop():
            return 1
        if len(peaks) < taps:
            wrong.append(b)
            out(f"  {name(b, 12)}: {'too weak or not felt' if not other else 'another key reacted instead'}; felt {len(peaks)} of {taps}.")
            continue
        own[i] = min(peaks)
        near = max((k for k in range(n) if k != i), key=lambda k: moved[k])
        stray = [max(s, m) if k != i else s for k, (s, m) in enumerate(zip(stray, moved))]
        out(f"  {name(b, 12)}: weakest {own[i]}, next to it at most {moved[near]} ({name(near + 1, 12)})")
    good = mpr121.suggest(noise, own, stray)
    out("")
    out("key  electrode  noise  weakest tap  from neighbours  threshold")
    for i in range(n):
        out(f"{i + 1:>3}  {'E' + str(inputs.electrodes[i]):<9}  {noise[i]:>5}  {own[i] if own[i] is not None else '--':>11}  {stray[i]:>15}  {good[i] or 'NOT GOOD':>9}")
    if None in good:
        out("NOT GOOD YET. No air gap behind the lid? Tap weaker than the noise or the neighbours? See docs/TOUCH-PANEL.md, 'If something is wrong'.")
        return 1
    setting = [0] * n
    for i, v in enumerate(good):
        setting[inputs.electrodes[i]] = v
    out("All twelve keys are good. 'Thresholds' on /admin/panel.php:")
    out("  " + " ".join(map(str, setting)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="PirateBox touch panel (docs/TOUCH-PANEL.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("daemon", "check", "device"):
        sub.add_parser(cmd)
    for cmd in ("find", "watch", "test"):
        p = sub.add_parser(cmd)
        p.add_argument("--wired", action="store_true")
        p.add_argument("--seconds", type=int, default=300)
    a = ap.parse_args(argv)
    stopped = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopped.append(1))
    stop = lambda: bool(stopped)  # noqa: E731
    try:
        hw = read_hardware()
        if a.cmd == "device":
            print(hw.device())
            return 0
        if a.cmd == "check":
            what = f"MPR121 keypad, bus {hw.bus}, address 0x{hw.address:02x}" if hw.panel == "mpr121" else f"GPIO {', '.join(map(str, hw.pins))} for buttons 1-5"
            print(f"{what}, order {hw.order}, approved: {'yes' if hw.approved else 'NO'}")
            return 0 if hw.approved else 3
        if a.cmd != "daemon" and not a.wired:
            raise ValueError("this uses the panel's wires: finish the wiring checks in docs/TOUCH-PANEL.md first, then add --wired")
        if a.cmd == "daemon":
            logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
            if not hw.approved:
                log.info("touch.conf says approved=no: the panel stays untouched.")
                while not stop():
                    time.sleep(1)
                return 0
        else:
            running = read_json(STATE)
            if running is not None and abs(time.time() - (running.get("at") or 0)) < 15 and hw.panel == "mpr121":
                raise OSError("piratebox-touch.service is using the keypad. Look at /admin/panel.php, or stop it first with tools/install_touch.sh deactivate")
        if a.cmd == "find":
            import piratebox_mpr121 as mpr121
            found, missing = mpr121.find()
            for bus, address, right in found:
                print(f"bus {bus}, address 0x{address:02x}: " + ("an MPR121" if right else "something else, or an MPR121 set up by another program"))
            for m in missing:
                print(m)
            if not found:
                print("No keypad found. Power, ground, the two data wires, ADD to ground?")
            return 0 if [x for x in found if x[2]] else 1
        s = settings(read_json(SETTINGS))
        inputs = open_inputs(hw, s)
        try:
            if a.cmd == "daemon":
                log.info("Touch panel: %s.", f"MPR121 keypad on bus {hw.bus}, address 0x{hw.address:02x}" if hw.keys == 12 else "GPIO " + ", ".join(map(str, hw.pins)))
                daemon(stop, inputs, hw=hw)
            elif a.cmd == "watch":
                watch(inputs, stop, a.seconds, keys=hw.keys, live=sys.stdout.isatty())
            else:
                return measure(inputs, stop) if hw.keys == 12 else guided(inputs, stop)
        finally:
            inputs.close()
    except (ValueError, OSError) as exc:
        print(f"Touch panel: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
