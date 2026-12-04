#!/usr/bin/env python3
"""
Map Library: download candidate maps, make viewing copies and thumbnails,
and write the library catalog (docs/MAP-LIBRARY-DESIGN.md).

Inputs are candidate lists from pcl_crawl.py and commons_resolve.py.
Output tree (--site), which is what gets copied into the web root at
public/utility/maps/library/:

  files/<id>.<jpg|png|gif>   the image the viewer shows (the original
                             itself whenever it is a browser-viewable
                             raster of sane size)
  orig/<id>.<ext>            the original, only when it differs from the
                             viewing copy (PDF originals, huge scans)
  thumbs/<id>.jpg            ~400 px preview

and the catalog JSON (--catalog). Resumable: per-map results are kept in
<site>/state.json, so a rerun only does what is missing.

Usage:
  python3 -I fetch.py --site ~/piratebox-map-library/site \
      --catalog var/www/html/data/utility/maps/library.json \
      --pcl ~/piratebox-map-library/pcl-candidates.json \
      --commons ~/piratebox-map-library/commons-candidates.json [--limit N]

Needs Pillow and pdftoppm (both already on the Pi). Run under nice.
"""
import argparse
import datetime as dt
import io
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from maplib_common import http_get, load_json, save_json, slug  # noqa: E402
from places import normalise_place, remap_commons  # noqa: E402

from PIL import Image  # noqa: E402

Image.MAX_IMAGE_PIXELS = 400_000_000
VIEW_MAX_PIXELS = 25_000_000      # bigger originals get a JPEG viewing copy (serialised)
VIEW_MAX_BYTES = 25 * 1024 * 1024
VIEW_LONG_SIDE = 6000             # long side of a generated viewing copy
PDF_LONG_SIDE = 5000
THUMB = 400
ORIG_MAX_BYTES = 80 * 1024 * 1024  # larger originals are linked, not stored
# The Pi 3 has ~1 GB RAM: downloads run in parallel, but only one PDF
# rasterisation and one big-image decode at a time.
PDF_LOCK = threading.Semaphore(1)
BIG_LOCK = threading.Semaphore(1)
LOCK_PIXELS = 8_000_000  # decodes above this size are serialised too

PCL_CREDIT = "University of Texas Libraries, Perry-Castañeda Library Map Collection"
PCL_RIGHTS = ("Public domain per the PCL collection's own rights statement (most maps are "
              "U.S. Government works; copyrighted items are marked and were excluded).")


KIND_LABELS = {  # keep in step with piratebox_maplib_kind_labels()
    "political": "Political", "physical": "Physical / relief", "administrative": "Administrative",
    "regional": "Regional", "city": "City", "thematic": "Thematic", "historical": "Historical",
    "reference": "Reference", "time-zones": "Time zones", "ocean": "Ocean", "satellite": "Satellite",
    "rivers": "Rivers", "lakes": "Lakes", "mountains": "Mountains",
}


def fold(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch)).encode("ascii", "ignore").decode()


def clean_text(t):
    t = re.sub(r"\(\s*[\d.]+\s*(K|KB|MB|M)\s*\)", "", t, flags=re.I)
    t = re.sub(r"\[?\s*(pdf|jpeg|jpg|gif) format\s*\]?", "", t, flags=re.I)
    t = re.sub(r"\)(?=[A-Z])", "). ", t)
    t = re.sub(r"\(\s*\)|\s+and\s*$", "", t)
    return re.sub(r"\s+", " ", t).strip(" ,;-")


def clean_title(it):
    t = it["text"]
    t = re.sub(r"\(\s*[\d.]+\s*(K|KB|MB|M)\s*\)", "", t, flags=re.I)
    t = re.sub(r"\[?\s*(pdf|jpeg|jpg|gif) format\s*\]?", "", t, flags=re.I)
    t = re.sub(r"\band\s*$|\band\s+(?=$)", "", t.strip())
    t = re.sub(r"\s+", " ", t).strip(" ,.;-")
    t = re.sub(r"\s+and$", "", t)
    # PCL often runs a title straight into its description ("Oregon
    # (reference map)Shaded relief..."): the title is the part up to there.
    m = re.match(r"^(.{3,100}?\))\s*(?=[A-Z])", t)
    if m and len(t) > len(m.group(1)) + 15:
        t = m.group(1)
    if len(t) > 160:
        t = t[:157].rsplit(" ", 1)[0] + "..."
    return t or it["label"]


