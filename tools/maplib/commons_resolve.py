#!/usr/bin/env python3
"""
Map Library: pick maps from Wikimedia Commons (docs/MAP-LIBRARY-DESIGN.md).

Reads commons_sources.json - categories and individual file titles, each
tagged with where it belongs in the library - asks the Commons API for
each file's size and licence metadata (50 files per request), and keeps
only files that:

  - carry an accepted licence in their own metadata (public domain, CC0,
    CC BY, CC BY-SA, open government licences; never NC/ND/fair use/
    unknown) - checked per file, never assumed per source;
  - are big enough to read (long side >= 1600 px);
  - are maps for an English reader: titles with another language tag
    (-de, (fr), _es ...) are skipped when the category has alternatives.

From a category it keeps the N largest qualifying files (N per entry).
SVGs are taken as Commons' own PNG rendering at 4000 px wide (the SVG
itself is linked from the source page). Writes commons-candidates.json
in fetch.py's normalised form.

Usage: python3 -I commons_resolve.py --sources commons_sources.json --out FILE
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from maplib_common import http_get, license_ok, save_json, slug  # noqa: E402

API = "https://commons.wikimedia.org/w/api.php?"
GAP = 3.0
MIN_SIDE = 1600
SVG_WIDTH = 4000

LANG_TAG = re.compile(r"(?:[-_ (](?:de|fr|es|it|pt|pl|nl|ru|ja|zh|ar|fa|he|hu|cs|sk|sv|fi|no|nb|da|ca|eu|gl|"
                      r"tr|uk|be|bg|sr|hr|sl|ro|el|ko|vi|th|id|ms|hi|bn|ur|ta|lt|lv|et|is|ga|cy|eo|la|"
                      r"oc|br|ast|an|lb|als|bar|gsw|nds|frr|fy|af|sq|mk|hy|ka|az|kk|uz|mn)(?:[)_ .-]|$))", re.I)
JUNK = re.compile(r"location map|locator|blank|outline|\bicon\b|flag|coat of arms|logo|"
                  r"orthographic projection|\bmini\b|stub|in (?:its )?region|highlighted", re.I)


def api(params):
    params = dict(params, format="json", formatversion="2")
    return json.loads(http_get(API + urllib.parse.urlencode(params), min_gap=GAP))


def category_files(cat, depth=0):
    files, cont = [], {}
    while True:
        r = api(dict({"action": "query", "list": "categorymembers", "cmtitle": cat,
                      "cmtype": "file|subcat" if depth else "file", "cmlimit": 500}, **cont))
        for m in r["query"]["categorymembers"]:
            if m["ns"] == 6:
                files.append(m["title"])
            elif m["ns"] == 14 and depth:
                files += category_files(m["title"], depth - 1)
        if "continue" not in r:
            break
        cont = r["continue"]
    return files


def file_info(titles):
    out = {}
    for i in range(0, len(titles), 50):
        r = api({"action": "query", "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
                 "iiurlwidth": SVG_WIDTH,
                 "iiextmetadatafilter": "LicenseShortName|Artist|ImageDescription|LicenseUrl|Credit|DateTimeOriginal|AttributionRequired",
                 "titles": "|".join(titles[i:i + 50])})
        for p in r["query"]["pages"]:
            if p.get("imageinfo"):
                out[p["title"]] = p["imageinfo"][0]
    return out


def strip_html(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def record(title, ii, entry):
    md = ii.get("extmetadata", {})
    g = lambda k: strip_html(md.get(k, {}).get("value", ""))  # noqa: E731
    lic = g("LicenseShortName")
    is_svg = ii.get("mime") == "image/svg+xml"
    url = ii.get("thumburl") if is_svg else ii["url"]
    url = url.split("?")[0]
    name = title[5:]
    pretty = re.sub(r"\.(svg|png|jpe?g|gif|tiff?|pdf)$", "", name, flags=re.I).replace("_", " ")
    desc = g("ImageDescription")
    if len(desc) > 600:
        desc = desc[:597].rsplit(" ", 1)[0] + "..."
    years = re.findall(r"\b(1[0-9]\d\d|20[0-3]\d)\b", g("DateTimeOriginal") + " " + name)
    return {
        "id": "wmc-" + slug(pretty, 70),
        "title": entry.get("title") or pretty,
        "kind": entry["kind"],
        "group": entry["group"],
        "place": entry["place"],
        "place_type": entry.get("place_type", "region"),
        "country": entry.get("country"),
        "year": int(years[0]) if years and entry["kind"] == "historical" else None,
        "section": entry.get("section", ""),
        "description": desc,
        "url": url,
        "source_page": ii["descriptionurl"],
        "collection": "Wikimedia Commons",
        "author": g("Artist")[:200] or None,
        "license": lic,
        "license_url": md.get("LicenseUrl", {}).get("value"),
        "credit": g("Credit")[:300] or None,
        "attribution_required": md.get("AttributionRequired", {}).get("value") == "true",
        "rendered_from_svg": is_svg,
        "_w": ii.get("thumbwidth") if is_svg else ii["width"],
        "_h": ii.get("thumbheight") if is_svg else ii["height"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    with open(a.sources) as f:
        entries = json.load(f)["entries"]
    out, seen = [], set()
    stats = {"listed": 0, "license": 0, "small": 0, "lang": 0, "junk": 0, "kept": 0}
    for e in entries:
        if "file" in e:
            titles = [e["file"] if e["file"].startswith("File:") else "File:" + e["file"]]
            cap = 1
        else:
            titles = category_files(e["category"], e.get("depth", 0))
            cap = e.get("max", 6)
        stats["listed"] += len(titles)
        infos = file_info(titles)
        good = []
        for t, ii in infos.items():
            if not ii.get("mime", "").startswith("image/") or ii.get("mime") in ("image/tiff", "image/webp"):
                continue
            r = record(t, ii, e)
            if not license_ok(r["license"]):
                stats["license"] += 1
                continue
            if max(r["_w"] or 0, r["_h"] or 0) < MIN_SIDE:
                stats["small"] += 1
                continue
            if "file" not in e:
                if JUNK.search(t) and not e.get("allow_junk"):
                    stats["junk"] += 1
                    continue
                if LANG_TAG.search(t[5:]) and not re.search(r"[-_ (]en[)_ .-]", t[5:]):
                    stats["lang"] += 1
                    continue
                if e.get("match") and not re.search(e["match"], t, re.I):
                    continue
            good.append(r)
        good.sort(key=lambda r: -(r["_w"] or 0) * (r["_h"] or 0))
        n = 0
        for r in good:
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            out.append({k: v for k, v in r.items() if not k.startswith("_")})
            n += 1
            if n >= cap:
                break
        stats["kept"] += n
        print(f"{n:3d}/{len(titles):4d}  {e.get('category') or e.get('file')}", file=sys.stderr)
    save_json(a.out, out)
    print(json.dumps(stats), file=sys.stderr)


if __name__ == "__main__":
    main()
