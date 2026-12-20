#!/usr/bin/env python3
"""The real piratebox_oled_daemon.main() on a simulated display and a simulated
clock: hours in seconds, nothing live is read or written. For the tests, and for
figures before anything is installed:

    python3 tools/oled_sim.py [normal|flair|max] [hours] [--silly off] [--source DIR]

Everything the daemon reads is put into a temporary folder. The bus costs what was
measured on this Pi (docs/OLED-FLAIR.md, section 7).
"""
import argparse
import collections
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
import time as real_time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
START = 1797764400.0             # 2026-12-20, a Sunday, 03:00 in California


class Clock:
    """Stands in for the time module."""

    def __init__(self, wall=START):
        self.wall, self.t, self.todo, self.end = wall, 5000.0, [], None

    def __getattr__(self, name):
        return getattr(real_time, name)

    def monotonic(self):
        return self.t

    def time(self):
        return self.wall + self.t - 5000.0

    def localtime(self, at=None):
        return real_time.localtime(self.time() if at is None else at)

    def gmtime(self, at=None):
        return real_time.gmtime(self.time() if at is None else at)

    def strftime(self, how, t=None):
        return real_time.strftime(how, t or self.localtime())

    def sleep(self, seconds):
        self.go(seconds)

    def go(self, seconds):
        to = self.t + max(0.0, seconds)
        while self.todo and self.todo[0][0] <= to:
            at, what = self.todo.pop(0)
            self.t = max(self.t, at)
            what()
        self.t = max(to, self.t)


class Stop:
    """Stands in for threading.Event: waiting is what makes time pass."""

    def __init__(self, clock):
        self.clock, self.on = clock, False

    def is_set(self):
        return self.on or self.clock.t >= self.clock.end

    def set(self):
        self.on = True

    def wait(self, seconds=0):
        self.clock.go(min(seconds, max(0.0, self.clock.end - self.clock.t)))
        return self.is_set()


class Inbox:
    """Stands in for piratebox_touch.Inbox: messages come at their time."""

    def __init__(self, clock):
        self.clock, self.got = clock, []

    def wake(self, *_):
        pass

    def take(self, seconds=0.0):
        end = self.clock.t + max(0.0, seconds)
        while self.clock.t < end and not self.got:
            self.clock.go(min(end, self.clock.todo[0][0] if self.clock.todo and self.clock.todo[0][0] > self.clock.t else end) - self.clock.t)
        out, self.got = self.got, []
        return out


