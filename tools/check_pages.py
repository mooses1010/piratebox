#!/usr/bin/env python3
"""Markup audit of every PirateBox page as actually rendered (docs/READABILITY.md
section 6). Starts PHP's test server on the repo copy, with scratch community
data (empty and populated with long, awkward content) and a scratch mode folder
(Normal and Emergency) - nothing live is read for the boards or the mode, and
nothing live is changed. Run:

    python3 tools/check_pages.py              # summary of problems
    python3 tools/check_pages.py --verbose    # every page

Checks per page: answers 200; <html lang>; viewport meta; one <h1>; no skipped
heading levels; every form control has a label (label for/wrapping,
aria-label, aria-labelledby or title); images have alt; buttons and links
have a name; no duplicate ids; tables have header cells; no fixed width over
320 px in inline styles; no unescaped test marker (the long/awkward content is
shown escaped). Exit 1 if any page has a problem not in KNOWN.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUB = ROOT / "var/www/html/public"
SKIP = {"board-counts.php", "form-token.php", "upload.php"}          # JSON / POST-only endpoints
NOT_PAGES = re.compile(r"\.svg\.php$|^utility/local/export\.php$")   # images and downloads
# Pages that are deliberately not ordinary pages, with the reason.
KNOWN = {
    ("utility/maps/library/view.php", "status"): "the 678 map images exist only on the box (not in git): no map to open in a test copy; the viewer's markup is covered by test_map_library.php",
}
# Classes that scroll sideways (overflow-x: auto) - a table must sit in one,
# so a wide table scrolls by itself instead of widening the whole page.
SCROLLERS = {"table-wrapper", "panel-table", "gnss-table-wrap", "li-table-wrap", "pb-scroll-x", "radio-spectrum-wrap", "message-container", "mesh-side-list"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
LONG = "Supercalifragilisticexpialidocious-and-a-very-long-unbroken-word-" * 3


class Audit(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.viewport = False
        self.headings = []
        self.controls = []          # (tag, attrs, inside_label)
        self.labels_for = set()
        self.ids = []
        self.imgs_no_alt = 0
        self.buttons = []           # [attrs, text]
        self.links = []
        self.tables = []            # [has_th]
        self.wide = []
        self.stack = []
        self.cls_stack = []
        self.unwrapped_tables = 0
        self.external = []
        self.label_depth = 0
        self.text_targets = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        st = a.get("style", "")
        for m in re.finditer(r"(?<![-\w])(?:min-)?width\s*:\s*(\d+)px", st):
            if int(m.group(1)) > 320:
                self.wide.append(f"<{tag} style=\"{st[:60]}\">")
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "meta" and a.get("name") == "viewport":
            self.viewport = "width=device-width" in a.get("content", "")
        elif re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        elif tag == "label":
            self.label_depth += 1
            if a.get("for"):
                self.labels_for.add(a["for"])
        elif tag in ("input", "select", "textarea"):
            if not (tag == "input" and a.get("type", "text") in ("hidden", "submit", "button", "image", "reset")):
                self.controls.append((tag, a, self.label_depth > 0))
        elif tag == "img" and "alt" not in a:
            self.imgs_no_alt += 1
        elif tag == "table":
            self.tables.append([a.get("role") == "presentation"])
            if not any(c in SCROLLERS for fr in self.cls_stack for c in fr):
                self.unwrapped_tables += 1
        elif tag == "th" and self.tables:
            self.tables[-1][0] = True
        if tag in ("button", "a"):
            rec = [a, ""]
            (self.buttons if tag == "button" else self.links).append(rec)
            self.text_targets.append(rec)
        if tag == "img" and self.text_targets and a.get("alt"):
            self.text_targets[-1][1] += a["alt"]
        for attr in ("src", "href", "action", "poster", "data"):
            v = a.get(attr) or ""
            if re.match(r"(?i)(https?:)?//", v) and tag in ("script", "link", "img", "iframe", "video", "audio", "source", "object", "embed", "form") \
                    and not re.match(r"(?i)(https?:)?//(piratebox|10\.0\.0\.1|127\.0\.0\.1|localhost)", v):
                self.external.append(f"<{tag} {attr}={v[:60]}>")
        if tag not in VOID:
            self.stack.append(tag)
            self.cls_stack.append((a.get("class") or "").split())

    def handle_endtag(self, tag):
        if tag == "label":
            self.label_depth = max(0, self.label_depth - 1)
        if tag in ("button", "a") and self.text_targets:
            self.text_targets.pop()
        if tag in self.stack:
            while self.stack:
                self.cls_stack.pop()
                if self.stack.pop() == tag:
                    break

    def handle_data(self, data):
        for rec in self.text_targets:
            rec[1] += data

    def problems(self):
        p = []
        if not self.lang:
            p.append(("lang", "no <html lang>"))
        if not self.viewport:
            p.append(("viewport", "no width=device-width viewport"))
        n1 = self.headings.count(1)
        if n1 != 1:
            p.append(("h1", f"{n1} <h1>"))
        last = 0
        for lvl in self.headings:
            if last and lvl > last + 1:
                p.append(("heading-skip", f"h{last} -> h{lvl}"))
            last = lvl
        for tag, a, wrapped in self.controls:
            named = wrapped or a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or (a.get("id") in self.labels_for)
            if not named:
                p.append(("label", f"<{tag} name={a.get('name')!r} id={a.get('id')!r} type={a.get('type')!r}> has no label"))
        if self.imgs_no_alt:
            p.append(("alt", f"{self.imgs_no_alt} <img> without alt"))
        for a, text in self.buttons:
            if not (text.strip() or a.get("aria-label") or a.get("aria-labelledby") or a.get("title")):
                p.append(("button-name", f"<button {a.get('class', '')}> has no name"))
        for a, text in self.links:
            if a.get("href") is not None and not (text.strip() or a.get("aria-label") or a.get("title")):
                p.append(("link-name", f"<a href={a.get('href')!r}> has no name"))
        seen, dup = set(), set()
        for i in self.ids:
            (dup if i in seen else seen).add(i)
        for i in sorted(dup):
            p.append(("dup-id", f"id {i!r} repeated"))
        for t in self.tables:
            if not t[0]:
                p.append(("table-th", "table without header cells"))
        if self.unwrapped_tables:
            p.append(("table-scroll", f"{self.unwrapped_tables} table(s) not inside a sideways-scrolling wrapper"))
        for e in self.external:
            p.append(("external", f"loads from outside the box: {e}"))
        for w in self.wide:
            p.append(("fixed-width", w))
        return p


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def seed_populated(data):
    now = int(time.time())
    msg = ("A long message with <b>markup</b> & \"quotes\", an unbroken " + LONG + " and a URL "
           "http://piratebox.lan/a/very/long/path/that/keeps/going/and/going/index.html?x=1&y=2 " + "and more words " * 40)
    chat = [{"id": i, "name": ("Captain " + LONG)[:32], "message": msg[:2000], "timestamp": now - 60 * (30 - i)} for i in range(30)]
    logbook = [{"id": i, "name": ("Visitor " + LONG)[:32], "message": msg[:2000], "timestamp": now - 3600 * i} for i in range(20)]
    bulletin = [{"id": i, "name": "Harbour master", "category": c, "message": msg[:2000], "timestamp": now - 3600 * i}
                for i, c in enumerate(["general", "event", "lost-found", "for-trade", "offer", "help"] * 3)]
    (data / "chat.json").write_text(json.dumps(chat))
    (data / "messages.json").write_text(json.dumps(logbook))
    (data / "bulletin.json").write_text(json.dumps(bulletin))


def run(verbose=False, modes=("normal", "emergency"), datasets=("empty", "populated")):
    base = Path.home() / ".cache/piratebox-tests"
    base.mkdir(parents=True, exist_ok=True)
    t = Path(tempfile.mkdtemp(prefix="pb-pages-", dir=base))
    pages = sorted(str(p.relative_to(PUB)) for p in PUB.rglob("*.php") if "uploads" not in p.parts)
    pages = [p for p in pages if p not in SKIP and not NOT_PAGES.search(p)]
    results = {}
    try:
        for mode in modes:
            for ds in datasets:
                root = t / f"{mode}-{ds}"
                data = root / "data"
                data.mkdir(parents=True)
                up = root / "uploads"
                up.mkdir()
                if ds == "populated":
                    seed_populated(data)
                    (up / ("A file with a very long name " + LONG[:120] + ".pdf")).write_text("x")
                    (up / "notes.txt").write_text("hello")
                (root / "sess").mkdir()
                mroot = root / "moderoot"
                (mroot / "tmp/piratebox").mkdir(parents=True)
                (mroot / "tmp/piratebox/mode").write_text(mode + "\n")
                port = free_port()
                env = dict(os.environ, PIRATEBOX_TEST_DATA_DIR=str(data), PIRATEBOX_TEST_UPLOADS_DIR=str(up), PIRATEBOX_MODE_TEST_ROOT=str(mroot),
                           PIRATEBOX_FS_TEST_TRAVEL="0", PHP_CLI_SERVER_WORKERS="3", TMPDIR=str(root))
                srv = subprocess.Popen(["php", "-d", "session.save_path=" + str(root / "sess"), "-d", "display_errors=0", "-d", "log_errors=1",
                                        "-d", "error_log=" + str(root / "php.log"), "-S", f"127.0.0.1:{port}", "-t", str(PUB)],
                                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    for _ in range(100):
                        try:
                            socket.create_connection(("127.0.0.1", port), 0.2).close()
                            break
                        except OSError:
                            time.sleep(0.05)
                    linked = {}
                    for page in pages:
                        url = f"http://127.0.0.1:{port}/" + (page[:-9] if page.endswith("index.php") else page)
                        if page in linked:                 # a page that needs a query: the first real link to it
                            url = f"http://127.0.0.1:{port}" + linked[page]
                        try:
                            with urllib.request.urlopen(url, timeout=30) as r:
                                code, html = r.status, r.read().decode("utf-8", "replace")
                        except urllib.error.HTTPError as e:
                            code, html = e.code, e.read().decode("utf-8", "replace")
                        except Exception as e:     # noqa: BLE001
                            code, html = 0, str(e)
                        a = Audit()
                        a.feed(html)
                        probs = [] if code == 200 else [("status", f"HTTP {code}")]
                        probs += a.problems() if code == 200 else []
                        if "<b>markup</b>" in html:
                            probs.append(("escape", "test markup printed unescaped"))
                        results[(page, mode, ds)] = (probs, html)
                        m = re.search(r'href="(/utility/maps/library/view\.php\?id=[^"]+)"', html)
                        if m and "utility/maps/library/view.php" not in linked:
                            linked["utility/maps/library/view.php"] = m.group(1).replace("&amp;", "&")
                finally:
                    srv.terminate()
                    srv.wait(5)
                log = (root / "php.log").read_text() if (root / "php.log").exists() else ""
                for line in log.splitlines():
                    if "PHP Warning" in line or "PHP Fatal" in line or "PHP Deprecated" in line:
                        m = re.search(r"in /.*?/public/(\S+) on line (\d+)", line)
                        key = (m.group(1) if m else "?", mode, ds)
                        results.setdefault(key, ([], ""))[0].append(("php", line.split("PHP ", 1)[1][:150]))
    finally:
        shutil.rmtree(t, ignore_errors=True)
    return pages, results


def main(argv):
    pages, results = run("--verbose" in argv)
    bad = 0
    by_kind = {}
    for (page, mode, ds), (probs, _) in sorted(results.items()):
        probs = [p for p in probs if (page, p[0]) not in KNOWN]
        for k, _m in probs:
            by_kind.setdefault(k, set()).add(page)
        if probs:
            bad += 1
            if "--verbose" in argv or True:
                for k, m in sorted(set(probs)):
                    print(f"{page:42} {mode:9} {ds:9} {k:12} {m}")
    print(f"\n{len(pages)} pages x {len(results) // max(1, len(pages))} variants; {bad} page-variants with problems")
    for k, ps in sorted(by_kind.items()):
        print(f"  {k:12} {len(ps)} pages")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