def producer(text):
    m = re.search(r"(U\.S\. [A-Z][A-Za-z ]+?(Agency|Service|Survey|Department|Army|Atlas|Command|Center|"
                  r"Office|Bureau|Administration)|Central Intelligence Agency|National Imagery and Mapping Agency|"
                  r"National Geospatial-Intelligence Agency|Defense Mapping Agency|Army Map Service|"
                  r"National Atlas|USGS|U\.S\. Geological Survey)", text)
    return m.group(0) if m else None


# Initial-phase selection caps per place (docs/MAP-LIBRARY-DESIGN.md):
# every country/continent-level map is kept; the long tails (city
# quads, thematic sheets, old road maps) are capped so coverage stays
# broad. The Pacific Northwest gets more. Raise these to grow the library.
CAPS = {"city": 4, "thematic": 4, "historical": 4}
PNW = {"Oregon", "Washington", "Idaho", "British Columbia"}
PNW_FACTOR = 4
MAX_KB = 40 * 1024


def pcl_kind(it):
    import pcl_crawl
    t = (it["label"] + " " + it["text"]).lower()
    kind = it["kind"]
    if "time zone" in t:
        return "time-zones"
    if re.search(r"\boceans?\b|sea floor|ocean floor", t) and it["place"] in ("World", "Oceans"):
        return "ocean"
    if kind == "historical" and it.get("year") and it["year"] >= 1950:
        kind = pcl_crawl.classify(dict(it, section=""))
        if kind == "historical":
            kind = "reference"
    return kind


def select_pcl(items):
    """Apply the per-place caps; newest first within each capped kind."""
    keep, counts = [], {}
    items = sorted(items, key=lambda x: -(x.get("year") or 0))
    for it in items:
        if (it.get("size_kb") or 0) > MAX_KB:
            continue
        kind = pcl_kind(it)
        cap = CAPS.get(kind)
        if cap is not None:
            if it["place"] in PNW:
                cap *= PNW_FACTOR
            key = (it["page"], kind)
            counts[key] = counts.get(key, 0) + 1
            if counts[key] > cap:
                continue
        keep.append(dict(it, kind=kind))
    return keep


def from_pcl(items):
    out = []
    for it in select_pcl(items):
        stem = os.path.splitext(it["url"].rsplit("/", 1)[-1])[0]
        place = normalise_place(it["place"], it["region"])
        prod = producer(it["text"]) or ("U.S. Central Intelligence Agency (presumed; PCL default for its country maps)"
                                        if it["section"].lower().startswith("country") or it["page"].endswith("/world.html") else None)
        out.append({
            "id": "pcl-" + slug(stem, 70),
            "title": clean_title(it),
            "kind": it["kind"],
            "group": place["group"],
            "place": place["place"],
            "place_type": place["type"],
            "country": place["country"],
            "year": it.get("year"),
            "section": it["section"],
            "description": clean_text(it["text"]),
            "url": it["url"],
            "source_page": it["page"],
            "collection": "Perry-Castañeda Library Map Collection",
            "author": prod,
            "license": "Public domain",
            "license_note": PCL_RIGHTS,
            "credit": PCL_CREDIT,
        })
    return out


def sniff(data):
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:5] == b"%PDF-":
        return "pdf"
    return None


def make_thumb(img, path):
    # In place (no copy): callers have already read the size they need.
    im = img
    if im.format == "JPEG":
        im.draft("RGB", (THUMB * 2, THUMB * 2))
    im.thumbnail((THUMB, THUMB), Image.LANCZOS)
    if im.mode not in ("RGB", "L"):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        im = im.convert("RGBA")
        bg.paste(im, mask=im.split()[-1])
        im = bg
    im.save(path, "JPEG", quality=74, optimize=True, progressive=True)


def open_limited(path):
    img = Image.open(path)
    if img.format == "JPEG":
        # draft() decodes huge JPEGs at a reduced scale: saves RAM on the Pi.
        if img.width * img.height > VIEW_MAX_PIXELS:
            img.draft("RGB", (VIEW_LONG_SIDE, VIEW_LONG_SIDE))
    return img


def finish_big(rec, raw, tmp, w, h, mid, files, orig, thumbs, site):
    kind = rec["format_original"].lower()
    rec["width_original"], rec["height_original"] = w, h
    img = open_limited(tmp)
    img.thumbnail((VIEW_LONG_SIDE, VIEW_LONG_SIDE), Image.LANCZOS)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    vpath = os.path.join(files, mid + ".jpg")
    img.save(vpath, "JPEG", quality=86, optimize=True)
    del img
    if len(raw) <= ORIG_MAX_BYTES:
        os.replace(tmp, os.path.join(orig, mid + "." + kind))
        rec["original"] = "orig/" + mid + "." + kind
    else:
        os.remove(tmp)
    rec["file"] = "files/" + mid + ".jpg"
    return finish(rec, Image.open(vpath), mid, thumbs, site)


