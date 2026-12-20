#!/usr/bin/env python3
"""The MPR121 twelve-key touch keypad -> level changes for piratebox_touch.py.
Guide: docs/TOUCH-PANEL.md.

  Port     the real I2C device, through smbus2; opened only when it is used
  Chip     the registers: is it really an MPR121, set it up, read it
  Keypad   polling, errors, retries, and the figures for the diagnostics

The chip measures, filters, follows slow drift and compares with the thresholds.
What counts as a tap is decided by the same filter as for the five buttons.

Nothing here raises after the start: a keypad that is missing, broken or
restarting is reported and tried again, less and less often.
"""
import collections
import logging
import time

log = logging.getLogger("piratebox-touch")
KEYS = 12
ADDRESSES = (0x5A, 0x5B, 0x5C, 0x5D)        # ADD pin to GND, VCC, SDA, SCL
BUSES = (7, 1)
# Which electrode lies where: rows from the top, seen from the touch side, connector below.
ELECTRODES = (3, 7, 11, 2, 6, 10, 1, 5, 9, 0, 4, 8)
TOUCH = 8                                   # counts below the baseline; a measured value belongs here
THRESHOLDS = (3, 60)

DATA, BASELINE, FILTER, LEVELS, DEBOUNCE, CONFIG, RUN, AUTO, RESET = 0x04, 0x1E, 0x2B, 0x41, 0x5B, 0x5C, 0x5E, 0x7B, 0x80
FRESH = (0x10, 0x24)                        # CONFIG after power-on or reset
# 10 samples at 16 uA per measurement; one every 4 ms, four averaged: a fresh value every 16 ms.
OURS = (0x50, 0x22)
RUNNING = 0xCC                              # all 12 electrodes, baseline tracked and begun with the first value
# Drift of the baseline: upwards quickly (a finger that was there at the start goes
# away), downwards slowly (a slow finger, a forming drop), and not at all while touched.
DRIFT = (1, 1, 0, 0, 1, 1, 0xFF, 2, 0, 0, 0)
# Charge per electrode chosen by the chip itself, once, at the start. Not again by
# itself (ARE=0): that would move the ground under a finger or a wet lid.
# Limits for a supply that sags to 3.1 V: (3.1-0.7)/3.1*256, 65 % and 90 % of it.
AUTOCONFIG = (0x5D, 0x00, 198, 129, 178)


def release(touch):
    """The release threshold that belongs to a touch threshold."""
    return max(1, min(touch - 1, round(touch * 0.6)))


class NotAKeypad(OSError):
    """Something answers, but it is not an MPR121 in a state we know."""


class Port:
    def __init__(self, bus, address):
        from smbus2 import SMBus, i2c_msg
        self.msg, self.address, self.bus = i2c_msg, address, SMBus(bus)

    def read(self, reg, n):
        answer = self.msg.read(self.address, n)
        self.bus.i2c_rdwr(self.msg.write(self.address, [reg]), answer)
        return list(answer)

    def write(self, reg, *data):
        self.bus.i2c_rdwr(self.msg.write(self.address, [reg, *data]))

    def close(self):
        self.bus.close()


def looks_right(three):
    """CONFIG, CONFIG2 and RUN as an MPR121 has them: fresh, or set up by us."""
    return tuple(three) in (FRESH + (0,), OURS + (0,), OURS + (RUNNING,))


class Chip:
    def __init__(self, port, sleep=time.sleep):
        self.port, self.sleep = port, sleep

    def start(self, touch):
        """Sets everything up from nothing. `touch`: 12 thresholds by electrode.
        Looks first and writes afterwards, so another device stays as it is."""
        three = self.port.read(CONFIG, 3)
        if not looks_right(three):
            raise NotAKeypad("what answers there is not an MPR121 (or another program has set it up: switch the power off and on)")
        self.port.write(RESET, 0x63)
        self.sleep(0.002)
        if not looks_right(self.port.read(CONFIG, 3)):
            raise NotAKeypad("the keypad did not reset")
        levels = [v for t in touch for v in (t, release(t))]
        want = ((FILTER, DRIFT), (LEVELS, levels), (DEBOUNCE, (0x11, *OURS)), (AUTO, AUTOCONFIG))
        for reg, data in want:
            self.port.write(reg, *data)
        for reg, data in want:
            if tuple(self.port.read(reg, len(data))) != tuple(data):
                raise OSError("the keypad did not keep its settings")
        self.port.write(RUN, RUNNING)

    def touched(self):
        """-> (bits 0-11, overcurrent)"""
        low, high = self.port.read(0x00, 2)
        if high & 0x70:                      # always 0: this was a disturbed transfer
            raise OSError("garbled answer")
        return low | (high & 0x0F) << 8, bool(high & 0x80)

    def running(self):
        return self.port.read(RUN, 1)[0] == RUNNING

    def measure(self):
        """Everything of one moment -> (out-of-range bits, 12 readings, 12 baselines).
        The chip shows the baseline in steps of 4, so a difference is exact to about 3."""
        d = self.port.read(0x02, 0x2A - 0x02)
        readings = [d[2 + 2 * i] | (d[3 + 2 * i] & 3) << 8 for i in range(KEYS)]
        return d[0] | (d[1] & 0x0F) << 8, readings, [v << 2 for v in d[BASELINE - 2:BASELINE - 2 + KEYS]]


