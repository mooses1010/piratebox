"""Shared helpers for the Map Library tools (docs/MAP-LIBRARY-DESIGN.md)."""
import json
import re
import sys
import time
import urllib.error
import urllib.request

UA = "PirateBoxMapLibrary/1.0 (offline reference appliance; batch catalog)"

_last = {}


def http_get(url, min_gap=1.0, tries=6, timeout=120):
    """GET with a per-host pause and Retry-After-aware backoff. Returns bytes."""
    host = url.split("/")[2]
    for attempt in range(tries):
        wait = _last.get(host, 0) + min_gap - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 503, 502, 504):
                ra = e.headers.get("Retry-After")
                delay = int(ra) if ra and ra.isdigit() else 10 * (attempt + 1)
                print(f"  {e.code} from {host}; waiting {delay}s", file=sys.stderr)
                time.sleep(min(delay, 300) + 1)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            print(f"  network error {e}; retrying", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("gave up on " + url)


def slug(s, n=60):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:n].strip("-") or "map"


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    import os
    os.replace(tmp, path)


# Licences accepted for redistribution on PirateBox. Anything else
# (NC, ND, "fair use", unknown, GFDL-only) is skipped, not guessed at.
ACCEPT_LICENSE = re.compile(
    r"^(public domain|pd\b|pd-|cc0|cc by(-sa)? ?\d|cc-by(-sa)?-\d|attribution|"
    r"ogl|open government licen[cs]e|copyrighted free use|no restrictions|"
    r"etalab|licence ouverte|dl-de)", re.I)
REJECT_LICENSE = re.compile(r"\bnc\b|non-?commercial|\bnd\b|no-?deriv|fair use|gfdl$", re.I)


def license_ok(name):
    name = (name or "").strip()
    return bool(name) and bool(ACCEPT_LICENSE.search(name)) and not REJECT_LICENSE.search(name)
