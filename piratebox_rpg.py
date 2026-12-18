#!/usr/bin/env python3
"""Voyages, standing orders, records and anniversaries (2026-12-16).

Part of Progression (piratebox_progression.py), which calls step() once per
tick and remains the only writer: everything here lives in state["rpg"] and
is saved, backed up and recovered with the rest. This module never reads a
file, awards XP itself or draws; it returns events. Design, limits and how GPS
can join later: docs/VOYAGES-AND-ORDERS.md.

Rules that hold throughout:
  - Unknown is unknown. Missing telemetry pauses a clock; it never counts as
    "at sea" or "offline" and never fails anything.
  - Nothing is lost by ignoring orders, shutting down, unplugging hardware or
    staying home. Orders never fail; at most a stale one is quietly swapped.
  - No order or award asks for a transmission, an empty battery or an
    emergency exercise.
  - Records hold counts, times and durations. No place, name or message.
"""
import math
import random
import time

VOYAGE_MIN_S = 1800.0        # at sea this long before it is a voyage at all
IN_PORT_S = 900.0            # external power this long ends one (a top-up does not)
FALSE_START_S = 300.0        # ...and this long drops one that never qualified
MOORED_S = 3 * 3600.0        # on battery but cabled to shore this long: in port
LAYOVER_MAX_S = 12 * 3600.0  # switched off longer than this: the next is a new one
DARK_MAX_S = 2 * 3600.0      # no power telemetry for this long: close the record
VOYAGES_KEPT = 60
MESH_FRESH_S = 3 * 86400.0

ENDINGS = {
    "port": "Made port",
    "lamps": "Lamps ran low, shut down in good order",
    "lights": "Lights out in good order",
    "lost": "The log breaks off - power was lost",
    "dark": "The log is incomplete - no power readings",
}


def default() -> dict:
    return {
        "voyage": None,          # the one in progress, see _cast_off()
        "voyages": [],           # finished, oldest first, newest VOYAGES_KEPT
        "voyage_count": 0,       # lifetime number; also the next one's number
        "tally": {},             # monotonic lifetime counts that orders measure
        "gauge": {},             # latest values (mesh counts)
        "records": {},           # name -> {"v": value, "t": when}
        "orders": {},            # slot -> the order in force
        "next": {},              # slot -> not before this time
        "done": {},              # order id -> times completed
        "last": {},              # slot -> the order it held before
        "dawn": None,            # the last day whose dawn was counted
        "voyage_day": None,      # the last day a voyage was counted
        "offline_s": 0.0,        # current stretch without internet
        "mesh_hour": [0, 0],     # [hour, packets already counted in it]
        "mesh_seen": 0.0,
        "odo": [0, 0, 0],        # GNSS odometer last seen: [run, metres, climb]
        "gnss_seen": 0.0,        # last time there was a fix
        "travel_day": [0, 0],    # [yyyymmdd, metres travelled that day]
        "years": 0,              # anniversaries already marked
        "boot": None,
        "clean": None,           # did the last run end in good order?
    }


def valid(r) -> bool:
    """Shape check used by progression.valid_state()."""
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)  # noqa: E731
    if not isinstance(r, dict):
        return False
    for key in ("tally", "gauge", "next", "done"):
        if not isinstance(r.get(key, {}), dict) or not all(num(v) for v in r.get(key, {}).values()):
            return False
    for key in ("records", "orders"):
        if not isinstance(r.get(key, {}), dict) or not all(isinstance(v, dict) for v in r.get(key, {}).values()):
            return False
    if not all(num(x.get("v")) for x in r.get("records", {}).values()):
        return False
    if not all(num(o.get("base")) and num(o.get("target")) and num(o.get("at")) and isinstance(o.get("id"), str)
               for o in r.get("orders", {}).values()):
        return False
    v = r.get("voyage")
    if v is not None and not (isinstance(v, dict) and all(num(v.get(k)) for k in ("at", "last", "sea", "port", "moored", "dark"))):
        return False
    if not isinstance(r.get("last", {}), dict):
        return False
    if not isinstance(r.get("voyages", []), list) or not all(
            isinstance(x, dict) and all(num(x.get(k)) for k in ("n", "at", "sea")) for x in r.get("voyages", [])):
        return False
    mh = r.get("mesh_hour", [0, 0])
    return isinstance(mh, list) and len(mh) == 2 and all(num(x) for x in mh) and all(
        num(r.get(k, 0)) for k in ("voyage_count", "offline_s", "mesh_seen", "gnss_seen", "years")) and (
        isinstance(r.get("travel_day", [0, 0]), list) and len(r.get("travel_day", [0, 0])) == 2 and all(num(x) for x in r.get("travel_day", [0, 0]))) and (
        isinstance(r.get("odo", []), list) and len(r.get("odo", [0, 0, 0])) == 3 and all(num(x) for x in r.get("odo", [])))