class Bench:
    """One run. `at(seconds, what)` plans something; `go()` -> self, with .pictures
    [(time, hash, lit share)], .chip, .log, .stage, .state (the progression)."""

    def __init__(self, level="normal", hours=1.0, silly=True, clients=0, seed=1, wall=START, settings=None, save=None, source=ROOT, keep_pictures=False, kind="ssd1306", reports=None):
        self.d = tempfile.mkdtemp(prefix="oled-sim-")
        self.clock, self.hours, self.seed, self.source = Clock(wall), hours, seed, source
        self.level, self.kind, self.keep = level, kind, keep_pictures
        self.reports = reports or {}
        self.status = {"wifi_clients": clients, "services": {"hostapd": True, "dnsmasq": True, "nginx": True, "php": True}, "power": {"undervoltage_now": False},
                       "time_source": {"rtc_detected": True, "ntp_synchronized": True},
                       "ups": {"monitor": "AVAILABLE", "estimated": {"percent": 88}, "inferred": {"power_source": "external", "flow": "idle"}, "measured": {"battery_voltage_v": 4.1}, "alert": {"level": "normal"}}}
        self.mode, self.silly, self.lux = "normal", silly, 180.0
        self.put("mode", self.mode)
        self.put("silly", "on" if silly else "off")
        self.put("progression.json", json.dumps(save)) if save else None
        self.set(level=level, **(settings or {}))
        self.pictures, self.frames, self.said = [], [], []
        self.gone = False
        self.rolls = collections.Counter()

    def put(self, name, text):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(text)

    def set(self, **s):
        """The admin page saves."""
        self.settings = getattr(self, "settings", {}) | s | {"at": f"{random.getrandbits(32):08x}"}
        self.put("oled.json", json.dumps(self.settings))

    def at(self, seconds, what):
        self.clock.todo.append((5000.0 + seconds, what))
        self.clock.todo.sort(key=lambda x: x[0])

    def tell(self, message):
        self.inbox.got.append(message)

    def write_status(self):
        self.put("status.json", json.dumps(self.status | {"generated_at": self.clock.time()}))

    def go(self):
        sys.path.insert(0, self.source)
        import piratebox_oled_daemon as o
        import piratebox_progression as p
        c, d = self.clock, self.d
        c.end = c.t + self.hours * 3600
        self.o = o
        for n, f in dict(SILLY_FILE="silly", MODE_FILE="mode", STATUS_FILE="status.json", SILLY_PREFERENCE_FILE="silly-mode.json", STATUS_CHECK_REQUEST_FILE="sc", SILLY_TOGGLE_REQUEST_FILE="st",
                         PREVIEW_REQUEST_FILE="pv", GLANCE_PREVIEW_REQUEST_FILE="gp", PROGRESSION_PUBLIC_FILE="none", VOYAGE_FILE="voyage.json", SENSORS_PUBLIC_FILE="sensors.json").items():
            setattr(o, n, os.path.join(d, f))
        o.SENSORS_PUBLIC_DIR = d
        p.DATA_DIR, p.DATA_FILE = d, os.path.join(d, "progression.json")
        p.RESET_REQUEST_FILE, p.IMPORT_REQUEST_FILE = os.path.join(d, "reset"), os.path.join(d, "import")
        import piratebox_esp32_client as esp
        esp.EXPORT_FILE, esp.GNSS_PRIVATE_FILE = os.path.join(d, "no-esp"), os.path.join(d, "no-gnss")
        if o.piratebox_fieldsync_oled is not None:
            o.piratebox_fieldsync_oled.read_status = lambda **k: {}
        o.piratebox_admin_tls_oled = None
        o.read_ssh_established = lambda: False
        o.read_current_ambient_lux = lambda m: self.lux
        o.read_boot_id = lambda: "boot-1"
        o.read_uptime_seconds = lambda: 90000.0 + c.t
        o.read_mesh_counts = lambda now: {}
        o.read_cpu_temp_c = lambda: 47.0
        o.read_cpu_jiffies = lambda: (int(c.t * 100), int(c.t * 70))
        o.read_meminfo_kb = lambda: (1000000, 500000)
        o.read_disk_free_total = lambda: (85, 100)
        o.read_emergency_runtime_seconds = lambda: 60.0
        o.read_ssid = lambda: "PirateBox"
        o.time = c
        o.threading = type("T", (), {"Event": lambda *a: Stop(c)})
        o.atexit = type("A", (), {"register": lambda *a: self.said.append(a[-1])})
        o.signal = type("S", (), {"SIGTERM": 15, "SIGINT": 2, "signal": lambda *a: None, "getsignal": lambda *a: None})
        seeds = random.Random(self.seed)
        o.random = type("R", (), {"Random": lambda *a: random.Random(seeds.random())})
        self.inbox = Inbox(c)
        if o.piratebox_oled_panel is not None:
            o.piratebox_touch = type("I", (), {"Inbox": lambda *a: self.inbox})
            real_panel = o.piratebox_oled_panel.Panel
            o.piratebox_oled_panel = type("P", (), {"Panel": lambda inbox: real_panel(inbox, c.monotonic), "SOCKET": "", "render": staticmethod(sys.modules["piratebox_oled_panel"].render)})
        roll = p.roll_event

        def counted(family, *a, **k):
            self.rolls[family] += 1
            return roll(family, *a, **k)
        p.roll_event = counted
        sys.path.insert(0, ROOT) if ROOT not in sys.path else None
        from piratebox_oled_screen import sim_device
        bench = self

        def init():
            if bench.gone:
                return None
            device, bench.chip = sim_device(spend, bench.kind)
            show = device.display
            write = bench.chip.i2c_rdwr

            def i2c(*m):
                if bench.gone:
                    raise OSError("the display is away")
                write(*m)
            bench.chip.i2c_rdwr = i2c

            def display(img):
                show(img)
                bench.note()
            device.display = display
            bench.sent = 0
            return device

        self.bus_s = 0.0

        def spend(s):
            self.bus_s += s
            c.go(s)
        o.init_device = init
        fl = getattr(o, "piratebox_oled_flair", None)
        self.stage = None
        if fl is not None:
            fl.time = c
            for n, f in dict(SETTINGS="oled.json", ASK="ask.json", KEPT="flair.json", STATE="oled-flair.json", MIRROR="oled-now").items():
                setattr(fl, n, os.path.join(d, f))
            stage = fl.Stage

            def given():
                f = {}
                now = c.time()
                day = now - (now - START) % 86400 + 3600 * 4.7
                f.update(sunrise=day, sunset=day + 8.7 * 3600, percent=self.status["ups"]["estimated"]["percent"], flow=self.status["ups"]["inferred"]["flow"], low=self.status["power"]["undervoltage_now"],
                         guests=self.status["wifi_clients"], temp=4.0, sky="rain", sky_words="Light Rain", weather_at=now - 1200, mesh=91.0, heard=63.0, stations=112, title="Quartermaster", name="Restless Anchor", xp=3169,
                         to_next=0.92, xp_left=28, days=21.0, orders_done=2, orders=[{"name": "The Long Haul", "text": "Put in 120 healthy hours.", "unit": "h", "done": 70, "target": 120}], fix=True, sats=8, trip=False, voyage=False, cpu_c=47.0)
                return f | self.reports

            def make(**k):
                senses = fl.Senses(gather=dict, wall=c.time)
                senses._read = lambda d, now: given()
                s = stage(clock=c.monotonic, rng=random.Random(seeds.random()), senses=senses)
                bench.stage = s
                show = s.attach

                def attach(device):
                    show(device)
                    if s.glass:
                        put = s.glass.show

                        def shown(img):
                            took = put(img)
                            bench.note(img)
                            return took
                        s.glass.show = shown
                s.attach = attach
                return s
            o.piratebox_oled_flair = type("F", (), {"Stage": make})

        def every_30():
            self.write_status()
            self.at(c.t - 5000 + 30, every_30)
        every_30()
        read = p.load_with_source

        def load(**k):
            self.state, how = read(**k)
            return self.state, how
        p.load_with_source = load
        begin = real_time.process_time()
        self.code = o.main()
        self.cpu_s = real_time.process_time() - begin
        for f in self.said:
            f() if callable(f) else None
        return self

    def note(self, img=None):
        pic = bytes(self.chip.ram)
        key = self.stage.cur.key if img is not None and self.stage.cur else None
        self.pictures.append((self.clock.t - 5000, hashlib.md5(pic).hexdigest(), sum(b.bit_count() for b in pic) / 8192, key))
        if self.keep:
            self.frames.append(pic)

    def close(self):
        shutil.rmtree(self.d, True)


