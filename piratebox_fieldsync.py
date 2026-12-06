#!/usr/bin/env python3
"""
PirateBox FieldSync - offline first, internet enhanced, never internet
dependent (docs/FIELDSYNC-DESIGN.md).

One small, unprivileged daemon. It watches the uplink (Ethernet first),
decides whether real internet is present (piratebox_fieldsync_net), and
when it is, refreshes each configured information provider
(piratebox_fieldsync_providers) in priority order. Everything it downloads
is kept as an offline cache that the website reads; nothing is ever pushed
to visitors' devices and nothing about visitors is ever uploaded.

Guarantees:
  - A provider's cache is replaced only by a complete, parsed, validated
    result (write temp -> fsync -> rename). A cable pulled mid-download
    leaves the previous good copy in place.
  - Each provider succeeds or fails on its own, with exponential retry
    backoff; one bad source never blocks the others.
  - Bounded: per-request byte caps, a per-session download budget, a
    storage quota, short timeouts, sequential requests, stdlib only.
  - SD-card friendly: live progress goes to tmpfs (/run); durable files are
    written only when content actually changes (hash compare) and the state
    file once per session.
  - Never changes network, firewall or time settings. Never executes
    downloaded content.

Usage:
  piratebox_fieldsync.py daemon            # systemd service entry point
  piratebox_fieldsync.py probe             # one connectivity check, print JSON
  piratebox_fieldsync.py sync [--all]      # one session now (if internet), print summary
  piratebox_fieldsync.py status            # print the current status JSON
Common options: --config FILE --state-dir DIR --run-dir DIR --iface NAME
"""
import argparse
import email.utils
import hashlib
import json
import os
import secrets
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piratebox_fieldsync_net as net  # noqa: E402
import piratebox_fieldsync_providers as prov  # noqa: E402

VERSION = "1.0"
DEFAULT_CONFIG = "/var/www/html/data/fieldsync/config.json"
DEFAULT_REQUESTS = "/var/www/html/data/fieldsync/requests.json"
DEFAULT_STATE_DIR = "/var/lib/piratebox-fieldsync"
DEFAULT_RUN_DIR = "/run/piratebox-fieldsync"

DEFAULTS = {
    "version": 1,
    "uplink_interface": "eth0",
    # Optional SECONDARY uplink (2026-12-05, WIRELESS-UPLINK-DESIGN.md §2):
    # e.g. "wlan0" once the operator has enabled the Wi-Fi uplink. None =
    # Ethernet only (unchanged behaviour). Used only while the primary has
    # no internet; never trusted (the trust file and the field firewall
    # stay about the primary/eth0 alone).
    "wifi_uplink_interface": None,
    "auto_sync": True,
    "sync_profile": "auto",
    # Field networks are untrusted for *inbound* access, but outbound HTTPS
    # to the configured providers is the whole point of plugging in.
    "auto_sync_untrusted": True,
    "bulk_enabled": False,
    "budgets": {"session_mb": 20, "storage_mb": 40},
    "location": {"active": "home", "home": {}, "operating": {}},
    "providers": {},
    "news_feeds": [
        ["news_npr", "NPR top stories", "NPR", "https://feeds.npr.org/1001/rss.xml", "national"],
        ["news_bbc_world", "BBC World", "BBC News", "https://feeds.bbci.co.uk/news/world/rss.xml", "global"],
    ],
}

# Synchronization profiles (2026-12-05, FIELDSYNC-DESIGN "Scheduling").
# Minutes between refreshes per provider while an uplink has internet.
# "auto" picks home on a trusted network, field on any other. An operator
# interval override for a provider (admin page) beats the profile. Providers
# not listed (future ones) keep their own interval_min. Every request is
# conditional (ETag/Last-Modified), so an unchanged source costs one small
# 304 response. "manual" = no automatic sessions.
SYNC_PROFILES = {
    #                  home  field  emergency
    "nws_alerts_local": (5, 5, 5),
    "nws_alerts_state": (5, 5, 5),
    "usgs_quakes": (5, 10, 5),
    "nws_forecast": (15, 30, 15),   # current conditions + forecast in one provider
    "gdacs": (15, 30, 15),
    "nifc_fires": (30, 60, 30),
    "nhc_storms": (30, 60, 30),
    "swpc": (30, 60, 60),
    "news": (30, 60, 120),          # every RSS news_* feed; deprioritized in an emergency
}
PROFILE_NAMES = ("auto", "home", "field", "emergency", "manual")
PROFILE_COLUMN = {"home": 0, "field": 1, "emergency": 2}
# A session is "prominent" (the OLED takes over, "keep plugged in") only when
# it matters to the person holding the cable: operator-requested, the first
# one after internet appears, or cached data is old. Routine background
# refreshes stay quiet.
PROMINENT_STALE_S = 6 * 3600
DUE_CHECK_S = 60
BACKOFF_BASE_S = 120
BACKOFF_MAX_S = 6 * 3600
LOC_KEYS = ("label", "country", "country_name", "subdivision", "subdivision_name", "county", "region",
            "city", "lat", "lon", "timezone")


