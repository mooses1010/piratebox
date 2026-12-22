#!/usr/bin/env python3
"""WCAG contrast of every PirateBox theme, measured from the real stylesheet
(docs/READABILITY.md section 2). Run:

    python3 tools/check_contrast.py            # summary + failures
    python3 tools/check_contrast.py --table    # Markdown table per theme
    python3 tools/check_contrast.py --all      # every measured pair

Each theme is the default tokens (`:root { ... }`) overlaid with its own
`:root[data-theme="x"]` / `html[data-theme="x"]` blocks. Pairs measured:

- text roles (4.5:1): primary, muted, accent (links), warning, danger, success
  on the page, panel and hover backgrounds; primary on input fields;
- controls (4.5:1 for their text): button text on the accent and its hover,
  badge text on the badge colour;
- non-text (3:1, WCAG 1.4.11): the accent as control border / focus ring on
  page, panel and input; the focus ring colour;
- every rule in the stylesheet that sets both a text colour and a background
  from tokens (or literal colours), measured per theme;
- literal text colours on the theme backgrounds they can appear on.

Semi-transparent colours are blended over the background they sit on; a
`color-mix(in srgb, A p%, B)` is resolved. Exits 1 if anything is below its
threshold, so tools/test_readability.py can hold the line.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = ROOT / "var/www/html/public/assets/styles.css"
DISPLAY_CSS = ROOT / "var/www/html/public/display/display.css"

# Rules whose text colour is judged against a background set elsewhere, with
# the reason. Everything else that sets its own text colour without a
# background is measured against page, panel and hover in every theme.
CONTEXT = {
    ".maplib-thumb-missing": "sits on .maplib-thumb's fixed map-paper colour #e9e6dc (4.6:1)",
    ".ld-oled-l3": "inside the OLED preview's fixed black screen - intentional pixel look",
    "#timer": "inside the accent-coloured upload button (button text on accent)",
}
DECORATIVE = ("::before", "::after")     # theme glyphs and flourishes, aria-hidden by nature

TEXT_FG = ["--text-primary", "--text-muted", "--accent", "--color-warning", "--color-danger", "--color-success"]
SURFACES = ["--bg-page", "--bg-panel", "--bg-panel-hover"]
NAMED = {"white": "#fff", "black": "#000", "transparent": "rgba(0,0,0,0)"}


def strip_comments(s):
    return re.sub(r"/\*.*?\*/", "", s, flags=re.S)


def blocks(css):
    """Yield (selector, body) for every rule, @media wrappers flattened."""
    css = strip_comments(css)
    i, n = 0, len(css)
    sel_start = 0
    depth_stack = []
    while i < n:
        c = css[i]
        if c == "{":
            sel = css[sel_start:i].strip()
            if sel.startswith("@"):
                depth_stack.append("@")
                sel_start = i + 1
            else:
                j = css.index("}", i)
                yield sel, css[i + 1:j]
                i = j
                sel_start = j + 1
        elif c == "}":
            if depth_stack:
                depth_stack.pop()
            sel_start = i + 1
        i += 1


def decls(body):
    out = {}
    for m in re.finditer(r"([\w-]+)\s*:\s*([^;]+)", body):
        out[m.group(1).strip()] = m.group(2).strip()
    return out


def themes(css):
    base, per = {}, {}
    for sel, body in blocks(css):
        d = {k: v for k, v in decls(body).items() if k.startswith("--")}
        if not d:
            continue
        if sel == ":root":
            base.update(d)
        for t in re.findall(r'(?:^|,)\s*(?::root|html)\[data-theme="([\w-]+)"\]\s*(?=,|$)', sel):
            per.setdefault(t, {}).update(d)
    out = {"default": dict(base)}
    for t, d in per.items():
        out[t] = {**base, **d}
    return out


def parse_color(v):
    """(r, g, b, a) in 0..1, or None."""
    v = NAMED.get(v.strip().lower(), v.strip())
    m = re.fullmatch(r"#([0-9a-fA-F]{3,8})", v)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        r, g, b = (int(h[k:k + 2], 16) / 255 for k in (0, 2, 4))
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
        return (r, g, b, a)
    m = re.fullmatch(r"rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:[\s,/]+([\d.]+%?))?\s*\)", v)
    if m:
        a = m.group(4)
        a = 1.0 if a is None else (float(a[:-1]) / 100 if a.endswith("%") else float(a))
        return (float(m.group(1)) / 255, float(m.group(2)) / 255, float(m.group(3)) / 255, a)
    return None


def resolve(v, tok, depth=0):
    """A colour value with var() and color-mix() resolved, or None."""
    if v is None or depth > 10:
        return None
    v = v.strip()
    v = re.sub(r"\s*!important$", "", v)
    m = re.fullmatch(r"var\(\s*(--[\w-]+)\s*(?:,\s*(.+))?\)", v)
    if m:
        return resolve(tok.get(m.group(1), m.group(2)), tok, depth + 1)
    m = re.fullmatch(r"color-mix\(\s*in srgb\s*,\s*(.+?)\s+([\d.]+)%\s*,\s*(.+?)(?:\s+([\d.]+)%)?\s*\)", v)
    if m:
        a, b = resolve(m.group(1), tok, depth + 1), resolve(m.group(3), tok, depth + 1)
        if a is None or b is None:
            return None
        p = float(m.group(2)) / 100
        return tuple(a[k] * p + b[k] * (1 - p) for k in range(4))
    return parse_color(v)


def blend(fg, bg):
    a = fg[3]
    return tuple(fg[k] * a + bg[k] * (1 - a) for k in range(3)) + (1.0,)


def lum(c):
    def ch(x):
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def ratio(fg, bg, page=None):
    if bg[3] < 1:
        bg = blend(bg, page or (0, 0, 0, 1))
    fg = blend(fg, bg)
    l1, l2 = sorted((lum(fg), lum(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def hexof(c):
    return "#%02x%02x%02x" % tuple(round(x * 255) for x in c[:3]) + ("" if c[3] >= 0.999 else "/%.2f" % c[3])


def measure(css_text=None, display_text=None):
    css = css_text if css_text is not None else CSS.read_text()
    disp = display_text if display_text is not None else (DISPLAY_CSS.read_text() if DISPLAY_CSS.exists() else "")
    th = themes(css)
    rules = list(blocks(css))
    for sel, body in blocks(disp):            # Live Display adds tokens of its own (:root) and rules
        if sel == ":root":
            for t in th:
                th[t] = {**th[t], **{k: v for k, v in decls(body).items() if k.startswith("--")}}
    rules += list(blocks(disp))
    rows = []      # (theme, kind, label, fg, bg, ratio, need, where)

    def add(t, tok, kind, label, fgv, bgv, need, where=""):
        page = resolve("var(--bg-page)", tok)
        fg, bg = resolve(fgv, tok), resolve(bgv, tok)
        if fg is None or bg is None:
            return
        rows.append((t, kind, label, hexof(fg), hexof(bg), ratio(fg, bg, page), need, where))

    for t, tok in th.items():
        for fg in TEXT_FG:
            for bg in SURFACES:
                add(t, tok, "text", f"{fg[2:]} on {bg[2:]}", f"var({fg})", f"var({bg})", 4.5)
        add(t, tok, "text", "text-primary on bg-input", "var(--text-primary)", "var(--bg-input)", 4.5)
        add(t, tok, "text", "placeholder (text-muted) on bg-input", "var(--text-muted)", "var(--bg-input)", 4.5)
        add(t, tok, "control", "button text on accent", "var(--text-on-accent)", "var(--accent)", 4.5)
        add(t, tok, "control", "button text on accent-hover", "var(--text-on-accent)", "var(--accent-hover)", 4.5)
        for bg in SURFACES + ["--bg-input"]:
            add(t, tok, "non-text", f"accent (control edge, focus ring) on {bg[2:]}", "var(--accent)", f"var({bg})", 3.0)

        # every rule pairing a text colour with its own background
        for sel, body in rules:
            d = decls(body)
            fgv = d.get("color")
            bgv = d.get("background-color") or d.get("background")
            if not fgv or not bgv:
                continue
            if bgv and not re.match(r"^(var\(|color-mix\(|#|rgb|white|black)", bgv.strip()):
                continue                      # gradients and images: judged by eye
            scope = re.findall(r'data-theme="([\w-]+)"', sel)
            if scope and t not in scope:
                continue
            if not scope and t != "default" and "data-theme" in sel:
                continue
            fg_c, bg_c = resolve(fgv, tok), resolve(bgv.split()[0] if bgv.startswith("#") else bgv, tok)
            if fg_c is None or bg_c is None:
                continue
            if fgv.strip() in ("inherit", "currentColor"):
                continue
            label = re.sub(r"\s+", " ", sel)[:70]
            add(t, tok, "rule", label, fgv, bgv if not bgv.startswith("#") else bgv.split()[0], 4.5, sel)

        # rules that set their own text colour (literal, mixed or another
        # token) but leave the background to the page or panel around them
        plain = {"var(--%s)" % n for n in ("text-primary", "text-muted", "accent", "accent-hover", "color-warning", "color-danger", "color-success")}
        for sel, body in rules:
            d = decls(body)
            fgv = re.sub(r"\s*!important$", "", d.get("color", ""))
            if not fgv or fgv in plain or fgv in ("inherit", "currentColor", "transparent") or d.get("background") or d.get("background-color"):
                continue
            key = re.sub(r"\s+", " ", sel).strip()
            if key in CONTEXT or any(p in key for p in DECORATIVE):
                continue
            scope = re.findall(r'data-theme="([\w-]+)"', sel)
            if scope and t not in scope:
                continue
            for bg in SURFACES:
                add(t, tok, "own-colour", "%s on %s" % (key[:60], bg[2:]), fgv, "var(%s)" % bg, 4.5, sel)
    return th, rows


def main(argv):
    th, rows = measure()
    fails = [r for r in rows if r[5] + 1e-9 < r[6]]
    if "--all" in argv:
        for r in rows:
            print("%-12s %-8s %5.2f (need %.1f) %s  [%s on %s]" % (r[0], r[1], r[5], r[6], r[2], r[3], r[4]))
    if "--table" in argv:
        cols = [("Text", "text-primary on bg-panel"), ("Muted/page", "text-muted on bg-page"), ("Muted/panel", "text-muted on bg-panel"),
                ("Muted/hover", "text-muted on bg-panel-hover"), ("Link/panel", "accent on bg-panel"), ("Warn/panel", "color-warning on bg-panel"),
                ("Danger/panel", "color-danger on bg-panel"), ("OK/panel", "color-success on bg-panel"), ("Button", "button text on accent"),
                ("Button hover", "button text on accent-hover"), ("Control edge", "accent (control edge, focus ring) on bg-input")]
        print("| Theme | " + " | ".join(c for c, _ in cols) + " | Lowest of all pairs |")
        print("|---" * (len(cols) + 2) + "|")
        for t in th:
            mine = {r[2]: r[5] for r in rows if r[0] == t}
            low = min((r for r in rows if r[0] == t), key=lambda r: r[5] / r[6])
            cells = []
            for _, k in cols:
                v = mine.get(k)
                need = 3.0 if k.startswith("accent (") else 4.5
                cells.append("—" if v is None else ("**%.1f**" % v if v < need else "%.1f" % v))
            print("| %s | %s | %.1f (%s) |" % (t, " | ".join(cells), low[5], low[2][:40]))
    print("%d themes, %d pairs measured, %d below threshold" % (len(th), len(rows), len(fails)))
    for r in sorted(fails, key=lambda r: (r[0], r[5])):
        print("  FAIL %-12s %-8s %5.2f < %.1f  %s  [%s on %s]" % (r[0], r[1], r[5], r[6], r[2], r[3], r[4]))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
