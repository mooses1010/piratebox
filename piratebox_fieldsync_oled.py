"""FieldSync on the OLED (docs/FIELDSYNC-DESIGN.md §11).

Pure helpers used by piratebox_oled_daemon.py: read FieldSync's public
status file and turn it into a few short lines for a 128x64 SSD1306, plus
the rule for when that view may briefly take over the screen.

Priority (enforced by the daemon, documented here): the FieldSync view may
take over the screen only when the display tier is "ok" - never during
Emergency/fault or while a battery/hardware warning is active. In every
tier it is also simply one more page in the ordinary serious rotation, so
"is it safe to unplug?" is always answerable without the website.

Imported defensively by the OLED daemon: if this file is missing or
raises, the display behaves exactly as before.
"""
import json
import time

STATUS_PATH = "/run/piratebox-fieldsync/status.json"
FRESH_SECONDS = 120          # daemon rewrites status every few seconds while busy
EVENT_HOLD_SECONDS = 45      # how long a plug-in / completion stays on screen


def read_status(path=STATUS_PATH, now=None):
    """FieldSync's status dict, or None if not installed / not running."""
    now = time.time() if now is None else now
    try:
        with open(path, "rb") as f:
            raw = f.read(512 * 1024)
        st = json.loads(raw)
    except (OSError, ValueError):
        return None
    if not isinstance(st, dict):
        return None
    try:
        if now - float(st.get("updated_at") or 0) > FRESH_SECONDS:
            return None
    except (TypeError, ValueError):
        return None
    return st


def _ago(ts, now):
    try:
        d = max(0, int(now - float(ts)))
    except (TypeError, ValueError):
        return "never"
    if d < 90:
        return "just now"
    if d < 5400:
        return f"{d // 60}m ago"
    if d < 172800:
        return f"{d // 3600}h ago"
    return f"{d // 86400}d ago"


def _kb(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "0 KB"
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(0, n) // 1024} KB"


def view(st, now=None):
    """Turn a status dict into display lines. Returns None when there is
    nothing to show (not installed / stale). Keys:
      key       stable state name (for change detection)
      title     <= 21 chars, the headline (UPLINK DETECTED, SYNC 4/11 ...)
      line1     <= 21 chars detail
      line2     <= 21 chars: the unplug advice
      progress  0..1 while synchronizing, else None
      safe      bool - safe to disconnect Ethernet
      busy      bool - a sync session is running
    """
    if not isinstance(st, dict):
        return None
    now = time.time() if now is None else now
    phase = st.get("phase") or "offline"
    up = st.get("uplink") or {}
    sess = st.get("session")
    last = st.get("last_session") or {}
    stats = st.get("stats") or {}
    last_ok = stats.get("last_success_at")
    safe = bool(st.get("safe_to_disconnect", sess is None))

    cached = f"Data {_ago(last_ok, now)}" if last_ok else "No data downloaded"
    # Routine background refreshes (2026-12-05 scheduler) never take over the
    # screen: no "keep plugged in", no "sync complete" announcement. Sessions
    # written before the flag existed count as prominent (old behaviour).
    quiet_now = isinstance(sess, dict) and sess.get("prominent") is False
    quiet_last = sess is None and phase in ("complete", "partial") and last.get("prominent") is False
    if quiet_now or quiet_last:
        return {"key": "connected", "title": "ONLINE - AUTO SYNC", "line1": cached,
                "line2": "OK TO UNPLUG", "progress": None, "safe": True, "busy": False}

    if isinstance(sess, dict):
        total = int(sess.get("total") or 0)
        done = int(sess.get("done") or 0)
        frac = (done / total) if total > 0 else 0.0
        return {"key": "syncing", "title": f"SYNC {done}/{total}" if total else "SYNC IN PROGRESS",
                "line1": f"{_kb(sess.get('bytes'))} received", "line2": "WAIT - KEEP PLUGGED IN",
                "progress": max(0.0, min(1.0, frac)), "safe": False, "busy": True}

    if phase == "complete":
        n = sum(1 for r in (last.get("results") or {}).values() if r in ("updated", "unchanged"))
        return {"key": "complete", "title": "SYNC COMPLETE", "line1": f"{n} sources, {_kb(last.get('bytes'))}",
                "line2": "OK TO UNPLUG", "progress": None, "safe": safe, "busy": False}
    if phase == "partial":
        res = (last.get("results") or {}).values()
        ok = sum(1 for r in res if r in ("updated", "unchanged"))
        return {"key": "partial", "title": "PARTIAL SYNC", "line1": f"{ok} of {len(last.get('results') or {})} sources ok",
                "line2": "OK TO UNPLUG", "progress": None, "safe": safe, "busy": False}
    if phase == "internet":
        return {"key": "internet", "title": "INTERNET AVAILABLE", "line1": cached,
                "line2": "Sync starting soon", "progress": None, "safe": safe, "busy": False}
    if phase == "captive":
        return {"key": "captive", "title": "LOGIN PAGE NETWORK", "line1": "No open internet",
                "line2": cached, "progress": None, "safe": safe, "busy": False}
    if phase == "uplink" or up.get("carrier"):
        state = up.get("state")
        detail = {"no_address": "Waiting for address", "no_gateway": "No route out",
                  "local_only": "No internet here"}.get(state, "Checking internet...")
        return {"key": "uplink", "title": "UPLINK DETECTED", "line1": detail,
                "line2": cached, "progress": None, "safe": safe, "busy": False}
    if phase == "stopped":
        return None
    if not last_ok:
        return {"key": "never", "title": "NO DATA YET", "line1": "Plug in Ethernet", "line2": "to download info",
                "progress": None, "safe": True, "busy": False}
    old = (now - float(last_ok)) > 86400
    return {"key": "offline", "title": "OFFLINE - DATA CACHED" if not old else "INFO OUTDATED",
            "line1": cached, "line2": "Situation Room ready", "progress": None, "safe": True, "busy": False}


class EventTracker:
    """Decides when the FieldSync view may take over the screen: for the
    whole of a sync session, and for EVENT_HOLD_SECONDS after the state
    changes to something worth announcing (cable in, internet found,
    complete, partial, login page). Quiet states never take over."""
    ANNOUNCE = {"uplink", "internet", "captive", "complete", "partial", "syncing"}

    def __init__(self):
        self.last_key = None
        self.until = 0.0

    def update(self, v, now):
        key = v["key"] if v else None
        if key != self.last_key:
            first = self.last_key is None and key is not None and key not in ("syncing",)
            self.last_key = key
            # Don't announce a state the daemon merely found on (re)start.
            if key in self.ANNOUNCE and not first:
                self.until = now + EVENT_HOLD_SECONDS
            elif key not in self.ANNOUNCE:
                self.until = 0.0
        return bool(v) and (v.get("busy") or now < self.until)


def progression_context(st):
    """Lifetime FieldSync numbers for the progression/Captain's Log tick
    (counts only - nothing about which networks were used)."""
    stats = (st or {}).get("stats") or {}
    try:
        return {"sessions_complete": int(stats.get("sessions_complete") or 0),
                "supply_runs": int(stats.get("supply_runs", stats.get("sessions_complete")) or 0),
                "sessions": int(stats.get("sessions") or 0),
                "bytes_total": int(stats.get("bytes_total") or 0)}
    except (TypeError, ValueError):
        return {}
