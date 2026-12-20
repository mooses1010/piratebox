#!/usr/bin/env python3
"""OLED Flair (docs/OLED-FLAIR.md). No display, no bus, nothing live: the real
daemon runs on tools/oled_sim.py. Groups can run side by side:
    python3 tools/test_oled_flair.py [Drawing|Pages|Rules|Daemon ...]
"""
import json
import logging
import multiprocessing
import os
import random
import re
import sys
import tempfile
import time
import unittest
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
from PIL import Image, ImageDraw  # noqa: E402

import oled_sim  # noqa: E402
import piratebox_expressions  # noqa: E402
import piratebox_glance as glance  # noqa: E402
import piratebox_oled_acts as acts  # noqa: E402
import piratebox_oled_art as art  # noqa: E402
import piratebox_oled_daemon as oled  # noqa: E402
import piratebox_oled_flair as flair  # noqa: E402
import piratebox_oled_pages as pages  # noqa: E402
import piratebox_oled_screen as screen  # noqa: E402
import piratebox_progression as prog  # noqa: E402

logging.disable(logging.CRITICAL)
warnings.simplefilter("ignore")
FACTS = flair.NOTHING | {"now": 1797800000.0, "night": True, "part": "evening", "temp": 1.0, "sky": "rain", "sky_words": "Light Rain", "windy": True, "weather_at": 1797799000.0, "guests": 2, "mesh": 91.0, "heard": 63.0,
                         "stations": 999, "moving": True, "course": 70.0, "moon": 0.37, "moon_name": "Waxing gibbous", "level": 99, "title": "Quartermaster", "name": "Restless Anchor", "xp": 3169, "to_next": 0.9, "xp_left": 28,
                         "days": 999.0, "voyages": 99, "orders_done": 99, "orders": [{"name": "The Long Haul", "text": "Put in 120 healthy hours.", "unit": "h", "done": 70, "target": 120}], "sunrise": 1797781564.0,
                         "sunset": 1797812905.0, "season": "christmas", "flow": "idle", "percent": 96.0}
BARE = flair.NOTHING | {"now": 1797800000.0, "moon": 0.37, "moon_name": "Waxing gibbous"}


def lit(img):
    return sum(b.bit_count() for b in img.tobytes()) / 8192


def apart(work):
    """In a process of its own: a Bench bends modules."""
    ctx = multiprocessing.get_context("fork")
    here, there = ctx.Pipe(False)

    def run():
        try:
            there.send((True, work()))
        except BaseException as exc:  # noqa: BLE001
            import traceback
            there.send((False, f"{exc!r}\n{traceback.format_exc()}"))
    p = ctx.Process(target=run)
    p.start()
    ok, got = here.recv()
    p.join()
    if not ok:
        raise AssertionError(got)
    return got


class Glass(unittest.TestCase):
    def pics(self, n=40):
        rng, img = random.Random(1), Image.new("1", (128, 64))
        for _ in range(n):
            d = ImageDraw.Draw(img)
            x, y = rng.randrange(128), rng.randrange(64)
            d.rectangle((x, y, x + rng.randrange(40), y + rng.randrange(20)), fill=rng.choice((0, 255)))
            yield img.copy()

    def test_the_chip_holds_exactly_the_picture_on_both_controllers(self):
        for kind in ("ssd1306", "ssd1309"):
            device, chip = screen.sim_device(kind=kind)
            glass = screen.Glass(device)
            for img in self.pics():
                glass.show(img)
                self.assertEqual(chip.picture().tobytes(), img.tobytes(), kind)
            device.display(img)                                 # Normal draws over it: the same memory
            self.assertEqual(chip.picture().tobytes(), img.tobytes())
            self.assertEqual(bytes(chip.ram), screen.pack(img))

    def test_pieces_stay_small_and_an_unchanged_picture_costs_nothing(self):
        device, chip = screen.sim_device()
        chip.largest = 0
        glass = screen.Glass(device)
        for img in self.pics():
            glass.show(img)
        self.assertLessEqual(chip.largest, 129)
        before = glass.bytes
        glass.show(img)
        self.assertEqual(glass.bytes, before)

    def test_everything_is_sent_again_now_and_then_and_after_a_fault(self):
        now = [0.0]
        device, chip = screen.sim_device()
        glass = screen.Glass(device, lambda: now[0])
        img = next(self.pics())
        glass.show(img)
        chip.ram[500] ^= 255                                     # a disturbed byte
        now[0] = 61
        glass.show(img)
        self.assertEqual(chip.picture().tobytes(), img.tobytes())
        write, chip.i2c_rdwr = chip.i2c_rdwr, lambda *m: (_ for _ in ()).throw(OSError("away"))
        with self.assertRaises(OSError):
            glass.show(Image.new("1", (128, 64), 255))
        chip.i2c_rdwr = write
        glass.show(img)
        self.assertEqual(chip.picture().tobytes(), img.tobytes())