# ------------------------------------------------------------------ files
def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_atomic(path, obj, durable=True):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}"
    data = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    with open(tmp, "wb") as f:
        f.write(data)
        if durable:
            f.flush()
            os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    if durable:
        try:
            fd = os.open(d, os.O_DIRECTORY)
            os.fsync(fd)
            os.close(fd)
        except OSError:
            pass
    return len(data)


def dir_bytes(d):
    total = 0
    try:
        for e in os.scandir(d):
            if e.is_file(follow_symlinks=False):
                total += e.stat().st_size
    except OSError:
        pass
    return total


# ------------------------------------------------------------------ config
def _num(v, lo, hi):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None


def clean_location(raw):
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for k in LOC_KEYS:
        v = raw.get(k)
        if k == "lat":
            out[k] = _num(v, -90, 90)
        elif k == "lon":
            out[k] = _num(v, -180, 180)
        elif isinstance(v, str):
            out[k] = v.strip()[:80]
    if out.get("country"):
        out["country"] = out["country"].upper()[:2]
    if out.get("subdivision"):
        out["subdivision"] = out["subdivision"].upper()[:6]
    return out


def load_config(path):
    cfg = json.loads(json.dumps(DEFAULTS))
    user = load_json(path, {}) if path else {}
    if isinstance(user, dict):
        for k in ("uplink_interface", "wifi_uplink_interface"):
            if isinstance(user.get(k), str) and user[k].replace("-", "").isalnum() and len(user[k]) <= 15:
                cfg[k] = user[k]
        if cfg["wifi_uplink_interface"] == cfg["uplink_interface"]:
            cfg["wifi_uplink_interface"] = None
        for k in ("auto_sync", "auto_sync_untrusted", "bulk_enabled"):
            if isinstance(user.get(k), bool):
                cfg[k] = user[k]
        if user.get("sync_profile") in PROFILE_NAMES:
            cfg["sync_profile"] = user["sync_profile"]
        b = user.get("budgets") or {}
        cfg["budgets"]["session_mb"] = _num(b.get("session_mb"), 1, 500) or cfg["budgets"]["session_mb"]
        cfg["budgets"]["storage_mb"] = _num(b.get("storage_mb"), 5, 2000) or cfg["budgets"]["storage_mb"]
        loc = user.get("location") or {}
        cfg["location"] = {"active": "operating" if loc.get("active") == "operating" else "home",
                           "home": clean_location(loc.get("home")), "operating": clean_location(loc.get("operating"))}
        if isinstance(user.get("providers"), dict):
            for pid, p in user["providers"].items():
                if isinstance(p, dict):
                    cfg["providers"][str(pid)[:40]] = {
                        "enabled": p.get("enabled") if isinstance(p.get("enabled"), bool) else None,
                        "interval_min": _num(p.get("interval_min"), 5, 10080)}
        if isinstance(user.get("news_feeds"), list):
            feeds = []
            for row in user["news_feeds"][:12]:
                if (isinstance(row, list) and len(row) == 5 and all(isinstance(x, str) for x in row)
                        and row[3].startswith("https://") and row[4] in ("local", "state", "national", "global")):
                    feeds.append([x[:200] for x in row])
            cfg["news_feeds"] = feeds
    return cfg


def active_location(cfg):
    loc = cfg["location"]
    use = loc["operating"] if loc["active"] == "operating" and loc["operating"] else loc["home"]
    out = dict(use)
    out["profile"] = "operating" if use is loc["operating"] and loc["active"] == "operating" else "home"
    return out