def process(c, site, store):
    """Download and prepare one map. Returns a catalog record or raises."""
    raw = http_get(c["url"], min_gap=c.get("_gap", 1.0))
    kind = sniff(raw)
    if kind is None:
        raise ValueError("not an image/PDF (%d bytes, starts %r)" % (len(raw), raw[:12]))
    rec = {k: v for k, v in c.items() if not k.startswith("_")}
    rec["bytes_original"] = len(raw)
    rec["format_original"] = kind.upper()
    files = os.path.join(site, "files")
    orig = os.path.join(site, "orig")
    thumbs = os.path.join(site, "thumbs")
    for d in (files, orig, thumbs):
        os.makedirs(d, exist_ok=True)
    mid = c["id"]
    if kind == "pdf":
        opath = os.path.join(orig, mid + ".pdf")
        with open(opath, "wb") as f:
            f.write(raw)
        with PDF_LOCK, tempfile.TemporaryDirectory(dir=store) as td:
            subprocess.run(["nice", "-n", "15", "pdftoppm", "-f", "1", "-l", "1", "-scale-to", str(PDF_LONG_SIDE),
                            "-jpeg", "-jpegopt", "quality=86", opath, os.path.join(td, "p")],
                           check=True, timeout=900, capture_output=True)
            pages = [p for p in os.listdir(td) if p.endswith(".jpg")]
            if not pages:
                raise ValueError("pdftoppm produced nothing")
            vpath = os.path.join(files, mid + ".jpg")
            os.replace(os.path.join(td, pages[0]), vpath)
        img = Image.open(vpath)
        rec["file"] = "files/" + mid + ".jpg"
        rec["original"] = "orig/" + mid + ".pdf"
    else:
        tmp = os.path.join(store, mid + "." + kind)
        with open(tmp, "wb") as f:
            f.write(raw)
        with Image.open(tmp) as probe:
            w, h = probe.size
        if w * h > VIEW_MAX_PIXELS or len(raw) > VIEW_MAX_BYTES:
            with BIG_LOCK:
                return finish_big(rec, raw, tmp, w, h, mid, files, orig, thumbs, site)
        if w * h > LOCK_PIXELS:
            # Medium images: still decode one at a time (OOM seen 2026-12-04
            # with three ~20 MP decodes in parallel on the Pi 3).
            with BIG_LOCK:
                return finish_plain(rec, raw, tmp, w, h, mid, kind, files, thumbs, site)
        return finish_plain(rec, raw, tmp, w, h, mid, kind, files, thumbs, site)


def finish_plain(rec, raw, tmp, w, h, mid, kind, files, thumbs, site):
    if True:
        img = open_limited(tmp)
        rec["width_original"], rec["height_original"] = w, h
        if w * h <= VIEW_MAX_PIXELS and len(raw) <= VIEW_MAX_BYTES:
            vpath = os.path.join(files, mid + "." + kind)
            os.replace(tmp, vpath)
            rec["file"] = "files/" + mid + "." + kind
            img = Image.open(vpath)
        else:
            raise AssertionError("big images go through finish_big")
    return finish(rec, img, mid, thumbs, site)