class Drawing(unittest.TestCase):
    def test_every_item_plays_through_without_glare_or_flashes(self):
        """Nothing shines over half the glass for long, nothing strobes, nothing freezes in one picture."""
        shares = []
        for group in ("act", "scene", "sleep", "event", "found", "card", "face", "look", "wear", "turn"):
            for name in flair.SHELVES[group]:
                for f in (FACTS, BARE):
                    key = f"{group}:{name}"
                    frames, fps = flair.film_of(key, {"level": "max"}, f, 3, fps=8.0)
                    light = [sum(b.bit_count() for b in p) / 8192 for p in frames]
                    shares += light
                    self.assertTrue(2 < len(frames) / fps < 19, (key, len(frames) / fps))
                    self.assertLess(max(light), 0.5, key)
                    self.assertLess(sum(light) / len(light), 0.36, key)
                    # a flash: a quarter of the glass changing up and down again and again
                    jumps = [b - a for a, b in zip(light, light[1:])]
                    swings = sum(a * b < 0 and min(abs(a), abs(b)) > 0.12 for a, b in zip(jumps, jumps[1:]))
                    self.assertLessEqual(swings, 3, key)
                    if group != "card" or f is FACTS:
                        self.assertGreater(len(set(frames)), 2, key)
        self.assertLess(sum(shares) / len(shares), 0.15)

    def test_expressions_differ_and_the_old_names_are_all_there(self):
        self.assertLessEqual(set(piratebox_expressions.EXPRESSIONS), set(art.EXP))
        seen = {}
        for look in art.LOOKS:
            for e in art.EXP:
                c = art.Canvas()
                art.face(c, art.pose(art.LOOKS[look], e))
                seen.setdefault(c.img.tobytes(), []).append((look, e))
        self.assertGreater(len(seen), len(art.LOOKS) * len(art.EXP) * 0.9)

    def test_captions_fit(self):
        wide = []
        text = art.Canvas.text

        def watched(c, x, y, words, size=9, anchor="la", on=art.ON, bold=False):
            w = c.width(words, size, bold)
            left = x - (w / 2 if anchor[0] == "m" else w if anchor[0] == "r" else 0)
            if left < -2 or left + w > 130:
                wide.append((words, round(left), round(left + w)))
            return text(c, x, y, words, size, anchor, on, bold)
        art.Canvas.text = watched
        try:
            for group in ("act", "event", "card", "found"):
                for name in flair.SHELVES[group]:
                    for seed in range(5):
                        a = flair.Cast(random.Random(seed), True, FACTS, art.LOOKS["classic"], ())
                        show = flair.exhibit(f"{group}:{name}", a, FACTS)
                        for i in range(12):
                            t, c = show.secs * i / 12, art.Canvas()
                            if show.draw:
                                show.draw(c, t)
                            elif show.over:
                                show.over(c, t, acts.pose_of(show, t, art.LOOKS["classic"]))
            for line in prog.LEVEL_TITLES.values() if isinstance(getattr(prog, "LEVEL_TITLES", None), dict) else ():
                acts.EVENTS["level-up"].make(a, title=line).draw(art.Canvas(), 5)
        finally:
            art.Canvas.text = text
        self.assertEqual([w for w in wide if w[0] not in art.Canvas.__dict__ and not re.fullmatch(r"[zZN?ES W]", w[0])], [])

    def test_turns_begin_with_the_old_and_end_with_the_new_picture(self):
        old, new = Image.new("1", (128, 64)), Image.new("1", (128, 64))
        ImageDraw.Draw(old).ellipse((10, 5, 60, 55), fill=255)
        ImageDraw.Draw(new).rectangle((70, 10, 120, 50), fill=255)
        for k, (title, turn) in flair.TURNS.items():
            diff = lambda a, b: sum((x ^ y).bit_count() for x, y in zip(a.tobytes(), b.tobytes()))  # noqa: E731
            self.assertLess(diff(turn(old, new, 0.0), old), 700, k)
            self.assertLess(diff(turn(old, new, 0.999), new), 700, k)
            for i in range(1, 10):
                self.assertLess(lit(turn(old, new, i / 10)), 0.6, k)


