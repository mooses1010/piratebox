#!/usr/bin/env python3
"""
QA-only PNG preview of an atlas SVG, using Pillow (no SVG library or
browser exists on the Pi). Understands exactly the subset that
build_atlas.py emits: <style> class rules, <g transform="translate()">,
nested <svg x y viewBox>, rect, path (M/L/Z with implicit line-tos),
line, circle, text (size/weight/anchor/fill, white halo) and
<image href="data:image/jpeg;base64,...">. Dash arrays and patterns are
approximated (solid strokes, flat tint). It is NOT the renderer
visitors see - their browser renders the SVG itself - it exists so the
generator's output can be inspected for layout, label collisions and
geometry errors on the Pi.

  python3 tools/atlas/svg_preview.py map.svg out.png [--scale 0.5]
"""
import argparse
import base64
import io
import re
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw, ImageFont

NS = "{http://www.w3.org/2000/svg}"
FONT_DIR = "/usr/share/fonts/truetype/dejavu/"


def parse_css(css):
    rules = {}
    for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", css):
        props = {}
        for decl in body.split(";"):
            if ":" in decl:
                k, v = decl.split(":", 1)
                props[k.strip()] = v.strip()
        for s in sel.split(","):
            s = s.strip()
            if s.startswith("."):
                rules.setdefault(s[1:], {}).update(props)
            elif s:
                rules.setdefault("tag:" + s, {}).update(props)
    return rules


def color(v, opacity=1.0):
    if not v or v == "none":
        return None
    if v.startswith("url("):
        return (176, 65, 62, int(60 * opacity))
    if v.startswith("#"):
        h = v[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(255 * opacity))
    named = {"white": (255, 255, 255), "black": (0, 0, 0), "currentColor": (0, 0, 0)}
    rgb = named.get(v, (0, 0, 0))
    return rgb + (int(255 * opacity),)


