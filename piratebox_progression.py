#!/usr/bin/env python3
#
# PirateBox Progression - a lightweight, persistent personality/history
# subsystem underneath Silly Mode (see piratebox_oled_daemon.py's "SILLY
# MODE" header for that layer's own design). Imported in-process by the
# OLED daemon - not a separate service, not a database, not a network
# call anywhere in this file.
#
# WHAT THIS FILE OWNS, so piratebox_oled_daemon.py doesn't have to:
#   - Durable state: XP/levels/titles, lifetime aggregate stats,
#     achievements, a small bounded "personality weights" vector, and a
#     locally-generated device identity - persisted to
#     /var/lib/piratebox-oled/progression.json (real disk, survives
#     reboot and Silly Mode being toggled off - explicitly NOT /tmp).
#   - Anti-farming: a generic cooldown/daily-cap helper used by every
#     XP source and every rare-event repeat check.
#   - The rarity/event engine: named "families" of alternate reactions
#     for situations the OLED daemon already detects (a client
#     arriving, waking up, the periodic flourish beat, plain ambient
#     idling), each with a common default plus uncommon/rare/legendary/
#     secret alternates gated by conditions, cooldowns, and history -
#     so a familiar moment can occasionally produce something the
#     operator has never seen before, even after months of daily use.
#   - A small, bounded, deterministic "personality weights" vector
#     (sociability/vigilance/resilience) - NOT machine learning, just a
#     clamped exponential moving average nudged by real history, used
#     only to gently bias which alternate a family roll favors.
#   - Clean extension points for hardware that is purchased/planned -
#     a signal registry a commissioning round registers a real reader
#     into (piratebox_bh1750.py's ambient_lux is the first: registered
#     by piratebox_oled_daemon.py at startup, 2026-09-07 - this file
#     itself still never imports or knows about the sensor directly),
#     without this file ever fabricating a reading for hardware that
#     isn't there or hasn't been. INA226, BME280, DS18B20, a future RGB
#     status light, and a future GPS/travel capability remain NOT YET
#     commissioned - no reader exists for any of them yet. (The DS3231
#     RTC is also fully commissioned, but integrates at the OS/kernel
#     level - system clock, not this registry - so it has no entry
#     here at all; see docs/RTC-TIME-READINESS-DESIGN.md.) See
#     "HARDWARE SIGNAL
#     EXTENSION POINTS" below.
#
# PRIVACY / ANTI-FARMING, BY CONSTRUCTION:
#   - No MAC address, IP, hostname, or per-client identity is ever read,
#     stored, or referenced anywhere in this file - every client-related
#     counter here is derived from status.json's existing
#     `wifi_clients` AGGREGATE integer, the exact same field every OLED
#     page already reads. This file cannot build a client identity
#     database even by accident - the data to do so never reaches it.
#   - Every repeatable XP source goes through `award_once()` below,
#     which enforces a cooldown and/or a daily cap - reconnecting the
#     same (or any) device over and over cannot produce unlimited XP.
#   - Progression NEVER unlocks or gates any core PirateBox capability
#     (networking, hostapd/dnsmasq/nginx/php-fpm, Emergency Mode). Every
#     reward this file can produce is cosmetic: XP, a level, a title, an
#     achievement flag, a personality-weight nudge, or a suggested
#     Silly Mode render - nothing here is ever consulted by anything
#     outside the OLED daemon's own display logic.
#
# PERSISTENCE / RELIABILITY:
#     (Reworked 2026-12-16 - docs/PROGRESSION-RELIABILITY.md.)
#   - Saver (below) owns every write: every SAVE_INTERVAL_SECONDS, sooner
#     after something notable, and once more when the daemon stops. An
#     unexpected power cut costs minutes, never days.
#   - Writes are atomic (temp file, fsync, rename, directory fsync). The
#     previous good save is kept beside it, plus a daily copy.
#   - A damaged save is never overwritten: it is set aside and the newest
#     valid copy is used. Only a device with no save at all starts fresh.
#     None of this can crash the daemon or affect Core.
#   - One writer: the OLED daemon, holding an exclusive lock.
#   - Schema-versioned (`SCHEMA_VERSION`) so a future format change can
#     migrate old files instead of discarding them.

import fcntl
import json
import math
import os
import random
import time

import piratebox_rpg as rpg

DATA_DIR = "/var/lib/piratebox-oled"
DATA_FILE = os.path.join(DATA_DIR, "progression.json")
SCHEMA_VERSION = 1

SAVE_COALESCE_SECONDS = 45.0   # minimum gap between writes, however many
                                 # notable events fire - bounds SD-card wear
SAVE_INTERVAL_SECONDS = 300.0  # routine save even when nothing notable
                                 # happened: the most an unexpected power cut
                                 # can cost (~6 KB a time)
DAILY_COPY_SECONDS = 86400.0
MAX_DAMAGED_KEPT = 3

# --- Small local word lists for a fully offline, no-personal-info,
# no-cloud device identity - generated once, stored, never regenerated
# unless the operator explicitly resets progression. ---
_NAME_ADJECTIVES = [
    "Rusty", "Salty", "Foggy", "Iron", "Quiet", "Restless", "Lucky",
    "Windward", "Hollow", "Brine", "Ember", "Tidal", "Drifting", "Old",
]
_NAME_NOUNS = [
    "Gull", "Anchor", "Compass", "Lantern", "Barnacle", "Tern", "Skiff",
    "Beacon", "Kraken", "Petrel", "Driftwood", "Sextant", "Ledger", "Buoy",
]


def _default_state() -> dict:
    now = time.time()
    return {
        "schema_version": SCHEMA_VERSION,
        "device": {
            "name": None,           # filled in once by ensure_identity()
            "born_at": now,
        },
        "xp": {"total": 0, "level": 1},
        "uptime_accumulator_seconds": 0.0,   # carries the sub-hour remainder
        "stats": {
            "lifetime_uptime_seconds": 0.0,
            "boots_observed": 0,
            "total_client_encounters": 0,     # count of 0->N arrival events
            "max_simultaneous_clients": 0,
            "emergency_exercises": 0,
            "ssh_sessions_observed": 0,
            "silly_days_used": 0,
            "external_radio_commissioned": False,
            "ds18b20_full_bus_confirmed": False,  # every currently-commissioned
                                             # DS18B20 probe was healthy at the
                                             # same moment at least once - a
                                             # one-time latch, never re-checked
                                             # against a hardcoded probe count
                                             # (see observe_tick()'s own comment)
            "rare_events_witnessed": 0,    # count of rare/legendary/secret-tier
                                             # variants ever chosen by roll_event() -
                                             # an aggregate only, never which ones
        },
        "achievements": [],            # list of achievement ids, unlocked order
        "achievement_unlocked_at": {},  # id -> unix ts (best-effort; ids unlocked
                                          # before this field existed have no entry -
                                          # see build_public_summary()'s handling)
        "history": [],                 # bounded Captain's Log entries - see
                                          # _append_history() - {"ts","kind","label"}
        "weights": {"sociability": 0.5, "vigilance": 0.5, "resilience": 0.5,
                    "wanderlust": 0.2, "attunement": 0.2},   # earned from nothing
        "_ssh_last_at": 0.0,
        "rpg": rpg.default(),          # voyages, standing orders, records
        "cooldowns": {},               # key -> {"last": ts, "day": "YYYY-MM-DD", "count": n}
        "seen_events": {},             # event id -> {"count": n, "last": ts}
        "milestones_shown": [],        # uptime-day thresholds already awarded
        "updated_at": now,
    }


HISTORY_MAX_ENTRIES = 300   # Captain's Log stays sparse/durable, not a raw event
                             # log - bounded by count, oldest trimmed, matching
                             # this project's existing bounded-history convention
                             # (piratebox_status_helper.sh's own boot_events/
                             # undervoltage_daily lists use the same discipline).


# When the log is full these go first (oldest first), so years of small
# entries can never push out a first voyage or a rank.
_MINOR_KINDS = ("rare_event", "order", "recovery")      # then voyages, then the rest


def _append_history(state: dict, kind: str, label: str, now: float) -> None:
    """kind: "achievement" / "level_up" / "title_change" / "rare_event" /
    "voyage" / "order" / "anniversary" / "recovery".
    `label` must already be spoiler-safe and human-readable - callers
    are responsible for that (see check_achievements(), observe_tick(),
    and roll_event() below for what each kind actually puts here)."""
    state["history"].append({"ts": now, "kind": kind, "label": label})
    while len(state["history"]) > HISTORY_MAX_ENTRIES:
        old = state["history"][:-1]
        del state["history"][next((i for kinds in (_MINOR_KINDS, ("voyage",)) for i, e in enumerate(old)
                                   if e.get("kind") in kinds), 0)]