def words_of(draw):
    """Every text a page writes, whatever it writes with."""
    got, real = [], ImageDraw.ImageDraw.text

    def text(self, xy, words, *a, **k):
        got.append(str(words))
        return real(self, xy, words, *a, **k)
    ImageDraw.ImageDraw.text = text
    try:
        draw()
    finally:
        ImageDraw.ImageDraw.text = real
    return " ".join(got)


class Pages(unittest.TestCase):
    METRICS = {"trip": {"voyage": False, "paused": False, "dist": 900, "distance": "12.4 km", "time": "1:23"}, "gnss_state": "fix", "gnss_dim": 3, "gnss_used": 7, "gnss_in_view": 9, "gnss_lost_s": 75, "gnss_speed_ms": 12.0,
               "gnss_course_deg": 70.0, "gnss_alt_m": 123.0, "cpu_percent": 34.0, "cpu_temp_c": 46.0, "ram_percent": 50.0, "disk_percent": 15.0, "clients": 3, "clients_recently_changed": False, "uptime_str": "1d 5h", "time_str": "14:09",
               "undervoltage_now": False, "ambient_lux": 230.0, "temp_unit": "F", "probe_name": "Enclosure", "probe_temp_c": 22.0, "climate_temp_c": 21.0, "climate_humidity_pct": 45.0, "climate_pressure_hpa": 1013.2, "ups_percent": 78,
               "ups_on_battery": True, "ups_alert": None, "ups_runtime_short": "3-4.5H"}

    def test_glance_pages_carry_every_figure_of_the_plain_ones(self):
        labels, cpu, medium, big = oled.load_glance_fonts()
        cases = [self.METRICS, self.METRICS | {"gnss_speed_ms": 0.1, "ups_alert": "low", "clients": None, "temp_unit": "C", "trip": self.METRICS["trip"] | {"paused": True, "voyage": True}},
                 self.METRICS | {"gnss_state": "stale", "ups_alert": "critical", "ups_percent": None}, self.METRICS | {"gnss_state": "acquiring", "trip": None, "clients": 12, "gnss_alt_m": None},
                 dict.fromkeys(self.METRICS) | {"temp_unit": "C", "ups_on_battery": False}]
        self.assertEqual(set(pages.GLANCE), set(glance.GLANCE_PAGES))
        for m in cases:
            for k in pages.GLANCE:
                plain = words_of(lambda: glance.render_glance_page(ImageDraw.Draw(Image.new("1", (128, 64))), labels, cpu, medium, big, k, m))
                for t in (0.0, 0.1, 3.3, 8.0):
                    got = words_of(lambda: pages.GLANCE[k](art.Canvas(), t, m | {"now": 0, "sun": {}, "moon": None}))
                    for w in plain.upper().split():
                        if w == "TIME" and k == "time":
                            continue                            # a clock needs no title
                        self.assertIn(w, got.upper(), (k, plain, got))

    def test_serious_pages_carry_every_figure_of_the_plain_ones(self):
        font, small, _ = oled.load_fonts()
        now = time.time()
        st = {"generated_at": now, "wifi_clients": 4, "services": {"hostapd": True, "dnsmasq": False, "nginx": True, "php": True}, "power": {"undervoltage_now": True}, "time_source": {"rtc_detected": True, "ntp_synchronized": True},
              "ups": {"monitor": "AVAILABLE", "estimated": {"percent": 88}, "inferred": {"power_source": "external", "flow": "idle"}, "measured": {"battery_voltage_v": 4.1}}}
        keep = oled.read_uptime_seconds, oled.read_cpu_temp_c, oled.read_ssid, oled.time
        oled.read_uptime_seconds, oled.read_cpu_temp_c, oled.read_ssid = (lambda: 100000.0), (lambda: 47.0), (lambda: "PirateBox")
        clock = oled_sim.Clock(now)
        oled.time = clock
        try:
            healthy = st | {"power": {"undervoltage_now": False}}
            for status, stale, mode, warning in ((st, False, "normal", None), (healthy, False, "emergency", None), (healthy, False, "normal", "PROBE: TWO MISSING"), (None, True, "normal", None)):
                for pulse in (False, True):
                    d = lambda: ImageDraw.Draw(Image.new("1", (128, 64)))  # noqa: E731
                    plain = {"status": lambda: oled.render_status(d(), font, small, mode, status, stale, True, pulse), "time": lambda: oled.render_time(d(), font, small, status, stale, True),
                             "network": lambda: oled.render_network(d(), font, small, status, stale, True), "health": lambda: oled.render_health(d(), font, small, status, stale, True, warning, "F")}
                    view = oled.flair_view(status, stale, mode, pulse, warning, "F", {})
                    for k, draw in plain.items():
                        want, got = words_of(draw), words_of(lambda: pages.SERIOUS[k](art.Canvas(), 1.0, view(k)))
                        for w in re.findall(r"[\w.:%~!-]+", want):
                            if w not in ("Local", "Date", "SSID:", "TIME"):
                                self.assertIn(w, got, (k, want, got))
        finally:
            oled.read_uptime_seconds, oled.read_cpu_temp_c, oled.read_ssid, oled.time = keep

    def test_a_card_without_facts_stays_away(self):
        self.assertEqual([k for k, (_, _, able) in pages.CARDS.items() if able(BARE)], [])
        self.assertEqual([k for k, (_, _, able) in pages.CARDS.items() if not able(FACTS)], [])