# ------------------------------------------------------------------ engine
class Engine:
    def __init__(self, config_path=DEFAULT_CONFIG, state_dir=DEFAULT_STATE_DIR, run_dir=DEFAULT_RUN_DIR,
                 requests_path=DEFAULT_REQUESTS, iface=None, probe_fn=None, http_factory=None, now=time.time,
                 log=None):
        self.config_path = config_path
        self.state_dir = state_dir
        self.data_dir = os.path.join(state_dir, "data")
        self.run_dir = run_dir
        self.requests_path = requests_path
        self.iface_override = iface
        self.probe_fn = probe_fn or net.probe
        self.http_factory = http_factory or (lambda budget, validators, abort: prov.Http(budget, validators, abort=abort))
        self.now = now
        self.log = log or (lambda m: print(m, file=sys.stderr, flush=True))
        self.cfg = load_config(config_path)
        self._cfg_mtime = self._mtime(config_path)
        self.state = self._load_state()
        self.uplink = {"state": "no_link", "carrier": False, "checked_at": None}
        self.uplink2 = None   # secondary (Wi-Fi) probe result, only when configured
        self.session = None
        self.phase = "starting"
        # This connection (internet on the active uplink) only - RAM, not state.
        self.conn = {"online_since": None, "sessions": 0, "bytes": 0, "initial_done": False}
        self.started_at = now()

    # -- state
    def _load_state(self):
        st = load_json(os.path.join(self.state_dir, "state.json"), {})
        st.setdefault("schema", 1)
        st.setdefault("providers", {})
        st.setdefault("validators", {})
        st.setdefault("trusted", {})
        st.setdefault("handled", {})
        st.setdefault("sessions", [])
        st.setdefault("stats", {"sessions": 0, "sessions_complete": 0, "sessions_partial": 0, "bytes_total": 0,
                                "providers_updated_total": 0, "first_sync_at": None, "last_success_at": None,
                                "offline_seconds_total": 0})
        # "Supply runs": prominent sessions only (connect, manual, stale data).
        # Before the 2026-12-05 scheduler every session was one; migrate.
        st["stats"].setdefault("supply_runs", int(st["stats"].get("sessions_complete") or 0))
        st.setdefault("salt", secrets.token_hex(16))
        st.setdefault("offline_since", None)
        st.setdefault("clock", {})
        return st

    def save_state(self):
        write_atomic(os.path.join(self.state_dir, "state.json"), self.state)

    @staticmethod
    def _mtime(p):
        try:
            return os.stat(p).st_mtime
        except OSError:
            return None

    def reload_config_if_changed(self):
        m = self._mtime(self.config_path)
        if m != self._cfg_mtime:
            self._cfg_mtime = m
            self.cfg = load_config(self.config_path)
            self.log("config reloaded")

    @property
    def iface(self):
        return self.iface_override or self.cfg["uplink_interface"]

    def providers(self):
        return prov.registry([tuple(r) for r in self.cfg["news_feeds"]])

    def effective_profile(self, up=None):
        """home | field | emergency | manual - what the scheduler uses now."""
        prof = self.cfg.get("sync_profile") or "auto"
        if not self.cfg["auto_sync"]:
            return "manual"
        if prof != "auto":
            return prof
        up = self.active_uplink() if up is None else up
        return "home" if up.get("trusted") else "field"

    def profile_interval(self, p, profile=None):
        profile = profile or self.effective_profile()
        row = SYNC_PROFILES.get("news" if p.id.startswith("news_") else p.id)
        col = PROFILE_COLUMN.get(profile, PROFILE_COLUMN["home"])
        return int(row[col]) if row else int(p.interval_min)

    def provider_settings(self, p):
        ov = self.cfg["providers"].get(p.id, {})
        enabled = ov.get("enabled")
        if enabled is None:
            enabled = not p.bulk
        if p.bulk and not self.cfg["bulk_enabled"]:
            enabled = False
        interval = ov.get("interval_min") or self.profile_interval(p)
        return enabled, int(interval)

    def next_due_at(self, p):
        """When this provider next becomes due (epoch s), None if never/automatic off."""
        meta = self.state["providers"].get(p.id, {})
        enabled, interval = self.provider_settings(p)
        if not enabled or p.bulk or p.available(active_location(self.cfg)):
            return None
        t = (meta.get("last_success") or 0) + interval * 60
        return max(t, meta.get("next_retry") or 0)

    # -- scheduling
    def due(self, p, now, manual=False):
        meta = self.state["providers"].get(p.id, {})
        enabled, interval = self.provider_settings(p)
        if not enabled:
            return False, "disabled"
        reason = p.available(active_location(self.cfg))
        if reason:
            return False, reason
        if p.bulk and not manual:
            return False, "bulk updates run only on manual request"
        if not manual and now < (meta.get("next_retry") or 0):
            return False, "waiting to retry"
        if manual:
            return True, None
        last = meta.get("last_success") or 0
        return (now - last) >= interval * 60, None

    def anything_due(self, now):
        return any(self.due(p, now)[0] for p in self.providers())

    # -- requests from the admin page
    def pending_requests(self):
        req = load_json(self.requests_path, {}) if self.requests_path else {}
        h = self.state["handled"]
        out = {}
        if not isinstance(req, dict):
            return out
        for key in ("sync_now", "trust_current", "forget_trust"):
            r = req.get(key)
            at = r.get("at") if isinstance(r, dict) else r
            if isinstance(at, (int, float)) and at > h.get(key, 0) and at <= self.now() + 300:
                out[key] = r if isinstance(r, dict) else {"at": at}
        return out

    def handle_trust_requests(self, reqs):
        changed = False
        t = reqs.get("trust_current")
        if t:
            fp = self.uplink.get("_fingerprint_private")
            label = str(t.get("label") or "Trusted network")[:40]
            if fp:
                self.state["trusted"][fp] = label
                self.log(f"network trusted as '{label}'")
            self.state["handled"]["trust_current"] = t["at"]
            changed = True
        f = reqs.get("forget_trust")
        if f:
            fp = str(f.get("fp") or "")
            if fp == "*":
                self.state["trusted"] = {}
            else:
                self.state["trusted"].pop(fp, None)
            self.state["handled"]["forget_trust"] = f["at"]
            changed = True
        if changed:
            self.save_state()
            self.do_probe()

    # -- uplink
    def do_probe(self, deep=True):
        res = self.probe_fn(self.iface, trusted=self.state["trusted"], salt=self.state["salt"], deep=deep)
        prev = self.uplink.get("state")
        if res.get("state") == "unknown" and self.uplink:
            # Couldn't read interface state this time - that is not evidence the
            # network changed. Keep the last known state; try again next probe.
            self.log(f"probe could not read interface state ({res.get('read_error')}); keeping '{prev}'")
            return self.uplink
        self.uplink = res
        now = self.now()
        if res.get("server_date"):
            self.note_clock(res["server_date"])
        online = res["state"] == "internet"
        if online and self.state.get("offline_since"):
            self.state["stats"]["offline_seconds_total"] += max(0, int(now - self.state["offline_since"]))
            self.state["offline_since"] = None
        elif not online and not self.state.get("offline_since"):
            self.state["offline_since"] = int(now)
        if prev != res["state"]:
            self.log(f"uplink {prev} -> {res['state']}" + (f" (trusted: {res['trust_label']})" if res.get("trusted") else ""))
        self.write_trust(res)
        return res

    def write_trust(self, res):
        """One word for the optional field-firewall helper (FIELDSYNC-DESIGN §4)."""
        word = "nolink" if not res.get("carrier") else ("trusted" if res.get("trusted") else "untrusted")
        if res.get("carrier") and res.get("state") in ("no_address", "no_gateway"):
            return  # not enough information yet to judge the network; keep the previous word
        path = os.path.join(self.run_dir, "trust")
        try:
            with open(path) as f:
                if f.read().strip() == word:
                    return
        except OSError:
            pass
        try:
            os.makedirs(self.run_dir, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                f.write(word + "\n")
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        except OSError as e:
            self.log(f"could not write trust file: {e}")

    def note_clock(self, date_hdr):
        try:
            server = email.utils.parsedate_to_datetime(date_hdr).timestamp()
        except (TypeError, ValueError):
            return
        skew = int(self.now() - server)
        self.state["clock"] = {"skew_s": skew, "checked_at": int(server), "source": "verified HTTPS Date header"}

    def carrier_ok(self):
        return bool(net.carrier(self.active_iface()))

    # -- primary / secondary selection (2026-12-05)
    def active_uplink(self):
        """The uplink sessions use: the primary when it has internet (or no
        secondary is configured/usable), else the secondary if it has."""
        u2 = self.uplink2
        if self.uplink.get("state") != "internet" and u2 and u2.get("state") == "internet" \
                and self.cfg.get("wifi_uplink_interface"):
            return u2
        return self.uplink

    def active_iface(self):
        return self.active_uplink().get("interface") or self.iface

    def probe_secondary(self, state, now):
        w = self.cfg.get("wifi_uplink_interface")
        if not w or w == self.iface:
            self.uplink2 = None
            return
        if self.uplink.get("state") == "internet":
            return   # primary is fine; leave the radio alone
        if not net.carrier(w):
            self.uplink2 = {"state": "no_link", "carrier": False, "interface": w, "checked_at": now}
            return
        if now >= state.get("next_probe2", 0):
            # Never trusted: Wi-Fi networks get no inbound access (§4).
            res = self.probe_fn(w, trusted={}, salt=self.state["salt"], deep=True)
            res["trusted"], res["trust_label"] = False, None
            res.pop("_fingerprint_private", None)
            res["interface"] = w
            if self.uplink2 is None or self.uplink2.get("state") != res.get("state"):
                self.log(f"secondary uplink {w}: {res.get('state')}")
            self.uplink2 = res
            state["next_probe2"] = now + (300 if res.get("state") == "internet" else 60)

    # -- one session
    def run_session(self, trigger="auto", force_all=False, prominent=None):
        now = self.now()
        if prominent is None:
            last_ok = self.state["stats"].get("last_success_at") or 0
            prominent = trigger == "manual" or (now - last_ok) > PROMINENT_STALE_S
        loc = active_location(self.cfg)
        todo = []
        for p in sorted(self.providers(), key=lambda p: (p.tier, p.id)):
            ok, _ = self.due(p, now, manual=(trigger == "manual" and (force_all or not p.bulk or self.cfg["bulk_enabled"])))
            if ok:
                todo.append(p)
        sess = {"id": int(now), "trigger": trigger, "prominent": bool(prominent),
                "profile": self.effective_profile(), "started_at": int(now), "ended_at": None, "total": len(todo),
                "done": 0, "current": None, "bytes": 0, "results": {}, "result": "running",
                "trusted": bool(self.active_uplink().get("trusted")),
                "interface": self.active_iface()}
        self.session = sess
        self.phase = "syncing"
        self.write_status()
        budget = int(self.cfg["budgets"]["session_mb"] * 1_000_000)
        quota = int(self.cfg["budgets"]["storage_mb"] * 1_000_000)
        lost = {"v": False}

        def abort():
            if not self.carrier_ok():
                lost["v"] = True
            return lost["v"]

        http = self.http_factory(budget, self.state["validators"], abort)
        updated = 0
        for p in todo:
            if abort():
                sess["results"][p.id] = "not reached (uplink lost)"
                continue
            sess["current"] = p.id
            self.write_status()
            meta = self.state["providers"].setdefault(p.id, {})
            meta["last_attempt"] = int(self.now())
            before = http.used
            try:
                prev = load_json(os.path.join(self.data_dir, f"{p.id}.json"), None)
                payload = p.collect(loc, http, prev)
                if payload is prov.UNCHANGED:
                    sess["results"][p.id] = "unchanged"
                else:
                    payload = {"provider": p.id, "name": p.name, "source": p.source, "category": p.category,
                               "official": p.official, "tier": p.tier, "license_note": p.license_note,
                               "fetched_at": int(self.now()), "location": {k: loc.get(k) for k in ("label", "city", "county", "subdivision", "country", "lat", "lon")},
                               **payload}
                    digest = hashlib.sha256(json.dumps({k: v for k, v in payload.items() if k != "fetched_at"},
                                                       sort_keys=True).encode()).hexdigest()[:16]
                    if digest == meta.get("hash"):
                        sess["results"][p.id] = "unchanged"
                    else:
                        est = len(json.dumps(payload))
                        old = self._mtime(os.path.join(self.data_dir, f"{p.id}.json")) and os.path.getsize(os.path.join(self.data_dir, f"{p.id}.json")) or 0
                        if dir_bytes(self.data_dir) - old + est > quota:
                            raise prov.FetchError("storage quota reached - kept the previous copy")
                        write_atomic(os.path.join(self.data_dir, f"{p.id}.json"), payload)
                        meta["hash"] = digest
                        meta["last_changed"] = int(self.now())
                        meta["items"] = len(payload.get("items") or payload.get("periods") or [])
                        sess["results"][p.id] = "updated"
                        updated += 1
                meta["last_success"] = int(self.now())
                meta["last_error"] = None
                meta["failures"] = 0
                meta["next_retry"] = None
            except prov.BudgetExceeded as e:
                sess["results"][p.id] = "skipped: " + str(e)
                meta["last_error"] = str(e)
                lost["v"] = lost["v"]  # not an uplink failure; remaining providers are skipped below
                for q in todo[todo.index(p) + 1:]:
                    sess["results"][q.id] = "skipped: session budget reached"
                break
            except Exception as e:  # each provider fails alone
                msg = str(e)[:160] if isinstance(e, prov.FetchError) else f"{type(e).__name__}: {str(e)[:120]}"
                if abort():
                    msg = "uplink lost - previous copy kept"
                sess["results"][p.id] = "failed: " + msg
                meta["last_error"] = msg
                meta["failures"] = int(meta.get("failures") or 0) + 1
                meta["next_retry"] = int(self.now() + min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** (meta["failures"] - 1)))
            finally:
                meta["bytes_last"] = http.used - before
                sess["bytes"] = http.used
                sess["done"] += 1
        for d in http.server_dates[-1:]:
            self.note_clock(d)
        sess["current"] = None
        sess["ended_at"] = int(self.now())
        results = sess["results"].values()
        failed = [r for r in results if not r.startswith(("updated", "unchanged"))]
        if lost["v"]:
            sess["result"] = "aborted"
        elif not todo:
            sess["result"] = "nothing_due"
        elif failed:
            sess["result"] = "partial"
        else:
            sess["result"] = "complete"
        st = self.state["stats"]
        if todo:
            st["sessions"] += 1
            st["bytes_total"] += sess["bytes"]
            st["providers_updated_total"] += updated
            if sess["result"] == "complete":
                st["sessions_complete"] += 1
            elif sess["result"] in ("partial", "aborted"):
                st["sessions_partial"] += 1
            if any(r.startswith(("updated", "unchanged")) for r in results):
                if sess["prominent"]:
                    st["supply_runs"] = st.get("supply_runs", 0) + 1
                st["last_success_at"] = sess["ended_at"]
                st["first_sync_at"] = st["first_sync_at"] or sess["ended_at"]
            self.state["sessions"] = (self.state["sessions"] + [{k: sess[k] for k in (
                "id", "trigger", "prominent", "started_at", "ended_at", "total", "bytes", "result")} | {"updated": updated,
                                                                                            "failed": len(failed)}])[-20:]
        self.state["last_session"] = sess
        if todo:
            # Accounting (2026-12-06): a "session" is a full resupply (connect,
            # manual, stale data); a scheduled check of the few sources that
            # happen to be due is a routine refresh. Both are logged in
            # stats["sessions"] (all runs, as before); the per-connection
            # figures keep them apart so displays never show one "session" a minute.
            c = self.conn
            if sess["prominent"]:
                c["sessions"] = c.get("sessions", 0) + 1
            else:
                c["routine"] = c.get("routine", 0) + 1
            c["bytes"] = c.get("bytes", 0) + sess["bytes"]
        self.save_state()
        self.session = None
        self.phase = {"complete": "complete", "partial": "partial", "aborted": "partial",
                      "nothing_due": "complete"}.get(sess["result"], "idle")
        if sess["prominent"] or not todo:
            if todo:
                self.log(f"session {sess['result']} ({sess['trigger']}): {updated} updated, {len(failed)} not, {sess['bytes'] // 1024} KB")
        elif updated or failed:
            # routine refreshes log only when something changed or failed, keeping the journal small
            self.log(f"refresh {', '.join(p.id for p in todo)}: {updated} updated, {len(failed)} not, {sess['bytes'] // 1024} KB")
        self.write_status()
        return sess

    # -- status
    def provider_status(self):
        now = self.now()
        out = {}
        loc = active_location(self.cfg)
        for p in self.providers():
            meta = self.state["providers"].get(p.id, {})
            enabled, interval = self.provider_settings(p)
            out[p.id] = p.describe() | {
                "enabled": enabled, "interval_min": interval, "unavailable": p.available(loc),
                "last_attempt": meta.get("last_attempt"), "last_success": meta.get("last_success"),
                "last_changed": meta.get("last_changed"), "last_error": meta.get("last_error"),
                "failures": meta.get("failures", 0), "next_retry": meta.get("next_retry"),
                "bytes_last": meta.get("bytes_last"), "items": meta.get("items"),
                "due": self.due(p, now)[0], "next_due_at": self.next_due_at(p),
                "interval_source": "operator" if self.cfg["providers"].get(p.id, {}).get("interval_min") else (
                    "profile" if SYNC_PROFILES.get("news" if p.id.startswith("news_") else p.id) else "provider")}
        return out

    def status(self):
        sess = self.session
        last = self.state.get("last_session")
        up = net.public_view(self.active_uplink())
        up.setdefault("interface", self.iface)
        up["kind"] = "wifi" if (up["interface"] != self.iface
                                and up["interface"] == self.cfg.get("wifi_uplink_interface")) else "ethernet"
        phase = self.phase
        if not sess and phase != "stopped":
            if up.get("state") == "internet":
                if phase not in ("complete", "partial"):
                    phase = "internet"
            elif up.get("carrier"):
                phase = "captive" if up.get("state") == "captive" else "uplink"
            else:
                phase = "offline"
        safe = sess is None
        return {
            "schema": 1, "version": VERSION, "updated_at": int(self.now()), "pid": os.getpid(),
            "started_at": int(self.started_at), "phase": phase, "uplink": up,
            "session": sess, "last_session": last, "safe_to_disconnect": safe,
            "auto_sync": self.cfg["auto_sync"], "auto_sync_untrusted": self.cfg["auto_sync_untrusted"],
            "bulk_enabled": self.cfg["bulk_enabled"], "budgets": self.cfg["budgets"],
            "location": active_location(self.cfg), "providers": self.provider_status(),
            "stats": self.state["stats"], "recent_sessions": self.state["sessions"][-5:],
            "clock": self.state.get("clock") or {}, "offline_since": self.state.get("offline_since"),
            "trusted_networks": [{"fp": fp, "label": lb} for fp, lb in self.state["trusted"].items()],
            "pending": sorted(self.pending_requests().keys()),
            "schedule": self.schedule_status(),
        }

    def schedule_status(self):
        prof = self.effective_profile()
        nexts = [t for t in (self.next_due_at(p) for p in self.providers()) if t]
        online = self.active_uplink().get("state") == "internet"
        retries = sum(1 for m in self.state["providers"].values() if (m.get("next_retry") or 0) > self.now())
        return {"profile": prof, "profile_setting": self.cfg.get("sync_profile") or "auto",
                "automatic": prof != "manual" and (self.active_uplink().get("trusted") or self.cfg["auto_sync_untrusted"]),
                "check_every_s": DUE_CHECK_S,
                "next_due_at": int(min(nexts)) if (nexts and prof != "manual") else None,
                "online_since": self.conn.get("online_since") if online else None,
                "sessions_this_connection": self.conn.get("sessions", 0) if online else 0,
                "routine_this_connection": self.conn.get("routine", 0) if online else 0,
                "bytes_this_connection": self.conn.get("bytes", 0) if online else 0,
                "retries_pending": retries}

    def write_status(self):
        try:
            write_atomic(os.path.join(self.run_dir, "status.json"), self.status(), durable=False)
        except OSError as e:
            self.log(f"could not write status: {e}")

    # -- daemon loop
    def tick(self, state):
        """One iteration; `state` carries timers between ticks."""
        now = self.now()
        self.reload_config_if_changed()
        reqs = self.pending_requests()
        if "trust_current" in reqs or "forget_trust" in reqs:
            self.handle_trust_requests(reqs)
        car = bool(net.carrier(self.iface))   # the PRIMARY link (trust file, firewall)
        if car != state.get("carrier"):
            state["carrier"] = car
            state["carrier_since"] = now
            state["next_probe"] = now  # probe immediately on plug/unplug
            if not car:
                self.do_probe(deep=False)
                if self.phase in ("complete", "partial", "internet", "uplink", "captive"):
                    self.phase = "offline"
        if car and now >= state.get("next_probe", 0):
            res = self.do_probe()
            young = now - state.get("carrier_since", now) < 120
            state["next_probe"] = now + (300 if res["state"] == "internet" else (10 if young else 60))
        self.probe_secondary(state, now)
        manual = "sync_now" in reqs
        act = self.active_uplink()
        online = act.get("state") == "internet" and (car if act is self.uplink else bool(net.carrier(self.active_iface())))
        if online and not self.conn.get("online_since"):
            self.conn = {"online_since": int(now), "sessions": 0, "routine": 0, "bytes": 0, "initial_done": False}
        elif not online and self.conn.get("online_since"):
            self.conn = {"online_since": None, "sessions": 0, "bytes": 0, "initial_done": False}
        if online:
            allowed = self.effective_profile(act) != "manual" and (act.get("trusted") or self.cfg["auto_sync_untrusted"])
            if manual:
                self.state["handled"]["sync_now"] = reqs["sync_now"]["at"]
                self.run_session("manual")
                self.conn["initial_done"] = True
            elif allowed and now >= state.get("next_due_check", 0):
                # Only re-arm the gate when the check actually happens. (Until
                # 2026-12-05 it was pushed forward on EVERY 5 s tick, so after
                # the first session of a daemon run no automatic session ever
                # started again.)
                state["next_due_check"] = now + DUE_CHECK_S
                if self.anything_due(now):
                    # The first session of a connection is announced - unless the
                    # daemon itself just (re)started onto an existing connection.
                    initial = not self.conn.get("initial_done") and (now - self.started_at) > 30
                    self.run_session("auto", prominent=True if initial else None)
                    self.conn["initial_done"] = True
        if now - state.get("last_status", 0) >= 20 or state.get("dirty"):
            self.write_status()
            state["last_status"] = now