class Renderer:
    def __init__(self, scale):
        self.s = scale
        self.fonts = {}

    def font(self, size, bold, italic):
        key = (round(size * self.s), bold)
        if key not in self.fonts:
            name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
            self.fonts[key] = ImageFont.truetype(FONT_DIR + name, max(6, key[0]))
        return self.fonts[key]

    def style(self, el):
        st = {}
        tag = el.tag.replace(NS, "")
        st.update(self.css.get("tag:" + tag, {}))
        for c in (el.get("class") or "").split():
            st.update(self.css.get(c, {}))
        for k in ("fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity", "font-size", "font-weight", "text-anchor"):
            if el.get(k) is not None:
                st[k] = el.get(k)
        return st

    def render(self, path, out, max_w=None):
        tree = ET.parse(path)
        root = tree.getroot()
        css = "".join(e.text or "" for e in root.iter(NS + "style"))
        self.css = parse_css(css)
        w, h = float(root.get("width")), float(root.get("height"))
        if max_w and w * self.s > max_w:
            self.s = max_w / w
        self.img = Image.new("RGBA", (int(w * self.s), int(h * self.s)), (255, 255, 255, 255))
        self.dr = ImageDraw.Draw(self.img, "RGBA")
        self.walk(root, 0.0, 0.0, 1.0)
        self.img.convert("RGB").save(out)

    def walk(self, el, ox, oy, k):
        for ch in el:
            tag = ch.tag.replace(NS, "")
            if tag in ("style", "defs", "title", "clipPath", "pattern"):
                continue
            if tag == "g":
                tx, ty = ox, oy
                m = re.match(r"translate\(([-\d.]+)[ ,]([-\d.]+)\)", ch.get("transform") or "")
                if m:
                    tx += float(m.group(1)) * k
                    ty += float(m.group(2)) * k
                self.walk(ch, tx, ty, k)
            elif tag == "svg":
                self.walk(ch, ox + float(ch.get("x", 0)) * k, oy + float(ch.get("y", 0)) * k, k)
            else:
                getattr(self, "do_" + tag, lambda *a: None)(ch, ox, oy, k)

    def P(self, x, y, ox, oy, k):
        return ((ox + x * k) * self.s, (oy + y * k) * self.s)

    def do_rect(self, el, ox, oy, k):
        st = self.style(el)
        x, y = float(el.get("x", 0)), float(el.get("y", 0))
        w, h = float(el.get("width")), float(el.get("height"))
        fill = color(st.get("fill", "#000"), float(st.get("fill-opacity", 1)))
        stroke = color(st.get("stroke"))
        a = self.P(x, y, ox, oy, k)
        b = self.P(x + w, y + h, ox, oy, k)
        self.dr.rectangle([a, b], fill=fill, outline=stroke)

    def do_line(self, el, ox, oy, k):
        st = self.style(el)
        a = self.P(float(el.get("x1")), float(el.get("y1")), ox, oy, k)
        b = self.P(float(el.get("x2")), float(el.get("y2")), ox, oy, k)
        self.dr.line([a, b], fill=color(st.get("stroke", "#000")), width=max(1, int(float(st.get("stroke-width", 1)) * self.s)))

    def do_circle(self, el, ox, oy, k):
        st = self.style(el)
        cx, cy = self.P(float(el.get("cx")), float(el.get("cy")), ox, oy, k)
        r = float(el.get("r")) * self.s
        self.dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color(st.get("fill", "#000")), outline=color(st.get("stroke")))

    def do_path(self, el, ox, oy, k):
        st = self.style(el)
        d = el.get("d") or ""
        fill = color(st.get("fill", "#000"), float(st.get("fill-opacity", 1)))
        stroke = color(st.get("stroke"), float(st.get("stroke-opacity", 1)))
        sw = max(1, int(round(float(st.get("stroke-width", 1)) * self.s)))
        for sub in re.findall(r"M([^M]*)", d):
            closed = sub.rstrip().endswith("Z")
            nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", sub)]
            pts = [self.P(nums[i], nums[i + 1], ox, oy, k) for i in range(0, len(nums) - 1, 2)]
            if len(pts) < 2:
                continue
            if closed and fill and len(pts) >= 3:
                self.dr.polygon(pts, fill=fill)
            if stroke:
                self.dr.line(pts + ([pts[0]] if closed else []), fill=stroke, width=sw)

    def do_text(self, el, ox, oy, k):
        st = self.style(el)
        size = float(str(st.get("font-size", "12")).replace("px", ""))
        bold = st.get("font-weight") == "bold"
        f = self.font(size, bold, False)
        txt = "".join(el.itertext())
        if st.get("text-transform") == "uppercase":
            txt = txt.upper()
        x, y = self.P(float(el.get("x", 0)), float(el.get("y", 0)), ox, oy, k)
        anchor = st.get("text-anchor", el.get("text-anchor") or "start")
        anc = {"start": "ls", "middle": "ms", "end": "rs"}.get(anchor, "ls")
        fill = color(st.get("fill", "#000"))
        if "hl" in (el.get("class") or ""):
            self.dr.text((x, y), txt, font=f, fill=fill, anchor=anc, stroke_width=max(1, int(1.5 * self.s)), stroke_fill=(255, 255, 255, 220))
        else:
            self.dr.text((x, y), txt, font=f, fill=fill, anchor=anc)

    def do_image(self, el, ox, oy, k):
        href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or ""
        if not href.startswith("data:image"):
            return
        im = Image.open(io.BytesIO(base64.b64decode(href.split(",", 1)[1]))).convert("RGBA")
        w, h = float(el.get("width")), float(el.get("height"))
        a = self.P(float(el.get("x", 0)), float(el.get("y", 0)), ox, oy, k)
        im = im.resize((max(1, int(w * k * self.s)), max(1, int(h * k * self.s))))
        self.img.paste(im, (int(a[0]), int(a[1])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("png")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--max-width", type=int, default=None)
    a = ap.parse_args()
    Renderer(a.scale).render(a.svg, a.png, a.max_width)


if __name__ == "__main__":
    main()