class Rules(unittest.TestCase):
    def stage(self, level="max", tier="ok", f=FACTS, **s):
        now = [100.0]
        st = flair.Stage(lambda: now[0], random.Random(2), type("S", (), {"facts": lambda self, **k: dict(st_f)})(), files=False)
        st_f = dict(f)
        st.now, st.facts = now, st_f
        st.s = flair.settings({"level": level} | s)
        st.attach(screen.sim_device()[0])
        st.tick(tier, True, False)
        return st

    def test_settings_are_checked_and_default_to_normal(self):
        self.assertEqual(flair.settings(None), flair.DEFAULTS)
        self.assertEqual(flair.settings(None)["level"], "normal")
        self.assertEqual(flair.settings({"level": "MAX", "often": 3, "acts": "no", "light": None, "at": "../x", "junk": 1}), flair.DEFAULTS)
        self.assertEqual(flair.settings({"level": "max", "acts": False, "at": "ab12"})["acts"], False)

    def test_levels_yield_to_warnings_battery_and_heat(self):
        for tier, alert, more, want in (("ok", False, {}, "max"), ("warning", False, {}, "max"), ("fault", False, {}, "normal"), ("emergency", False, {}, "normal"), ("ok", True, {}, "normal"),
                                        ("ok", False, {"percent": 20, "flow": "discharging"}, "normal"), ("ok", False, {"percent": 20, "flow": "charging"}, "max"), ("ok", False, {"cpu_c": 81}, "normal")):
            st = self.stage()
            st.facts.update(more)
            self.assertEqual((st.tick(tier, True, False, alert=alert), st.level), (want != "normal", want), (tier, alert, more))

    def test_unlocks_follow_the_real_history_and_most_is_free(self):
        new = [i for g in ("act", "scene", "wear") for i in flair.SHELVES[g].values()]
        need = lambda i: i.need if isinstance(i, acts.Item) else i[2]  # noqa: E731
        at_start = sum(flair.free(need(i), BARE) for i in new)
        self.assertGreater(at_start / len(new), 0.55)
        self.assertEqual(sum(flair.free(need(i), FACTS) for i in new), len(new) - 1)      # one hat waits for October
        self.assertTrue({need(i)[0] for i in new if need(i)} <= set(flair.NEEDS))

    def test_hidden_finds_are_counted_never_named(self):
        g, hidden = flair.gallery(FACTS, set())
        self.assertEqual((hidden, g["Found"]), (len(acts.FOUND), []))
        g, hidden = flair.gallery(FACTS, {"found:" + next(iter(acts.FOUND))})
        self.assertEqual((hidden, len(g["Found"])), (len(acts.FOUND) - 1, 1))
        st = self.stage()
        self.assertFalse(st.play("found:" + next(iter(acts.FOUND))))
        st.facts["level"] = 1
        st.tick("ok", True, False)
        self.assertFalse(st.play("act:balloon"))
        self.assertFalse(st.play("rotation") or st.play(None) or st.play("act:../x"))
        self.assertTrue(st.play("act:hats"))

    def test_the_daemons_rare_finds_have_animated_versions(self):
        self.assertEqual(set(acts.FOUND), set(piratebox_expressions.SCENES))
        st = self.stage()
        for family in prog.EVENT_FAMILIES.values():
            for variant in family:
                r = variant["render"]
                if r.get("anim"):
                    r = oled.resolve_animation_frames(r["anim"], "ok", quip=r.get("quip"))[0][-1]["render"] | {"anim": r["anim"]}
                self.assertIsNotNone(st.special(r), r)

    def test_the_lcd_pairs_exist(self):
        import piratebox_lcd_shows
        self.assertLessEqual(set(acts.PAIRS), set(piratebox_lcd_shows.SHOWS))
        for k, make in acts.PAIRS.items():
            self.assertGreater(make(self.stage().cast(), 10.0).secs, 2, k)

    def test_a_broken_drawing_is_left_out_and_the_display_goes_on(self):
        st, real = self.stage(), acts.ACTS["whistle"]
        acts.ACTS["whistle"] = acts.Item("whistle", "x", "", lambda a: acts.Show(5, lambda c, t: 1 / 0), None, None, 1.0)
        try:
            st.play("act:whistle")
            plain, stop, n = Image.new("1", (128, 64), 255), type("E", (), {"is_set": lambda s: False, "wait": lambda s, n: st.now.__setitem__(0, st.now[0] + max(0.01, n))})(), []
            st.perform(1.0, stop, None, lambda: ("silly", {"render": {"expression": "idle"}}, False), lambda p, e: n.append(1) or plain, None, lambda: False)
            self.assertEqual((sorted(st.broken), len(n)), (["act:whistle"], 1))
        finally:
            acts.ACTS["whistle"] = real

    def test_the_place_is_never_handed_on(self):
        import piratebox_lcd
        d = piratebox_lcd.demo("voyage")
        d["field"] = {"updated_at": d["now"], "location": {"lat": 47.123456, "lon": -122.654321}}
        got = flair.Senses(gather=lambda: d, wall=lambda: d["now"]).facts()
        self.assertIsNotNone(got["sunrise"])
        self.assertFalse(re.search(r"47\.1|122\.6|\"lat\"|\"latitude|\"lon", json.dumps(got)), got)

    def test_no_reports_at_all(self):
        def fails():
            raise OSError
        f = flair.Senses(gather=fails).facts()
        self.assertEqual((f["temp"], f["mesh"], f["guests"], f["orders"]), (None, None, None, []))

    def test_light(self):
        st = self.stage(level="normal")
        self.assertEqual(st.contrast(140, "ok"), 140)                  # auto in Normal: the room-light rule alone
        st.s["light"] = "full"
        self.assertEqual([st.contrast(40, t) for t in ("ok", "warning", "fault")], [255, 40, 40])
        st.s["light"] = "soft"
        self.assertEqual([st.contrast(200, "ok"), st.contrast(200, "fault")], [90, 200])

    def test_preview_answers(self):
        d = tempfile.mkdtemp()
        keep = flair.KEPT, flair.STATE, flair.MIRROR
        flair.KEPT, flair.STATE, flair.MIRROR = (os.path.join(d, n) for n in "abc")
        try:
            got = flair.answer({"what": "act:hats", "settings": {"level": "flair"}})
            self.assertTrue(got["ok"] and got["frames"] > 20)
            self.assertFalse(flair.answer({"what": "found:" + next(iter(acts.FOUND))})["ok"])
            for odd in (None, "x", "act:", "act:nope", "x" * 99, ["act"], "card:rank:x"):
                self.assertFalse(flair.answer({"what": odd})["ok"], odd)
            self.assertFalse(flair.answer({"what": "now"})["ok"])
            self.assertEqual(flair.answer({"what": "state"}), {"ok": True, "daemon": None})
            self.assertGreater(flair.answer({"what": "gallery"})["hidden"], 0)
        finally:
            flair.KEPT, flair.STATE, flair.MIRROR = keep


