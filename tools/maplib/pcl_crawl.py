#!/usr/bin/env python3
"""
Map Library: discover candidate maps in the Perry-Castaneda Library Map
Collection (University of Texas Libraries), docs/MAP-LIBRARY-DESIGN.md.

Reads PCL's region index pages and the country/state/province pages they
link to, and writes one JSON list of candidate map images with the page
context needed to catalogue them (country, region, section, title, year).
Downloads nothing but HTML; fetch.py does the images.

Rights rule (PCL FAQ "Are the maps copyrighted?", checked 2026-12-04):
"Most of the maps ... are in the public domain ... A few maps are
copyrighted, and are clearly marked as such", and "The U.S. Government
may claim copyright outside of the U.S. for maps such as nautical and
aeronautical charts". So an item is a candidate only if it is an image
or PDF on PCL's own host, its text carries no copyright / courtesy /
permission marking, and it is not an aeronautical or nautical chart.

Usage: python3 -I pcl_crawl.py --cache DIR --out candidates.json
Stdlib only. Polite: one request at a time, a pause between pages, and
every page cached on disk so reruns do not refetch.
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

BASE = "https://maps.lib.utexas.edu/maps/"
UA = "PirateBoxMapLibrary/1.0 (offline reference appliance; batch catalog)"
HOSTS = {"maps.lib.utexas.edu", "legacy.lib.utexas.edu"}

# Region index page -> continent/group label used by the library.
REGION_PAGES = {
    "world.html": "World",
    "africa.html": "Africa",
    "americas.html": "Americas",
    "asia.html": "Asia",
    "australia.html": "Oceania",
    "europe.html": "Europe",
    "middle_east.html": "Middle East",
    "polar.html": "Polar Regions",
    "united_states.html": "United States",
    "commonwealth.html": "Former Soviet Union",
}

# Pages linked from region pages that are not one place.
SKIP_PAGES = re.compile(r"(index|faq|thematic|topical|historical|world_cities|texas|ams|imw|onc|tpc|jog|"
                        r"news_|online_maps|map_sites|county|national_parks|cia\d*)", re.I)

REJECT_TEXT = re.compile(r"copyright|©|courtesy|permission|used with|not for navigation|"
                         r"aeronautical|nautical|pilotage|navigation chart|operational navigation|"
                         r"joint operations graphic|small map", re.I)
IMG_EXT = (".jpg", ".jpeg", ".gif", ".png", ".pdf")


def fetch_page(url, cache):
    key = hashlib.sha1(url.encode()).hexdigest()[:16] + ".html"
    path = os.path.join(cache, key)
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
    except Exception as e:  # a missing page is not fatal
        print("  page failed:", url, e, file=sys.stderr)
        data = b""
    with open(path, "wb") as f:
        f.write(data)
    time.sleep(1.0)
    return data.decode("utf-8", "replace")


def text_of(fragment):
    t = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def page_title(doc):
    m = re.search(r"<h1[^>]*>(.*?)</h1>", doc, re.S | re.I)
    t = text_of(m.group(1)) if m else ""
    if not t:
        m = re.search(r"<title>(.*?)</title>", doc, re.S | re.I)
        t = text_of(m.group(1)).split(" - ")[0] if m else ""
    return re.sub(r"\s*Maps?\s*$", "", t).strip()


YEAR = re.compile(r"\b(1[5-9]\d\d|20[0-3]\d)\b")
SIZE = re.compile(r"\(\s*([\d.]+)\s*(K|KB|MB|M)\s*\)", re.I)


def parse_items(doc, page_url):
    """Split a PCL page into list items and pick each item's main map link."""
    body = doc
    m = re.search(r"Perry-Casta&ntilde;eda Library Map Collection</", doc)
    if m:
        body = doc[m.end():]
    # Section headings on PCL pages are bold runs or h2/h3.
    tokens = re.split(r"(<(?:li|dt|p|br|h[1-4]|b|strong)\b[^>]*>)", body, flags=re.I)
    section = ""
    items = []
    buf = ""

    def flush(chunk, section):
        anchors = re.findall(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', chunk, re.S | re.I)
        if not anchors:
            return
        txt = text_of(chunk)
        main = None
        alts = []
        for href, label in anchors:
            u = urllib.parse.urljoin(page_url, html.unescape(href.strip()))
            pu = urllib.parse.urlparse(u)
            if pu.netloc not in HOSTS or not pu.path.lower().endswith(IMG_EXT):
                continue
            if main is None:
                main = (u, text_of(label))
            else:
                alts.append(u)
        if main is None:
            return
        items.append({"url": main[0], "label": main[1], "text": txt, "alts": alts, "section": section})

    for tok in tokens:
        if re.match(r"<(li|dt|p|br|h[1-4]|b|strong)\b", tok or "", re.I):
            flush(buf, section)
            buf = ""
            low = tok.lower()
            if low.startswith(("<b", "<h", "<strong")):
                # The heading text is what follows up to the closing tag.
                buf = ""
                section_next = True
            else:
                section_next = False
            buf = tok
            buf_is_heading = low.startswith(("<b", "<h", "<strong"))
            if buf_is_heading:
                buf = "\x00HEAD" + tok
            continue
        if buf.startswith("\x00HEAD"):
            close = re.search(r"</(b|h[1-4]|strong)>", tok, re.I)
            if close:
                head_txt = text_of(tok[:close.start()])
                rest = tok[close.end():]
                if (head_txt and re.search(r'\bmaps?\b', head_txt, re.I)
                        and not re.search(r'<a\s', tok[:close.start()], re.I) and len(head_txt) < 60):
                    section = head_txt
                    buf = rest
                    continue
            buf = buf[len("\x00HEAD"):]
        buf += tok
    flush(buf, section)
    return items


def classify(item):
    t = (item["label"] + " " + item["text"]).lower()
    s = item["section"].lower()
    if "histor" in s:
        return "historical"
    if "city" in s or "cities" in s:
        return "city"
    rules = [
        ("political", r"political|\bpol\b|reference map|\bref\b"),
        ("physical", r"physical|shaded relief|relief|terrain|elevation|topograph"),
        ("administrative", r"administrative|divisions|provinces|states|regions\b|counties"),
        ("city", r"\bcity\b|downtown|metropolitan|street map"),
        ("thematic", r"population|ethnic|religio|language|economic|land use|land utilization|vegetation|"
                     r"climate|mineral|industry|agricultur|oil|gas|transport|rail|road|precipitation|"
                     r"temperature|soil|density|resources|energy|pipeline"),
        ("historical", r"\b1[5-8]\d\d\b|historical"),
    ]
    for kind, pat in rules:
        if re.search(pat, t):
            return kind
    if "regional" in s or "region" in s:
        return "regional"
    return "reference"


def group_key(item):
    """Same map in another edition -> same key (strip years, sizes, formats)."""
    t = item["label"] + " " + re.sub(r"\(.*?(K|MB|M)\)", "", item["text"])
    t = t.lower()
    t = YEAR.sub("", t)
    t = re.sub(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b", "", t)
    t = re.sub(r"\[?(pdf|jpeg|jpg|gif) format\]?|\band\b|[^a-z ]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pages", default="", help="comma list of region pages to limit to")
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)

    regions = REGION_PAGES
    if a.pages:
        regions = {k: v for k, v in REGION_PAGES.items() if k in a.pages.split(",")}
    seen_pages = set()
    candidates = []
    queue = []
    for rp, region in regions.items():
        queue.append((BASE + rp, region, True))
    # Canada's provinces are on canada.html, reached from americas.html.
    while queue:
        url, region, is_region = queue.pop(0)
        if url in seen_pages:
            continue
        seen_pages.add(url)
        doc = fetch_page(url, a.cache)
        if not doc:
            continue
        place = page_title(doc) or region
        items = parse_items(doc, url)
        for it in items:
            it.update({"page": url, "place": place, "region": region, "is_region_page": is_region})
            candidates.append(it)
        if is_region or url.endswith(("canada.html", "united_states.html")):
            for href in re.findall(r'href="([a-z0-9_\-]+\.html)"', doc, re.I):
                if SKIP_PAGES.search(href) or href in REGION_PAGES:
                    continue
                child = urllib.parse.urljoin(url, href)
                if child not in seen_pages:
                    # canada.html and united_states.html pages list their own subdivisions.
                    sub_region = region
                    queue.append((child, sub_region, href in ("canada.html",)))
        print(f"{len(seen_pages):4d} pages  {len(candidates):6d} items  {place}", file=sys.stderr)

    # Filter, classify, and keep the newest edition of each map per page.
    kept = {}
    rejected = 0
    for it in candidates:
        blob = it["label"] + " " + it["text"] + " " + it["section"]
        if REJECT_TEXT.search(blob):
            rejected += 1
            continue
        years = [int(y) for y in YEAR.findall(it["text"])]
        it["year"] = max(years) if years else None
        it["kind"] = classify(it)
        sz = SIZE.search(it["text"])
        if sz:
            n = float(sz.group(1)) * (1024 if sz.group(2).upper().startswith("M") else 1)
            it["size_kb"] = int(n)
        key = (it["page"], group_key(it))
        old = kept.get(key)
        if old is None:
            kept[key] = it
            continue
        # Newest year wins; at equal year prefer an image over a PDF.
        def rank(x):
            return ((x["year"] or 0), 0 if x["url"].lower().endswith(".pdf") else 1)
        if rank(it) > rank(old):
            kept[key] = it
    out = sorted(kept.values(), key=lambda x: (x["region"], x["place"], x["section"], x["label"]))
    # Same file linked from several pages: keep the first (most specific page wins below).
    by_url = {}
    for it in out:
        prev = by_url.get(it["url"])
        if prev is None or (prev["is_region_page"] and not it["is_region_page"]):
            by_url[it["url"]] = it
    out = list(by_url.values())
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    print(f"pages {len(seen_pages)}, raw items {len(candidates)}, rejected {rejected}, "
          f"kept {len(out)}", file=sys.stderr)


if __name__ == "__main__":
    main()