def finish(rec, img, mid, thumbs, site):
    rec["width"], rec["height"] = img.size
    rec["bytes"] = os.path.getsize(os.path.join(site, rec["file"]))
    if img.mode == "P" or img.mode == "LA":
        img = img.convert("RGBA")
    make_thumb(img, os.path.join(thumbs, mid + ".jpg"))
    rec["thumb"] = "thumbs/" + mid + ".jpg"
    rec["fetched"] = dt.date.today().isoformat()
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--pcl")
    ap.add_argument("--commons", action="append", default=[])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="", help="regex on id")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--catalog-only", action="store_true", help="rebuild the catalog from saved state; fetch nothing")
    a = ap.parse_args()

    # Resumable, so if memory runs out the kernel should pick this, not a service.
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("1000")
    except OSError:
        pass
    site = os.path.abspath(os.path.expanduser(a.site))
    store = os.path.join(os.path.dirname(site), "incoming")
    os.makedirs(site, exist_ok=True)
    os.makedirs(store, exist_ok=True)
    state_path = os.path.join(site, "state.json")
    state = load_json(state_path, {}) or {}

    cands = []
    if a.pcl:
        cands += from_pcl(load_json(os.path.expanduser(a.pcl), []))
    for cp in a.commons:
        for c in load_json(os.path.expanduser(cp), []):
            c = remap_commons(c)
            c["_gap"] = 2.0
            cands.append(c)
    # Unique ids (two PCL dirs can hold the same file name).
    seen = {}
    for c in cands:
        base = c["id"]
        n = seen.get(base, 0)
        seen[base] = n + 1
        if n:
            c["id"] = f"{base}-{n + 1}"
    if a.only:
        cands = [c for c in cands if re.search(a.only, c["id"])]

    done = 0
    prio = {"political": 0, "physical": 0, "administrative": 0, "time-zones": 0, "ocean": 0,
            "reference": 1, "regional": 1, "satellite": 1, "mountains": 1, "rivers": 1, "lakes": 1,
            "city": 2, "thematic": 2, "historical": 3}
    todo = [c for c in cands if c["id"] not in state]
    # Most essential first, so a partial run still covers every country.
    todo.sort(key=lambda c: (prio.get(c["kind"], 2), c["place_type"] not in ("world", "continent", "country")))
    print(f"{len(cands)} candidates, {len(todo)} to fetch", file=sys.stderr)
    t0 = time.time()
    if a.catalog_only:
        todo = []
    elif a.limit:
        todo = todo[:a.limit]
    lock = threading.Lock()

    def one(c):
        try:
            return c, process(c, site, store), None
        except Exception as e:  # recorded, not fatal
            return c, None, e

    with ThreadPoolExecutor(max_workers=max(1, a.workers)) as pool:
        futs = [pool.submit(one, c) for c in todo]
        for fut in as_completed(futs):
            c, rec, err = fut.result()
            with lock:
                if rec is not None:
                    state[c["id"]] = {"ok": True, "rec": rec}
                    print(f"ok   {c['id']}  {rec['width']}x{rec['height']}  {rec['bytes'] // 1024}K", file=sys.stderr)
                else:
                    state[c["id"]] = {"ok": False, "error": str(err)[:300], "url": c["url"]}
                    print(f"FAIL {c['id']}  {err}", file=sys.stderr)
                done += 1
                if done % 20 == 0:
                    save_json(state_path, state)
                    print(f"--- {done}/{len(todo)} in {(time.time() - t0) / 60:.1f} min", file=sys.stderr)
    if not a.catalog_only:
        save_json(state_path, state)

    # Catalog = every successful record whose candidate is still listed.
    # Metadata comes from the current candidates (so classification or
    # title fixes apply without refetching); file facts from the state.
    file_keys = ("file", "original", "thumb", "width", "height", "bytes", "bytes_original",
                 "format_original", "width_original", "height_original", "fetched")
    maps = []
    for c in cands:
        st = state.get(c["id"])
        if not st or not st.get("ok"):
            continue
        rec = {k: v for k, v in c.items() if not k.startswith("_")}
        rec.update({k: st["rec"][k] for k in file_keys if k in st["rec"]})
        if rec.get("description") == rec.get("title"):
            rec["description"] = ""
        # Pre-folded search text (lowercase ASCII) so the PHP search does
        # not have to transliterate thousands of entries per request.
        rec["search_head"] = fold(" ".join(str(x) for x in (
            rec.get("title"), rec.get("place"), rec.get("country"), rec.get("group"),
            KIND_LABELS.get(rec.get("kind"), rec.get("kind")), rec.get("year")) if x))
        rec["search_body"] = fold(" ".join(str(x) for x in (
            rec.get("description"), rec.get("section"), rec.get("author")) if x))
        maps.append(rec)
    maps.sort(key=lambda r: (r["group"], r["place"], r["kind"], r["title"]))
    total = sum(r["bytes"] for r in maps) + sum(
        os.path.getsize(os.path.join(site, r["original"])) for r in maps if r.get("original"))
    catalog = {
        "schema": 1,
        "generated": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "count": len(maps),
        "bytes": total,
        "maps": maps,
    }
    save_json(os.path.expanduser(a.catalog), catalog)
    fails = sum(1 for v in state.values() if not v.get("ok"))
    print(f"catalog: {len(maps)} maps, {total / 1048576:.0f} MB; {fails} failures recorded", file=sys.stderr)


if __name__ == "__main__":
    main()
