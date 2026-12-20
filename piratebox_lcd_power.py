"""Is the Pi's 5 V supply low, and should the LCD's light go off for it?
docs/LCD-20X4.md "Weak 5 V supply". Reads two places in /sys, opens no device,
starts no program, writes nothing, and can do nothing but answer.

The Pi only says "low" or "not low" (below about 4.63 V). How far it fell, nobody
knows, so nothing here speaks of volts. And "low since boot" is history, never
a reason to act.
"""
import collections
import glob
import os

MODES = ("off", "adaptive", "strict")
SUSTAIN_5V = (5, 120)       # allowed "seconds of low supply before the light goes off"
LOOK_S = 1.0
USB_S = 1.95                # the list of USB devices: every other look
GAP_S = 10.0                # not looked for this long: what lies between is unknown
DENSE_S, DENSE_OF_S = 40.0, 60.0    # low for so much of the last minute is sustained too, short breaks or not
UNKNOWN_S = 120.0           # no telemetry for this long: the light does not stay off on a guess
NEAR_S = 5.0                # a fault this close to low supply belongs to it
BACK_S = 15.0               # a USB device back within this time was not unplugged by hand


class Kernel:
    """The kernel asks the firmware every two seconds whether the supply was low
    since its last question, and keeps the answer in a file. So no dip is missed,
    however short, and reading costs nothing more. The answer stays for another
    two to four seconds after the dip: a dip of one second looks like four."""

    def __init__(self, root="/sys/class/hwmon"):
        self.root, self.path, self.again = root, None, 0.0

    def __call__(self, now):
        if self.path is None:
            if now < self.again:
                return None
            self.again = now + 60.0
            for name in glob.glob(self.root + "/hwmon*/name"):
                if self._text(name) == "rpi_volt":
                    self.path = os.path.join(os.path.dirname(name), "in0_lcrit_alarm")
        v = self._text(self.path) if self.path else None
        if v not in ("0", "1"):
            self.path = None
            return None
        return v == "1"

    @staticmethod
    def _text(path):
        try:
            with open(path) as f:
                return f.read(32).strip()
        except (OSError, UnicodeDecodeError):
            return None


class Usb:
    """Which USB devices left and came back by themselves. Only that counts as a
    fault: one that just leaves may have been unplugged. Nothing is reset here."""

    def __init__(self, root="/sys/bus/usb/devices"):
        self.root, self.seen, self.gone = root, None, {}

    def __call__(self):
        """-> {place: (number, what it is)}; the kernel gives a new number at every connection."""
        out = {}
        try:
            names = os.listdir(self.root)
        except OSError:
            return None
        for n in names:
            if ":" in n or n.startswith("usb"):
                continue
            num = Kernel._text(f"{self.root}/{n}/devnum")
            if num is None:
                continue
            old = (self.seen or {}).get(n)
            out[n] = old if old and old[0] == num else (num, "%s:%s" % (Kernel._text(f"{self.root}/{n}/idVendor"), Kernel._text(f"{self.root}/{n}/idProduct")))
        return out

    def look(self, now, low):
        """-> (devices that returned by themselves, devices that stayed away); both only near low supply."""
        new = self()
        if new is None:
            return 0, 0
        for n, dev in (self.seen or {}).items():
            if new.get(n) != dev and n not in self.gone:
                self.gone[n] = {"dev": dev[1], "at": now, "near": False}
        self.seen = new
        back = away = 0
        for n, g in list(self.gone.items()):
            g["near"] |= low and now - g["at"] <= NEAR_S
            here = n in new and new[n][1] == g["dev"]
            if g["near"] and here:
                back += 1
            elif now - g["at"] <= (NEAR_S if here else BACK_S):
                continue
            elif g["near"]:
                away += 1
            del self.gone[n]
        return back, away


