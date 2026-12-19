#!/usr/bin/env python3
"""Five capacitive touch buttons (TTP223) -> clean taps. docs/TOUCH-PANEL.md.

This program does one thing: it watches five GPIO inputs, throws away
everything that is not one deliberate tap on one button, and passes the number
of that button on. What a tap means is decided by the LCD program
(piratebox_lcd_ui.py). Nothing here can run a command, change a setting or
write anything but its own report.

OFF BY DEFAULT: piratebox-touch.service is not enabled, /etc/piratebox/touch.conf
says approved=no, and the admin page's switch is off.

  piratebox_touch.py watch --wired    show the five inputs live; passes nothing on
  piratebox_touch.py test --wired     guided check of every button and its neighbours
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

log = logging.getLogger("piratebox-touch")
PINS = (13, 19, 26, 16, 20)         # button 1 (top) to 5; physical pins 33 35 37 36 38. Not a setting.
HARDWARE = "/etc/piratebox/touch.conf"
SETTINGS = "/var/www/html/data/touch.json"
STATE = "/run/piratebox-touch/state.json"
LCD_SOCKET = "/run/piratebox-lcd/touch.sock"
OLED_SOCKET = "/run/piratebox-sensors/touch.sock"
LOCK_FILE = "/var/lib/piratebox-panel/lock.json"
UNLOCK = "514253"


# --- Settings (admin page), shared with the LCD program ---------------------------

NUMBERS = {                         # name: (default, least, most)
    "timeout": (30, 10, 600),       # seconds without a touch until the pages rotate again
    "min_ms": (40, 20, 200), "max_ms": (1200, 400, 3000), "gap_ms": (120, 50, 500),
    "lock_after": (0, 0, 240),      # minutes without a touch until the controls lock; 0 = never
}
SWITCHES = {"enabled": False, "reply": True, "play": True, "trips": True, "night_wake": True, "hints": True}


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
    """/etc/piratebox/touch.conf, owned by root. The pins are fixed in the program."""

    def __init__(self, text):
        v = {"approved": "no", "order": "normal"}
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
        self.pins = PINS if self.order == "normal" else PINS[::-1]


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

    def __init__(self, now, opts=None):
        self.configure(opts or settings(None))
        self.raw, self.raw_at = [0] * 5, [now] * 5
        self.level = [0] * 5
        self.out = ["starting"] * 5      # why a line does not count, or None
        self.edges = [collections.deque(maxlen=self.NOISE_EDGES) for _ in range(5)]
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

    def tick(self, t):
        events = []
        for i in sorted(range(5), key=lambda n: self.raw_at[n]):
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
        if not self.group or any(self.level[i] and not self.out[i] for i in range(5)):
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

    def __init__(self, path=None, wall=time.time):
        self.path, self.wall = path, wall
        self.taps, self.refused = [0] * 5, collections.Counter()
        self.pairs = collections.Counter()
        self.last = collections.deque(maxlen=12)
        self.sent_to = None
        self.written, self.key = -1e9, None

    def add(self, event):
        if "tap" in event:
            self.taps[event["tap"] - 1] += 1
            self.last.append({"at": self.wall(), "button": event["tap"], "ms": round((event["t1"] - event["t0"]) * 1000)})
        else:
            self.refused[event["refused"]] += 1
            if event["refused"] == "overlap":
                self.pairs["+".join(map(str, event["buttons"]))] += 1
            self.last.append({"at": self.wall(), "buttons": event["buttons"], "refused": event["refused"],
                              "ms": round((event["t1"] - event["t0"]) * 1000)})

    def data(self, f, now):
        return {"at": self.wall(), "levels": list(f.raw), "out": list(f.out), "paused": now < f.paused_until, "taps": list(self.taps),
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
        return "OLED" if self._send(self.oled, {"locked": True} if locked else {"nav": event["tap"]}) else None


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


def daemon(stop, inputs, clock=time.monotonic, send=None, report=None, settings_path=None, order="normal"):
    send, report = send or Sender(), report or Report(STATE)
    f = Filter(clock())
    s, seen = settings(None), -1e9
    for now, events in rounds(inputs, f, stop, clock):
        if now - seen >= 2.0:
            s, seen = settings(read_json(settings_path or SETTINGS)), now
            f.configure(s)
        for e in events:
            report.add(e)
            if s["enabled"]:
                report.sent_to = send(e)
        report.write(f, now, {"enabled": s["enabled"], "order": order})


# --- By hand ----------------------------------------------------------------------------

def watch(inputs, stop, seconds, out=print):
    f, report, end, before = Filter(time.monotonic()), Report(), time.monotonic() + seconds, None
    out("Keep your fingers away for three seconds. Nothing is passed on. End with Ctrl+C.")
    for now, events in rounds(inputs, f, lambda: stop() or time.monotonic() > end):
        for e in events:
            report.add(e)
            ms = round((e["t1"] - e["t0"]) * 1000)
            out(f"  TAP button {e['tap']}  ({ms} ms)" if "tap" in e else f"  refused: {e['refused']}, button(s) {'+'.join(map(str, e['buttons']))}  ({ms} ms)")
        now_is = " ".join(f"{i + 1}:{'ON ' if v else '-- '}{'(' + o + ')' if o else ''}" for i, (v, o) in enumerate(zip(f.raw, f.out)))
        if now_is != before:
            out(now_is)
            before = now_is
    out(f"Taps per button: {report.taps}   refused: {dict(report.refused) or 'none'}   together: {dict(report.pairs) or 'none'}")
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


def main(argv=None):
    ap = argparse.ArgumentParser(description="PirateBox touch panel (docs/TOUCH-PANEL.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("daemon", "check"):
        sub.add_parser(name)
    for name in ("watch", "test"):
        p = sub.add_parser(name)
        p.add_argument("--wired", action="store_true")
        p.add_argument("--seconds", type=int, default=300)
    a = ap.parse_args(argv)
    stopped = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopped.append(1))
    stop = lambda: bool(stopped)  # noqa: E731
    try:
        hw = read_hardware()
        if a.cmd == "check":
            print(f"GPIO {', '.join(map(str, hw.pins))} for buttons 1-5, order {hw.order}, approved: {'yes' if hw.approved else 'NO'}")
            return 0 if hw.approved else 3
        if a.cmd != "daemon" and not a.wired:
            raise ValueError("this reads the five GPIO inputs: finish the wiring checks in docs/TOUCH-PANEL.md first, then add --wired")
        if a.cmd == "daemon":
            logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
            if not hw.approved:
                log.info("touch.conf says approved=no: the inputs stay untouched.")
                while not stop():
                    time.sleep(1)
                return 0
        try:
            inputs = Inputs(hw.pins)
        except Exception as exc:  # noqa: BLE001 - lgpio has its own error class
            raise OSError(f"the GPIO inputs cannot be used ({exc}). Is piratebox-touch.service already running?") from None
        try:
            if a.cmd == "daemon":
                log.info("Touch panel: GPIO %s for buttons 1-5.", ", ".join(map(str, hw.pins)))
                daemon(stop, inputs, order=hw.order)
            elif a.cmd == "watch":
                watch(inputs, stop, a.seconds)
            else:
                return guided(inputs, stop)
        finally:
            inputs.close()
    except (ValueError, OSError) as exc:
        print(f"Touch panel: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