def summary(b):
    """Figures for the report."""
    secs = b.hours * 3600
    time_on = collections.Counter()
    for (t, _, _, key), nxt in zip(b.pictures, b.pictures[1:] + [(secs, 0, 0, 0)]):
        time_on[":".join(str(k) for k in key[:2]) if isinstance(key, tuple) else key or "normal"] += nxt[0] - t
    return {"level": b.level, "hours": b.hours, "pictures_per_s": round(len(b.pictures) / secs, 2), "different": len({p[1] for p in b.pictures}), "bus_share": round(b.bus_s / secs, 4), "cpu_s_per_hour": round(b.cpu_s / b.hours, 1),
            "lit_average": round(sum(p[2] for p in b.pictures) / max(1, len(b.pictures)), 3), "lit_most": round(max(p[2] for p in b.pictures), 3), "longest_message": b.chip.largest,
            "shows": len([k for k in time_on if k.split(":")[0] in ("act", "scene", "card", "event", "found", "sleep", "duet")]), "most": [(k, round(v / secs, 3)) for k, v in time_on.most_common(6)], "rolls": dict(b.rolls)}


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("level", nargs="?", default="max")
    a.add_argument("hours", nargs="?", type=float, default=2.0)
    a.add_argument("--silly", default="on")
    a.add_argument("--clients", type=int, default=0)
    a.add_argument("--source", default=ROOT)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--from-hour", type=float, default=10.0, help="o'clock at the start")
    a = a.parse_args()
    b = Bench(a.level, a.hours, a.silly == "on", a.clients, a.seed, START + (a.from_hour - 3) * 3600, source=a.source).go()
    print(json.dumps(summary(b)))
    b.close()
