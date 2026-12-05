#!/usr/bin/env python3
"""OLED "ADMIN CERT" page (2026-12-04, docs/SECURE-ADMIN-DESIGN.md §6).

While HTTPS administration is installed but not yet enforced - the
enrollment period - the OLED rotation includes a page showing the admin
CA's SHA-256 fingerprint, so the operator can compare it against what a
phone or laptop shows when installing the certificate. The display is a
channel an attacker on the network cannot alter, which is what makes the
comparison meaningful. After enforcement the page leaves the rotation.

Optional module: the OLED daemon imports it inside try/except, and any
error here just means no page. Reads one small public JSON written by
setup_piratebox_admin_tls.sh into a root-owned directory (never the
www-data-writable web data tree), so the web server cannot change the
fingerprint shown. Cached by mtime.
"""
import json
import os
import time

INFO_FILE = "/etc/piratebox/admin-ca-public/info.json"   # root-owned: the web server cannot alter what the OLED shows
_cache = {"mtime": None, "view": None}


def view_from(info, now=None) -> dict:
    """Pure: info dict -> page view, or None when there is nothing to show.
    Shown while HTTPS admin is not enforced (enrollment), and for a while
    after a CA replacement ("oled_until", epoch seconds)."""
    if not isinstance(info, dict) or not info.get("installed"):
        return None
    now = time.time() if now is None else now
    if info.get("enforced") and not (isinstance(info.get("oled_until"), (int, float)) and info["oled_until"] > now):
        return None
    fp = "".join(c for c in str(info.get("ca_sha256", "")).upper() if c in "0123456789ABCDEF")
    if len(fp) != 64:
        return None
    groups = [fp[i:i + 4] for i in range(0, 64, 4)]
    # 4 lines x 4 groups of 4 hex digits ("3C4C F8EE 06EE 1776" = 19 chars).
    return {"lines": [" ".join(groups[i:i + 4]) for i in range(0, 16, 4)]}


def view(path: str = INFO_FILE):
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        _cache.update(mtime=None, view=None)
        return None
    if mtime != _cache["mtime"]:
        try:
            with open(path, encoding="utf-8") as fh:
                info = json.load(fh)
        except (OSError, ValueError):
            info = None
        _cache.update(mtime=mtime, view=view_from(info))
    return _cache["view"]
