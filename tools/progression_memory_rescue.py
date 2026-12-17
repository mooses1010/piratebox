#!/usr/bin/env python3
"""One-time rescue of Progression state that only exists in a running OLED
daemon's memory (2026-12-16, docs/PROGRESSION-RELIABILITY.md).

Daemons built before that date saved progression.json only at startup and on a
level-up/achievement, so days of XP and uptime could exist nowhere but RAM.
This reads that process's memory READ-ONLY (/proc/PID/mem) and rebuilds the
state dict. It never writes to the process, injects code, or touches the live
save; it only writes the file named by --out.

The process is paused (SIGSTOP) for the read and always resumed. Nothing is
estimated: the result is exactly the dict the daemon held, and it is refused
unless it is a plausible continuation of the save on disk.

Run as root:  progression_memory_rescue.py --pid PID --disk progression.json --out FILE
Exit status: 0 = rescued and validated; anything else = nothing written.
"""
import argparse
import json
import math
import os
import signal
import struct
import sys
import time

WANTED = {"schema_version", "device", "xp", "stats", "achievements", "history", "weights",
          "cooldowns", "seen_events", "uptime_accumulator_seconds"}


class Unreadable(Exception):
    pass


def exe_base(pid):
    """(load address, path, device+inode) of the process's main executable."""
    path = os.readlink(f"/proc/{pid}/exe")
    if path.endswith(" (deleted)"):
        raise Unreadable("the interpreter binary was replaced since the daemon started")
    with open(f"/proc/{pid}/maps") as f:
        for line in f:
            p = line.split(maxsplit=5)
            if len(p) == 6 and p[5].strip() == path and int(p[2], 16) == 0:
                return int(p[0].split("-")[0], 16), path, (p[3], p[4])
    raise Unreadable("could not find the interpreter in the process map")


class Reader:
    """Decodes plain CPython 3.13 objects out of another process."""

    def __init__(self, pid):
        if sys.version_info[:2] != (3, 13):
            raise Unreadable("object layout is only known for CPython 3.13")
        here, there = exe_base("self"), exe_base(pid)
        if here[1:] != there[1:]:
            raise Unreadable("the daemon runs a different Python binary than this tool")
        shift = there[0] - here[0]
        # Built-in types/singletons live in the executable: same offset, new base.
        self.t = {id(t) + shift: t for t in (dict, list, str, int, float, bool)}
        self.dict_type = id(dict) + shift
        self.none = id(None) + shift
        self.pid = pid
        self.fd = os.open(f"/proc/{pid}/mem", os.O_RDONLY)

    def close(self):
        os.close(self.fd)

    def mem(self, addr, n):
        if not (0 < addr < 1 << 56) or n < 0 or n > 1 << 24:
            raise Unreadable("bad address")
        try:
            b = os.pread(self.fd, n, addr)
        except (OSError, OverflowError) as exc:
            raise Unreadable(str(exc)) from None
        if len(b) != n:
            raise Unreadable("short read")
        return b

    def obj(self, addr, depth=0):
        if depth > 8:
            raise Unreadable("too deep")
        if addr == self.none:
            return None
        head = self.mem(addr, 24)
        kind = self.t.get(struct.unpack_from("<Q", head, 8)[0])
        if kind is float:
            return struct.unpack_from("<d", head, 16)[0]
        if kind is int or kind is bool:
            tag = struct.unpack_from("<Q", head, 16)[0]
            n, sign = tag >> 3, tag & 3
            if n > 8 or sign == 3:
                raise Unreadable("bad int")
            digits = struct.unpack(f"<{n}I", self.mem(addr + 24, 4 * n))
            v = sum(d << (30 * i) for i, d in enumerate(digits))
            if kind is bool:
                return bool(v)
            return 0 if sign == 1 else (-v if sign == 2 else v)
        if kind is str:
            n = struct.unpack_from("<Q", head, 16)[0]
            state = struct.unpack("<I", self.mem(addr + 32, 4))[0]
            width, compact, ascii_ = (state >> 2) & 7, (state >> 5) & 1, (state >> 6) & 1
            if not compact or n > 1 << 16 or width not in (1, 2, 4):
                raise Unreadable("bad str")
            raw = self.mem(addr + (40 if ascii_ else 56), n * width)
            return raw.decode({1: "latin-1", 2: "utf-16-le", 4: "utf-32-le"}[width])
        if kind is list:
            n = struct.unpack_from("<Q", head, 16)[0]
            if n > 1 << 16:
                raise Unreadable("bad list")
            items = struct.unpack("<Q", self.mem(addr + 24, 8))[0]
            return [self.obj(p, depth + 1) for p in struct.unpack(f"<{n}Q", self.mem(items, 8 * n))] if n else []
        if kind is dict:
            return {k: self.obj(v, depth + 1) for k, v in self.pairs(addr)}
        raise Unreadable("unexpected type")

    def pairs(self, addr):
        """[(key, value address)] of a combined-table dict, insertion order."""
        _, _, used, _, keys, values = struct.unpack("<6Q", self.mem(addr, 48))
        if values or used > 1 << 16:
            raise Unreadable("not a combined dict")
        if used == 0:
            return []
        hdr = self.mem(keys, 32)
        log2_bytes, kind = hdr[9], hdr[10]
        entries = struct.unpack_from("<q", hdr, 24)[0]
        if log2_bytes > 24 or kind > 1 or not used <= entries <= 1 << 16:
            raise Unreadable("bad dict keys")
        width = 24 if kind == 0 else 16        # general tables also store the hash
        raw = self.mem(keys + 32 + (1 << log2_bytes), entries * width)
        out = []
        for i in range(entries):
            k, v = struct.unpack_from("<2Q", raw, i * width + width - 16)
            if v:
                key = self.obj(k, 7)
                if not isinstance(key, str):
                    raise Unreadable("non-string key")
                out.append((key, v))
        if len(out) != used:
            raise Unreadable("dict count mismatch")
        return out

    def find_states(self):
        """Every live, fully decodable dict that has Progression's top-level shape."""
        needle, found = struct.pack("<Q", self.dict_type), []
        with open(f"/proc/{self.pid}/maps") as f:
            regions = [l.split(maxsplit=5) for l in f]
        for r in regions:
            if not r[1].startswith("rw") or (len(r) == 6 and r[5].startswith("[v")):
                continue
            lo, hi = (int(x, 16) for x in r[0].split("-"))
            for at in range(lo, hi, 1 << 22):
                try:
                    block = self.mem(at, min(1 << 22, hi - at))
                except Unreadable:
                    continue
                i = block.find(needle)
                while i != -1:
                    if i % 8 == 0 and i >= 8:
                        addr = at + i - 8
                        try:
                            if 8 <= struct.unpack("<Q", self.mem(addr + 16, 8))[0] <= 64 \
                                    and WANTED <= {k for k, _ in self.pairs(addr)}:
                                found.append(self.obj(addr))
                        except Unreadable:
                            pass
                    i = block.find(needle, i + 1)
        return found