def duration(seconds) -> str:
    m = int(seconds // 60)
    d, h, m = m // 1440, m // 60 % 24, m % 60
    return f"{d}d {h}h" if d else (f"{h}h {m:02d}m" if h else f"{m}m")


# --- What the daemon already knows, in the shape step() uses ----------------

def world(status, stale, fieldsync, mesh, hardware, healthy, boot, boot_uptime, gnss=None) -> dict:
    """Pure. Any source may be missing (None/{}/stale); its values are None."""
    st = status if isinstance(status, dict) and not stale else {}
    ups = st.get("ups") if isinstance(st.get("ups"), dict) else {}
    part = lambda d, k: d.get(k) if isinstance(d.get(k), dict) else {}  # noqa: E731
    source = part(ups, "inferred").get("power_source") if ups.get("monitor") == "AVAILABLE" else None
    up = part(fieldsync or {}, "uplink")
    carrier, net = up.get("carrier"), up.get("state")
    ts = part(st, "time_source")
    runs = part(fieldsync or {}, "stats").get("supply_runs")
    ok, want = hardware.get("ds18b20_probes_ok"), hardware.get("ds18b20_probes_commissioned")
    number = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None  # noqa: E731
    # Two running totals and "is there a fix" - the coordinates in the same
    # file stop here and never reach Progression's state.
    odo = part(gnss or {}, "odometer")
    odo = [number(odo.get(k)) for k in ("run", "metres", "climb_m")]
    return {
        "source": source if source in ("battery", "external") else None,
        "shore": carrier if isinstance(carrier, bool) else None,
        "online": (net == "internet") if isinstance(net, str) and net != "unknown" else None,
        "percent": number(part(ups, "estimated").get("percent")),
        "volts": number(part(ups, "measured").get("battery_voltage_v")),
        "watts": number(part(ups, "derived").get("battery_power_w")),
        "low": part(ups, "alert").get("level") in ("low", "critical"),
        "clients": number(st.get("wifi_clients")),
        "supply_runs": number(runs),
        "mesh": mesh if isinstance(mesh, dict) else None,
        "healthy": bool(healthy),
        "probes": (want > 0 and ok == want) if isinstance(ok, int) and isinstance(want, int) else None,
        "time_ok": time_known(ts),
        "odo": None if None in odo else odo, "gnss_fix": (gnss or {}).get("state") == "fix",
        "boot": boot, "boot_uptime": boot_uptime,
    }


def time_known(ts) -> bool:
    """Is the wall clock good enough for dates? (status.json "time_source",
    docs/TIMEKEEPING.md.) An RTC that had no usable time does not count."""
    clock = ts.get("clock")
    if isinstance(clock, dict) and clock.get("source"):
        return clock["source"] != "unsynchronized"
    return bool(ts.get("ntp_synchronized")) or bool(ts.get("rtc_detected"))


def mesh_counts(public) -> dict:
    """The few anonymous counts Progression uses from the mesh daemon's
    visitor-safe public.json. Whatever the operator hid there is absent here."""
    act = public.get("activity") if isinstance(public, dict) else None
    if not isinstance(act, dict):
        return {}
    out = {k: int(act[k]) for k in ("heard_1h", "heard_24h", "heard_ever") if isinstance(act.get(k), (int, float))}
    rows = [[int(r[0]), int(r[1])] for r in act.get("history") or []
            if isinstance(r, list) and len(r) > 1 and isinstance(r[0], (int, float)) and isinstance(r[1], (int, float))]
    if rows:
        out["hours"] = rows[-48:]
    return out


def nodes_since(nodes, trips) -> dict:
    """{trip id: different stations heard by radio since it started}."""
    heard = [n.get("heard_live") for n in nodes if isinstance(n, dict)]
    return {str(t["id"]): sum(1 for h in heard if isinstance(h, (int, float)) and h >= t["started"]) for t in trips}


# --- Small helpers -------------------------------------------------------

def _add(r, name, amount):
    r["tally"][name] = r["tally"].get(name, 0) + amount


def _record(r, name, value, now) -> bool:
    old = r["records"].get(name)
    if old is not None and value <= old["v"]:
        return False
    r["records"][name] = {"v": value, "t": now}
    return True


def _event(kind, label, xp=0, banner=None):
    return {"kind": kind, "label": label, "xp": xp, "banner": banner}


# --- Voyages -------------------------------------------------------------

def _cast_off(r, w, now, visitors) -> dict:
    return {
        "at": now, "last": now, "sea": 0.0, "n": None, "boot": w["boot"],
        "port": 0.0, "moored": 0.0, "dark": 0.0,
        "pct": [w["percent"], w["percent"]], "volts": [w["volts"], w["volts"]], "wh": 0.0,
        "crew": 0, "visitors0": visitors, "packets0": r["tally"].get("packets", 0), "stations": 0,
        "supply0": w["supply_runs"], "low": False, "stops": 0, "stop": None, "night": 0,
    }


def _finish_voyage(state, r, v, how) -> list:
    """Close `v` exactly once: it leaves r["voyage"] in the same step that its
    record and reward are made, and all of it is saved together."""
    r["voyage"] = None
    if v["n"] is None:
        return []
    rec = {
        "n": v["n"], "at": round(v["at"]), "end": round(v["last"]), "sea": round(v["sea"]), "how": how,
        "pct": v["pct"], "volts": v["volts"], "wh": round(v["wh"], 1), "crew": v["crew"],
        "visitors": max(0, state["stats"]["total_client_encounters"] - v["visitors0"]),
        "packets": max(0, r["tally"].get("packets", 0) - v["packets0"]), "stations": v["stations"],
        "resupplied": v.get("resupplied", 0), "low": v["low"], "stops": v["stops"],
        "marks": v.get("marks", [])[:4],
        # None = no satellite fix on this voyage, not "went nowhere"
        "m": round(v["dist"]) if v.get("nav") else None, "climb": round(v.get("climb", 0)) if v.get("nav") else None,
    }
    r["voyages"] = (r["voyages"] + [rec])[-VOYAGES_KEPT:]
    first = r["records"].get("voyage") is None
    best = _record(r, "voyage", rec["sea"], rec["end"])
    if rec["m"]:
        _record(r, "distance", rec["m"], rec["end"])
    hours = v["sea"] / 3600.0
    # One voyage a day counts toward orders, achievements and XP, however many
    # times the charger is pulled. Every one is still written in the log.
    day = time.strftime("%Y-%m-%d", time.localtime(v["last"]))
    counted = r["voyage_day"] != day
    if counted:
        r["voyage_day"] = day
        _add(r, "voyages", 1)
    label = f"Voyage {rec['n']}: {duration(rec['sea'])} at sea"
    if best and not first:
        label += ", the longest yet"
    return [_event("voyage", label, xp=min(15, 5 + 2 * int(hours)) if counted else 0,
                   banner=("VOYAGE LOGGED", f"No. {rec['n']}  {duration(rec['sea'])}"))]


def _voyage_step(state, r, w, now, dt) -> list:
    v, events = r["voyage"], []
    if v is not None and v["boot"] != w["boot"]:
        # Switched off and on again mid-voyage.
        away = now - v["last"]
        v["stop"] = v["stop"] or "lost"
        if w["time_ok"] and away > LAYOVER_MAX_S:
            events += _finish_voyage(state, r, v, v["stop"])
            v = None
        else:
            v.update(boot=w["boot"], stops=v["stops"] + 1, port=0.0, moored=0.0, dark=0.0, resumed=False)
    if v is None:
        if w["source"] != "battery" or w["shore"] is True:
            return events
        v = r["voyage"] = _cast_off(r, w, now, state["stats"]["total_client_encounters"])
    ending = lambda: "port" if v.get("resumed", True) else (v["stop"] or "port")  # noqa: E731

    if w["source"] is None:
        v["dark"] += dt
        if v["dark"] >= DARK_MAX_S:
            events += _finish_voyage(state, r, v, "dark")
        return events
    v["dark"] = 0.0
    if w["source"] == "external":
        v["port"] += dt
        if v["port"] >= (IN_PORT_S if v["n"] else FALSE_START_S):
            events += _finish_voyage(state, r, v, ending())
        return events
    v["port"] = 0.0
    if w["shore"] is True:             # on battery, but tied up alongside
        v["moored"] += dt
        if w["supply_runs"] is not None and v["supply0"] is not None:
            v["resupplied"] = max(v.get("resupplied", 0), int(w["supply_runs"] - v["supply0"]))
        if v["moored"] >= (MOORED_S if v["n"] else FALSE_START_S):
            events += _finish_voyage(state, r, v, ending())
        return events

    # Under way.
    v["moored"] = 0.0
    v["resumed"], v["stop"] = True, None
    v["last"], v["sea"] = now, v["sea"] + dt
    for key, value in (("pct", w["percent"]), ("volts", w["volts"])):
        if value is not None:
            v[key] = [value if v[key][0] is None else v[key][0], value]
    if w["watts"] is not None:
        v["wh"] += abs(w["watts"]) * dt / 3600.0
    v["crew"] = max(v["crew"], int(w["clients"] or 0))
    if w.get("gnss_fix"):
        v["nav"] = True
    dist, climb = w.get("moved", (0, 0))
    v["dist"], v["climb"] = v.get("dist", 0) + dist, v.get("climb", 0) + climb
    v["low"] = v["low"] or w["low"]
    if w["mesh"]:
        v["stations"] = max(v["stations"], w["mesh"].get("heard_1h", 0))
    if w["time_ok"]:
        hour = time.localtime(now).tm_hour
        v["night"] |= (1 if hour == 0 else 0) | (2 if v["night"] & 1 and hour == 5 else 0)
    if v["n"] is None and v["sea"] >= VOYAGE_MIN_S:
        r["voyage_count"] += 1
        v["n"] = r["voyage_count"]
        _add(r, "sea_h", v["sea"] / 3600.0)
        events.append(_event("depart", f"Voyage {v['n']} under way", banner=("UNDER WAY", f"Voyage No. {v['n']}")))
    elif v["n"] is not None:
        _add(r, "sea_h", dt / 3600.0)
    return events


def under_way(state) -> bool:
    """A real voyage, at sea right now (not stopped in port)."""
    v = state["rpg"]["voyage"]
    return bool(v and v["n"] and v["port"] == 0 and v["moored"] == 0 and v["dark"] == 0)


def mark_stop(state, shutting_down_low: bool) -> None:
    """The daemon is stopping in good order. If the same boot carries on (an
    update), step() forgets this; after a reboot it says how the run ended."""
    r = state["rpg"]
    r["clean"] = True
    if r["voyage"] is not None:
        r["voyage"]["stop"] = "lamps" if shutting_down_low else "lights"


def start(state, boot) -> list:
    """Once per daemon start. Notices a run that ended without a goodbye."""
    r, events = state["rpg"], []
    if r["boot"] is not None and boot is not None and r["boot"] != boot and r["clean"] is False:
        _add(r, "power_losses", 1)
        events.append(_event("recovery", "Lost power without warning, and came back"))
    if r["boot"] == boot and r["voyage"] is not None:
        r["voyage"]["stop"] = None
    if r["voyage"] is not None:        # fields a later version may have added
        r["voyage"] = {**_cast_off(r, dict.fromkeys(("boot", "percent", "volts", "supply_runs")),
                                   r["voyage"]["at"], state["stats"]["total_client_encounters"]), **r["voyage"]}
    r["boot"], r["clean"] = boot, False
    return events


# --- Standing orders -------------------------------------------------------
# (name, what to do, tally or gauge measured, target, unit, what it needs)
# "~x" measures the best value of gauge x since the order was given; anything
# else the growth of that tally. All of it happens by itself in ordinary use.

ORDERS = {
    "watch": {
        "steady":   ("Steady Watch", "Keep a healthy watch for 12 hours.", "healthy_h", 12, "h", None),
        "lantern":  ("Keep the Lantern Lit", "Stay running through 6 hours of night.", "night_h", 6, "h", "time"),
        "ear":      ("An Ear to the Wind", "Hear 200 packets on the mesh.", "packets", 200, "", "mesh"),
        "sails":    ("Count the Sails", "Hear 25 different stations within a day.", "~heard_24h", 25, "", "mesh"),
        "gangway":  ("Gangway Down", "Welcome a visitor aboard.", "visitors", 1, "", None),
        "word":     ("Fresh Tidings", "Take on one fresh load of news.", "supply_runs", 1, "", "shore"),
        "headway":  ("Make Headway", "Travel 2 kilometres.", "travel_km", 2, " km", "gnss"),
    },
    "passage": {
        "longhaul": ("The Long Haul", "Put in 120 healthy hours.", "healthy_h", 120, "h", None),
        "shakedown": ("Shakedown Cruise", "Complete a voyage, however short.", "voyages", 1, "", "ups"),
        "sealegs":  ("Sea Legs", "Spend 5 hours at sea, over any number of voyages.", "sea_h", 5, "h", "ups"),
        "wide":     ("Wide Horizon", "Hear 5,000 packets on the mesh.", "packets", 5000, "", "mesh"),
        "company":  ("Good Company", "Welcome visitors on 5 occasions.", "visitors", 5, "", None),
        "stores":   ("Well Stocked", "Take on 3 fresh loads of news.", "supply_runs", 3, "", "shore"),
        "nights":   ("Seven Lanterns", "Stay running through 50 hours of night.", "night_h", 50, "h", "time"),
        "outings":  ("Out and About", "Travel at least a kilometre on 3 different days.", "travel_days", 3, " days", "gnss"),
        "hills":    ("Up Hill and Down", "Climb 250 metres in all while travelling.", "climb_m", 250, " m", "gnss"),
        "courses":  ("New Waters", "Travel 25 kilometres, in as many stages as you like.", "travel_km", 25, " km", "gnss"),
    },
    "charter": {
        "thousand": ("Thousand-Hour Charter", "Put in 1,000 healthy hours.", "healthy_h", 1000, "h", None),
        "passages": ("Ten Passages", "Complete 10 voyages.", "voyages", 10, "", "ups"),
        "post":     ("The Listening Charter", "Hear 50,000 packets on the mesh.", "packets", 50000, "", "mesh"),
        "chart":    ("The Long Passage", "Travel 500 kilometres, in as many stages as you like.", "travel_km", 500, " km", "gnss"),
        "harbour":  ("Harbour Master", "Welcome visitors on 50 occasions.", "visitors", 50, "", None),
    },
    # Sealed orders: the public text never says what is in them.
    "sealed": {
        "dawn":     ("Sealed Orders", "", "dawns", 3, "", "time"),
        "fleet":    ("Sealed Orders", "", "~heard_1h", 35, "", "mesh"),
        "stranger": ("Sealed Orders", "", "strangers", 1, "", None),
    },
}
SLOTS = {        # XP, pause after completion, quietly swapped after
    "watch":   (8, 20 * 3600.0, 7 * 86400.0),
    "passage": (25, 4 * 86400.0, 35 * 86400.0),
    "charter": (100, 7 * 86400.0, None),
    "sealed":  (40, 30 * 86400.0, 21 * 86400.0),
}
SEALED_TEXT = "The seal breaks when it is done."
SEALED_CHANCE_PER_DAY = 1 / 25
SEALED_AFTER_ORDERS = 5


def _can(r, need, w, now) -> bool:
    return {
        None: True, "time": w["time_ok"], "ups": w["source"] is not None, "shore": w["supply_runs"] is not None,
        "mesh": 0 <= now - r["mesh_seen"] < MESH_FRESH_S,
        "gnss": 0 <= now - r["gnss_seen"] < MESH_FRESH_S,
    }[need]


def order_progress(r, order, spec) -> float:
    if spec[2].startswith("~"):
        return order.get("peak", 0)
    return max(0, r["tally"].get(spec[2], 0) - order["base"])


def _orders_step(state, r, w, now) -> list:
    events = []
    for slot, (xp, pause, stale) in SLOTS.items():
        order = r["orders"].get(slot)
        spec = ORDERS[slot].get(order["id"]) if order else None
        if order and spec is None:             # a definition that no longer exists
            del r["orders"][slot]
            continue
        if order:
            if spec[2].startswith("~"):
                order["peak"] = max(order.get("peak", 0), r["gauge"].get(spec[2][1:], 0))
            progress = order_progress(r, order, spec)
            if progress >= order["target"]:
                del r["orders"][slot]
                r["done"][order["id"]] = r["done"].get(order["id"], 0) + 1
                r["next"][slot] = now + pause
                r["last"][slot] = order["id"]
                _add(r, "orders", 1)
                if slot == "sealed":
                    _add(r, "sealed", 1)
                events.append(_event("order", f"Order carried out: {spec[0]}", xp, ("ORDER DONE", spec[0])))
            elif stale and now - order["at"] > stale and progress < order["target"] / 2:
                del r["orders"][slot]          # no entry, no penalty
                r["last"][slot] = order["id"]
            continue
        wait = r["next"].get(slot, 0)
        if wait - now > pause:                 # the clock was wrong when this was set
            wait = r["next"][slot] = now + pause
        if not w["time_ok"] or now < wait:
            continue
        serial = r["tally"].get("orders", 0)
        rng = random.Random(f"{state['device'].get('name')}/{slot}/{serial}/{int(now // 86400)}")
        if slot == "sealed":
            r["next"][slot] = now + 86400.0    # one draw a day
            if serial < SEALED_AFTER_ORDERS or rng.random() >= SEALED_CHANCE_PER_DAY:
                continue
        last = r["last"].get(slot)
        pick = [i for i, d in ORDERS[slot].items() if i != last and _can(r, d[5], w, now)]
        if not pick:
            continue
        oid = rng.choice(sorted(pick))
        spec = ORDERS[slot][oid]
        # A charter comes round again, half as long again each time.
        target = round(spec[3] * (1 + 0.5 * r["done"].get(oid, 0))) if slot == "charter" else spec[3]
        r["orders"][slot] = {"id": oid, "at": now, "target": target,
                             "base": 0 if spec[2].startswith("~") else r["tally"].get(spec[2], 0)}
    return events


# --- Everything else that is counted ------------------------------------------

def _mesh_step(r, w, now) -> None:
    m = w["mesh"]
    if not m:
        return
    for k in ("heard_1h", "heard_24h", "heard_ever"):
        if k in m:
            r["gauge"][k] = m[k]
    hours = m.get("hours") or []
    if not hours:
        return
    hour, counted = r["mesh_hour"]
    if hour == 0:                         # first sight: count from here on
        r["mesh_hour"] = list(hours[-1])
        r["mesh_seen"] = now
        return
    for h, packets in hours:
        if h < hour:
            continue
        new = packets - counted if h == hour else packets
        if new > 0:
            _add(r, "packets", new)
            r["mesh_seen"] = now
        hour, counted = h, packets
    r["mesh_hour"] = [hour, counted]


def _gnss_step(r, w, now) -> None:
    """Growth of the supervisor's odometer since the last tick. It starts at
    zero with each run of that service, and it already left out stationary
    drift, jumps and poor fixes (piratebox_gnss.Odometer)."""
    w["moved"] = (0, 0)
    if w.get("gnss_fix"):
        r["gnss_seen"] = now
    odo = w.get("odo")
    if odo is None:
        return
    last, r["odo"] = r["odo"], list(odo)
    if last[0] == 0:                      # first sight: count from here on
        return
    base = last[1:] if last[0] == odo[0] else (0, 0)
    w["moved"] = (max(0, odo[1] - base[0]), max(0, odo[2] - base[1]))
    if w["moved"][0]:
        _add(r, "travel_km", w["moved"][0] / 1000.0)
        # A day out: at least a kilometre in it, by the local calendar.
        today = int(time.strftime("%Y%m%d", time.localtime(now)))
        day, metres = r["travel_day"]
        metres = w["moved"][0] + (metres if day == today else 0)
        if w.get("time_ok") and metres >= 1000 and (day != today or metres - w["moved"][0] < 1000):
            _add(r, "travel_days", 1)
        r["travel_day"] = [today, metres]
    if w["moved"][1]:
        _add(r, "climb_m", w["moved"][1])


def _counts_step(state, r, w, now, dt) -> None:
    t, hours = r["tally"], dt / 3600.0
    if w["healthy"]:
        _add(r, "healthy_h", hours)
    if w["probes"]:
        _add(r, "probe_h", hours)
    t["visitors"] = max(t.get("visitors", 0), state["stats"]["total_client_encounters"])
    if w["supply_runs"] is not None:
        t["supply_runs"] = max(t.get("supply_runs", 0), w["supply_runs"])
    if w["time_ok"]:
        local = time.localtime(now)
        if local.tm_hour >= 22 or local.tm_hour < 6:
            _add(r, "night_h", hours)
        today = time.strftime("%Y-%m-%d", local)
        if local.tm_hour == 5 and r["dawn"] != today:
            r["dawn"] = today
            _add(r, "dawns", 1)
    if w["online"] is False:
        r["offline_s"] += dt
        _add(r, "offline_h", hours)
        _record(r, "offline", r["offline_s"], now)
    elif w["online"]:
        r["offline_s"] = 0.0
    if w["boot_uptime"]:
        _record(r, "run", w["boot_uptime"], now)
    if r["gauge"].get("heard_24h"):
        _record(r, "stations", r["gauge"]["heard_24h"], now)


def note_arrival(state, idle_before) -> None:
    """A visitor arrived after `idle_before` seconds alone."""
    if idle_before >= 86400:
        _add(state["rpg"], "strangers", 1)


def _anniversary_step(state, r, w, now) -> list:
    born = state["device"].get("born_at")
    if not w["time_ok"] or not born or now < born:
        return []
    a, b = time.localtime(born), time.localtime(now)
    years = b.tm_year - a.tm_year - ((b.tm_mon, b.tm_mday) < (a.tm_mon, a.tm_mday))
    if years <= r["years"]:
        return []
    r["years"] = years                  # only the latest, if it slept through some
    s, t = state["stats"], r["tally"]
    label = (f"{years} year{'s' if years > 1 else ''} since first light: {int(s['lifetime_uptime_seconds'] // 86400)} days "
             f"running, {r['voyage_count']} voyages, {s['total_client_encounters']} visitors")
    return [_event("anniversary", label, 100, ("ANNIVERSARY", f"{years} year{'s' if years > 1 else ''} afloat"))]


def step(state, w, now, dt) -> list:
    """One tick. Mutates state["rpg"] only; the caller applies the events."""
    r = state["rpg"]
    _mesh_step(r, w, now)
    _gnss_step(r, w, now)
    _counts_step(state, r, w, now, dt)
    return (_voyage_step(state, r, w, now, dt) + _orders_step(state, r, w, now)
            + _anniversary_step(state, r, w, now))


def note_mark(state, name) -> None:
    """An achievement earned at sea is written into that voyage's record."""
    if under_way(state):
        state["rpg"]["voyage"].setdefault("marks", []).append(name)


# --- Public view ---------------------------------------------------------

def public(state) -> dict:
    """Allow-listed, for build_public_summary(). No places and no names."""
    r = state["rpg"]
    day = lambda t: time.strftime("%Y-%m-%d", time.localtime(t))  # noqa: E731
    v = r["voyage"]
    orders = []
    for slot in ("watch", "passage", "charter", "sealed"):
        o = r["orders"].get(slot)
        spec = ORDERS[slot].get(o["id"]) if o else None
        if spec is None:
            continue
        if slot == "sealed":
            orders.append({"slot": slot, "name": spec[0], "text": SEALED_TEXT, "done": None, "target": None, "unit": ""})
        else:
            text = spec[1] if o["target"] == spec[3] else spec[1].replace(f"{spec[3]:,}", f"{o['target']:,}")
            orders.append({"slot": slot, "name": spec[0], "text": text, "unit": spec[4],
                           "done": min(int(order_progress(r, o, spec)), o["target"]), "target": o["target"]})
    return {
        "voyage": {"n": v["n"], "sea": round(v["sea"]), "in_port": not under_way(state)} if v and v["n"] else None,
        "voyages": [{
            "n": x["n"], "day": day(x["at"]), "sea": x["sea"], "ending": ENDINGS.get(x.get("how"), ENDINGS["dark"]),
            "pct": x.get("pct"), "wh": x.get("wh"), "crew": x.get("crew"), "visitors": x.get("visitors"),
            "packets": x.get("packets"), "stations": x.get("stations"), "resupplied": x.get("resupplied"),
            "marks": x.get("marks", []), "m": x.get("m"), "climb": x.get("climb"),
        } for x in reversed(r["voyages"][-12:])],
        "voyage_count": r["voyage_count"] - (1 if v and v["n"] else 0),
        "travel_km": round(r["tally"].get("travel_km", 0), 1),
        "sea_hours": round(r["tally"].get("sea_h", 0), 1),
        "orders": orders,
        "orders_done": r["tally"].get("orders", 0),
        "records": {k: {"v": round(x["v"]), "day": day(x.get("t") or 0)} for k, x in r["records"].items()},
    }
