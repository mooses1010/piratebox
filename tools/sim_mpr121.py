"""A pretended MPR121 for the tests: registers, stop and run mode, charge search,
baseline tracking, debounce, restarts, and wires that fail. Written from the
datasheet (Rev 4), not copied from the driver; it knows nothing of keys.

  s = Sim(); port = s.port(); s.load[3] = 25; s.run(1.0)
"""
import random


class Sim:
    def __init__(self, seed=1, noise=1, present=True):
        self.rng, self.noise, self.present = random.Random(seed), noise, present
        self.load = [0.0] * 12              # counts a finger (or water) takes away, by electrode
        self.now = 0.0
        self.fail = 0                       # so many transfers fail
        self.dead = False                   # a wire is off
        self.transfers, self.bytes, self.writes = 0, 0, []
        self.broken_electrode = None
        self.opened = 0
        self.swing = [self.rng.randint(-noise, noise) for _ in range(4099)]      # enough of it, and quick
        self.at = 0
        self.power_on()

    def power_on(self):
        self.reg = [0] * 256
        self.reg[0x5C], self.reg[0x5D] = 0x10, 0x24
        self.base, self.value, self.state = [0.0] * 12, [0] * 12, [0] * 12
        self.same, self.slow, self.first = [0] * 12, [0] * 12, False

    # -- time

    def run(self, seconds):
        step = self.step_s()
        end = self.now + seconds
        while self.now + step <= end + 1e-9:
            self.now += step
            self.measure()
        return self

    def step_s(self):
        sfi = (4, 6, 10, 18)[self.reg[0x5D] >> 3 & 3]
        return sfi * 2 ** (self.reg[0x5D] & 7) / 1000

    def running(self):
        return bool(self.reg[0x5E] & 0x3F)

    def measure(self):
        if not self.running():
            return
        dt, dr = self.reg[0x5B] & 7, self.reg[0x5B] >> 4 & 7
        for e in range(12):
            target = self.reg[0x7F] << 2
            self.at = (self.at + 1) % 4099
            v = 0 if e == self.broken_electrode else target - self.load[e] + self.swing[self.at]
            self.value[e] = v = max(0, min(1023, round(v)))
            if self.first:
                self.base[e] = v
            diff = self.base[e] - v
            wants = 1 if diff > self.reg[0x41 + 2 * e] else 0 if diff < self.reg[0x42 + 2 * e] else self.state[e]
            self.same[e] = self.same[e] + 1 if wants != self.state[e] else 0
            if self.same[e] > (dt if wants else dr):
                self.state[e], self.same[e] = wants, 0
            # baseline: not at all while touched, upwards at once, downwards by count and delay
            if self.state[e] and not any(self.reg[0x33:0x36]):
                continue
            if v > self.base[e]:
                self.base[e] += min(self.reg[0x2C] or 0, v - self.base[e])
            elif v < self.base[e]:
                self.slow[e] += 1
                if self.slow[e] > self.reg[0x31] * (1 if self.base[e] - v > self.reg[0x2F] else 0.1) + self.reg[0x32]:
                    self.base[e] -= min(self.reg[0x30], self.base[e] - v)
                    self.slow[e] = 0
            else:
                self.slow[e] = 0
        self.first = False
        bits = sum(s << e for e, s in enumerate(self.state))
        self.reg[0], self.reg[1] = bits & 255, (self.reg[1] & 0x80) | bits >> 8
        low, high = self.reg[0x7E] << 2, self.reg[0x7D] << 2
        oor = sum(1 << e for e in range(12) if not low <= self.value[e] <= high + 8)
        self.reg[2], self.reg[3] = oor & 255, oor >> 8
        for e in range(12):
            self.reg[4 + 2 * e], self.reg[5 + 2 * e] = self.value[e] & 255, self.value[e] >> 8
            self.reg[0x1E + e] = int(self.base[e]) >> 2

    # -- the bus

    def _transfer(self, n):
        self.transfers += 1
        if self.dead or not self.present:
            raise OSError(121, "Remote I/O error")
        if self.fail:
            self.fail -= 1
            raise OSError(5, "Input/output error")
        self.bytes += n

    def read(self, reg, n):
        self._transfer(3 + n)
        return self.reg[reg:reg + n]

    def write(self, reg, *data):
        self._transfer(2 + len(data))
        self.writes.append((reg, *data))
        for i, v in enumerate(data):
            r = reg + i
            if r == 0x80 and v == 0x63:
                self.power_on()
            elif r == 0x01:
                self.reg[1] &= ~0x80 if v & 0x80 else 0xFF
            elif r == 0x5E:
                if self.reg[1] & 0x80:
                    continue
                self.first = v >> 6 >= 2 and not self.running()
                self.reg[r] = v
            elif r >= 0x1E and not self.running():       # everything else only while stopped
                self.reg[r] = v

    def overcurrent(self):
        self.reg[0] = self.reg[0x5E] = 0
        self.reg[1] = 0x80
        self.state = [0] * 12

    def port(self):
        sim = self

        class Port:
            read = staticmethod(sim.read)
            write = staticmethod(sim.write)

            @staticmethod
            def close():
                pass
        self.opened += 1
        sim._transfer(0)
        return Port()


class Desk:
    """The real Keypad and Filter on a Sim, with one clock for both."""

    def __init__(self, touch, mpr121, opts=None, settle=True, electrodes=None, thresholds=None, **kw):
        self.sim = Sim(**kw)
        self.electrodes = electrodes or mpr121.ELECTRODES
        self.pad = mpr121.Keypad(self.sim.port, self.electrodes, thresholds, sleep=self.sleep)
        self.f = touch.Filter(0.0, touch.settings(opts), keys=12)
        self.got = []
        if settle:
            self.run(5.0)

    def clock(self):
        return self.sim.now

    def sleep(self, seconds):
        self.left = getattr(self, "left", 0.0) + seconds
        step = self.sim.step_s()
        n = int(self.left / step)
        self.sim.run(n * step + 1e-6)
        self.left -= n * step

    def run(self, seconds):
        end = self.sim.now + seconds
        for _, events in self.pad.rounds(self.f, lambda: self.sim.now >= end, self.clock):
            self.got += events
        return self

    def press(self, key, counts=25, near=0.2):
        """A finger: its key fully, the keys beside it by the share `near`."""
        for k in range(1, 13):
            (ra, ca), (rb, cb) = divmod(k - 1, 3), divmod(key - 1, 3)
            d = abs(ra - rb) + abs(ca - cb)
            if d <= 1:
                self.sim.load[self.electrodes[k - 1]] += counts * (1 if d == 0 else near)
        return self

    def lift(self):
        self.sim.load = [0.0] * 12
        return self

    def tap(self, *keys, held=0.15, after=0.35, **kw):
        for k in keys:
            self.press(k, **kw).run(held)
            self.lift().run(after)
        return self

    def taps(self):
        return [e["tap"] for e in self.got if "tap" in e]

    def refused(self):
        return [e["refused"] for e in self.got if "refused" in e]