class Guard:
    """Adaptive protection, and the figures for the admin page in every mode.

    Off goes the light after `sustain` seconds of low supply without a break, when
    it was low for 40 of the last 60 seconds, or at once when hardware failed at
    the same time. On again after `hold` healthy seconds; a further dip takes its
    own length off that count instead of starting it again, so dips that would
    not have switched the light off cannot keep it off for ever either."""

    def __init__(self, kernel=None, usb=None):
        self.kernel, self.usb = kernel, usb
        self.mode, self.usb_at = None, -1e9
        self.at = self.low = self.source = None
        self.low_at = None              # since when it is low
        self.last_low = -1e9
        self.minute = collections.deque()       # (when, seconds low) of the last minute
        self.acting = False
        self.why = None
        self.healthy = 0.0
        self.unknown_at = None
        self.report = None              # fallback: (its time, low since which report)
        self.faults = collections.deque(maxlen=8)
        self.dips = self.tolerated = self.interventions = self.usb_away = 0
        self.longest = self.low_total = 0.0
        self.touched = False            # did the protection act during this dip?
        self.began = None
        self.strict = False

    def fault(self, now, what):
        """Something else failed just now; it counts only together with low supply."""
        self.faults.append((now, what))

    def _read(self, now, status):
        """-> low now? (None: unknown), seconds it has been low for certain"""
        v = self.kernel(now) if self.kernel else None
        if v is not None:
            self.source, self.report = "kernel", None
            return v, None
        power = status.get("power") if isinstance(status, dict) else None
        v = power.get("undervoltage_now") if isinstance(power, dict) else None
        if not isinstance(v, bool) or power.get("throttled_hex") == "unavailable":
            self.source, self.report = None, None
            return None, None
        # Every half minute only: one report is one moment, so it takes a second one to say "still".
        self.source = "report"
        t = status.get("generated_at")
        t = float(t) if isinstance(t, (int, float)) and not isinstance(t, bool) else 0.0
        if not v:
            self.report = None
            return False, None
        self.report = (t, self.report[1] if self.report else t)
        return True, max(0.0, self.report[0] - self.report[1])

    def look(self, now, status, mode, sustain, hold):
        """As often as you like; it works once a second."""
        if mode != self.mode:
            self.mode, self.acting, self.why, self.strict = mode, False, None, False
        elif self.at is not None and 0 <= now - self.at < LOOK_S - 0.05:
            return
        if self.began is None:
            self.began = now
        dt, self.at = 0.0 if self.at is None else now - self.at, now
        if not 0 <= dt <= GAP_S:
            self.low, self.low_at, dt = None, None, 0.0
            self.minute.clear()
        was, (self.low, sure) = self.low, self._read(now, status)
        if self.low:
            if not was:
                self.low_at, self.touched = now, False
                self.dips += 1
            self.last_low = now
            self.low_total += dt
            self.longest = max(self.longest, now - self.low_at)
        elif was:
            self._over()
        self.minute.append((now, dt if self.low and was else 0.0))
        while now - self.minute[0][0] > DENSE_OF_S:
            self.minute.popleft()
        if self.usb is not None and now - self.usb_at >= USB_S:
            self.usb_at = now
            back, away = self.usb.look(now, now - self.last_low <= NEAR_S)
            self.usb_away += away
            if back:
                self.fault(now, "a USB device lost its connection")
        if mode == "adaptive":
            self._adaptive(now, dt, sure, sustain, hold)
        self.touched |= self.acting or self.strict

    def _over(self):
        self.low_at = None
        if not self.touched:
            self.tolerated += 1

    def _adaptive(self, now, dt, sure, sustain, hold):
        faults = [w for t, w in self.faults if now - t <= NEAR_S and now - self.last_low <= NEAR_S]
        if not self.acting:
            if self.low and (now - self.low_at if sure is None else sure) >= sustain:
                self._act(f"low for {sustain} seconds without a break")
            elif self.low and sure is None and sum(s for _, s in self.minute) >= DENSE_S:
                self._act(f"low for {DENSE_S:.0f} of the last {DENSE_OF_S:.0f} seconds")
            elif faults:
                self._act(f"low, and {faults[0]}")
            return
        if self.low is None:
            self.unknown_at = now if self.unknown_at is None else self.unknown_at
            if now - self.unknown_at >= UNKNOWN_S:
                self._release()
            return
        self.unknown_at = None
        self.healthy = max(0.0, self.healthy - dt) if self.low else self.healthy + dt
        if not self.low and self.healthy >= hold:
            self._release()

    def _act(self, why):
        self.acting, self.why, self.healthy, self.unknown_at = True, why, 0.0, None
        self.interventions += 1
        self.faults.clear()
        if not self.low and not self.touched and self.tolerated:
            self.tolerated -= 1         # the fault came to light just after its dip
        self.touched = True

    def _release(self):
        self.acting, self.healthy = False, 0.0
        self.minute.clear()             # what came before has been answered

    def follow_strict(self, dark, hold):
        """Strict decides in its own old way; here it is only counted."""
        if dark and not self.strict:
            self.interventions += 1
            self.why = f"a report said low; waiting for {hold} healthy seconds or more"
        self.strict = dark
        self.touched |= dark

    def left(self, hold):
        return max(0.0, hold - self.healthy) if self.acting else 0.0

    def state(self, now):
        on = self.acting or self.strict
        return {"mode": self.mode, "source": self.source, "low": self.low, "low_s": None if not self.low or self.low_at is None else round(now - self.low_at),
                "acting": on, "why": self.why if on else None, "last_why": self.why, "dips": self.dips, "tolerated": self.tolerated, "interventions": self.interventions,
                "longest_s": round(self.longest), "low_total_s": round(self.low_total), "usb_away": self.usb_away, "watched_s": 0 if self.began is None else round(now - self.began)}