def keys(b):
    """(when it began, what) for everything that was on the glass."""
    out = []
    for t, _, _, key in b.pictures:
        k = ":".join(str(x) for x in key[:2]) if isinstance(key, tuple) else key
        if not out or out[-1][1] != k:
            out.append((t, k))
    return out


class Daemon(unittest.TestCase):
    def test_a_morning_at_maximum_is_varied_and_never_costs_too_much(self):
        def work():
            b = oled_sim.Bench("max", 0.5, clients=1, seed=3, wall=oled_sim.START + 6 * 3600).go()
            return oled_sim.summary(b), keys(b), sorted(b.stage.broken)
        s, k, broken = apart(work)
        self.assertEqual(broken, [])
        shows = [x for _, x in k if x and x.split(":")[0] in ("act", "scene", "card", "event", "duet")]
        self.assertGreater(len(set(shows)), 28)
        for i, x in enumerate(shows):
            if not x.startswith(("event", "card")):
                self.assertNotIn(x, shows[max(0, i - 8):i])
        self.assertLess(dict(s["most"]).get("rest", 0), 0.4)
        self.assertLess(s["bus_share"], 0.25)
        self.assertLess(s["lit_average"], 0.15)
        self.assertLess(s["lit_most"], 0.5)
        self.assertTrue({"page:status", "page:time", "page:network", "page:health"} <= {x for _, x in k})

    def test_normal_never_uses_flair(self):
        def work():
            b = oled_sim.Bench("normal", 0.2, seed=3)
            b.go()
            return b.stage.glass.pictures, {p[3] for p in b.pictures}
        self.assertEqual(apart(work), (0, {None}))

    def test_a_warning_ends_decoration_at_once_and_is_read(self):
        def work():
            b = oled_sim.Bench("max", 0.2, clients=1, seed=5, wall=oled_sim.START + 6 * 3600)
            b.at(301, lambda: (b.status["power"].update(undervoltage_now=True), b.write_status()))
            b.at(420, lambda: b.put("mode", "emergency"))
            b.at(480, lambda: b.put("mode", "normal"))
            b.at(541, lambda: (b.status["services"].update(nginx=False), b.write_status()))
            b.at(600, lambda: (b.status["services"].update(nginx=True), b.status["power"].update(undervoltage_now=False), b.status["ups"]["alert"].update(level="low"), b.write_status()))
            b.go()
            return [(t, ":".join(str(x) for x in k[:2]) if isinstance(k, tuple) else k) for t, _, _, k in b.pictures]
        k = apart(work)
        first = lambda a, z: [x for t, x in k if a <= t <= z]  # noqa: E731
        self.assertEqual(set(first(302.0, 307)), {"page:health"})
        self.assertEqual(set(first(421.0, 479.9)), {None})         # None: drawn by the plain path, as ever
        self.assertEqual(set(first(542.0, 599)), {None})
        self.assertEqual(set(first(604.0, 719)), {None})

    def test_panel_keypad_and_admin(self):
        def work():
            b = oled_sim.Bench("normal", 0.25, seed=5, wall=oled_sim.START + 8 * 3600)
            b.at(60, lambda: b.tell({"flair": {"level": "max", "acts": False, "x": 1}}))
            b.at(100, lambda: b.put("ask.json", json.dumps({"at": b.clock.time(), "play": "scene:sail"})))
            b.at(200, lambda: b.tell({"face": "happy", "text": "Aye!", "seconds": 4, "asked": True}))
            b.at(300, lambda: b.tell({"duet": "storm"}))
            b.at(303, lambda: b.tell({"face": "surprised", "text": "", "seconds": 4, "asked": True, "from": "show"}))
            b.at(400, lambda: b.tell({"locked": True, "code": "1234", "got": 1}))
            kept = []
            b.at(500, lambda: kept.append(json.load(open(os.path.join(b.d, "flair.json")))))
            b.at(600, lambda: b.set(level="normal"))
            b.at(700, lambda: b.put("ask.json", json.dumps({"at": b.clock.time(), "play": "act:hats"})))
            b.go()
            return keys(b), kept[0], json.load(open(os.path.join(b.d, "oled-flair.json"))), sorted(b.stage.broken)
        k, kept, state, broken = apart(work)
        on = lambda t: [x for at, x in k if at <= t][-1]  # noqa: E731
        self.assertEqual((on(59), broken), (None, []))
        self.assertIsNotNone(on(66))
        self.assertEqual(kept["choice"], {"level": "max"})
        self.assertEqual(on(106), "scene:sail")
        self.assertEqual(on(201), "reply:happy")
        self.assertEqual(on(306), "duet:storm")
        self.assertEqual(on(401), "plain:panel")
        self.assertIsNone(on(610))                                 # saved on the admin page: that counts
        self.assertEqual(on(706), "act:hats")                      # played on request, also in Normal
        self.assertIsNone(on(740))
        self.assertEqual(state["level"], "normal")

    def test_cosmetics_do_not_touch_progression_or_its_dice(self):
        """Same day, same seed: with Flair the dice fall no more often, and the save is the plain one's."""
        def work(level):
            b = oled_sim.Bench(level, 0.5, clients=1, seed=11, wall=oled_sim.START + 6 * 3600).go()
            return dict(b.rolls), b.state["xp"]["total"], len(b.state["achievements"])
        a, z = apart(lambda: work("normal")), apart(lambda: work("max"))
        self.assertLessEqual(sum(z[0].values()), sum(a[0].values()) * 1.08)
        self.assertGreater(sum(z[0].values()), sum(a[0].values()) * 0.8)
        self.assertLessEqual(abs(a[1] - z[1]), 45)                   # one shared achievement may fall on another side of the end
        for name in ("piratebox_oled_flair.py", "piratebox_oled_acts.py", "piratebox_oled_pages.py", "piratebox_oled_art.py"):
            with open(os.path.join(ROOT, name)) as f:
                self.assertNotRegex(f.read(), r"piratebox_progression |import piratebox_progression|progression\.(roll|observe|save|award)")

    def test_silly_off_shows_the_character_between_pages_without_jokes(self):
        def work(**s):
            b = oled_sim.Bench("flair", 0.25, silly=False, seed=4, wall=oled_sim.START + 6 * 3600, settings=s).go()
            return keys(b), dict(b.rolls)
        k, rolls = apart(work)
        self.assertEqual(rolls, {})
        groups = {x.split(":")[0] for _, x in k if x}
        self.assertTrue({"page", "rest"} <= groups and not {"found"} & groups)
        self.assertNotIn("event:quip", [x for _, x in k])
        k, _ = apart(lambda: work(quiet=False))
        self.assertEqual({x.split(":")[0] for _, x in k if x}, {"page"})

    def test_real_night_is_asleep_and_day_is_not(self):
        def work(hour):
            b = oled_sim.Bench("max", 0.5, seed=4, wall=oled_sim.START + (hour - 3) * 3600)
            b.lux = 0.5 if hour < 5 else 200.0
            k = keys(b.go())
            return [x for t, x in k if t > 700]
        night, day = apart(lambda: work(2)), apart(lambda: work(13))
        self.assertTrue(any(x.startswith("sleep:") for x in night) and not any(x.startswith(("act:", "scene:")) for x in night), night)
        self.assertTrue(sum(x.startswith(("act:", "scene:")) for x in day) > 12 and not any(x.startswith("sleep:") for x in day), day)

    def test_events_come_once_and_with_real_figures(self):
        def work():
            b = oled_sim.Bench("max", 0.4, silly=False, seed=4, wall=oled_sim.START + 6 * 3600)
            for at, flow in ((300, "discharging"), (600, "idle"), (640, "discharging"), (660, "idle")):
                b.at(at, lambda flow=flow: (b.status["ups"]["inferred"].update(flow=flow), b.write_status()))
            for t in range(800, 1000, 8):                              # a phone at the edge of reach
                b.at(t, lambda t=t: (b.status.update(wifi_clients=t // 8 % 2), b.write_status()))
            b.go()
            return [x for _, x in keys(b) if x and x.startswith("event")]
        got = apart(work)
        self.assertEqual((got.count("event:unplugged"), got.count("event:charger")), (1, 1))
        self.assertLessEqual(got.count("event:guest"), 2)

    def test_the_display_may_come_and_go(self):
        def work():
            b = oled_sim.Bench("max", 0.15, clients=1, seed=5)
            b.at(100, lambda: setattr(b, "gone", True))
            b.at(200, lambda: setattr(b, "gone", False))
            b.go()
            return [p[0] for p in b.pictures], b.code
        t, code = apart(work)
        self.assertEqual(code, 0)
        self.assertFalse([x for x in t if 101 < x < 200])
        self.assertTrue([x for x in t if 200 < x < 225])

    def test_without_the_flair_files_the_daemon_is_the_old_one(self):
        def work():
            oled.piratebox_oled_flair = None
            b = oled_sim.Bench("max", 0.05, seed=5).go()
            return len(b.pictures), b.code
        n, code = apart(work)
        self.assertEqual(code, 0)
        self.assertGreater(n, 50)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