def process_age(pid):
    with open(f"/proc/{pid}/stat") as f:
        start = int(f.read().rsplit(")", 1)[1].split()[19]) / os.sysconf("SC_CLK_TCK")
    with open("/proc/uptime") as f:
        return float(f.read().split()[0]) - start


def problems(mem, disk, age):
    """Why `mem` is NOT a believable continuation of `disk` (empty = it is)."""
    bad = []
    try:
        if mem["device"] != disk["device"]:
            bad.append("different device identity")
        if mem["schema_version"] != disk["schema_version"]:
            bad.append("different schema version")
        gained = mem["stats"]["lifetime_uptime_seconds"] - disk["stats"]["lifetime_uptime_seconds"]
        if not (math.isfinite(gained) and -0.001 <= gained <= age + 10):
            bad.append(f"uptime gain {gained} does not fit a process {age:.0f}s old")
        xp = mem["xp"]["total"] - disk["xp"]["total"]
        new = len(mem["achievements"]) - len(disk["achievements"])
        hours = age / 3600 + 1
        # Most an hour can earn is 2 (uptime) + 5 (SSH); the rest is daily-capped.
        if xp < 0 or (new == 0 and xp > hours * 7 + (hours / 24 + 1) * 150 + 250):
            bad.append(f"XP gain {xp} is not possible in {hours:.0f}h")
        if mem["xp"]["level"] < disk["xp"]["level"]:
            bad.append("level went down")
        if mem["achievements"][:len(disk["achievements"])] != disk["achievements"]:
            bad.append("saved achievements are missing or reordered")
        if len(disk["history"]) < 200 and mem["history"][:len(disk["history"])] != disk["history"]:
            bad.append("saved history is missing or changed")
        for k, v in disk["stats"].items():
            if type(mem["stats"][k]) is not type(v) or mem["stats"][k] < v:
                bad.append(f"stat {k} went backwards")
        json.dumps(mem, allow_nan=False)
    except (KeyError, TypeError, ValueError) as exc:
        bad.append(f"unexpected shape ({exc!r})")
    return bad


def rescue(pid, disk, attempts=5):
    age, why = process_age(pid), ["no Progression state found in memory"]
    reader = Reader(pid)
    try:
        for _ in range(attempts):
            os.kill(pid, signal.SIGSTOP)
            try:
                for _ in range(100):           # wait until it is really stopped
                    with open(f"/proc/{pid}/stat") as f:
                        if f.read().rsplit(")", 1)[1].split()[0] in "Tt":
                            break
                    time.sleep(0.01)
                states = reader.find_states()
            finally:
                os.kill(pid, signal.SIGCONT)
            good = [s for s in states if not problems(s, disk, age)]
            for s in states:
                why = problems(s, disk, age) or why
            if good:
                # A stale copy (e.g. freed memory) can only be older, never ahead.
                return max(good, key=lambda s: (s["stats"]["lifetime_uptime_seconds"], s["xp"]["total"]))
            time.sleep(0.7)
    finally:
        reader.close()
    raise Unreadable("; ".join(why))


def main():
    ap = argparse.ArgumentParser(description="Copy unsaved Progression out of a running OLED daemon.")
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--disk", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        with open(a.disk) as f:
            disk = json.load(f)
        state = rescue(a.pid, disk)
    except (Unreadable, OSError, ValueError) as exc:
        print(f"RESCUE FAILED: {exc}. The daemon was not changed; nothing was written.", file=sys.stderr)
        return 1
    fd = os.open(a.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
    with os.fdopen(fd, "w") as f:
        json.dump(state, f, separators=(",", ":"), allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    gain = state["stats"]["lifetime_uptime_seconds"] - disk["stats"]["lifetime_uptime_seconds"]
    print(f"Rescued: level {state['xp']['level']}, {state['xp']['total']} XP "
          f"(+{state['xp']['total'] - disk['xp']['total']}), +{gain / 86400:.2f} days of uptime "
          f"that was never saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