def run_daemon(engine, interval=5.0):
    stop = {"v": False}

    def _stop(*_):
        stop["v"] = True
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    engine.log(f"FieldSync {VERSION} watching {engine.iface}")
    state = {}
    engine.do_probe(deep=bool(net.carrier(engine.iface)))
    engine.write_status()
    while not stop["v"]:
        try:
            engine.tick(state)
        except Exception as e:  # never die on one bad tick
            engine.log(f"tick error: {type(e).__name__}: {e}")
        for _ in range(int(interval * 10)):
            if stop["v"]:
                break
            time.sleep(0.1)
    engine.phase = "stopped"
    engine.write_status()
    engine.log("stopped")


def main(argv=None):
    ap = argparse.ArgumentParser(description="PirateBox FieldSync")
    ap.add_argument("command", choices=("daemon", "probe", "sync", "status"))
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--requests", default=DEFAULT_REQUESTS)
    ap.add_argument("--state-dir", default=DEFAULT_STATE_DIR)
    ap.add_argument("--run-dir", default=DEFAULT_RUN_DIR)
    ap.add_argument("--iface")
    ap.add_argument("--all", action="store_true", help="sync: refresh every enabled provider, due or not")
    a = ap.parse_args(argv)
    eng = Engine(a.config, a.state_dir, a.run_dir, a.requests, iface=a.iface)
    if a.command == "daemon":
        run_daemon(eng)
    elif a.command == "probe":
        print(json.dumps(net.public_view(eng.do_probe()), indent=1))
    elif a.command == "sync":
        res = eng.do_probe()
        if res["state"] != "internet":
            print(f"no internet ({res['state']}); nothing synced", file=sys.stderr)
            eng.write_status()
            return 2
        sess = eng.run_session("manual" if a.all else "auto", force_all=a.all)
        print(json.dumps({k: sess[k] for k in ("result", "total", "bytes", "results")}, indent=1))
    elif a.command == "status":
        print(json.dumps(eng.status(), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