def suggest(noise, own, stray):
    """Thresholds by key from what was measured, or None where they cannot be good.
    `noise` the swing without a touch, `own` the weakest tap, `stray` the most a tap
    on another key moved this one. Above whatever is no touch, well below a touch."""
    out = []
    for n, peak, s in zip(noise, own, stray):
        floor = max(THRESHOLDS[0], round(1.5 * n) + 1, round(1.3 * s) + 1)
        best = round(0.55 * peak) if peak is not None else 0
        out.append(min(THRESHOLDS[1], max(floor, best)) if peak is not None and floor <= 0.75 * peak else None)
    return out


class Keypad:
    """A source of level changes, like piratebox_touch.Inputs, for `rounds`."""
    IDLE_S, ACTIVE_S = 0.025, 0.012          # between two looks at the keys
    CHECK_S = 1.0                            # is it still set up, the readings
    FINGER_S = 0.06                          # readings while something is touched
    RETRY_S = (2, 5, 15, 60, 300)            # after a loss; the last one for ever
    MISSES = 3                               # failed looks in a row that make a loss
    SOUND_S = 60.0                           # without a loss: begin with short waits again
    STILL_S, STILL = 300.0, 8                # a stuck key that stays this long within so many counts
    RENEW_S = (600.0, 3600.0)                # gets a new baseline, at most this often, then rarer

    def __init__(self, open_port, electrodes=ELECTRODES, touch=None, sleep=time.sleep):
        self.open, self.electrodes, self.sleep = open_port, tuple(electrodes), sleep
        self.touch = list(touch or [TOUCH] * KEYS)       # by electrode, as the chip counts
        self.port = self.chip = None
        self.retry_at, self.tries, self.misses, self.since = -1e9, 0, 0, None     # since: working without a break
        self.word = "not tried yet"
        self.errors = self.losses = self.resets = self.renewed = 0
        self.renew_at, self.renew_wait = -1e9, self.RENEW_S[0]
        self.readings = self.baselines = None            # by key
        self.oor = [False] * KEYS
        self.idle = [collections.deque(maxlen=30) for _ in range(KEYS)]
        self.still = {}                                  # key: (since, least, most)
        self.best = [0] * KEYS                           # strongest difference of the present touch
        self.peaks = [collections.deque(maxlen=8) for _ in range(KEYS)]
        self.stray = [0] * KEYS
        self.checked = self.measured = -1e9

    # -- connection

    def configure(self, touch):
        """New thresholds: the chip takes them only while stopped, so it starts again."""
        if list(touch) != self.touch:
            self.touch = list(touch)
            if self.chip is not None:
                self.word, self.since = "new thresholds", None
                self._close()
                self.retry_at = -1e9

    def _close(self):
        if self.port is not None:
            try:
                self.port.close()
            except OSError:
                pass
        self.port = self.chip = None

    def close(self):
        self._close()

    def _lost(self, why, now):
        if self.since is not None and now - self.since >= self.SOUND_S:
            self.tries = 0
        self.since = None
        if self.word != why:
            log.warning("Keypad not usable (%s). Trying again, less and less often.", why)
        self.word = why
        self.losses += 1
        self._close()
        self.retry_at = now + self.RETRY_S[min(self.tries, len(self.RETRY_S) - 1)]
        self.tries += 1

    def _connect(self, now):
        try:
            self.port = self.open()
            chip = Chip(self.port, self.sleep)
            chip.start(self.touch)
        except NotAKeypad as exc:
            self.tries = len(self.RETRY_S)           # it will not become one: look seldom
            self._lost(str(exc), now)
            return False
        except OSError as exc:
            self.errors += 1
            self._lost(f"no answer: {exc.strerror or exc}", now)
            return False
        self.chip, self.word, self.misses, self.since = chip, "working", 0, now
        self.checked = self.measured = now
        self.readings = self.baselines = None
        self.oor, self.still = [False] * KEYS, {}
        for q in self.idle:
            q.clear()
        log.info("Keypad ready.")
        return True

    # -- reading

    def _by_key(self, values):
        return [values[e] for e in self.electrodes]

    def _measure(self, f, now):
        oor, readings, baselines = self.chip.measure()
        self.measured = now
        self.readings, self.baselines = self._by_key(readings), self._by_key(baselines)
        self.oor = [bool(oor >> e & 1) for e in self.electrodes]
        down = [i for i in range(KEYS) if f.raw[i]]
        for i, diff in enumerate(self.differences()):
            if down:
                self.best[i] = max(self.best[i], diff)
            elif not f.busy():
                self.idle[i].append(self.readings[i])

    def differences(self):
        return [0] * KEYS if self.readings is None else [b - r for r, b in zip(self.readings, self.baselines)]

    def _stuck(self, f, now):
        """A key that has been on for minutes without moving is no finger but a changed
        lid: one new start, so that the chip takes a new baseline. Never under a hand."""
        for i in range(KEYS):
            if f.out[i] != "stuck" or not f.raw[i]:
                self.still.pop(i, None)
                continue
            v = self.readings[i]
            since, low, high = self.still.get(i, (now, v, v))
            low, high = min(low, v), max(high, v)
            self.still[i] = (since, low, high) if high - low <= self.STILL else (now, v, v)
        if not self.still or now < self.renew_at or any(f.raw[i] and i not in self.still for i in range(KEYS)):
            return False
        if min(now - s for s, _, _ in self.still.values()) < self.STILL_S:
            return False
        self.renewed += 1
        self.renew_at = now + self.renew_wait
        self.renew_wait = min(self.RENEW_S[1], self.renew_wait * 2)
        return True

    def look(self, f, now):
        """One round -> the filter's events."""
        if self.chip is None:
            if now < self.retry_at or not self._connect(now):
                return []
            return f.restart(now, "keypad restarted")
        try:
            bits, over = self.chip.touched()
            levels = [bits >> e & 1 for e in self.electrodes]
            due = now - self.checked >= self.CHECK_S
            # A restart of the chip looks like fingers leaving: ask before believing it.
            if over or ((due or levels != f.raw) and not self.chip.running()):
                if over:
                    self.port.write(0x01, 0x80)          # takes the fault back; it has stopped by itself
                self.resets += 1
                self._lost("overcurrent at the sensor" if over else "the keypad restarted by itself: look at its supply", now)
                return f.restart(now, "keypad lost")
            began = [i for i, v in enumerate(levels) if v and not f.raw[i]]
            if began and not any(f.raw):
                self.best = [0] * KEYS
            events = []
            for i, v in enumerate(levels):
                events += f.edge(i, v, now)
            if due:
                self.checked = now
            if due or (any(levels) and now - self.measured >= self.FINGER_S):
                self._measure(f, now)
                for i, bad in enumerate(self.oor):
                    if bad:
                        events += f.bar(i, "out of range", now)
                if due and self._stuck(f, now):
                    self._close()
                    self.retry_at, self.word = now, "new baseline"
                    return events + f.restart(now, "new baseline")
            self.misses = 0
        except OSError as exc:
            self.errors += 1
            self.misses += 1
            if self.misses < self.MISSES:
                return f.tick(now)
            self._lost(f"no answer: {exc.strerror or exc}", now)
            return f.restart(now, "keypad lost")
        events += f.tick(now)
        for e in events:
            keys = [e["tap"]] if "tap" in e else e["buttons"]
            e["peak"] = max((self.best[k - 1] for k in keys), default=0)
            if "tap" in e and e["peak"] > 0:
                self.peaks[e["tap"] - 1].append(e["peak"])
                for i in range(KEYS):
                    if i != e["tap"] - 1:
                        self.stray[i] = max(self.stray[i], self.best[i])
        return events

    def rounds(self, f, stop, clock=time.monotonic):
        """Like piratebox_touch.rounds: yields (now, events) when there is something to
        do with it, and once a second otherwise."""
        told = -1e9
        while not stop():
            now = clock()
            events = self.look(f, now)
            if events or now - told >= (0.25 if f.busy() else 1.0):
                told = now
                yield now, events
            self.sleep(0.5 if self.chip is None else self.ACTIVE_S if any(f.raw) or any(f.level) else self.IDLE_S)

    # -- for people

    def noise(self):
        return [max(q) - min(q) if len(q) >= 5 else None for q in self.idle]

    def report(self, now):
        """By key, for the admin page and `watch`."""
        noise, limits = self.noise(), self._by_key(self.touch)
        own = [min(p) if len(p) >= 3 else None for p in self.peaks]
        ready = None not in noise and None not in own
        good = suggest(noise, own, self.stray) if ready else None
        out = None
        if good is not None:
            out = [0] * KEYS
            for k, v in enumerate(good):
                out[self.electrodes[k]] = v              # as the setting wants it: by electrode
        return {"word": self.word, "working": self.chip is not None, "retry_s": None if self.chip else max(0, round(self.retry_at - now)),
                "electrodes": list(self.electrodes), "readings": self.readings, "baselines": self.baselines, "touch": limits, "release": [release(t) for t in limits],
                "noise": noise, "weakest": own, "stray": list(self.stray), "oor": list(self.oor), "suggest": out,
                "errors": self.errors, "losses": self.losses, "resets": self.resets, "renewed": self.renewed}


def find(open_port=Port, buses=BUSES):
    """Reads three registers at the four possible addresses; writes nothing.
    -> [(bus, address, is it one)], and what could not be looked at."""
    found, not_there = [], []
    for bus in buses:
        for address in ADDRESSES:
            try:
                port = open_port(bus, address)
            except OSError as exc:
                not_there.append(f"bus {bus}: {exc.strerror or exc}")
                break
            try:
                found.append((bus, address, looks_right(port.read(CONFIG, 3))))
            except OSError:
                pass
            finally:
                port.close()
    return found, not_there
