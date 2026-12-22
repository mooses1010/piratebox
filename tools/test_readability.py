#!/usr/bin/env python3
"""Readability and phones (docs/READABILITY.md): holds the Phase 3 results in
place. Automated checks of the real CSS and of every page as rendered by PHP's
test server - not a substitute for looking at a real screen (section 8 of the
doc lists what still needs eyes). Run: python3 tools/test_readability.py"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check_contrast as cc      # noqa: E402
import check_pages as cp         # noqa: E402

PUB = ROOT / "var/www/html/public"
CSS = (PUB / "assets/styles.css").read_text()
DISPLAY = (PUB / "display/display.css").read_text()
_PAGES = None
# Classes always given together by the page scripts (display.js builds each
# feed link as el('div', 'ld-fs-link ld-fs-link1')), so a rule for one reaches both.
ALSO_CARRIES = {"ld-fs-link1": {"ld-fs-link"}, "ld-fs-link2": {"ld-fs-link"}}


def pages():
    global _PAGES
    if _PAGES is None:
        _PAGES = cp.run()
    return _PAGES


def split_selectors(sel):
    """Split a selector list on top-level commas (not those inside :is(...))."""
    out, depth, cur = [], 0, ""
    for ch in sel:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [x for x in out if x.strip()]


def nocomment(s):
    return re.sub(r"/\*.*?\*/", "", s, flags=re.S)


class Contrast(unittest.TestCase):
    def test_every_theme_meets_aa(self):
        th, rows = cc.measure()
        self.assertEqual(len(th), 19)
        fails = ["%s %s %.2f<%.1f %s" % (r[0], r[1], r[5], r[6], r[2]) for r in rows if r[5] + 1e-9 < r[6]]
        self.assertEqual(fails, [])
        self.assertGreater(len(rows), 2000)

    def test_theme_character_kept(self):
        th = cc.themes(CSS)
        # Lowlight stays dim and warm: its text is not brighter than before, its page stays near black.
        lo = th["lowlight"]
        self.assertEqual(lo["--text-primary"], "#c9b8a8")
        self.assertLess(cc.lum(cc.parse_color(lo["--bg-page"])), 0.01)
        self.assertLess(cc.lum(cc.parse_color(lo["--text-muted"])), cc.lum(cc.parse_color(lo["--text-primary"])))
        # Terminal Amber and Terminal keep their phosphor colours.
        self.assertEqual(th["amber"]["--text-primary"], "#ffb000")
        self.assertEqual(th["terminal"]["--text-primary"], "#3ddc72")
        for t in ("amber", "terminal"):
            r, g, b, _ = cc.parse_color(th[t]["--text-muted"])
            self.assertTrue((r > b and g > b) if t == "amber" else (g > r and g > b), t)

    def test_measured_cases_include_states(self):
        _, rows = cc.measure()
        labels = {r[2] for r in rows}
        for want in ("placeholder (text-muted) on bg-input", "button text on accent-hover", "button:disabled", ".badge", ".em-911"):
            self.assertTrue(any(want in l for l in labels), want)


class Pages(unittest.TestCase):
    def test_every_page_in_both_modes_with_empty_and_full_boards(self):
        names, results = pages()
        self.assertGreaterEqual(len(names), 60)
        problems = []
        for (page, mode, ds), (probs, _) in results.items():
            for k, m in probs:
                if (page, k) not in cp.KNOWN:
                    problems.append(f"{page} {mode} {ds}: {k} {m}")
        self.assertEqual(problems, [])

    def test_admin_areas_reachable_without_scripts(self):
        names, results = pages()
        home = results[("admin/index.php", "normal", "empty")][1]
        # The list sits in the page, not in the menu that phones hide.
        areas = re.search(r'<nav class="admin-areas".*?</nav>', home, re.S)
        self.assertIsNotNone(areas)
        self.assertNotIn("navbar-menu", home.split('<nav class="admin-areas"')[0].split("<body")[1])
        linked = set(re.findall(r'href="(/admin/[^"#?]*)"', areas.group(0)))
        files = {"/admin/" + p.split("/", 1)[1] for p in names if p.startswith("admin/") and p != "admin/index.php"}
        children = {"/admin/mesh-map.php": "/admin/mesh.php", "/admin/mesh-preview.php": "/admin/mesh.php", "/admin/panel-labels.php": "/admin/panel.php"}
        for f in files:
            self.assertIn(children.get(f, f), linked, f)
            if f in children:     # sub-areas are linked from their parent page
                self.assertIn(f'href="{f}"', results[("admin/" + children[f].rsplit("/", 1)[1], "normal", "empty")][1])
        for f in files:
            html = results[("admin/" + f.rsplit("/", 1)[1], "normal", "empty")][1]
            self.assertIn('class="admin-jump"', html, f)
            self.assertIn('aria-current="page"', html, f)

    def test_skip_link_and_labels(self):
        names, results = pages()
        for page in ("index.php", "chat.php", "messages.php", "help.php", "utility/index.php"):
            html = results[(page, "normal", "populated")][1]
            self.assertIn('class="skip-link" href="#main-content"', html, page)
            self.assertIn('id="main-content"', html, page)
        chat = results[("chat.php", "normal", "populated")][1]
        self.assertRegex(chat, r'<label class="visually-hidden" for="chat-message">')
        idx = results[("index.php", "normal", "empty")][1]
        self.assertIn('role="progressbar"', idx)

    def test_emergency_presentation_renders(self):
        _, results = pages()
        em = results[("index.php", "emergency", "populated")][1]
        self.assertIn('class="mode-banner"', em)
        self.assertNotIn('class="mode-banner"', results[("index.php", "normal", "populated")][1])


class Css(unittest.TestCase):
    def test_motion_is_always_stoppable(self):
        """Every CSS animation stops under prefers-reduced-motion (and, in the main
        stylesheet, under PirateBox's own "animations off" choice). An animation
        counts as stopped when a rule in that context turns animation off for a
        selector whose classes the animated element also carries."""
        def stoppers(css, context):
            out = []
            for sel, body in cc.blocks(css):
                if context(sel) and re.search(r"animation(?:-name)?\s*:\s*none", body):
                    for part in split_selectors(sel):
                        out.append(set(re.findall(r"\.([\w-]+)", part.strip().split()[-1])) if part.strip() else set())
            return out

        def rm_blocks(css):
            c = nocomment(css)
            inner = " ".join(re.findall(r"@media \(prefers-reduced-motion: reduce\)\s*\{((?:[^{}]*\{[^{}]*\})*)\s*\}", c))
            return inner

        for name, css, need_off in (("styles", CSS, True), ("display", DISPLAY, False)):
            c = nocomment(css)
            frames = re.findall(r"@keyframes\s+([\w-]+)", c)
            rm = stoppers(rm_blocks(css), lambda sel: True)
            off = stoppers(css, lambda sel: 'data-motion="off"' in sel)
            for sel, body in cc.blocks(css):
                anim = re.search(r"animation(?:-name)?\s*:\s*([^;]+)", body)
                if not anim or "none" in anim.group(1) or not any(re.search(r"\b%s\b" % re.escape(f), anim.group(1)) for f in frames):
                    continue
                if "@" in sel or "%" in sel or sel.strip() in ("from", "to"):
                    continue
                for part in split_selectors(sel):
                    last = set(re.findall(r"\.([\w-]+)", part.strip().split()[-1]))
                    for cls in list(last):
                        last |= ALSO_CARRIES.get(cls, set())
                    themed = 'data-theme="' in part
                    ok_rm = any(st and st <= last for st in rm) or (themed and any(st == set() or st <= last for st in rm))
                    self.assertTrue(ok_rm, f"{name}: {part.strip()} keeps moving under prefers-reduced-motion")
                    if need_off:
                        ok_off = any(st and st <= last for st in off) or (themed and any(st == set() or st <= last for st in off))
                        self.assertTrue(ok_off, f"{name}: {part.strip()} ignores the visitor's own 'animations off'")

    def test_rules_phones_depend_on(self):
        c = nocomment(CSS)
        self.assertRegex(c, r"body\.chat-page \{\s*height: 100vh;\s*height: 100dvh;\s*height: var\(--pb-visible-height, 100dvh\);")
        self.assertRegex(c, r"@media \(pointer: coarse\) \{[^}]*min-height: 44px")
        self.assertRegex(c, r"input, select, textarea, \.theme-switcher \{ font-size: max\(16px, 1rem\); \}")
        self.assertIn(":where(a, button, input, select, textarea, summary, [tabindex]):focus-visible", c)
        self.assertIn("button.upload-animation:disabled { animation: none; }", c)
        self.assertNotIn("width: 96%", c)
        self.assertIn(".message-container { max-width: 48rem; }", c)

    def test_no_fixed_width_wider_than_a_phone(self):
        allowed = {"table": "only inside sideways-scrolling wrappers (checked on every page)",
                   ".radio-spectrum-wrap svg": "inside its own scrolling wrapper",
                   'html[data-theme="mariner"] body::before': "fixed decoration, cannot scroll the page",
                   'html[data-theme="magi"] body::before': "fixed decoration, cannot scroll the page"}
        for css in (CSS, DISPLAY):
            for sel, body in cc.blocks(css):
                for m in re.finditer(r"(?<![-\w])(min-width|width|flex-basis)\s*:\s*(\d+)px", body):
                    if int(m.group(2)) > 320:
                        self.assertIn(re.sub(r"\s+", " ", sel).strip(), allowed, m.group(0))

    def test_no_new_external_or_newer_syntax(self):
        js = (PUB / "assets/community.js").read_text()
        js = re.sub(r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"", "''", nocomment(js))     # string contents are text, not syntax
        js = re.sub(r"//[^\n]*", "", js)
        for pat in (r"=>", r"\blet\b", r"\bconst\b", r"`", r"\.\.\.", r"\bclass\s+\w+\s*\{"):
            self.assertIsNone(re.search(pat, js), pat)
        self.assertIsNone(re.search(r"(?i)url\(\s*['\"]?https?://", CSS + DISPLAY))
        self.assertIsNone(re.search(r"(?i)@import", CSS + DISPLAY))


if __name__ == "__main__":
    unittest.main()