def _fsync_dir(path: str) -> None:
    """Makes a rename itself survive a power cut, not just the file content."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_write_bytes(path: str, data: bytes) -> None:
    tmp = f"{path}.tmp-{os.getpid()}"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o640)   # owner rw, group r (moose is in the `gpio`
                                 # group - see etc/tmpfiles.d's own comment)
                                 # regardless of this process's umask
        os.replace(tmp, path)   # atomic on the same filesystem
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _fsync_dir(os.path.dirname(path))


def previous_file() -> str:
    return DATA_FILE + ".previous"


def daily_file() -> str:
    return DATA_FILE + ".daily"


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def valid_state(c) -> bool:
    """Structural check for anything about to be trusted as Progression
    data (a save, a backup copy, an import). Fields an older version never
    wrote may be absent; a field that is present must be usable."""
    if not isinstance(c, dict) or c.get("schema_version") != SCHEMA_VERSION:
        return False
    xp, stats = c.get("xp"), c.get("stats")
    if not isinstance(xp, dict) or not _number(xp.get("total")) or xp["total"] < 0:
        return False
    if not isinstance(xp.get("level", 1), int) or xp.get("level", 1) < 1:
        return False
    if not isinstance(stats, dict) or not all(isinstance(v, bool) or (_number(v) and v >= 0) for v in stats.values()):
        return False
    if not isinstance(c.get("achievements"), list) or not all(isinstance(a, str) for a in c["achievements"]):
        return False
    for key in ("device", "achievement_unlocked_at", "weights", "cooldowns", "seen_events"):
        if not isinstance(c.get(key, {}), dict):
            return False
    if not all(_number(v) for v in c.get("weights", {}).values()):
        return False
    if not all(isinstance(v, dict) for key in ("cooldowns", "seen_events") for v in c.get(key, {}).values()):
        return False
    if not isinstance(c.get("history", []), list) or not all(isinstance(e, dict) for e in c.get("history", [])):
        return False
    if "rpg" in c and not rpg.valid(c["rpg"]):
        return False
    return all(_number(c.get(k, 0)) for k in ("uptime_accumulator_seconds", "updated_at", "_ssh_last_at"))


def _read_valid(path: str):
    """The parsed save, None if it does not exist. Raises ValueError if it
    is damaged, OSError if it cannot be read."""
    try:
        with open(path, "rb") as f:
            raw = json.loads(f.read().decode("utf-8"))
    except FileNotFoundError:
        return None
    except RecursionError as exc:
        raise ValueError("nested too deeply") from exc
    if not valid_state(raw):
        raise ValueError("unexpected shape/version")
    return raw


def load_with_source(log=None):
    """-> (state, source). Read-only and never raises. source is "saved",
    "previous" or "daily" (recovered from that copy), "new" (no save has
    ever existed), or "lost" (saves exist but none is usable)."""
    damaged = False
    for source, path in (("saved", DATA_FILE), ("previous", previous_file()), ("daily", daily_file())):
        try:
            raw = _read_valid(path)
        except (OSError, ValueError) as exc:
            damaged = True
            if log is not None:
                log.warning("%s unusable (%s) - trying the next copy.", path, exc)
            continue
        if raw is not None:
            # Merge onto a fresh default so an older file, or a future field
            # addition, never KeyErrors downstream.
            state = _default_state()
            _deep_merge(state, raw)
            if source != "saved" and log is not None:
                log.warning("Progression recovered from its %s copy: %s XP.", source, state["xp"]["total"])
            return state, source
    return _default_state(), ("lost" if damaged else "new")


def load_state(log=None) -> dict:
    """The state alone - see load_with_source()."""
    return load_with_source(log)[0]


def _deep_merge(base: dict, overlay: dict) -> None:
    for k, v in overlay.items():
        if k in base and isinstance(base[k], dict) and isinstance(v, dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v


def _set_aside_if_damaged(log=None) -> None:
    """Moves an existing but unusable main save out of the way, so that no
    later save can destroy it. Raises OSError if it cannot be moved or read."""
    try:
        _read_valid(DATA_FILE)
        return
    except ValueError:
        pass
    keep = f"{DATA_FILE}.damaged-{time.time_ns()}"
    os.replace(DATA_FILE, keep)
    if log is not None:
        log.warning("Damaged progression.json kept as %s.", keep)
    prefix = os.path.basename(DATA_FILE) + ".damaged-"
    old = sorted(n for n in os.listdir(DATA_DIR) if n.startswith(prefix))
    for n in old[:-MAX_DAMAGED_KEPT]:
        os.unlink(os.path.join(DATA_DIR, n))


def save_state(state: dict, log=None) -> bool:
    """Best-effort durable save - a failure here (disk full, permission
    issue) is logged and swallowed, never raised: losing a progression
    write must never take down the OLED daemon or anything it drives.
    The save it replaces stays available as previous_file(); there is no
    moment at which neither exists."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        state["updated_at"] = time.time()
        data = json.dumps(state, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if not valid_state(json.loads(data)):
            raise ValueError("refusing to write an invalid state")
        _set_aside_if_damaged(log)
        if os.path.exists(DATA_FILE):
            link = f"{previous_file()}.tmp-{os.getpid()}"
            try:
                os.unlink(link)
            except FileNotFoundError:
                pass
            os.link(DATA_FILE, link)
            os.replace(link, previous_file())
        _atomic_write_bytes(DATA_FILE, data)
        try:
            due = time.time() - os.path.getmtime(daily_file()) >= DAILY_COPY_SECONDS
        except OSError:
            due = True
        if due:
            _atomic_write_bytes(daily_file(), data)
        return True
    except (OSError, ValueError, TypeError) as exc:
        if log is not None:
            log.warning("Could not save progression.json (%s) - continuing in-memory only.", exc)
        return False


def lock_for_writing():
    """Exclusive lock held for the writer's lifetime (the kernel drops it
    however the process ends). Returns the open file, or None if another
    process already owns Progression."""
    os.makedirs(DATA_DIR, exist_ok=True)
    f = open(os.path.join(DATA_DIR, "writer.lock"), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


class Saver:
    """Decides when the one live state reaches disk. Times are monotonic."""

    def __init__(self, state: dict, log=None):
        self.state, self.log = state, log
        self.last = None          # last attempt; None = never, so save at once
        self.mark = None

    def _notable(self):
        s = self.state
        # Everything discrete. Plain uptime and drifting weights wait for the
        # routine save.
        r = s["rpg"]
        return (s["xp"]["total"], len(s["achievements"]), s["history"][-1:], r["voyage_count"], len(r["voyages"]),
                sorted((slot, o["id"]) for slot, o in r["orders"].items()),
                {k: v for k, v in s["stats"].items() if k != "lifetime_uptime_seconds"})

    def tick(self, mono: float) -> bool:
        now = self._notable()
        age = None if self.last is None else mono - self.last
        if age is not None and age < (SAVE_COALESCE_SECONDS if now != self.mark else SAVE_INTERVAL_SECONDS):
            return False
        self.last = mono          # also after a failure: no retry storm
        if not save_state(self.state, self.log):
            return False
        self.mark = now
        return True


def ensure_identity(state: dict, rng: random.Random) -> None:
    if state["device"].get("name") is None:
        state["device"]["name"] = f"{rng.choice(_NAME_ADJECTIVES)} {rng.choice(_NAME_NOUNS)}"


# --- XP / levels / titles ------------------------------------------------
# Progressively longer curve: early levels are quick and encouraging,
# later ones take real months/years of accumulated uptime + activity -
# see the module header for the tuning rationale.

def xp_for_level(level: int) -> int:
    """Cumulative XP required to REACH `level` (level 1 = 0)."""
    if level <= 1:
        return 0
    return round(60 * (level ** 1.55))


def level_for_xp(total_xp: int) -> int:
    level = 1
    while xp_for_level(level + 1) <= total_xp:
        level += 1
    return level


# Titles are intentionally sparse here in source comments - the full
# flavor text lives in TITLES below (source code is fair game per
# instruction; this file is not the operator-facing report).
TITLES = [
    (1, "Fresh Off the Dock"),
    (3, "Deckhand"),
    (6, "Able Seaman"),
    (10, "Quartermaster"),
    (15, "Bosun"),
    (18, "Sailing Master"),        # 18, 26, 35, 47, 65 and 87 added 2026-12-16
    (22, "First Mate"),            # to break up the long stretches; no older
    (26, "Navigator"),             # title moved
    (30, "Captain"),
    (35, "Captain of the Fleet"),
    (40, "Commodore"),
    (47, "Warden of the Wires"),
    (55, "Airwave Admiral"),
    (65, "Keeper of the Light"),
    (75, "Broadcast Ghost"),
    (87, "Voice of the Deep"),
    (100, "Static Sea Legend"),
]


def title_for_level(level: int) -> str:
    best = TITLES[0][1]
    for threshold, name in TITLES:
        if level >= threshold:
            best = name
        else:
            break
    return best


# --- Generic anti-farming helper ------------------------------------------

def award_once(state: dict, key: str, now: float, cooldown_s: float = None, daily_cap: int = None) -> bool:
    """Returns True exactly when `key` is allowed to award right now,
    and records that it did. `cooldown_s`: minimum seconds since the
    last successful award of this key. `daily_cap`: maximum successful
    awards of this key per calendar day (device-local date, from
    `time.localtime`). Either, both, or neither may be given - with
    neither, this degrades to "exactly once ever" (a plain unlock)."""
    cd = state["cooldowns"].setdefault(key, {"last": 0.0, "day": "", "count": 0})
    today = time.strftime("%Y-%m-%d", time.localtime(now))

    if cooldown_s is not None and (now - cd["last"]) < cooldown_s:
        return False

    if daily_cap is not None:
        if cd["day"] != today:
            cd["day"], cd["count"] = today, 0
        if cd["count"] >= daily_cap:
            return False
        cd["count"] += 1

    if cooldown_s is None and daily_cap is None:
        if cd["count"] >= 1:
            return False
        cd["count"] = 1

    cd["last"] = now
    return True


def add_xp(state: dict, amount: int) -> bool:
    """Returns True if this pushed the device to a new level."""
    if amount <= 0:
        return False
    state["xp"]["total"] += amount
    new_level = level_for_xp(state["xp"]["total"])
    if new_level > state["xp"]["level"]:
        state["xp"]["level"] = new_level
        return True
    return False


# --- Personality weights (bounded EMA, NOT machine learning) -------------
# Each event nudges one weight toward `target` by a small fixed fraction,
# then clamps to [0, 1]. Between events, sociability and vigilance relax by
# ELAPSED TIME, not per tick (2026-12-16: a per-tick decay used to pin
# sociability at 0.4 within minutes, and vigilance could never fall, so one
# end of each trait was unreachable). Regular visitors or admin visits hold a
# trait up; a quiet month lets it settle. Fully deterministic.

_WEIGHT_ALPHA = 0.02
_WEIGHT_REST = 0.2
_WEIGHT_HALF_LIFE_S = {"sociability": 14 * 86400.0, "vigilance": 30 * 86400.0,
                       "wanderlust": 60 * 86400.0, "attunement": 21 * 86400.0}


def relax_weights(state: dict, dt: float) -> None:
    for name, half_life in _WEIGHT_HALF_LIFE_S.items():
        w = state["weights"].get(name, 0.5)
        if w > _WEIGHT_REST:
            state["weights"][name] = _WEIGHT_REST + (w - _WEIGHT_REST) * 0.5 ** (dt / half_life)


def nudge_weight(state: dict, name: str, target: float, alpha: float = _WEIGHT_ALPHA) -> None:
    w = state["weights"].get(name, 0.5)
    w = w + alpha * (target - w)
    state["weights"][name] = max(0.0, min(1.0, w))


# --- Achievements ----------------------------------------------------------
# Each achievement is a pure predicate over (state, ctx) - checked once
# per tick against the NOT-YET-unlocked set only (see check_achievements()
# below), so a predicate can be as simple as a ">=" comparison; it never
# needs to reason about "did I already fire," that's handled generically.
#
# `hidden`: True means this project's own operator-facing docs and the
# final feature report deliberately do NOT enumerate this one - it's
# meant to be discovered, not read about in advance. This module (and
# its own tests) MUST still be fully explicit about what triggers it -
# secrecy here is an operator-facing UX choice, not a codebase one.
#
# `description`: a short, spoiler-safe, human-readable sentence
# explaining what the achievement MEANS - shown on Captain's Log, but
# ONLY once an achievement has actually been unlocked (see
# build_public_summary() below, which only ever iterates the device's
# own unlocked list, never this whole catalog). This is a REQUIRED
# positional argument specifically so a future achievement added
# without one is a loud TypeError at import time, not a silently blank
# card discovered later. The distinction that matters (2026-09-06,
# Captain's Log achievement-description round):
#   MEANING (this field) - what happened / what it recognizes. Safe to
#     reveal after discovery, and the whole point of this field.
#   MECHANICS (the `check` lambda below) - the exact threshold/code
#     condition that unlocked it. Never surfaced anywhere web-facing,
#     regardless of discovery state - a description must never restate
#     a `check` lambda's literal number/comparison (see the module's
#     own BAD/GOOD examples this round: "uptime_seconds >= 604800" is
#     mechanics; "Kept watch through a very long voyage" is meaning).
#
# Every threshold below reads real, already-tracked state - nothing is
# invented or estimated to make an achievement "hittable."

def _mk(name, xp, hidden, description, check):
    return {"name": name, "xp": xp, "hidden": hidden, "description": description, "check": check}


def _tally(s, name):
    return s["rpg"]["tally"].get(name, 0)


ACHIEVEMENTS = {
    # --- Distance made good (GNSS, 2026-12-17). Counts validated movement
    # only (piratebox_gnss.Odometer); sharing a position earns nothing. ---
    "travel_10":    _mk("Under Way at Last", 40, False,
                        "Travelled 10 kilometres by its own satellite fix.",
                        lambda s, c: _tally(s, "travel_km") >= 10),
    "travel_100":   _mk("Hundred Km Made Good", 100, False,
                        "Travelled 100 kilometres by its own satellite fix.",
                        lambda s, c: _tally(s, "travel_km") >= 100),
    "travel_1000":  _mk("A Thousand Astern", 250, False,
                        "Travelled 1,000 kilometres by its own satellite fix.",
                        lambda s, c: _tally(s, "travel_km") >= 1000),
    "climb_1000":   _mk("Crow's Nest", 100, False,
                        "Climbed 1,000 metres in all while travelling.",
                        lambda s, c: _tally(s, "climb_m") >= 1000),
    "travel_5000":  _mk("Five Thousand Astern", 400, False,
                        "Travelled 5,000 kilometres by its own satellite fix.",
                        lambda s, c: _tally(s, "travel_km") >= 5000),
    "voyage_50km":  _mk("A Good Day's Run", 80, False,
                        "Covered 50 kilometres in a single voyage.",
                        lambda s, c: s["rpg"]["records"].get("distance", {}).get("v", 0) >= 50000),
    "travel_30d":   _mk("Wayfarer", 120, False,
                        "Was out and about on 30 different days.",
                        lambda s, c: _tally(s, "travel_days") >= 30),
    "climb_8849":   _mk("Higher Than Everest", 250, False,
                        "Climbed 8,849 metres in all, the height of Mount Everest, a hill at a time.",
                        lambda s, c: _tally(s, "climb_m") >= 8849),
    # --- Lifetime uptime ---
    "uptime_1d":    _mk("First Full Day", 40, False,
                        "Clocked a full day of running time since it was first switched on.",
                        lambda s, c: s["stats"]["lifetime_uptime_seconds"] >= 86400),
    "uptime_1w":    _mk("One Week Underway", 100, False,
                        "Added up to a full week of running time so far.",
                        lambda s, c: s["stats"]["lifetime_uptime_seconds"] >= 604800),
    "uptime_1m":    _mk("A Month at Sea", 250, False,
                        "Tallied a month's worth of running time across its life so far.",
                        lambda s, c: s["stats"]["lifetime_uptime_seconds"] >= 2592000),
    "uptime_100d":  _mk("Hundred-Day Voyage", 400, False,
                        "Racked up a hundred days of running time over its life so far.",
                        lambda s, c: s["stats"]["lifetime_uptime_seconds"] >= 8640000),
    "uptime_1y":    _mk("One Year Underway", 1200, False,
                        "Reached a full year of accumulated running time since it was first switched on.",
                        lambda s, c: s["stats"]["lifetime_uptime_seconds"] >= 31536000),

    # --- Boots / resilience ---
    "boots_10":     _mk("Ten Landings", 30, False,
                        "Has come back online again and again - restarts are old news to it by now.",
                        lambda s, c: s["stats"]["boots_observed"] >= 10),
    "boots_50":     _mk("Old Salt", 150, False,
                        "A true veteran of restarts - nothing about coming back online rattles it anymore.",
                        lambda s, c: s["stats"]["boots_observed"] >= 50),

    # --- Client encounters (aggregate only, never per-device) ---
    "encounter_1":  _mk("First Contact", 15, False,
                        "Welcomed its very first visitor aboard.",
                        lambda s, c: s["stats"]["total_client_encounters"] >= 1),
    "encounter_10": _mk("Small Crowd", 40, False,
                        "Has welcomed a modest, steady trickle of visitors over time.",
                        lambda s, c: s["stats"]["total_client_encounters"] >= 10),
    "encounter_100": _mk("Regular Haunt", 150, False,
                        "Become a regular stop for a good number of visitors by now.",
                        lambda s, c: s["stats"]["total_client_encounters"] >= 100),
    "encounter_1000": _mk("Local Legend", 600, False,
                        "Welcomed enough visitors, over time, to become a fixture of the neighborhood.",
                        lambda s, c: s["stats"]["total_client_encounters"] >= 1000),

    # --- Simultaneous clients ---
    "simul_2":      _mk("A Pair Aboard", 20, False,
                        "Had two visitors connected at the very same moment.",
                        lambda s, c: s["stats"]["max_simultaneous_clients"] >= 2),
    "simul_5":      _mk("Standing Room Only", 80, False,
                        "Hosted a genuinely busy moment with several visitors aboard at once.",
                        lambda s, c: s["stats"]["max_simultaneous_clients"] >= 5),
    "simul_10":     _mk("Packed Deck", 250, False,
                        "Hosted its busiest moment yet - a real crowd, all connected at once.",
                        lambda s, c: s["stats"]["max_simultaneous_clients"] >= 10),

    # --- Emergency Mode history ---
    "emergency_1":  _mk("Weathered the Storm", 50, False,
                        "Came through an Emergency Mode exercise and settled back into normal service.",
                        lambda s, c: s["stats"]["emergency_exercises"] >= 1),
    "emergency_10": _mk("Storm-Tested", 300, False,
                        "Has weathered Emergency Mode enough times to be thoroughly practiced at it.",
                        lambda s, c: s["stats"]["emergency_exercises"] >= 10),

    # --- SSH / admin activity ---
    "ssh_1":        _mk("Bridge Visitor", 15, False,
                        "Received its first visit from someone working directly at the terminal.",
                        lambda s, c: s["stats"]["ssh_sessions_observed"] >= 1),
    "ssh_100":      _mk("Well-Worn Terminal", 200, False,
                        "Has seen the operator sit down at its terminal a great many times.",
                        lambda s, c: s["stats"]["ssh_sessions_observed"] >= 100),

    # --- Silly Mode adoption itself ---
    "silly_1":      _mk("Let Loose", 10, False,
                        "Had its playful side switched on for the very first time.",
                        lambda s, c: s["stats"]["silly_days_used"] >= 1),
    "silly_30":     _mk("Habitual", 120, False,
                        "Its playful side has been switched on so often it's practically routine now.",
                        lambda s, c: s["stats"]["silly_days_used"] >= 30),

    # --- Real hardware/capability milestones (already-available signals only) ---
    "external_radio": _mk("Upgraded Rigging", 80, False,
                        "Gained a proper external radio receiver of its own.",
                        lambda s, c: s["stats"]["external_radio_commissioned"]),
    "ds18b20_full_bus": _mk("Full Sensor Muster", 90, False,
                        "Every one of its commissioned temperature probes checked in healthy at the same moment.",
                        lambda s, c: s["stats"]["ds18b20_full_bus_confirmed"]),

    # --- FieldSync (2026-12-04): counts only, nothing about which networks ---
    "fieldsync_first": _mk("Word from Shore", 60, False,
                        "Took on its first full load of fresh news and forecasts while tied up to a wired connection.",
                        lambda s, c: (c.get("fieldsync") or {}).get("sessions_complete", 0) >= 1),
    "fieldsync_10":  _mk("Regular Supply Runs", 120, False,
                        "Completed ten full information resupplies over its life.",
                        # supply_runs: connections/manual/stale resupplies, not the
                        # 5-minute background refreshes (2026-12-05 scheduler).
                        lambda s, c: (c.get("fieldsync") or {}).get(
                            "supply_runs", (c.get("fieldsync") or {}).get("sessions_complete", 0)) >= 10),

    # --- Voyages, mesh, distance and time (2026-12-16) ---
    "voyage_1":     _mk("Maiden Voyage", 60, False,
                        "Slipped its moorings and came back with a story: its first voyage on battery power.",
                        lambda s, c: s["rpg"]["tally"].get("voyages", 0) >= 1),
    "voyage_3h":    _mk("Fair Wind", 80, False,
                        "Stayed out for a good long sail in one go.",
                        lambda s, c: s["rpg"]["records"].get("voyage", {}).get("v", 0) >= 3 * 3600),
    "voyage_10":    _mk("Seasoned Traveller", 150, False,
                        "Has been out and back often enough to know the way.",
                        lambda s, c: s["rpg"]["tally"].get("voyages", 0) >= 10),
    "sea_100h":     _mk("A Hundred Hours Adrift", 300, False,
                        "Voyage by voyage, spent a hundred hours away from any shore line.",
                        lambda s, c: s["rpg"]["tally"].get("sea_h", 0) >= 100),
    "mesh_first":   _mk("Voices on the Wind", 40, False,
                        "Put an ear to the mesh and heard that somebody else was out there.",
                        lambda s, c: s["rpg"]["gauge"].get("heard_ever", 0) >= 1),
    "mesh_250":     _mk("Crowded Horizon", 150, False,
                        "Has heard from a whole fleet of different stations over the mesh.",
                        lambda s, c: s["rpg"]["gauge"].get("heard_ever", 0) >= 250),
    "mesh_100k":    _mk("The Listening Post", 300, False,
                        "Kept a patient ear on the mesh through a truly vast number of packets.",
                        lambda s, c: s["rpg"]["tally"].get("packets", 0) >= 100000),
    "offline_3d":   _mk("Beyond the Horizon", 120, False,
                        "Carried on for days with no word from the internet, and was fine.",
                        lambda s, c: s["rpg"]["records"].get("offline", {}).get("v", 0) >= 3 * 86400),
    "supply_50":    _mk("Well-Found Ship", 200, False,
                        "Kept its stores of news fresh through a great many resupplies.",
                        lambda s, c: s["rpg"]["tally"].get("supply_runs", 0) >= 50),
    "probes_30d":   _mk("Weather Eye", 120, False,
                        "Kept a steady month's watch over its own temperatures, every probe reporting.",
                        lambda s, c: s["rpg"]["tally"].get("probe_h", 0) >= 720),
    "run_30d":      _mk("Unbroken Watch", 250, False,
                        "Ran for a month without once going dark.",
                        lambda s, c: s["rpg"]["records"].get("run", {}).get("v", 0) >= 30 * 86400),
    "orders_25":    _mk("By the Book", 200, False,
                        "Carried out enough standing orders to have earned the trust of any captain.",
                        lambda s, c: s["rpg"]["tally"].get("orders", 0) >= 25),
    "year_1":       _mk("Once Around the Sun", 150, False,
                        "Saw a full year go by since first light.",
                        lambda s, c: s["rpg"]["years"] >= 1),

    # --- Meta ---
    "collector_10": _mk("Collector", 150, False,
                        "Amassed a solid handful of achievements along the way.",
                        lambda s, c: len(s["achievements"]) >= 10),

    # --- Hidden / secret (deliberately not summarized in operator docs) ---
    "hidden_night_owl": _mk(
        "Night Owl", 60, True,
        "Had a visitor drop by in the dead of night.",
        lambda s, c: 2 <= time.localtime(c["now"]).tm_hour < 4 and (c.get("current_clients") or 0) > 0,
    ),
    "hidden_long_watch": _mk(
        "The Long Watch", 90, True,
        "Stood a long, quiet watch with nobody around to keep it company.",
        lambda s, c: c.get("idle_seconds", 0) >= 86400,
    ),
    "hidden_leet": _mk(
        "Nice", 13, True,
        "Its lifetime clock ticked past a suspiciously tidy number, right on the nose.",
        lambda s, c: s["stats"]["lifetime_uptime_seconds"] >= 133700
        and int(s["stats"]["lifetime_uptime_seconds"]) % 133700 < 45,
    ),
    "hidden_insomniac": _mk(
        "Insomniac", 70, True,
        "Was roused from rest again and again within a single day.",
        lambda s, c: c.get("wake_count_today", 0) >= 5,
    ),
    "hidden_full_house": _mk(
        "Full House", 100, True,
        "Had a full house - visitors aboard and the operator on deck, all at once.",
        lambda s, c: (c.get("current_clients") or 0) >= 3 and c.get("ssh_active"),
    ),
    "hidden_night_passage": _mk(
        "Night Passage", 120, True,
        "Sailed clean through the night and met the morning still under way.",
        lambda s, c: bool((s["rpg"]["voyage"] or {}).get("n")) and s["rpg"]["voyage"].get("night") == 3,
    ),
    "hidden_sealed": _mk(
        "For Your Eyes Only", 100, True,
        "Carried out an order without ever being told what it was.",
        lambda s, c: s["rpg"]["tally"].get("sealed", 0) >= 1,
    ),
    "hidden_curious_collection": _mk(
        # Expression Engine v2 (2026-09-04) - rewards actually having
        # witnessed a real spread of the rarer visual variants, not any
        # specific one by name (this predicate never names a variant id
        # - see _record_variant_choice()'s own rare_events_witnessed
        # counter, which every rare/legendary/secret pick already
        # increments regardless of which family/variant it came from).
        "The Curious Collection", 90, True,
        "Has been lucky enough to witness a handful of its own rarer moments and reactions.",
        lambda s, c: s["stats"].get("rare_events_witnessed", 0) >= 8,
    ),
}


RARITY_COMMON = "common"
RARITY_UNCOMMON = "uncommon"
RARITY_RARE = "rare"
RARITY_LEGENDARY = "legendary"
RARITY_SECRET = "secret"


def _v(vid, rarity, weight, render, condition=None, cooldown_s=None, min_level=1, asleep=False):
    """One alternate reaction inside an event family. `render` is a
    plain dict the OLED daemon interprets - this module never imports a
    drawing library, keeping it fully testable without hardware or
    Pillow. `condition`, if given, is (state, ctx) -> bool; `cooldown_s`
    suppresses re-selection of this specific variant for that many
    seconds after it last won a roll (common variants should leave this
    None - they're meant to recur freely). `asleep`: may also appear while
    the face is sleeping (quiet night scenes that want nobody around)."""
    return {
        "id": vid, "rarity": rarity, "weight": weight, "render": render,
        "condition": condition, "cooldown_s": cooldown_s, "min_level": min_level,
        "asleep": asleep,
    }


def _long_idle(hours):
    return lambda s, c: c.get("idle_seconds", 0) >= hours * 3600


def _quiet_hours(c):
    h = time.localtime(c["now"]).tm_hour
    return h < 6 or h >= 22


# Event families - see the module header. Every family MUST include at
# least one condition-free, cooldown-free "common" entry so a roll can
# never come back empty; everything above that is genuinely optional
# texture. Rarity/weight numbers and the exact hidden variants are
# deliberately not summarized in operator-facing docs (see instruction).
#
# Expression Engine v2 (2026-09-04) additions below use two new render-
# spec shapes on top of the pre-existing {"expression":...}/{"scene":...}:
#   {"anim": <ANIMATIONS key>} - a brief multi-frame reaction, resolved
#     and flashed by piratebox_oled_daemon.py's play_animation_burst()
#     (this module never imports piratebox_expressions.py or knows what
#     an animation actually looks like - same separation of concerns as
#     every existing {"scene":...} entry already had).
#   A `condition` reading `ctx["hardware"]` - the future-sensor-hook
#   pattern: `read_hardware_signals()` returns `{}` until a real reader
#   is registered (see that function's own header), so any such
#   condition is permanently False today and becomes eligible on its
#   own, automatically, the moment a future round registers the real
#   reader - no code here needs to change when that happens.
EVENT_FAMILIES = {
    "client_arrival": [
        _v("client_arrival.common_excited", RARITY_COMMON, 100, {"expression": "excited"}),
        _v("client_arrival.uncommon_delighted", RARITY_UNCOMMON, 18,
           {"expression": "excited", "decoration": "sparkle", "quip": "Well, look who it is!"},
           cooldown_s=3600),
        _v("client_arrival.uncommon_wave", RARITY_UNCOMMON, 14,
           {"anim": "wave_hello", "quip": "Ahoy there!"}, cooldown_s=5400, min_level=2),
        _v("client_arrival.rare_royal", RARITY_RARE, 4,
           {"expression": "royal_welcome", "quip": "A guest of note!"},
           condition=lambda s, c: s["stats"]["total_client_encounters"] >= 10,
           cooldown_s=86400 * 2, min_level=5),
        # Weight (2026-12-16): the condition is what makes this legendary.
        # At 0.4 a qualifying arrival showed it 1 time in 300+ - in practice
        # never. ~1 in 8 of arrivals after two silent days.
        _v("client_arrival.legendary_reunion", RARITY_LEGENDARY, 20,
           {"scene": "reunion", "quip": "It's been a while, hasn't it?"},
           condition=_long_idle(48), cooldown_s=86400 * 21, min_level=8),
    ],
    "wake": [
        _v("wake.common", RARITY_COMMON, 100, {"expression": "waking"}),
        _v("wake.uncommon_groggy", RARITY_UNCOMMON, 20,
           {"expression": "waking", "quip": "Five more minutes..."}, cooldown_s=7200),
        _v("wake.uncommon_look_around", RARITY_UNCOMMON, 16,
           {"anim": "look_around_curious", "quip": "Where was I?"}, cooldown_s=5400, min_level=2),
        _v("wake.rare_startled", RARITY_RARE, 5,
           {"anim": "startle_and_settle", "quip": "Oh! Didn't see you there."},
           condition=lambda s, c: _quiet_hours(c), cooldown_s=86400, min_level=4),
    ],
    "flourish": [
        _v("flourish.common", RARITY_COMMON, 100, {"expression": "pirate_flourish"}),
        _v("flourish.uncommon_wink", RARITY_UNCOMMON, 15,
           {"expression": "pirate_flourish", "decoration": "wink"}, cooldown_s=3600 * 6),
        _v("flourish.uncommon_salty", RARITY_UNCOMMON, 12,
           {"expression": "salty", "quip": "Aye, matey."}, cooldown_s=3600 * 5, min_level=3),
        _v("flourish.rare_logbook", RARITY_RARE, 3,
           {"scene": "logbook"}, condition=lambda s, c: len(s["achievements"]) >= 3,
           cooldown_s=86400 * 3, min_level=6),
        _v("flourish.rare_victory", RARITY_RARE, 2,
           {"anim": "victory_flourish"},
           condition=lambda s, c: len(s["achievements"]) >= 5,
           cooldown_s=86400 * 4, min_level=7),
        _v("flourish.legendary_bottle", RARITY_LEGENDARY, 0.3,
           {"scene": "message_bottle"},
           condition=lambda s, c: s["stats"]["lifetime_uptime_seconds"] >= 86400 * 30,
           cooldown_s=86400 * 30, min_level=10),
        _v("flourish.rare_compass", RARITY_RARE, 2,
           {"scene": "compass_spin", "quip": "She points somewhere."},
           condition=lambda s, c: s["rpg"]["voyage_count"] >= 3,
           cooldown_s=86400 * 6, min_level=10),
    ],
    "ambient": [
        # No common entry needed here - this family is only ever rolled
        # opportunistically as texture ON TOP of the normal ambient
        # cycle (see the daemon's own integration), so an empty result
        # (None) is the expected, ordinary outcome almost every time.
        # HOW OFTEN (2026-12-16): weights here are RATES, not shares - see
        # AMBIENT_RATE_PER_WEIGHT_HOUR. This family used to pick a winner on
        # every tick that had anything eligible, so a "secret" appeared
        # within seconds of qualifying.
        _v("ambient.uncommon_skeptical", RARITY_UNCOMMON, 8,
           {"expression": "skeptical"}, cooldown_s=3600 * 10, min_level=2),
        _v("ambient.uncommon_curiouser", RARITY_UNCOMMON, 6,
           {"expression": "curiouser"}, cooldown_s=3600 * 14, min_level=3),
        _v("ambient.secret_star", RARITY_SECRET, 0.15,
           {"scene": "shooting_star", "quip": "Make a wish."},
           condition=lambda s, c: c.get("idle_seconds", 0) >= 1800 and _quiet_hours(c),
           cooldown_s=86400 * 14, min_level=3, asleep=True),
        _v("ambient.secret_glimmer", RARITY_SECRET, 0.1,
           {"scene": "treasure_glimmer"},
           condition=lambda s, c: s["weights"].get("sociability", 0.5) < 0.3,
           cooldown_s=86400 * 10, min_level=7, asleep=True),
        # Eligible only at sea, so its rate is higher to be met at all.
        _v("ambient.secret_whale", RARITY_SECRET, 1.2,
           {"scene": "whale", "quip": "Thar she blows."},
           condition=lambda s, c: rpg.under_way(s),
           cooldown_s=86400 * 5, min_level=5, asleep=True),
        _v("ambient.secret_lighthouse", RARITY_SECRET, 0.15,
           {"scene": "lighthouse", "quip": "A light, far off."},
           condition=lambda s, c: _quiet_hours(c) and s["rpg"]["gauge"].get("heard_24h", 0) >= 50,
           cooldown_s=86400 * 20, min_level=10, asleep=True),
        _v("ambient.legendary_ghost_ship", RARITY_LEGENDARY, 0.4,
           {"scene": "ghost_ship", "quip": "...did you see that?"},
           condition=lambda s, c: (time.localtime(c["now"]).tm_hour == 0
                                   and s["stats"]["lifetime_uptime_seconds"] >= 86400 * 60),
           cooldown_s=86400 * 60, min_level=12, asleep=True),
        _v("ambient.secret_night_watch", RARITY_SECRET, 0.1,
           {"scene": "night_watch"},
           # Future BH1750 hook: `ctx["hardware"]["ambient_lux"]` is
           # always None until a real reader is registered (see
           # HARDWARE_SIGNALS below) - this variant is permanently
           # ineligible until that happens, exactly matching "no
           # sensor-dependent behavior becomes eligible until that
           # capability is actually commissioned."
           condition=lambda s, c: (
               (c.get("hardware") or {}).get("ambient_lux") is not None
               and c["hardware"]["ambient_lux"] < 5
           ),
           cooldown_s=86400 * 5, min_level=4, asleep=True),
    ],
}

# Expected appearances per eligible hour on screen, per unit of weight, for
# "ambient": uncommon (8) about every 3 h, secret (0.15) about every 150 h,
# each on top of its own cooldown.
AMBIENT_RATE_PER_WEIGHT_HOUR = 0.044

_forced_queue = []


def force_next_event(family: str, variant_id: str) -> None:
    """TEST/DEV ONLY. Not called from any CLI or production code path -
    pushes an override consumed by the very next roll_event(family, ...)
    call, bypassing weight/condition/cooldown filtering entirely, so
    this module's own tests can deterministically exercise rare/
    legendary/secret content without depending on real probability."""
    _forced_queue.append((family, variant_id))


def _pop_forced(family: str):
    for i, (fam, vid) in enumerate(_forced_queue):
        if fam == family:
            return _forced_queue.pop(i)[1]
    return None


def roll_event(family: str, state: dict, ctx: dict, rng: random.Random):
    """Returns a winning variant dict, or None if the family is unknown/
    empty. Every well-formed family (see EVENT_FAMILIES) always has an
    unconditioned common entry, so None only happens for a family with
    no unconditioned fallback (deliberately true for "ambient", which is
    opportunistic texture, not a required reaction)."""
    variants = EVENT_FAMILIES.get(family, [])
    if not variants:
        return None

    forced_id = _pop_forced(family)
    if forced_id is not None:
        for v in variants:
            if v["id"] == forced_id:
                _record_variant_choice(state, v, ctx["now"])
                return v
        return None

    now = ctx["now"]
    level = state["xp"]["level"]
    pool, weights = [], []
    for v in variants:
        if v["min_level"] > level:
            continue
        if ctx.get("asleep") and not v["asleep"]:
            continue
        if v["condition"] is not None and not v["condition"](state, ctx):
            continue
        if v["cooldown_s"] is not None:
            last = state["cooldowns"].get(v["id"], {}).get("last", 0.0)
            if (now - last) < v["cooldown_s"]:
                continue
        pool.append(v)
        weights.append(v["weight"])

    if not pool:
        return None
    if family == "ambient":
        rate = AMBIENT_RATE_PER_WEIGHT_HOUR * sum(weights)
        if rng.random() >= 1.0 - math.exp(-rate * ctx.get("dt", 3.0) / 3600.0):
            return None

    chosen = rng.choices(pool, weights=weights, k=1)[0]
    if chosen["cooldown_s"] is not None:
        state["cooldowns"].setdefault(chosen["id"], {"last": 0.0, "day": "", "count": 0})["last"] = now
    _record_variant_choice(state, chosen, now)
    return chosen


def _record_variant_choice(state: dict, variant: dict, now: float) -> None:
    """Shared bookkeeping for a variant that just won a roll (forced or
    weighted): updates its seen-history, and - for rare/legendary/secret
    tiers only - bumps the aggregate `rare_events_witnessed` counter and
    logs a spoiler-safe Captain's Log entry (the variant's own quip if it
    has one, else a generic rarity-tier label - never the internal
    family/variant id, never a hint at how it triggered)."""
    seen = state["seen_events"].setdefault(variant["id"], {"count": 0, "last": 0.0})
    seen["count"] += 1
    seen["last"] = now
    if variant["rarity"] in (RARITY_RARE, RARITY_LEGENDARY, RARITY_SECRET):
        state["stats"]["rare_events_witnessed"] = state["stats"].get("rare_events_witnessed", 0) + 1
        label = variant["render"].get("quip") or f"A {variant['rarity']} moment."
        _append_history(state, "rare_event", label, now)


# --- Hardware signal extension points --------------------------------------
# Purchased/planned hardware still NOT YET commissioned (INA226 power
# telemetry, BME280 environmental, DS18B20 temperature probes, a future
# addressable-RGB status light, a future GPS/travel capability) has NO
# reader implemented here, per instruction - this file never fabricates
# a reading for hardware that isn't there.
#
# BH1750 ambient light (commissioned 2026-09-07) is the first real
# signal this registry has ever carried: piratebox_bh1750.py owns all
# direct I2C access to it, and piratebox_oled_daemon.py registers
# `register_hardware_signal("ambient_lux", piratebox_bh1750.
# read_ambient_lux)` once at its own startup - this file (the engine)
# never imports piratebox_bh1750 or knows anything about I2C/lux/
# addresses itself, exactly as designed below.
#
# The general mechanism, for whatever gets commissioned next: a place
# for a commissioning round to register a reader, without touching the
# engine above at all. A signal is a zero-argument callable returning a
# small JSON-safe value (or raising/returning None if the hardware
# isn't currently reachable - the same "honest missing value, never
# fabricated" discipline this whole file already follows elsewhere).
# Once registered, an event/achievement condition can read it from
# `ctx["hardware"]` (populated by read_hardware_signals() below, called
# once per tick alongside every other read) - no change needed to
# roll_event()/check_achievements() themselves. Starts empty at import
# time and MUST stay empty here (in this file) until a commissioning
# round registers a real reader from outside it - never populate this
# speculatively, and never register a reader for hardware that hasn't
# actually been wired and confirmed.
HARDWARE_SIGNALS = {}


def register_hardware_signal(name: str, reader) -> None:
    HARDWARE_SIGNALS[name] = reader


def read_hardware_signals() -> dict:
    out = {}
    for name, reader in HARDWARE_SIGNALS.items():
        try:
            out[name] = reader()
        except Exception:  # noqa: BLE001 - one bad sensor must never stop the tick
            out[name] = None
    return out


def check_achievements(state: dict, ctx: dict) -> list:
    """Returns the list of newly-unlocked achievement ids this tick (may
    be empty, occasionally more than one). Mutates state (records the
    unlock + awards its XP via add_xp) - callers should inspect the
    return value for anything display-worthy, not re-derive it."""
    newly = []
    unlocked = set(state["achievements"])
    for aid, spec in ACHIEVEMENTS.items():
        if aid in unlocked:
            continue
        try:
            if spec["check"](state, ctx):
                state["achievements"].append(aid)
                state["achievement_unlocked_at"][aid] = ctx["now"]
                add_xp(state, spec["xp"])
                _append_history(state, "achievement", spec["name"], ctx["now"])
                rpg.note_mark(state, spec["name"])
                newly.append(aid)
        except Exception:  # noqa: BLE001 - a bad predicate must never crash the daemon
            continue
    return newly


# --- Main orchestration ----------------------------------------------------
# The one entrypoint piratebox_oled_daemon.py calls, once per tick,
# regardless of whether Silly Mode's display is currently toggled on -
# progression is a fact about the device's life, not about whether its
# cosmetic display is switched on right now. All XP sources here are
# deliberately small and gated by award_once() - see the module header.

def observe_boot(state: dict, boot_id: str = None, booted_at: float = None) -> bool:
    """Call once at daemon startup. Counts a boot of the device, not a
    restart of the daemon (an update is not a voyage). A save from before
    boot ids were recorded was already counted if it was written since
    `booted_at`. With no boot id at all, every call counts."""
    seen = state.get("last_boot_id")
    if boot_id is not None:
        state["last_boot_id"] = boot_id
        counted = seen == boot_id or (
            seen is None and booted_at is not None
            and state["stats"]["boots_observed"] > 0 and state["updated_at"] >= booted_at)
        if counted:
            return False
    state["stats"]["boots_observed"] += 1
    return True


SSH_VISIT_GAP_S = 1800.0


def _apply_rpg(state: dict, events: list, now: float) -> list:
    """The one place voyages, orders and anniversaries turn into XP, log
    entries and trait changes. Returns the banners to show."""
    banners = []
    for e in events:
        add_xp(state, e["xp"])
        if e["kind"] != "depart":         # the finished voyage is the entry
            _append_history(state, e["kind"], e["label"], now)
        if e["kind"] == "voyage" and e["xp"]:
            nudge_weight(state, "wanderlust", 1.0, 0.10)
        elif e["kind"] == "recovery":
            nudge_weight(state, "resilience", 1.0, 0.03)
        if e["banner"]:
            banners.append(e["banner"])
    return banners


def observe_start(state: dict, boot_id: str, now: float) -> None:
    """Call once at daemon startup, after observe_boot()."""
    _apply_rpg(state, rpg.start(state, boot_id), now)


def observe_tick(state: dict, ctx: dict) -> dict:
    """`ctx` (all already computed by the daemon from data it reads
    anyway - nothing new is polled here):
      now, dt (MEASURED monotonic seconds since the last tick), tier, current_clients
      (int or None), ssh_active (bool), idle_seconds (float),
      emergency_exercised (bool - True exactly on an emergency->normal
      transition tick), silly_enabled (bool), external_radio (bool),
      hardware (dict from read_hardware_signals(), may be empty).
    Returns {"leveled_up": bool, "new_level": int|None,
    "new_achievements": [ids]} - the daemon decides what, if anything,
    to show; this function never touches a display."""
    now = ctx["now"]
    tier = ctx.get("tier")
    dt = ctx.get("dt", 0.0)
    current_clients = ctx.get("current_clients")
    level_before = state["xp"]["level"]

    # Lifetime uptime counts all operational time, any tier - it's a
    # fact about the device, not a reward for being perfectly healthy.
    state["stats"]["lifetime_uptime_seconds"] += dt
    relax_weights(state, dt)

    # Passive XP: 2 an hour, 1 while a real power warning is up (low battery,
    # undervoltage). A warning about missing optional hardware costs nothing
    # since 2026-12-16 - unplugging a sensor board for maintenance is not poor
    # health. A caller that does not say counts any warning. Pure
    # elapsed time, so no action can accelerate it.
    if tier in ("ok", "warning"):
        rate = 1 if ctx.get("power_warning", tier == "warning") else 2
        state["uptime_accumulator_seconds"] += dt
        while state["uptime_accumulator_seconds"] >= 3600.0:
            state["uptime_accumulator_seconds"] -= 3600.0
            add_xp(state, rate)

    # Client arrival / simultaneous-record tracking - aggregate count
    # only, exactly status.json's own wifi_clients field, never a
    # per-device identity.
    prev = state.get("_last_clients_seen")
    if current_clients is not None:
        if current_clients > 0 and current_clients > state["stats"]["max_simultaneous_clients"]:
            state["stats"]["max_simultaneous_clients"] = current_clients
            add_xp(state, 25)  # monotonic record - no cap needed, can't be farmed
        if prev is not None and prev == 0 and current_clients > 0:
            state["stats"]["total_client_encounters"] += 1
            if award_once(state, "xp.client_arrival", now, daily_cap=10):
                add_xp(state, 8)
            nudge_weight(state, "sociability", 1.0)
            rpg.note_arrival(state, ctx.get("idle_ended", 0.0))
        state["_last_clients_seen"] = current_clients

    # A visit, not an hour: 30 minutes away before it is a new one. Two a day
    # earn XP. (Until 2026-12-16 every connected hour counted and paid 5, so a
    # long session out-earned running the box.)
    if ctx.get("ssh_active"):
        if not 0 <= now - state.get("_ssh_last_at", 0.0) < SSH_VISIT_GAP_S:
            state["stats"]["ssh_sessions_observed"] += 1
            nudge_weight(state, "vigilance", 1.0)
            if award_once(state, "xp.ssh_daily", now, daily_cap=2):
                add_xp(state, 5)
        state["_ssh_last_at"] = now

    if ctx.get("emergency_exercised"):
        state["stats"]["emergency_exercises"] += 1
        if award_once(state, "xp.emergency", now, daily_cap=3):
            add_xp(state, 20)
        nudge_weight(state, "resilience", 1.0)

    if ctx.get("silly_enabled") and award_once(state, "xp.silly_daily", now, cooldown_s=68000):
        state["stats"]["silly_days_used"] += 1
        add_xp(state, 3)

    if ctx.get("external_radio") and not state["stats"]["external_radio_commissioned"]:
        state["stats"]["external_radio_commissioned"] = True

    # DS18B20 "all commissioned probes healthy at once" latch (2026-09-08,
    # hardware-awareness phase) - deliberately compares two live signals
    # against EACH OTHER (ok count vs. commissioned count), never a
    # hardcoded probe count, so this stays correct whether this device
    # ever has five probes or a different number later. hardware.get()
    # returns None (not 0) when the supervisor link itself isn't
    # available - `> 0` below excludes that case from ever falsely
    # latching on a coincidental 0 == 0.
    hw = ctx.get("hardware") or {}
    probes_ok = hw.get("ds18b20_probes_ok")
    probes_commissioned = hw.get("ds18b20_probes_commissioned")
    if (
        isinstance(probes_ok, int) and isinstance(probes_commissioned, int)
        and probes_commissioned > 0 and probes_ok == probes_commissioned
        and not state["stats"]["ds18b20_full_bus_confirmed"]
    ):
        state["stats"]["ds18b20_full_bus_confirmed"] = True

    banners = []
    world = ctx.get("world")
    if world is not None:
        banners = _apply_rpg(state, rpg.step(state, world, now, dt), now)
        # Slow growth from simply being well and listening: a day of either
        # moves its trait about a hundredth of the way.
        if world["healthy"]:
            nudge_weight(state, "resilience", 1.0, 0.004 * dt / 86400.0)
        if (world["mesh"] or {}).get("heard_1h"):
            nudge_weight(state, "attunement", 1.0, 0.06 * dt / 86400.0)

    new_achievements = check_achievements(state, ctx)

    level_after = state["xp"]["level"]
    leveled_up = level_after > level_before
    if leveled_up:
        _append_history(state, "level_up", f"Reached level {level_after}", now)
        title_before, title_after = title_for_level(level_before), title_for_level(level_after)
        if title_after != title_before:
            _append_history(state, "title_change", f"Became {title_after}", now)

    return {
        "leveled_up": leveled_up,
        "new_level": level_after if leveled_up else None,
        "new_achievements": new_achievements,
        "banners": banners,
    }


# --- Reset / import, single-writer design -----------------------------
# `piratebox-silly` (unprivileged) never writes progression.json
# directly - only this daemon process does, avoiding any concurrent-
# writer hazard. Instead the CLI drops a request into the already-
# bind-mounted /tmp/piratebox (see piratebox-oled.service's own
# comment), this daemon notices it on its next tick (a plain mtime
# check - negligible cost), and only THIS process ever touches the
# real durable file. The CLI is responsible for deleting the request
# file itself shortly after (operating on the real host path, which it
# can always write - only the DAEMON's view of this directory is
# read-only), so a stale marker never lingers meaningfully. `markers`
# is a small dict the caller keeps in memory across ticks (never
# persisted - a reset/import request is a one-time action, not history
# worth remembering).

RESET_REQUEST_FILE = "/tmp/piratebox/progression-reset-request"
IMPORT_REQUEST_FILE = "/tmp/piratebox/progression-import-request"
RESET_CONFIRM_TOKEN = "RESET-CONFIRMED"


def check_reset_request(state: dict, markers: dict, log=None) -> bool:
    """Returns True if a reset was just performed (state is now a fresh
    default, already saved to disk). A present-but-unconfirmed file
    (including the empty placeholder tmpfiles.d always keeps there) is
    silently ignored - only the exact confirmation token, freshly
    written, triggers anything."""
    try:
        mtime = os.path.getmtime(RESET_REQUEST_FILE)
    except OSError:
        return False
    if mtime <= markers.get("reset_mtime", 0.0):
        return False
    markers["reset_mtime"] = mtime
    try:
        with open(RESET_REQUEST_FILE, "r") as f:
            token = f.read().strip()
    except OSError:
        return False
    if token != RESET_CONFIRM_TOKEN:
        return False
    fresh = _default_state()
    state.clear()
    state.update(fresh)
    save_state(state, log=log)
    if log is not None:
        log.info("Progression state reset (operator-requested via piratebox-silly reset).")
    return True


def check_import_request(state: dict, markers: dict, log=None) -> bool:
    """Returns True if an import was just adopted. An invalid/malformed
    staged file is rejected and logged - live state is left completely
    unchanged, never partially applied."""
    try:
        mtime = os.path.getmtime(IMPORT_REQUEST_FILE)
    except OSError:
        return False
    if mtime <= markers.get("import_mtime", 0.0):
        return False
    markers["import_mtime"] = mtime
    try:
        with open(IMPORT_REQUEST_FILE, "r") as f:
            raw = f.read()
        if not raw.strip():
            return False
        candidate = json.loads(raw)
    except (OSError, ValueError) as exc:
        if log is not None:
            log.warning("Progression import request unreadable/invalid JSON (%s) - ignored.", exc)
        return False
    if not valid_state(candidate):
        if log is not None:
            log.warning("Progression import request failed validation - ignored, live state unchanged.")
        return False
    fresh = _default_state()
    _deep_merge(fresh, candidate)
    state.clear()
    state.update(fresh)
    save_state(state, log=log)
    if log is not None:
        log.info("Progression state imported (operator-requested via piratebox-silly import).")
    return True


# --- Web profile export (Captain's Log page) --------------------------
# This section decides what's safe to publish to the site-facing
# Captain's Log / Profile page - the ONE place in this file that has to
# think about a web visitor as its audience, not the OLED. Deliberately
# excludes anything that could reveal undiscovered content: internal
# achievement/event ids, cooldown timers, per-variant seen_events
# detail, hidden-achievement predicates, or any count of how many
# achievements/events remain undiscovered (`len(ACHIEVEMENTS)` is never
# exposed here). Only what has actually happened to THIS device is ever
# included - see docs/OPERATIONAL-DECISIONS.md's own note on why the
# full achievement/event list isn't documented anywhere operator-facing
# either.
#
# 2026-09-06 addition: each unlocked achievement now also carries its
# spoiler-safe `description` (see _mk()'s own header for the MEANING-
# vs-MECHANICS distinction that governs its wording) - still subject to
# the exact same "only what's already unlocked" boundary as `name`
# itself, since both come from the same per-achievement loop below.
#
# This module never writes web-reachable state directly (that would
# mean www-data and piratebox-gpio both needing access to the same
# path, or loosening this directory's permissions - neither acceptable
# per this project's existing security boundaries). Instead:
# `python3 piratebox_progression.py` (this file's own `__main__` below)
# prints this summary as JSON to stdout; `piratebox_status_helper.sh`
# (already running as root, on its existing 30s timer) captures that
# output and publishes it to /run/piratebox/progression-public.json
# (world-readable tmpfs) - the exact same "privileged reader bridges to
# a public snapshot" pattern that script already uses for status.json.
# No permission was loosened anywhere to make this possible.

def _trait_label(value: float, low: str, mid: str, high: str) -> str:
    if value < 0.35:
        return low
    if value > 0.65:
        return high
    return mid


def personality_traits(weights: dict, stats: dict = None) -> dict:
    """Broad, human-readable trait labels derived from the bounded
    weights - never the raw floats (see the module header's "NOT
    machine learning" note). Any presentation layer (this web page, a
    future status light) should use this, never `weights` directly.
    Resilience starts mid-scale and only rises, so "Untested" comes from
    the record itself: no Emergency Mode exercise yet, and not much else
    weathered either."""
    untested = (stats is not None and not stats.get("emergency_exercises")
                and weights.get("resilience", 0.5) < 0.58)
    return {
        "sociability": _trait_label(weights.get("sociability", 0.5), "Solitary", "Balanced", "Social"),
        "vigilance": _trait_label(weights.get("vigilance", 0.5), "Relaxed", "Watchful", "Vigilant"),
        "resilience": "Untested" if untested else _trait_label(weights.get("resilience", 0.5), "Untested", "Steady", "Resilient"),
        "wanderlust": _trait_label(weights.get("wanderlust", 0.2), "Harbour-bound", "Coastal", "Seafaring"),
        "attunement": _trait_label(weights.get("attunement", 0.2), "Quiet-eared", "Listening", "Keen-eared"),
    }


def build_public_summary(state: dict, now: float = None) -> dict:
    """The one function every web-facing consumer of Progression data
    goes through - see the section header above for the full rationale.
    Pure (given `state`/`now`), so it's directly unit-testable without
    touching disk."""
    if now is None:
        now = time.time()

    level = state["xp"]["level"]
    xp_total = state["xp"]["total"]
    this_level_floor = xp_for_level(level)
    next_level_need = xp_for_level(level + 1)
    span = max(1, next_level_need - this_level_floor)
    progress_fraction = max(0.0, min(1.0, (xp_total - this_level_floor) / span))

    unlocked_at = state.get("achievement_unlocked_at", {})
    achievements = []
    for aid in state.get("achievements", []):
        spec = ACHIEVEMENTS.get(aid)
        if spec is None:
            continue  # a removed/renamed achievement id - skip rather than guess
        achievements.append({
            "name": spec["name"],
            "hidden": bool(spec["hidden"]),
            "earned": True,   # by construction; a missing date is not "locked"
            "unlocked_at": unlocked_at.get(aid),  # None for pre-existing unlocks
            # Spoiler-safe MEANING only (see _mk()'s own header) - safe
            # to include here specifically because this loop only ever
            # runs over state["achievements"] (what THIS device has
            # actually unlocked), never over ACHIEVEMENTS itself. An
            # achievement not yet in that list never reaches this line
            # at all, so its description can never leak ahead of
            # discovery by construction, not by a runtime check here.
            "description": spec.get("description") or "",
        })

    history = [
        {"ts": e.get("ts"), "kind": e.get("kind"), "label": e.get("label")}
        for e in state.get("history", [])
        if isinstance(e, dict) and isinstance(e.get("label"), str)
    ]

    return {
        "available": True,
        "generated_at": now,
        "saved_at": state.get("updated_at"),   # how current the figures are
        "device": {"name": state.get("device", {}).get("name") or "Unnamed PirateBox"},
        "xp": {
            "total": xp_total,
            "level": level,
            "this_level_floor": this_level_floor,
            "next_level_at": next_level_need,
            "progress_fraction": round(progress_fraction, 4),
        },
        "title": title_for_level(level),
        "stats": dict(state.get("stats", {})),
        "achievements": achievements,
        "history": history,
        "traits": personality_traits(state.get("weights", {}), state.get("stats", {})),
        "ship": rpg.public(state),     # voyages, standing orders, records
        "hardware": read_hardware_signals(),  # {} in this file alone (nothing
        # registered at import time by design) - a running daemon that has
        # registered a reader (ambient_lux, since 2026-09-07) sees it here too;
        # see HARDWARE_SIGNALS
    }


if __name__ == "__main__":
    # Invoked by piratebox_status_helper.sh, as root, on its existing
    # 30s timer - never invoked by the web server or in response to a
    # request. Always prints valid JSON, even on total failure, so the
    # caller's redirect is never at risk of writing garbage.
    try:
        _state, _source = load_with_source()
        _summary = build_public_summary(_state) if _source not in ("lost", "new") else {"available": False}
    except Exception:  # noqa: BLE001 - this must never fail to produce valid JSON
        _summary = {"available": False}
    # Root is the only account that can reach the mesh daemon's directory, and
    # this already runs as root every 30 s: pass its visitor-safe counts on to
    # the OLED daemon through the same file.
    try:
        with open("/run/piratebox-mesh/public.json", "rb") as _f:
            _pub = json.loads(_f.read(4 * 1024 * 1024))
        _summary["mesh_counts"] = rpg.mesh_counts(_pub)
        _summary["mesh_counts_at"] = os.path.getmtime("/run/piratebox-mesh/public.json")
        # Three more visitor-safe facts, for the optional 20x4 LCD.
        _summary["mesh_radio"] = {"state": (_pub.get("connection") or {}).get("state"),
                                  "channel_util": (_pub.get("radio") or {}).get("channel_util"),
                                  "packets_1h": (_pub.get("activity") or {}).get("packets_1h")}
    except Exception:  # noqa: BLE001 - no mesh service, or not running
        pass
    # How many different stations were heard since each running trip or voyage
    # began: a number per trip id, for the Voyage Computer. Nothing about who.
    try:
        with open("/run/piratebox-esp32/gnss-private.json", "rb") as _f:
            _trips = json.loads(_f.read(1024 * 1024)).get("trips") or {}
        _running = [_trips[k] for k in ("trip", "voyage") if _trips.get(k)]
        if _running:
            with open("/run/piratebox-mesh/private.json", "rb") as _f:
                _nodes = json.loads(_f.read(8 * 1024 * 1024)).get("nodes") or []
            _summary["trip_nodes"] = rpg.nodes_since(_nodes, _running)
    except Exception:  # noqa: BLE001 - no receiver or no mesh service
        pass
    print(json.dumps(_summary))
