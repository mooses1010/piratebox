#!/usr/bin/env python3
"""
PirateBox offline atlas generator (docs/MAP-ATLAS-DESIGN.md).

Builds a consistent, self-contained set of reference maps from Natural
Earth public-domain data, entirely offline once the sources are on disk:

  world maps (political, physical, terrain, oceans, time zones,
  latitude/longitude, continents, regions, rivers, landforms), the seven
  continents, ~40 regions, every country and territory in Natural
  Earth's admin-0 layer (minus a short list of technical slivers),
  US states, Canadian provinces/territories, Australian states and a few
  multi-state regions - political/reference sheets for all, physical
  (relief) sheets wherever the 1:50m relief raster has enough pixels.

Output, under --out (default: ./atlas-build):
  files/<kind>/<slug>.svg     one self-contained SVG per map (vector
                              linework + labels; physical sheets embed
                              their relief as a JPEG data: URI so the
                              file has no external references)
  thumbs/<kind>/<slug>.jpg    ~360 px preview
  catalog.json                every map's metadata (see the design doc)

Usage:
  python3 tools/atlas/build_atlas.py --src ~/piratebox-atlas-sources/data --out ~/piratebox-atlas-build
      [--only world,continent,region,country,subnational] [--ids fra,deu]
      [--resume] [--limit N]

Stdlib + Pillow only (both already on the Pi). Run it at low priority
(`nice -n 19`): it is single-threaded and takes a while on a Pi 3.
"""
import argparse
import base64
import datetime as dt
import io
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas_geo import (EARTH_KM, LAEA, Equirect, Frame, bbox_hits, clip_polygon,  # noqa: E402
                       clip_polyline, fmt_lat, fmt_lon, graticule_lines, nice_interval,
                       ring_area, simplify)
import atlas_spec as spec  # noqa: E402
from ne_shapefile import Layer  # noqa: E402

try:
    from PIL import Image, ImageDraw
    Image.MAX_IMAGE_PIXELS = None
except ImportError:  # pragma: no cover
    print("Pillow is required", file=sys.stderr)
    raise

GENERATOR_VERSION = "1.0"
HEADER_H = 64
FOOTER_H = 48
THUMB_W = 360
FONT = "DejaVu Sans, Verdana, Arial, Helvetica, sans-serif"

# Natural Earth MAPCOLOR7 -> pastel fills (1..7)
MAPCOLORS = ["#f3e3b5", "#d9e8c4", "#f2cfc4", "#d6dcef", "#efd6e6", "#d4ebe6", "#ece2d0"]
NEUTRAL_LAND = "#e9e6de"
OCEAN = "#c9dff0"
LAKE = "#bcd5ec"

STYLE = f"""
text{{font-family:{FONT};}}
.ocean{{fill:{OCEAN};}}
.land{{fill:{NEUTRAL_LAND};stroke:#a9a393;stroke-width:.5;stroke-linejoin:round;}}
.tgt{{stroke:#7a6a45;stroke-width:.7;stroke-linejoin:round;}}
.lake{{fill:{LAKE};stroke:#7ea7cc;stroke-width:.4;}}
.river{{fill:none;stroke:#6e9fcf;stroke-linecap:round;stroke-linejoin:round;}}
.adm1{{fill:none;stroke:#9c8a63;stroke-width:.6;stroke-dasharray:3 2;}}
.adm1x{{fill:none;stroke:#b8ae98;stroke-width:.45;stroke-dasharray:2 2;}}
.b0{{fill:none;stroke:#5f5546;stroke-width:1.1;stroke-linejoin:round;}}
.bdisp{{fill:none;stroke:#b0413e;stroke-width:1.1;stroke-dasharray:5 3;}}
.bloc{{fill:none;stroke:#b0413e;stroke-width:1.1;stroke-dasharray:7 2 1.5 2;}}
.bindef{{fill:none;stroke:#7c6f5b;stroke-width:1;stroke-dasharray:1.5 2.5;}}
.disp{{fill:url(#hatch);stroke:none;}}
.grat{{fill:none;stroke:#7f9bb5;stroke-width:.4;stroke-opacity:.55;}}
.gratl{{font-size:10px;fill:#4d6a85;}}
.hl{{paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round;stroke-opacity:.85;}}
.city{{font-size:11px;fill:#222;}}
.cap{{font-size:12px;fill:#111;font-weight:bold;}}
.ctry{{font-size:12px;fill:#5d5345;letter-spacing:1.5px;text-transform:uppercase;}}
.ctryT{{font-size:17px;fill:#3a3020;font-weight:bold;letter-spacing:2.5px;}}
.adm1l{{font-size:10px;fill:#7b6a46;font-style:italic;}}
.sea{{font-size:11px;fill:#3e6e9a;font-style:italic;letter-spacing:1px;}}
.phys{{font-size:10.5px;fill:#6b4a2a;font-style:italic;letter-spacing:1px;}}
.peak{{font-size:10px;fill:#4a2e16;}}
.dot{{fill:#222;stroke:#fff;stroke-width:1;}}
.capdot{{fill:#b0413e;stroke:#fff;stroke-width:1;}}
.frame{{fill:none;stroke:#3d4a57;stroke-width:1.2;}}
.hdr{{fill:#f7f5ef;}}
.title{{font-size:24px;font-weight:bold;fill:#1e2a36;}}
.sub{{font-size:13px;fill:#4f5d6b;}}
.foot{{font-size:10.5px;fill:#4f5d6b;}}
.panel{{fill:#fff;fill-opacity:.88;stroke:#8a96a3;stroke-width:.8;}}
.sbar{{fill:#333;}}
.sbarw{{fill:#fff;stroke:#333;stroke-width:.8;}}
.small{{font-size:10px;fill:#333;}}
.loc-land{{fill:#cfcab9;}}
.loc-box{{fill:none;stroke:#b0413e;stroke-width:1.6;}}
"""

SOURCES = {
    "ne_admin0": ("Natural Earth 1:10m Admin 0 - Countries", "ne_10m_admin_0_countries"),
    "ne_boundaries": ("Natural Earth 1:10m Admin 0 - Boundary lines (land)", "ne_10m_admin_0_boundary_lines_land"),
    "ne_disputed": ("Natural Earth 1:10m Admin 0 - Breakaway and disputed areas", "ne_10m_admin_0_disputed_areas"),
    "ne_admin1": ("Natural Earth 1:10m Admin 1 - States, provinces", "ne_10m_admin_1_states_provinces"),
    "ne_admin1_lines": ("Natural Earth 1:10m Admin 1 - boundary lines", "ne_10m_admin_1_states_provinces_lines"),
    "ne_places": ("Natural Earth 1:10m Populated places (simple)", "ne_10m_populated_places_simple"),
    "ne_lakes": ("Natural Earth 1:10m Lakes", "ne_10m_lakes"),
    "ne_rivers": ("Natural Earth 1:10m Rivers and lake centerlines", "ne_10m_rivers_lake_centerlines"),
    "ne_marine": ("Natural Earth 1:10m Marine areas (labels)", "ne_10m_geography_marine_polys"),
    "ne_regions": ("Natural Earth 1:10m Physical labels (regions)", "ne_10m_geography_regions_polys"),
    "ne_peaks": ("Natural Earth 1:10m Elevation points", "ne_10m_geography_regions_elevation_points"),
    "ne_land": ("Natural Earth 1:10m Land", "ne_10m_land"),
    "ne_tz": ("Natural Earth 1:10m Time zones (v4, from CIA World Factbook May 2012)", "ne_10m_time_zones"),
    "ne_glaciers": ("Natural Earth 1:50m Glaciated areas", "ne_50m_glaciated_areas"),
    "ne_iceshelves": ("Natural Earth 1:10m Antarctic ice shelves", "ne_10m_antarctic_ice_shelves_polys"),
    "ne_bathy": ("Natural Earth 1:10m Bathymetry", "ne_10m_bathymetry_all"),
    "ne_hyp": ("Natural Earth 1:50m Cross-blended hypsometric tints with shaded relief and water", "HYP_50M_SR_W"),
    "ne_sr": ("Natural Earth 1:50m Shaded relief", "SR_50M"),
}

BORDER_NOTE = ("Borders and names follow Natural Earth's default (de facto) depiction. "
               "Red dashed lines mark disputed boundaries or lines of control; hatched areas are disputed or breakaway territories. "
               "Shown for reference only - not an endorsement of any claim.")


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def slugify(s):
    out = []
    for ch in s.lower():
        if ch.isalnum() and ch.isascii():
            out.append(ch)
        elif out and out[-1] != "-":
            out.append("-")
    return "".join(out).strip("-")


def fmt_pop(n):
    if not n or n <= 0:
        return None
    if n >= 1e9:
        return f"{n / 1e9:.2f} billion"
    if n >= 1e6:
        return f"{n / 1e6:.1f} million"
    if n >= 1e3:
        return f"{n / 1e3:.0f} thousand"
    return f"{int(n)}"


# ------------------------------------------------------------------ sources

class Sources:
    def __init__(self, root):
        self.root = Path(root)
        self._layers = {}
        self._hyp = None
        self._sr = None

    def layer(self, key):
        if key not in self._layers:
            stem = SOURCES[key][1]
            self._layers[key] = Layer(self.root / stem / f"{stem}.shp")
        return self._layers[key]

    def bathy_layers(self):
        d = self.root / "ne_10m_bathymetry_all"
        out = []
        for shp in sorted(d.glob("ne_10m_bathymetry_*.shp")):
            depth = int(shp.stem.rsplit("_", 1)[1])
            out.append((depth, Layer(shp)))
        return sorted(out, key=lambda t: t[0])

    def hyp(self):
        if self._hyp is None:
            self._hyp = Image.open(self.root / "HYP_50M_SR_W" / "HYP_50M_SR_W.tif").convert("RGB")
        return self._hyp

    def sr(self):
        if self._sr is None:
            self._sr = Image.open(self.root / "SR_50M" / "SR_50M.tif").convert("L")
        return self._sr

    def version(self, key):
        stem = SOURCES[key][1]
        d = self.root / stem
        if key == "ne_bathy":
            vs = list(d.glob("*.VERSION.txt"))
        else:
            vs = list(d.glob(f"{stem}.VERSION.txt")) or list(d.glob("*.VERSION.txt"))
        if vs:
            return vs[0].read_text(errors="replace").strip().splitlines()[0]
        return None


# --------------------------------------------------------------- labelling

class Labels:
    def __init__(self, w, h, top=0):
        self.rects = []
        self.w, self.h, self.top = w, h, top
        self.out = []

    def _fits(self, r):
        x0, y0, x1, y1 = r
        if x0 < 2 or y0 < self.top + 2 or x1 > self.w - 2 or y1 > self.h - 2:
            return False
        for a in self.rects:
            if not (x1 < a[0] or x0 > a[2] or y1 < a[1] or y0 > a[3]):
                return False
        return True

    def block(self, r):
        self.rects.append(r)

    def place(self, x, y, text, cls, size, anchor="middle", dy=0.35, spacing=0.0, upper=False,
              force=False, pad=2):
        t = text.upper() if upper else text
        w = len(t) * size * 0.58 + len(t) * spacing
        h = size * 1.15
        if anchor == "middle":
            x0 = x - w / 2
        elif anchor == "start":
            x0 = x
        else:
            x0 = x - w
        y0 = y + dy * size - size * 0.95
        r = (x0 - pad, y0 - pad, x0 + w + pad, y0 + h + pad)
        if not force and not self._fits(r):
            return False
        self.rects.append(r)
        self.out.append(f'<text class="{cls} hl" x="{x:.1f}" y="{y + dy * size:.1f}" text-anchor="{anchor}">{esc(text)}</text>')
        return True


# ---------------------------------------------------------------- the map

class MapBuild:
    def __init__(self, src, frame, title, subtitle, kind, variant, raster=None):
        self.src = src
        self.f = frame
        self.title, self.subtitle = title, subtitle
        self.kind, self.variant = kind, variant
        self.body = []        # SVG fragments in map-pixel space
        self.thumb_polys = []  # (fill, [pts]) for the PIL thumbnail
        self.labels = Labels(frame.width, frame.height)
        self.clip = (-2, -2, frame.width + 2, frame.height + 2)
        self.boxes = frame.geo_query_boxes()
        self.raster = raster
        self.sources_used = {"ne_admin0"}
        self.notes = []
        self.has_disputes = False
        kpp = frame.km_per_px()
        self.kpp = kpp
        self.tol = 0.45 if variant != "thumbless" else 0.6

    # -- geometry to pixel paths
    def _ring_px(self, ring, closed=True):
        proj = self.f.proj
        n = len(ring)
        if n > 40:
            lons = [p[0] for p in ring]
            lats = [p[1] for p in ring]
            rb = (min(lons), min(lats), max(lons), max(lats))
            if not bbox_hits(rb, self.boxes):
                return None
        step = max(1, n // 24)
        for i in range(0, n, step):
            if proj.far_side(*ring[i]):
                return None
        fwd = proj.fwd
        s, mx, my = self.f.scale, self.f.minx, self.f.maxy
        pts = []
        for lon, lat in ring:
            x, y = fwd(lon, lat)
            pts.append(((x - mx) * s, (my - y) * s))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0, y0, x1, y1 = self.clip
        if max(xs) < x0 or min(xs) > x1 or max(ys) < y0 or min(ys) > y1:
            return None
        inside = min(xs) >= x0 and max(xs) <= x1 and min(ys) >= y0 and max(ys) <= y1
        pts = simplify(pts, self.tol)
        if closed:
            if len(pts) < 3:
                return None
            if not inside:
                pts = clip_polygon(pts, x0, y0, x1, y1)
                if len(pts) < 3:
                    return None
            if ring_area(pts) < 0.25:
                return None
            return [pts]
        if len(pts) < 2:
            return None
        return clip_polyline(pts, x0, y0, x1, y1)

    @staticmethod
    def _d(rings, closed=True):
        out = []
        for pts in rings:
            seg = " ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
            out.append(f"M{seg}{'Z' if closed else ''}")
        return "".join(out)

    def poly_paths(self, geom):
        rings = []
        for ring in geom or []:
            r = self._ring_px(ring, True)
            if r:
                rings.extend(r)
        return rings

    def line_paths(self, geom):
        lines = []
        for part in geom or []:
            r = self._ring_px(part, False)
            if r:
                lines.extend(r)
        return lines

    def add_poly(self, geom, cls, fill=None, thumb_fill=None, extra=""):
        rings = self.poly_paths(geom)
        if not rings:
            return None
        fa = f' fill="{fill}"' if fill else ""
        self.body.append(f'<path class="{cls}"{fa}{extra} fill-rule="evenodd" d="{self._d(rings)}"/>')
        if thumb_fill:
            for r in rings:
                self.thumb_polys.append((thumb_fill, r))
        return rings

    def add_line(self, geom, cls, extra=""):
        lines = self.line_paths(geom)
        if lines:
            self.body.append(f'<path class="{cls}"{extra} d="{self._d(lines, False)}"/>')
        return lines

    # -- standard layers
    def countries(self, fill_fn, target_codes=(), outline_targets=True):
        L = self.src.layer("ne_admin0")
        tgt = []
        for i in L.where(bbox=None):
            if not bbox_hits(L.records[i][2], self.boxes):
                continue
            a = L.attrs[i]
            fill = fill_fn(a)
            geom = L.geometry(i)
            is_t = a["ADM0_A3"] in target_codes
            rings = self.add_poly(geom, "land tgt" if is_t else "land", fill=fill, thumb_fill=fill)
            if is_t and rings:
                tgt.append(rings)
        return tgt

    def lakes(self, max_rank):
        L = self.src.layer("ne_lakes")
        self.sources_used.add("ne_lakes")
        for i in L.where(lambda a: (a["scalerank"] or 99) <= max_rank):
            if bbox_hits(L.records[i][2], self.boxes):
                self.add_poly(L.geometry(i), "lake", thumb_fill=LAKE)

    def rivers(self, max_rank):
        L = self.src.layer("ne_rivers")
        self.sources_used.add("ne_rivers")
        for i in L.where(lambda a: (a["scalerank"] or 99) <= max_rank and a["featurecla"] != "Lake Centerline"):
            if bbox_hits(L.records[i][2], self.boxes):
                r = L.attrs[i]["scalerank"] or 9
                w = max(0.5, 1.6 - 0.12 * r)
                self.add_line(L.geometry(i), "river", extra=f' stroke-width="{w:.2f}"')

    def admin1_lines(self, codes, cls="adm1"):
        if not codes:
            return
        L = self.src.layer("ne_admin1_lines")
        self.sources_used.add("ne_admin1_lines")
        for i in L.where(lambda a: a["ADM0_A3"] in codes):
            if bbox_hits(L.records[i][2], self.boxes):
                self.add_line(L.geometry(i), cls)

    def boundaries(self):
        L = self.src.layer("ne_boundaries")
        self.sources_used.add("ne_boundaries")
        groups = {"b0": [], "bdisp": [], "bloc": [], "bindef": []}
        for i in L.where():
            if not bbox_hits(L.records[i][2], self.boxes):
                continue
            fc = L.attrs[i]["FEATURECLA"] or ""
            if fc.startswith("Disputed") or fc == "Unrecognized":
                cls = "bdisp"
            elif fc.startswith("Line of control"):
                cls = "bloc"
            elif fc.startswith("Indefinite") or fc.startswith("Indeterminant") or fc in ("Lease limit", "Overlay limit"):
                cls = "bindef"
            else:
                cls = "b0"
            lines = self.line_paths(L.geometry(i))
            if lines:
                groups[cls].extend(lines)
                if cls in ("bdisp", "bloc"):
                    self.has_disputes = True
        for cls, lines in groups.items():
            if lines:
                self.body.append(f'<path class="{cls}" d="{self._d(lines, False)}"/>')

    def disputed_areas(self):
        L = self.src.layer("ne_disputed")
        self.sources_used.add("ne_disputed")
        for i in L.where():
            if bbox_hits(L.records[i][2], self.boxes):
                if self.add_poly(L.geometry(i), "disp"):
                    self.has_disputes = True

    def graticule(self, step=None, label=True):
        if step is None:
            w_deg = self.f.width * self.kpp / 111.0
            step = nice_interval(w_deg)
        segs = []
        labels = []
        x0, y0, x1, y1 = self.clip
        for kind, val, pts in graticule_lines(self.f, step):
            for part in clip_polyline(pts, x0, y0, x1, y1):
                segs.append(part)
                if label:
                    a = part[0]
                    b = part[-1]
                    if kind == "lon":
                        for p in (a, b):
                            if p[1] >= self.f.height - 3:
                                labels.append((p[0], self.f.height - 9, fmt_lon(val), "middle"))
                    else:
                        for p in (a, b):
                            if p[0] <= 3:
                                labels.append((4, p[1] - 3, fmt_lat(val), "start"))
        if segs:
            self.body.append(f'<path class="grat" d="{self._d(segs, False)}"/>')
        for x, y, t, anc in labels:
            self.labels.place(x, y, t, "gratl", 10, anchor=anc, dy=0)

    def cities(self, max_rank, prefer_codes=(), limit=60, capitals_only=False):
        L = self.src.layer("ne_places")
        self.sources_used.add("ne_places")
        cands = []
        for i in L.where(lambda a: (a["scalerank"] or 99) <= max_rank):
            a = L.attrs[i]
            lon, lat = a["longitude"], a["latitude"]
            if self.f.proj.far_side(lon, lat):
                continue
            x, y = self.f.lonlat_to_px(lon, lat)
            if not (6 <= x <= self.f.width - 6 and 6 <= y <= self.f.height - 6):
                continue
            cap = (a["adm0cap"] or 0) >= 1
            if capitals_only and not cap:
                continue
            home = a["adm0_a3"] in prefer_codes
            pri = (0 if cap else 1, 0 if home else 1, a["scalerank"] or 9, -(a["pop_max"] or 0))
            cands.append((pri, x, y, a["name"] or a["nameascii"], cap))
        cands.sort()
        placed = 0
        dots = []
        for _pri, x, y, name, cap in cands:
            if placed >= limit:
                break
            r = (x - 3, y - 3, x + 3, y + 3)
            if not self.labels._fits(r):
                continue
            size = 12 if cap else 11
            ok = (self.labels.place(x + 5, y, name, "cap" if cap else "city", size, anchor="start")
                  or self.labels.place(x - 5, y, name, "cap" if cap else "city", size, anchor="end")
                  or self.labels.place(x, y - 9, name, "cap" if cap else "city", size))
            if not ok:
                continue
            self.labels.block(r)
            if cap:
                dots.append(f'<rect class="capdot" x="{x - 3.5:.1f}" y="{y - 3.5:.1f}" width="7" height="7"/>')
            else:
                dots.append(f'<circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="2.6"/>')
            placed += 1
        self.body.append("".join(dots))

    def country_labels(self, codes_big=(), skip=(), size_min_px=26, upper=True):
        L = self.src.layer("ne_admin0")
        items = []
        for i in L.where():
            a = L.attrs[i]
            if a["ADM0_A3"] in skip:
                continue
            lon, lat = a["LABEL_X"], a["LABEL_Y"]
            if lon is None or self.f.proj.far_side(lon, lat):
                continue
            x, y = self.f.lonlat_to_px(lon, lat)
            if not (0 <= x <= self.f.width and 0 <= y <= self.f.height):
                continue
            rb = L.records[i][2]
            # rough on-map size in px from the geographic bbox at this scale
            span_km = max((rb[2] - rb[0]) * 111 * math.cos(math.radians(lat)), (rb[3] - rb[1]) * 111)
            big = a["ADM0_A3"] in codes_big
            items.append((0 if big else 1, a["LABELRANK"] or 9, x, y, a["NAME"], big, span_km / self.kpp))
        items.sort()
        for _b, _r, x, y, name, big, span_px in items:
            if big:
                self.labels.place(x, y, name, "ctryT", 17, upper=True, spacing=2.5)
            elif span_px >= size_min_px:
                self.labels.place(x, y, name, "ctry", 12, upper=upper, spacing=1.5)

    def admin1_labels(self, codes, names_only=None, size=10, cls="adm1l", min_area_px=900):
        L = self.src.layer("ne_admin1")
        for i in L.where(lambda a: a["adm0_a3"] in codes):
            a = L.attrs[i]
            if names_only is not None and a["name"] not in names_only:
                continue
            lon, lat = a["longitude"], a["latitude"]
            if lon is None or self.f.proj.far_side(lon, lat):
                continue
            rb = L.records[i][2]
            w = (rb[2] - rb[0]) * 111 * math.cos(math.radians(lat)) / self.kpp
            h = (rb[3] - rb[1]) * 111 / self.kpp
            if w * h < min_area_px:
                continue
            x, y = self.f.lonlat_to_px(lon, lat)
            self.labels.place(x, y, a["name"], cls, size)

    def marine_labels(self, max_rank):
        L = self.src.layer("ne_marine")
        self.sources_used.add("ne_marine")
        items = []
        for i in L.where(lambda a: (a["scalerank"] or 99) <= max_rank):
            if not bbox_hits(L.records[i][2], self.boxes):
                continue
            geom = L.geometry(i)
            best = max(geom, key=len) if geom else None
            if not best:
                continue
            lon = sum(p[0] for p in best) / len(best)
            lat = sum(p[1] for p in best) / len(best)
            if self.f.proj.far_side(lon, lat):
                continue
            x, y = self.f.lonlat_to_px(lon, lat)
            a = L.attrs[i]
            items.append((a["scalerank"] or 9, x, y, a["name"], a["featurecla"]))
        items.sort()
        for _r, x, y, name, fc in items:
            if name:
                size = 13 if fc == "ocean" else 11
                self.labels.place(x, y, name, "sea", size, upper=(fc == "ocean"), spacing=1)

    def physical_labels(self, max_rank, classes=("Range/mtn", "Desert", "Plateau", "Plain", "Basin", "Peninsula", "Pen/cape", "Geoarea", "Tundra", "Delta", "Wetlands", "Lowland", "Valley")):
        L = self.src.layer("ne_regions")
        self.sources_used.add("ne_regions")
        items = []
        for i in L.where(lambda a: (a["SCALERANK"] or 99) <= max_rank and a["FEATURECLA"] in classes):
            if not bbox_hits(L.records[i][2], self.boxes):
                continue
            rb = L.records[i][2]
            lon, lat = (rb[0] + rb[2]) / 2, (rb[1] + rb[3]) / 2
            if self.f.proj.far_side(lon, lat):
                continue
            x, y = self.f.lonlat_to_px(lon, lat)
            a = L.attrs[i]
            items.append((a["SCALERANK"] or 9, x, y, a["NAME"]))
        items.sort()
        for _r, x, y, name in items:
            if name:
                self.labels.place(x, y, name, "phys", 10.5, upper=True, spacing=1)

    def peaks(self, max_rank, limit=25):
        L = self.src.layer("ne_peaks")
        self.sources_used.add("ne_peaks")
        items = []
        for i in L.where(lambda a: (a["scalerank"] or 99) <= max_rank and a["featurecla"] in ("mountain", "spot elevation", "depression")):
            a = L.attrs[i]
            lon, lat = a["long_x"], a["lat_y"]
            if lon is None or self.f.proj.far_side(lon, lat):
                continue
            x, y = self.f.lonlat_to_px(lon, lat)
            if not (8 <= x <= self.f.width - 8 and 8 <= y <= self.f.height - 8):
                continue
            items.append((a["scalerank"] or 9, -(a["elevation"] or 0), x, y, a["name"], a["elevation"], a["featurecla"]))
        items.sort()
        n = 0
        marks = []
        for _r, _e, x, y, name, elev, fc in items:
            if n >= limit or not name:
                break
            t = f"{name} {int(elev):,} m" if elev is not None else name
            if self.labels.place(x + 6, y, t, "peak", 10, anchor="start"):
                tri = "▼" if fc == "depression" else "▲"
                marks.append(f'<text class="peak" x="{x:.1f}" y="{y + 3.5:.1f}" text-anchor="middle">{tri}</text>')
                n += 1
        self.body.extend(marks)

    # -- raster base for physical sheets
    def relief(self, which="hyp"):
        img = self.src.hyp() if which == "hyp" else self.src.sr()
        self.sources_used.add("ne_hyp" if which == "hyp" else "ne_sr")
        W, H = img.size
        ppd = W / 360.0
        f = self.f
        # Output raster size: roughly 2.2x the source resolution, capped.
        lon_span = (f.width * self.kpp) / (111.0 * max(0.2, math.cos(math.radians(self._centre_lat()))))
        rw = int(max(520, min(1600, lon_span * ppd * 2.2)))
        rh = max(1, int(round(rw * f.height / f.width)))
        sx = f.width / rw
        polar = len(self.boxes) == 1 and self.boxes[0][0] == -180 and self.boxes[0][2] == 180 and isinstance(f.proj, LAEA)
        if isinstance(f.proj, Equirect):
            rw, rh = f.width, f.height  # world sheets: full width
            out = img.resize((rw, rh), Image.LANCZOS)
        elif polar:
            out = self._relief_per_pixel(img, rw, rh, sx, ppd)
        else:
            out = self._relief_mesh(img, rw, rh, sx, ppd)
        self.raster = out
        return out

    def _centre_lat(self):
        return getattr(self.f.proj, "lat0", 0.0)

    def _relief_per_pixel(self, img, rw, rh, sx, ppd):
        W, H = img.size
        small = img
        if rw * rh < 1:
            return None
        px = img.load()
        mode_l = img.mode == "L"
        data = []
        f = self.f
        for j in range(rh):
            Y = (j + 0.5) * sx
            for i in range(rw):
                lon, lat = f.px_to_lonlat((i + 0.5) * sx, Y)
                u = int((lon + 180.0) * ppd) % W
                v = min(H - 1, max(0, int((90.0 - lat) * ppd)))
                data.append(px[u, v])
        out = Image.new(small.mode, (rw, rh))
        out.putdata(data)
        return out.convert("RGB") if not mode_l else out

    def _relief_mesh(self, img, rw, rh, sx, ppd):
        W, H = img.size
        f = self.f
        lon0 = getattr(f.proj, "lon0", 0.0)
        n = 20
        verts = {}
        for gj in range(n + 1):
            for gi in range(n + 1):
                X, Y = f.width * gi / n, f.height * gj / n
                lon, lat = f.px_to_lonlat(X, Y)
                lon = ((lon - lon0 + 540.0) % 360.0) - 180.0 + lon0
                verts[(gi, gj)] = (lon, lat)
        lons = [v[0] for v in verts.values()]
        lats = [v[1] for v in verts.values()]
        west, east = min(lons) - 1, max(lons) + 1
        south, north = max(-90, min(lats) - 1), min(90, max(lats) + 1)
        cx0 = int(math.floor((west + 180.0) * ppd))
        cx1 = int(math.ceil((east + 180.0) * ppd))
        cy0 = max(0, int(math.floor((90.0 - north) * ppd)))
        cy1 = min(H, int(math.ceil((90.0 - south) * ppd)))
        cw, ch = cx1 - cx0, cy1 - cy0
        crop = Image.new(img.mode, (cw, ch))
        x = cx0
        while x < cx1:
            sxp = x % W
            take = min(W - sxp, cx1 - x)
            crop.paste(img.crop((sxp, cy0, sxp + take, cy1)), (x - cx0, 0))
            x += take

        def src_xy(lon, lat):
            return ((lon + 180.0) * ppd - cx0, (90.0 - lat) * ppd - cy0)

        mesh = []
        for gj in range(n):
            for gi in range(n):
                b = (int(round(rw * gi / n)), int(round(rh * gj / n)),
                     int(round(rw * (gi + 1) / n)), int(round(rh * (gj + 1) / n)))
                ul = src_xy(*verts[(gi, gj)])
                ll = src_xy(*verts[(gi, gj + 1)])
                lr = src_xy(*verts[(gi + 1, gj + 1)])
                ur = src_xy(*verts[(gi + 1, gj)])
                mesh.append((b, ul + ll + lr + ur))
        out = crop.transform((rw, rh), Image.MESH, mesh, Image.BILINEAR)
        return out.convert("RGB") if out.mode != "L" else out

    # -- decorations
    def scale_bar(self):
        if isinstance(self.f.proj, Equirect):
            return
        target_px = 150
        km = target_px * self.kpp
        mag = 10 ** math.floor(math.log10(km))
        for m in (1, 2, 2.5, 5, 10):
            if m * mag >= km * 0.6:
                nice = m * mag
                break
        px = nice / self.kpp
        mi = nice * 0.621371
        x, y = 14, self.f.height - 30
        self.labels.block((x - 6, y - 22, x + px + 70, y + 20))
        self.body.append(
            f'<g><rect class="panel" x="{x - 6}" y="{y - 20}" width="{px + 64:.1f}" height="34" rx="3"/>'
            f'<rect class="sbar" x="{x}" y="{y}" width="{px / 2:.1f}" height="5"/>'
            f'<rect class="sbarw" x="{x + px / 2:.1f}" y="{y}" width="{px / 2:.1f}" height="5"/>'
            f'<text class="small" x="{x}" y="{y - 5}">0</text>'
            f'<text class="small" x="{x + px:.1f}" y="{y - 5}" text-anchor="middle">{nice:g} km</text>'
            f'<text class="small" x="{x + px + 8:.1f}" y="{y + 6}">≈{mi:.0f} mi</text>'
            f'<text class="small" x="{x}" y="{y + 16}">Scale true near the map centre</text></g>')

    def locator(self, world_land_path):
        if isinstance(self.f.proj, Equirect):
            return
        lw, lh = 200, 100
        x0, y0 = self.f.width - lw - 12, self.f.height - lh - 12
        self.labels.block((x0 - 4, y0 - 4, x0 + lw + 4, y0 + lh + 4))
        boxes = self.boxes
        rects = []
        for b in boxes:
            bx0 = (b[0] + 180) / 360 * lw
            bx1 = (b[2] + 180) / 360 * lw
            by0 = (90 - b[3]) / 180 * lh
            by1 = (90 - b[1]) / 180 * lh
            rects.append(f'<rect class="loc-box" x="{bx0:.1f}" y="{by0:.1f}" width="{max(2.5, bx1 - bx0):.1f}" height="{max(2.5, by1 - by0):.1f}"/>')
        self.body.append(
            f'<g transform="translate({x0},{y0})"><rect class="panel" x="-3" y="-3" width="{lw + 6}" height="{lh + 6}" rx="3"/>'
            f'<rect x="0" y="0" width="{lw}" height="{lh}" fill="{OCEAN}"/>'
            f'<path class="loc-land" d="{world_land_path}"/>{"".join(rects)}</g>')

    # -- output
    def svg(self, footer_lines, insets_svg="", insets_h=0, legend=""):
        f = self.f
        W = f.width
        H = HEADER_H + f.height + insets_h + FOOTER_H
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{esc(self.title)} - {esc(self.subtitle)}">',
               f"<title>{esc(self.title)} - {esc(self.subtitle)}</title>",
               f"<style>{STYLE}</style>",
               '<defs><pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
               '<rect width="7" height="7" fill="#b0413e" fill-opacity=".08"/><line x1="0" y1="0" x2="0" y2="7" stroke="#b0413e" stroke-width="1.6" stroke-opacity=".55"/></pattern>'
               f'<clipPath id="mapclip"><rect x="0" y="0" width="{W}" height="{f.height}"/></clipPath></defs>',
               f'<rect class="hdr" x="0" y="0" width="{W}" height="{H}"/>',
               f'<text class="title" x="16" y="32">{esc(self.title)}</text>',
               f'<text class="sub" x="16" y="52">{esc(self.subtitle)}</text>',
               f'<g transform="translate(0,{HEADER_H})"><g clip-path="url(#mapclip)">',
               f'<rect class="ocean" x="0" y="0" width="{W}" height="{f.height}"/>']
        if self.raster is not None:
            buf = io.BytesIO()
            self.raster.save(buf, "JPEG", quality=80, optimize=True, progressive=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            out.append(f'<image x="0" y="0" width="{W}" height="{f.height}" preserveAspectRatio="none" href="data:image/jpeg;base64,{b64}"/>')
        out.extend(self.body)
        out.extend(self.labels.out)
        out.append(f'</g><rect class="frame" x="0.6" y="0.6" width="{W - 1.2}" height="{f.height - 1.2}"/>{legend}</g>')
        if insets_svg:
            out.append(f'<g transform="translate(0,{HEADER_H + f.height})">{insets_svg}</g>')
        fy = HEADER_H + f.height + insets_h + 16
        for k, line in enumerate(footer_lines):
            out.append(f'<text class="foot" x="16" y="{fy + 14 * k}">{esc(line)}</text>')
        out.append("</svg>")
        return "".join(out), H

    def thumbnail(self, total_h):
        f = self.f
        tw = THUMB_W
        s = tw / f.width
        th = max(1, int(round(f.height * s)))
        if self.raster is not None:
            im = self.raster.convert("RGB").resize((tw, th), Image.LANCZOS)
            dr = ImageDraw.Draw(im)
            for fill, pts in self.thumb_polys:
                if fill == "outline":
                    dr.line([(x * s, y * s) for x, y in pts] + [(pts[0][0] * s, pts[0][1] * s)], fill=(176, 65, 62), width=2)
            return im
        k = 2
        im = Image.new("RGB", (tw * k, th * k), OCEAN)
        dr = ImageDraw.Draw(im)
        for fill, pts in self.thumb_polys:
            if fill == "outline" or len(pts) < 3:
                continue
            dr.polygon([(x * s * k, y * s * k) for x, y in pts], fill=fill)
        return im.resize((tw, th), Image.LANCZOS)


# ----------------------------------------------------------- the generator

class Atlas:
    def __init__(self, src_root, out_root, resume=False):
        self.src = Sources(src_root)
        self.out = Path(out_root)
        self.catalog = {}
        self.resume = resume
        cat = self.out / "catalog.json"
        if resume and cat.exists():
            try:
                for e in json.loads(cat.read_text())["maps"]:
                    self.catalog[e["id"]] = e
            except (ValueError, KeyError):
                self.catalog = {}
        self.today = dt.date.today().isoformat()
        self._world_land = None
        self._a0 = None
        self.count_new = 0

    # -- shared data
    def a0(self):
        if self._a0 is None:
            L = self.src.layer("ne_admin0")
            self._a0 = {a["ADM0_A3"]: (i, a) for i, a in enumerate(L.attrs)}
        return self._a0

    def world_land_path(self):
        if self._world_land is None:
            L = self.src.layer("ne_land")
            lw, lh = 200, 100
            parts = []
            for i in range(len(L)):
                for ring in L.geometry(i) or []:
                    pts = [((lon + 180) / 360 * lw, (90 - lat) / 180 * lh) for lon, lat in ring]
                    pts = simplify(pts, 0.7)
                    if len(pts) >= 3 and ring_area(pts) >= 0.6:
                        parts.append("M" + " ".join(f"{x:.1f} {y:.1f}" for x, y in pts) + "Z")
            self._world_land = "".join(parts)
        return self._world_land

    def capital_of(self, a3):
        L = self.src.layer("ne_places")
        best = None
        for i in L.where(lambda a: a["adm0_a3"] == a3 and (a["adm0cap"] or 0) >= 1):
            a = L.attrs[i]
            if best is None or (a["featurecla"] == "Admin-0 capital" and best["featurecla"] != "Admin-0 capital"):
                best = a
        return best["name"] if best else None

    # -- frames
    def frame_from_box(self, box, centre=None, width=1600, max_aspect=1.45):
        w, s, e, n = box
        if centre is None:
            centre = ((s + n) / 2, (w + e) / 2)
        lat0, lon0 = centre
        lon0 = ((lon0 + 540) % 360) - 180
        proj = LAEA(lat0, lon0)
        xs, ys = [], []
        steps = 24
        for k in range(steps + 1):
            lon = w + (e - w) * k / steps
            for lat in (s, n):
                if abs(lat) < 89.999:
                    x, y = proj.fwd(lon, lat)
                    xs.append(x)
                    ys.append(y)
            lat = s + (n - s) * k / steps
            for lon2 in (w, e):
                x, y = proj.fwd(lon2, lat)
                xs.append(x)
                ys.append(y)
        if abs(lat0) == 90:
            xs.append(0.0)
            ys.append(0.0)
        b = (min(xs), min(ys), max(xs), max(ys))
        return Frame(proj, b, width, max_aspect=max_aspect)

    def main_clusters(self, geom, anchor):
        """Split a feature's polygons into the main cluster (around the
        anchor lon/lat) and distant clusters - for frames and insets."""
        polys = []
        for ring_idx, ring in enumerate(geom):
            lons = [p[0] for p in ring]
            lats = [p[1] for p in ring]
            bb = (min(lons), min(lats), max(lons), max(lats))
            area = (bb[2] - bb[0]) * (bb[3] - bb[1]) * max(0.05, math.cos(math.radians((bb[1] + bb[3]) / 2)))
            polys.append((ring_idx, bb, area))
        if not polys:
            return [], []
        ax, ay = anchor
        # main = polygon whose bbox contains the anchor, else the largest
        main = None
        for p in polys:
            bb = p[1]
            if bb[0] <= ax <= bb[2] and bb[1] <= ay <= bb[3]:
                if main is None or p[2] > main[2]:
                    main = p
        if main is None:
            main = max(polys, key=lambda p: p[2])
        mb = main[1]
        mspan = max(mb[2] - mb[0], mb[3] - mb[1])
        reach = max(6.0, 0.6 * mspan)
        cx, cy = (mb[0] + mb[2]) / 2, (mb[1] + mb[3]) / 2
        inside, far = [], []
        for p in polys:
            bb = p[1]
            px_, py_ = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
            dlon = abs(((px_ - cx + 540) % 360) - 180)
            d = math.hypot(dlon * math.cos(math.radians((py_ + cy) / 2)), py_ - cy)
            (inside if d <= reach else far).append(p)
        return inside, far

    def box_of(self, geom, idxs):
        lons, lats = [], []
        ref = None
        for p in idxs:
            for lon, lat in geom[p[0]]:
                if ref is None:
                    ref = lon
                lons.append(((lon - ref + 540) % 360) - 180 + ref)
                lats.append(lat)
        return (min(lons), min(lats), max(lons), max(lats))

    # -- writing
    def write(self, kind, slug, mb, meta, svg_text, total_h):
        fdir = self.out / "files" / kind
        tdir = self.out / "thumbs" / kind
        fdir.mkdir(parents=True, exist_ok=True)
        tdir.mkdir(parents=True, exist_ok=True)
        fpath = fdir / f"{slug}.svg"
        tpath = tdir / f"{slug}.jpg"
        tmp = fpath.with_suffix(".svg.tmp")
        tmp.write_text(svg_text, encoding="utf-8")
        os.replace(tmp, fpath)
        th = mb.thumbnail(total_h)
        th.save(tpath, "JPEG", quality=78, optimize=True, progressive=True)
        meta.update({
            "file": f"{kind}/{slug}.svg",
            "thumb": f"{kind}/{slug}.jpg",
            "width": mb.f.width,
            "height": total_h,
            "bytes": fpath.stat().st_size,
            "thumb_bytes": tpath.stat().st_size,
            "projection": mb.f.proj.describe(),
            "sources": sorted(mb.sources_used),
            "license": "Public domain (Natural Earth). Map design: PirateBox, released into the public domain.",
            "generated": self.today,
            "generator": f"tools/atlas/build_atlas.py {GENERATOR_VERSION}",
            "disputed": bool(mb.has_disputes),
        })
        if mb.has_disputes:
            meta.setdefault("notes", []).append(BORDER_NOTE)
        self.catalog[meta["id"]] = meta
        self.count_new += 1
        if self.count_new % 10 == 0:
            self.save_catalog()

    def skip(self, map_id):
        if not self.resume:
            return False
        e = self.catalog.get(map_id)
        return bool(e) and (self.out / "files" / e["file"]).exists()

    def save_catalog(self):
        maps = sorted(self.catalog.values(), key=lambda e: (e["kind_order"], e.get("group", ""), e["title"]))
        doc = {
            "schema_version": 1,
            "generated": self.today,
            "generator": f"tools/atlas/build_atlas.py {GENERATOR_VERSION}",
            "count": len(maps),
            "total_bytes": sum(e["bytes"] + e["thumb_bytes"] for e in maps),
            "sources": {k: {"name": v[0], "layer": v[1], "version": self.src.version(k)} for k, v in SOURCES.items()},
            "border_policy": BORDER_NOTE,
            "maps": maps,
        }
        p = self.out / "catalog.json"
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, p)

    def footer(self, mb, extra=None):
        lines = [
            f"Data: Made with Natural Earth (public domain), naturalearthdata.com. Projection: {mb.f.proj.describe()}. Generated {self.today} by PirateBox (offline atlas).",
        ]
        if mb.has_disputes:
            lines.append("Borders: Natural Earth de facto depiction; red dashed = disputed boundary / line of control; hatched = disputed area. Reference only.")
        elif extra:
            lines.append(extra)
        else:
            lines.append("Borders follow Natural Earth's de facto depiction. For general reference only - not for navigation.")
        return lines

    # -- standard reference sheet (shared by region/country/subnational)
    def reference_sheet(self, frame, title, subtitle, kind, variant, target_codes, fill_fn,
                        city_codes=(), admin1_codes=(), admin1_label_codes=(), target_geoms=None,
                        big_label_codes=(), skip_label_codes=(), admin1_highlight=None, admin1_names=None):
        mb = MapBuild(self.src, frame, title, subtitle, kind, variant)
        kpp = mb.kpp
        physical = variant == "physical"
        if physical:
            mb.relief("hyp")
            # light country outlines over the relief
            L = self.src.layer("ne_admin0")
            for code in target_codes:
                if code in self.a0():
                    i, _a = self.a0()[code]
                    for r in mb.poly_paths(L.geometry(i)):
                        mb.thumb_polys.append(("outline", r))
        else:
            mb.countries(fill_fn, target_codes=target_codes)
            if admin1_highlight:
                self._admin1_fill(mb, admin1_highlight)
            mb.lakes(self._rank(kpp, (0.6, 10), (1.5, 8), (4, 6), (9, 4), (99, 2)))
        mb.rivers(self._rank(kpp, (0.6, 10), (1.5, 8), (4, 6), (9, 4), (99, 2)))
        if physical:
            mb.lakes(self._rank(kpp, (1.5, 6), (4, 4), (99, 1)))
        mb.disputed_areas()
        mb.admin1_lines(admin1_codes, "adm1")
        mb.boundaries()
        mb.graticule()
        mb.scale_bar()
        mb.locator(self.world_land_path())
        if physical:
            mb.peaks(self._rank(kpp, (1, 10), (3, 8), (8, 6), (99, 4)), limit=18)
            mb.physical_labels(self._rank(kpp, (1.5, 8), (4, 6), (9, 4), (99, 3)))
        mb.country_labels(codes_big=big_label_codes, skip=skip_label_codes)
        mb.cities(self._rank(kpp, (0.6, 10), (1.5, 8), (3, 7), (6, 6), (12, 4), (99, 2)),
                  prefer_codes=city_codes, limit=45 if physical else 60)
        if admin1_label_codes:
            mb.admin1_labels(admin1_label_codes, names_only=admin1_names)
        mb.marine_labels(self._rank(kpp, (1.5, 8), (4, 6), (9, 4), (99, 2)))
        return mb

    def _admin1_fill(self, mb, highlight):
        """highlight: dict (adm0_a3, name) -> fill colour"""
        L = self.src.layer("ne_admin1")
        mb.sources_used.add("ne_admin1")
        codes = {k[0] for k in highlight}
        for i in L.where(lambda a: a["adm0_a3"] in codes):
            a = L.attrs[i]
            fill = highlight.get((a["adm0_a3"], a["name"]))
            if fill and bbox_hits(L.records[i][2], mb.boxes):
                mb.add_poly(L.geometry(i), "land tgt", fill=fill, thumb_fill=fill)

    @staticmethod
    def _rank(kpp, *pairs):
        for lim, val in pairs:
            if kpp <= lim:
                return val
        return pairs[-1][1]

    @staticmethod
    def mapcolor(a, dim=False):
        c = a.get("MAPCOLOR7") or 1
        return MAPCOLORS[(int(c) - 1) % 7]

    @staticmethod
    def has_relief(box):
        # Physical sheet only if the land itself spans >= ~75 px of the
        # 1:50m relief raster (30 px per degree), i.e. ~2.5 degrees.
        w, s, e, n = box
        mid = math.cos(math.radians((s + n) / 2))
        return max((e - w) * mid, n - s) * 30 >= 75

    # ======================================================== world maps
    def world(self):
        W = 2400
        mk = lambda: Frame(Equirect(0.0), (-math.pi, -math.pi / 2, math.pi, math.pi / 2), W, min_aspect=0.45)
        items = [
            ("world-political", "World - Political", "Countries and territories, capitals", "political"),
            ("world-physical", "World - Physical", "Relief, land cover tints, mountain ranges, deserts and oceans", "physical"),
            ("world-terrain", "World - Shaded relief", "Terrain shading only - mountains, plateaus and ocean floor", "terrain"),
            ("world-oceans", "World - Oceans and seas", "Ocean depth bands and named seas, gulfs and straits", "oceans"),
            ("world-time-zones", "World - Time zones", "Standard-time offsets from UTC (no daylight saving)", "timezones"),
            ("world-latitude-longitude", "World - Latitude and longitude", "Graticule, Equator, Tropics, polar circles and the Prime Meridian", "graticule"),
            ("world-continents", "World - Continents", "Countries grouped by continent", "continents"),
            ("world-regions", "World - Regions", "UN geoscheme subregions", "subregions"),
            ("world-rivers-lakes", "World - Rivers and lakes", "Major rivers and lakes", "hydro"),
            ("world-landforms", "World - Landforms", "Mountain ranges, deserts, plateaus, plains and basins", "landforms"),
            ("world-capitals", "World - Capital cities", "National capitals", "capitals"),
        ]
        for mid, title, sub, var in items:
            if self.skip(mid):
                continue
            t0 = time.time()
            f = mk()
            mb = MapBuild(self.src, f, title, sub, "world", var)
            mb.tol = 0.6
            getattr(self, f"_world_{var}")(mb)
            mb.graticule(step=30 if var != "graticule" else 15, label=(var != "graticule"))
            if var == "graticule":
                self._world_graticule_specials(mb)
            svg, H = mb.svg(self.footer(mb, extra="Equirectangular projection: areas and shapes are distorted toward the poles. Reference only - not for navigation."))
            meta = {"id": mid, "title": title, "subtitle": sub, "kind": "world", "kind_order": 0,
                    "variant": var, "group": "World", "region": "World",
                    "description": self._world_desc(var),
                    "keywords": ["world", "global", "earth", var]}
            self.write("world", mid, mb, meta, svg, H)
            print(f"  {mid}: {time.time() - t0:.1f}s", flush=True)

    def _world_desc(self, var):
        return {
            "political": "Every country and territory in Natural Earth's admin-0 layer, coloured so neighbours differ, with national capitals.",
            "physical": "Natural Earth's cross-blended hypsometric tints with shaded relief: green lowlands, brown and white highlands, plus named mountain ranges, deserts and oceans.",
            "terrain": "Grey shaded relief of land and sea floor, without political colouring - good for reading landforms at a glance.",
            "oceans": "Ocean depth in bands from the continental shelf (0-200 m) to the deepest trenches (below 10,000 m), with the names of oceans, seas, gulfs and straits.",
            "timezones": "Standard-time zones (offset from UTC, no daylight saving). Natural Earth v4 time zones, derived from the CIA World Factbook map of May 2012 - some countries have changed their zones since; check before relying on it.",
            "graticule": "Latitude and longitude every 15 degrees, with the Equator, Tropics of Cancer and Capricorn, Arctic and Antarctic Circles, Prime Meridian and the 180th meridian highlighted.",
            "continents": "Countries coloured by the continent Natural Earth assigns them to.",
            "subregions": "Countries coloured by United Nations geoscheme subregion (e.g. Western Africa, South-Eastern Asia).",
            "hydro": "The world's principal rivers and lakes (Natural Earth 1:10m, larger features only at this scale).",
            "landforms": "Named mountain ranges, deserts, plateaus, plains, basins and other physical regions from Natural Earth's physical labels layer.",
            "capitals": "National capitals and their countries.",
        }[var]

    def _world_political(self, mb):
        mb.countries(self.mapcolor)
        mb.lakes(2)
        mb.disputed_areas()
        mb.boundaries()
        mb.country_labels(size_min_px=40)
        mb.cities(1, capitals_only=True, limit=120)
        mb.marine_labels(1)

    def _world_physical(self, mb):
        mb.relief("hyp")
        mb.rivers(3)
        mb.physical_labels(3, classes=("Range/mtn", "Desert", "Plateau", "Basin", "Plain", "Tundra"))
        mb.peaks(1, limit=12)
        mb.marine_labels(2)

    def _world_terrain(self, mb):
        mb.relief("sr")
        mb.physical_labels(2, classes=("Range/mtn", "Plateau", "Desert", "Basin"))
        mb.marine_labels(1)

    def _world_oceans(self, mb):
        mb.sources_used.add("ne_bathy")
        mb.tol = 1.1  # depth bands are broad; keeps the file ~1 MB
        colors = {0: "#c9dff0", 200: "#b6d2ea", 1000: "#a3c4e2", 2000: "#8fb6d9", 3000: "#7ba7cf",
                  4000: "#6898c4", 5000: "#5689b8", 6000: "#467aab", 7000: "#386b9d", 8000: "#2c5d8f",
                  9000: "#224f80", 10000: "#1a4271"}
        for depth, L in self.src.bathy_layers():
            fill = colors.get(depth, "#5689b8")
            for i in range(len(L)):
                mb.add_poly(L.geometry(i), "x", fill=fill, thumb_fill=fill, extra=' stroke="none"')
        L = self.src.layer("ne_land")
        mb.sources_used.add("ne_land")
        for i in range(len(L)):
            mb.add_poly(L.geometry(i), "land", thumb_fill=NEUTRAL_LAND)
        mb.marine_labels(4)
        leg = []
        x, y = 16, mb.f.height - 40
        mb.labels.block((x - 6, y - 26, x + 12 * 62 + 10, y + 26))
        leg.append(f'<rect class="panel" x="{x - 6}" y="{y - 22}" width="{12 * 62 + 12}" height="46" rx="3"/>')
        leg.append(f'<text class="small" x="{x}" y="{y - 8}">Depth below sea level (metres)</text>')
        for k, (d, c) in enumerate(sorted(colors.items())):
            leg.append(f'<rect x="{x + 62 * k}" y="{y}" width="60" height="10" fill="{c}"/>'
                       f'<text class="small" x="{x + 62 * k}" y="{y + 21}">{d:,}+</text>')
        mb.body.append("".join(leg))

    def _world_timezones(self, mb):
        L = self.src.layer("ne_tz")
        mb.sources_used.add("ne_tz")
        pal = ["#f2d7a6", "#cfe3b4", "#f4c2b3", "#bcd4ee", "#e8c5df", "#bfe3dc", "#f0e0b8", "#d7cbe9"]
        labs = []
        for i in range(len(L)):
            a = L.attrs[i]
            fill = pal[((a["map_color8"] or 1) - 1) % 8]
            rings = mb.add_poly(L.geometry(i), "x", fill=fill, thumb_fill=fill, extra=' stroke="#8a8270" stroke-width=".4"')
            if rings and a["name"]:
                big = max(rings, key=ring_area)
                if ring_area(big) > 1500:
                    xs = [p[0] for p in big]
                    labs.append(((min(xs) + max(xs)) / 2, a["name"]))
        Ll = self.src.layer("ne_land")
        mb.sources_used.add("ne_land")
        for i in range(len(Ll)):
            mb.add_line(Ll.geometry(i), "x", extra=' fill="none" stroke="#4d4636" stroke-width=".7"')
        Lb = self.src.layer("ne_boundaries")
        for i in range(len(Lb)):
            mb.add_line(Lb.geometry(i), "b0", extra=' stroke-width=".45" stroke-opacity=".5"')
        last = {}
        for x, name in sorted(labs):
            if name in last and x - last[name] < 90:
                continue  # same offset again right next door: once is enough
            if mb.labels.place(x, 22, name, "cap", 12):
                last[name] = x
        mb.notes.append("Time zones: Natural Earth v4 (2012 source).")

    def _world_graticule(self, mb):
        mb.countries(lambda a: NEUTRAL_LAND)
        mb.country_labels(size_min_px=80)

    def _world_graticule_specials(self, mb):
        f = mb.f
        specials = [("lat", 0, "Equator", "#b0413e"), ("lat", 23.436, "Tropic of Cancer 23.4°N", "#c47c2c"),
                    ("lat", -23.436, "Tropic of Capricorn 23.4°S", "#c47c2c"),
                    ("lat", 66.564, "Arctic Circle 66.6°N", "#3d6d99"), ("lat", -66.564, "Antarctic Circle 66.6°S", "#3d6d99"),
                    ("lon", 0, "Prime Meridian 0°", "#b0413e"), ("lon", 179.999, "180th meridian", "#7a5b9a")]
        for kind, v, name, col in specials:
            if kind == "lat":
                _x, y = f.lonlat_to_px(0, v)
                mb.body.append(f'<line x1="0" y1="{y:.1f}" x2="{f.width}" y2="{y:.1f}" stroke="{col}" stroke-width="1.6" stroke-dasharray="{"none" if v == 0 else "8 4"}"/>')
                mb.labels.place(f.width * 0.42, y - 5, name, "cap", 12, dy=0, force=True)
            else:
                x, _y = f.lonlat_to_px(v, 0)
                mb.body.append(f'<line x1="{x:.1f}" y1="0" x2="{x:.1f}" y2="{f.height}" stroke="{col}" stroke-width="1.6"/>')
                mb.labels.place(x - 6 if v > 90 else x + 6, f.height * 0.12, name, "cap", 12, anchor="end" if v > 90 else "start", force=True)
        for lon in range(-180, 181, 15):
            x, _ = f.lonlat_to_px(lon, 0)
            mb.labels.place(min(f.width - 14, max(14, x)), f.height - 6, fmt_lon(lon), "gratl", 10, dy=0, force=True)
            mb.labels.place(min(f.width - 14, max(14, x)), 14, fmt_lon(lon), "gratl", 10, dy=0, force=True)
        for lat in range(-75, 90, 15):
            _x, y = f.lonlat_to_px(0, lat)
            mb.labels.place(4, y - 3, fmt_lat(lat), "gratl", 10, anchor="start", dy=0, force=True)
            mb.labels.place(f.width - 4, y - 3, fmt_lat(lat), "gratl", 10, anchor="end", dy=0, force=True)

    def _world_continents(self, mb):
        cols = {"Africa": "#f2cf9c", "Asia": "#f2b8a8", "Europe": "#c4d3ef", "North America": "#cfe3b4",
                "South America": "#b8e0d2", "Oceania": "#e8c5df", "Antarctica": "#f4f4f4", "Seven seas (open ocean)": "#e6e0d0"}
        mb.countries(lambda a: cols.get(a["CONTINENT"], NEUTRAL_LAND))
        mb.boundaries()
        cont_pts = {"Africa": (20, 5), "Asia": (90, 48), "Europe": (20, 54), "North America": (-100, 45),
                    "South America": (-60, -15), "Oceania": (135, -25), "Antarctica": (20, -82)}
        for name, (lon, lat) in cont_pts.items():
            x, y = mb.f.lonlat_to_px(lon, lat)
            mb.labels.place(x, y, name, "ctryT", 17, upper=True, spacing=2.5, force=True)
        mb.marine_labels(0)

    def _world_subregions(self, mb):
        L = self.src.layer("ne_admin0")
        subs = sorted({a["SUBREGION"] for a in L.attrs})
        pal = ["#f2cf9c", "#f2b8a8", "#c4d3ef", "#cfe3b4", "#b8e0d2", "#e8c5df", "#f0e0b8", "#d7cbe9",
               "#bfe3dc", "#f4c2b3", "#bcd4ee", "#e3d3a8", "#c9e0c0", "#ecc9c0", "#cfd8e8", "#e6d0e6",
               "#d8e6c0", "#f0d0b0", "#c0d8d8", "#e0c8d8", "#d0d0b8", "#c8c0e0", "#e8e0c8"]
        col = {s: pal[k % len(pal)] for k, s in enumerate(subs)}
        mb.countries(lambda a: col[a["SUBREGION"]])
        mb.boundaries()
        groups = {}
        for i, a in enumerate(L.attrs):
            if a["SUBREGION"] and a["LABEL_X"] is not None and (a["POP_EST"] or 0) > 0:
                groups.setdefault(a["SUBREGION"], []).append((a["POP_EST"], a["LABEL_X"], a["LABEL_Y"]))
        for sub, pts in groups.items():
            if sub.startswith("Seven seas"):
                continue
            pts.sort(reverse=True)
            _p, lon, lat = pts[0]
            x, y = mb.f.lonlat_to_px(lon, lat)
            mb.labels.place(x, y, sub, "ctry", 12, upper=True, spacing=1.5)

    def _world_hydro(self, mb):
        mb.countries(lambda a: NEUTRAL_LAND)
        mb.lakes(3)
        mb.rivers(4)
        mb.marine_labels(1)
        L = self.src.layer("ne_rivers")
        items = []
        for i in L.where(lambda a: (a["scalerank"] or 99) <= 2 and a["name"]):
            geom = L.geometry(i)
            if not geom:
                continue
            part = max(geom, key=len)
            lon, lat = part[len(part) // 2]
            x, y = mb.f.lonlat_to_px(lon, lat)
            items.append((L.attrs[i]["scalerank"], x, y, L.attrs[i]["name"]))
        for _r, x, y, name in sorted(items):
            mb.labels.place(x, y, name, "sea", 11)

    def _world_landforms(self, mb):
        mb.countries(lambda a: NEUTRAL_LAND)
        L = self.src.layer("ne_regions")
        mb.sources_used.add("ne_regions")
        cols = {"Range/mtn": "#d9b38c", "Desert": "#f2dc9c", "Plateau": "#e3c9a8", "Plain": "#cfe3b4",
                "Basin": "#bfe3dc", "Tundra": "#dfe7ec", "Lowland": "#d4e8c4", "Delta": "#b8e0d2", "Wetlands": "#b8d8c8"}
        for i in L.where(lambda a: a["FEATURECLA"] in cols and (a["SCALERANK"] or 99) <= 4):
            mb.add_poly(L.geometry(i), "x", fill=cols[L.attrs[i]["FEATURECLA"]], thumb_fill=cols[L.attrs[i]["FEATURECLA"]],
                        extra=' fill-opacity=".85" stroke="#9a8060" stroke-width=".4"')
        mb.boundaries()
        mb.physical_labels(4)
        leg = []
        x, y = 16, mb.f.height - 34
        mb.labels.block((x - 6, y - 10, x + len(cols) * 112, y + 22))
        leg.append(f'<rect class="panel" x="{x - 6}" y="{y - 8}" width="{len(cols) * 112}" height="28" rx="3"/>')
        for k, (n, c) in enumerate(cols.items()):
            leg.append(f'<rect x="{x + 112 * k}" y="{y}" width="14" height="12" fill="{c}" stroke="#9a8060" stroke-width=".5"/>'
                       f'<text class="small" x="{x + 112 * k + 18}" y="{y + 10}">{esc(n.replace("Range/mtn", "Mountains"))}</text>')
        mb.body.append("".join(leg))

    def _world_capitals(self, mb):
        mb.countries(self.mapcolor)
        mb.boundaries()
        mb.cities(1, capitals_only=True, limit=400)

    # ===================================================== continents
    def continents(self):
        for c in spec.CONTINENTS:
            members = [a3 for a3, (_i, a) in self.a0().items() if a["CONTINENT"] == c["continent"]]
            for variant in ("political", "physical"):
                mid = f"continent-{c['id']}-{variant}"
                if self.skip(mid):
                    continue
                t0 = time.time()
                f = self.frame_from_box(c["box"], c.get("centre"), width=1800)
                sub = "Political: countries, capitals and major cities" if variant == "political" else "Physical: relief, mountains, rivers and lakes"
                mb = self.reference_sheet(f, c["title"], sub, "continent", variant, set(members),
                                          lambda a, m=set(members): self.mapcolor(a) if a["ADM0_A3"] in m else NEUTRAL_LAND,
                                          city_codes=set(members))
                svg, H = mb.svg(self.footer(mb))
                meta = {"id": mid, "title": f"{c['title']} - {variant.title()}", "subtitle": sub, "kind": "continent",
                        "kind_order": 1, "variant": variant, "group": c["title"], "region": c["title"],
                        "description": f"{variant.title()} map of {c['title']} ({len(members)} countries and territories in Natural Earth's continent grouping).",
                        "keywords": [c["title"].lower(), "continent", variant]}
                self.write("continent", mid, mb, meta, svg, H)
                print(f"  {mid}: {time.time() - t0:.1f}s", flush=True)

    # ======================================================== regions
    def resolve_members(self, members):
        out = set()
        for m in members:
            if isinstance(m, tuple):
                field, val = m
                out |= {a3 for a3, (_i, a) in self.a0().items() if a[field] == val}
            else:
                out.add(m)
        return out

    def regions(self):
        for r in spec.REGIONS:
            members = self.resolve_members(r["members"])
            for variant in ("political", "physical"):
                mid = f"region-{r['id']}-{variant}"
                if self.skip(mid):
                    continue
                t0 = time.time()
                f = self.frame_from_box(r["box"], r.get("centre"), width=1600)
                sub = ("Political: countries, capitals, cities, rivers" if variant == "political"
                       else "Physical: relief, mountains, rivers and lakes")
                fill = (lambda a, m=members: self.mapcolor(a) if (not m or a["ADM0_A3"] in m) else NEUTRAL_LAND)
                mb = self.reference_sheet(f, r["title"], sub, "region", variant, members, fill, city_codes=members)
                svg, H = mb.svg(self.footer(mb))
                names = sorted(self.a0()[m][1]["NAME"] for m in members if m in self.a0())
                desc = f"{variant.title()} map of {r['title']}."
                if names:
                    desc += " Highlighted: " + ", ".join(names) + "."
                if r.get("note"):
                    desc += " " + r["note"]
                meta = {"id": mid, "title": f"{r['title']} - {variant.title()}", "subtitle": sub, "kind": "region",
                        "kind_order": 2, "variant": variant, "group": r["group"], "region": r["title"],
                        "description": desc, "members": sorted(members),
                        "keywords": [r["title"].lower(), r["group"].lower(), "region", variant] + [n.lower() for n in names]}
                self.write("region", mid, mb, meta, svg, H)
                print(f"  {mid}: {time.time() - t0:.1f}s", flush=True)

    # ====================================================== countries
    def countries(self, ids=None):
        L = self.src.layer("ne_admin0")
        for a3, (i, a) in sorted(self.a0().items(), key=lambda kv: kv[1][1]["NAME"]):
            if a3 in spec.COUNTRY_SKIP or a3 == "ATA":
                continue
            if ids and a3.lower() not in ids:
                continue
            geom = L.geometry(i)
            if not geom:
                continue
            anchor = (a["LABEL_X"], a["LABEL_Y"])
            inside, far = self.main_clusters(geom, anchor)
            box = self.box_of(geom, inside)
            land_box = box
            # largest single landmass, in degrees: atolls and small islands
            # are invisible on the 1:50m relief raster
            main_span = max(max(p[1][2] - p[1][0], p[1][3] - p[1][1]) for p in inside) if inside else 0
            span = max(box[2] - box[0], box[3] - box[1])
            pad = max(0.22 * span, 0.8)
            box = (box[0] - pad, box[1] - pad * 0.8, box[2] + pad, box[3] + pad * 0.8)
            centre = ((box[1] + box[3]) / 2, (box[0] + box[2]) / 2)
            frame = self.frame_from_box(box, centre, width=1600)
            capital = self.capital_of(a3)
            for variant in ("political", "physical"):
                mid = f"country-{a3.lower()}-{variant}"
                if variant == "physical" and (not self.has_relief(land_box) or main_span < 1.0):
                    continue
                if self.skip(mid):
                    continue
                t0 = time.time()
                sub_bits = [a["FORMAL_EN"] or a["NAME_LONG"] or a["NAME"]]
                if a["TYPE"] in ("Dependency", "Lease") and a["SOVEREIGNT"] and a["SOVEREIGNT"] != a["ADMIN"]:
                    sub_bits.append(f"({a['TYPE'].lower()} of {a['SOVEREIGNT']})")
                sub = " ".join(sub_bits) + (" - political / reference" if variant == "political" else " - physical")
                fill = (lambda x, t=a3: "#f6dc94" if x["ADM0_A3"] == t else NEUTRAL_LAND)
                mb = self.reference_sheet(frame, a["NAME_LONG"] or a["NAME"], sub, "country", variant, {a3}, fill,
                                          city_codes={a3}, admin1_codes={a3}, admin1_label_codes={a3},
                                          big_label_codes={a3})
                insets_svg, insets_h, inset_names = ("", 0, [])
                if far and variant == "political":
                    far = [p for p in far if not self.visible_in(frame, p[1])]
                    if far:
                        insets_svg, insets_h, inset_names = self.insets(a3, geom, far, frame.width)
                svg, H = mb.svg(self.footer(mb), insets_svg=insets_svg, insets_h=insets_h)
                pop = fmt_pop(a["POP_EST"])
                desc = []
                if variant == "political":
                    desc.append(f"Reference map of {a['NAME_LONG'] or a['NAME']}: international borders, first-level administrative divisions, cities and major rivers.")
                else:
                    desc.append(f"Physical map of {a['NAME_LONG'] or a['NAME']}: relief and land-cover tints, peaks with elevations, mountain ranges and other landforms, rivers and lakes.")
                if capital:
                    desc.append(f"Capital: {capital}.")
                if a["TYPE"] in ("Dependency", "Lease") and a["SOVEREIGNT"] != a["ADMIN"]:
                    desc.append(f"Status in Natural Earth: {a['TYPE'].lower()} of {a['SOVEREIGNT']}.")
                elif a["TYPE"] in ("Disputed", "Indeterminate"):
                    desc.append(f"Status in Natural Earth: {a['TYPE'].lower()} - see the border note.")
                if pop:
                    desc.append(f"Population estimate: {pop} ({a['POP_YEAR']}, Natural Earth).")
                if inset_names:
                    desc.append("Insets: " + ", ".join(inset_names) + ".")
                meta = {"id": mid, "title": f"{a['NAME_LONG'] or a['NAME']} - {variant.title()}", "subtitle": sub,
                        "kind": "country", "kind_order": 3, "variant": variant, "group": a["CONTINENT"],
                        "region": a["SUBREGION"], "country": a["NAME"], "country_long": a["NAME_LONG"],
                        "a3": a3, "iso_a2": a["ISO_A2_EH"] if a["ISO_A2_EH"] not in (None, "-99") else None,
                        "type": a["TYPE"], "sovereign": a["SOVEREIGNT"], "capital": capital,
                        "population": a["POP_EST"], "population_year": a["POP_YEAR"],
                        "description": " ".join(desc), "insets": inset_names,
                        "keywords": [x.lower() for x in {a["NAME"], a["NAME_LONG"] or "", a["ADMIN"], a["FORMAL_EN"] or "",
                                                         a["NAME_ALT"] or "", a["SUBREGION"], a["CONTINENT"], a3, capital or "", variant} if x]}
                self.write("country", mid, mb, meta, svg, H)
                print(f"  {mid}: {time.time() - t0:.1f}s", flush=True)

    @staticmethod
    def visible_in(frame, bb):
        """True if a lon/lat box lies wholly inside the frame's map area
        (then it is already on the main map and needs no inset)."""
        for lon in (bb[0], (bb[0] + bb[2]) / 2, bb[2]):
            for lat in (bb[1], bb[3]):
                if frame.proj.far_side(lon, lat):
                    return False
                x, y = frame.lonlat_to_px(lon, lat)
                if not (4 <= x <= frame.width - 4 and 4 <= y <= frame.height - 4):
                    return False
        return True

    def insets(self, a3, geom, far, width):
        """Small panels for a country's distant parts (overseas regions,
        remote islands). Max 5, largest first."""
        # cluster far polygons by proximity
        clusters = []
        for p in sorted(far, key=lambda p: -p[2]):
            bb = p[1]
            cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
            for c in clusters:
                if abs(((cx - c["cx"] + 540) % 360) - 180) < 7 and abs(cy - c["cy"]) < 7:
                    c["polys"].append(p)
                    c["area"] += p[2]
                    break
            else:
                clusters.append({"cx": cx, "cy": cy, "polys": [p], "area": p[2]})
        clusters.sort(key=lambda c: -c["area"])
        L1 = self.src.layer("ne_admin1")
        # Name each cluster (admin-1 units it touches), then keep at most
        # one inset per name - the largest - and at most five overall.
        named, seen = [], set()
        for c in clusters:
            found = []
            for p in c["polys"]:
                bb = p[1]
                px_, py_ = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
                for i in L1.where(lambda x: x["adm0_a3"] == a3, bbox=(px_ - 0.01, py_ - 0.01, px_ + 0.01, py_ + 0.01)):
                    n_ = L1.attrs[i]["name"]
                    if n_ and n_ not in found:
                        found.append(n_)
                    break
            name = ", ".join(found[:3]) if found else f"{fmt_lat(round(c['cy'], 1))} {fmt_lon(round(c['cx'], 1))}"
            if name in seen:
                continue
            seen.add(name)
            named.append((c, name))
            if len(named) == 5:
                break
        if not named:
            return "", 0, []
        pw, ph = 300, 230
        per_row = max(1, width // (pw + 12))
        rows = (len(named) + per_row - 1) // per_row
        out = []
        names = []
        for k, (c, name) in enumerate(named):
            box = self.box_of(geom, c["polys"])
            span = max(box[2] - box[0], box[3] - box[1])
            pad = max(0.3 * span, 0.6)
            box = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
            fr = self.frame_from_box(box, None, width=pw, max_aspect=ph / pw)
            fr.height = min(fr.height, ph)
            mb = MapBuild(self.src, fr, "", "", "inset", "political")
            mb.countries(lambda x, t=a3: "#f6dc94" if x["ADM0_A3"] == t else NEUTRAL_LAND, target_codes={a3})
            mb.boundaries()
            mb.cities(self._rank(mb.kpp, (1.5, 8), (4, 6), (99, 4)), prefer_codes={a3}, limit=4)
            names.append(name)
            col, row = k % per_row, k // per_row
            x0 = 12 + col * (pw + 12)
            y0 = 10 + row * (ph + 30)
            km = fr.km_per_px() * 100
            out.append(
                f'<g transform="translate({x0},{y0 + 18})"><svg x="0" y="0" width="{pw}" height="{fr.height}" viewBox="0 0 {pw} {fr.height}" overflow="hidden">'
                f'<rect class="ocean" width="{pw}" height="{fr.height}"/>{"".join(mb.body)}{"".join(mb.labels.out)}</svg>'
                f'<rect class="frame" x="0" y="0" width="{pw}" height="{fr.height}"/>'
                f'<text class="sub" x="0" y="-5">{esc(name)} (inset; 100 px ≈ {km:,.0f} km)</text></g>')
        return "".join(out), rows * (ph + 30) + 14, names

    # ==================================================== subnational
    def subnational(self, ids=None):
        L1 = self.src.layer("ne_admin1")
        for sset in spec.SUBNATIONAL:
            c3 = sset["country"]
            cname = self.a0()[c3][1]["NAME"]
            for i in L1.where(lambda a: a["adm0_a3"] == c3):
                a = L1.attrs[i]
                if sset["names"] is not None and a["name"] not in sset["names"]:
                    continue
                slug = f"{c3.lower()}-{slugify(a['name'])}"
                if ids and slug not in ids:
                    continue
                geom = L1.geometry(i)
                anchor = (a["longitude"], a["latitude"])
                inside, _far = self.main_clusters(geom, anchor)
                box = self.box_of(geom, inside)
                land_box = box
                span = max(box[2] - box[0], box[3] - box[1])
                pad = max(0.22 * span, 0.5)
                box = (box[0] - pad, box[1] - pad * 0.8, box[2] + pad, box[3] + pad * 0.8)
                frame = self.frame_from_box(box, None, width=1600)
                self._sub_sheet(frame, slug, a["name"], f"{a['type_en'] or 'Division'} of {cname}", cname, sset["set"],
                                c3, {(c3, a["name"]): "#f6dc94"}, [a["name"]], a, land_box=land_box)
        for r in spec.SUBNATIONAL_REGIONS:
            c3 = r["country"]
            slug = r["id"]
            if ids and slug not in ids:
                continue
            frame = self.frame_from_box(r["box"], None, width=1600)
            hl = {(c3, n): "#f6dc94" for n in r["members"]}
            for (x3, n) in r.get("extra_highlight", []):
                hl[(x3, n)] = "#f3e7c2"
            self._sub_sheet(frame, slug, r["title"], f"Region of {r['group']}", self.a0()[c3][1]["NAME"], r["group"],
                            c3, hl, r["members"], None, note=r.get("note"), land_box=r["box"])

    def _sub_sheet(self, frame, slug, title, subtitle_base, cname, set_name, c3, highlight, member_names, a, note=None, land_box=None):
        codes = {k[0] for k in highlight} | {c3}
        for variant in ("political", "physical"):
            if variant == "physical" and not self.has_relief(land_box):
                continue
            mid = f"sub-{slug}-{variant}"
            if self.skip(mid):
                continue
            t0 = time.time()
            sub = f"{subtitle_base} - " + ("political / reference" if variant == "political" else "physical")
            mb = self.reference_sheet(frame, title, sub, "subnational", variant, {c3},
                                      lambda x: "#efe9da" if x["ADM0_A3"] == c3 else NEUTRAL_LAND,
                                      city_codes={c3}, admin1_codes=codes, admin1_label_codes=codes,
                                      admin1_highlight=highlight if variant == "political" else None,
                                      skip_label_codes={c3})
            if variant == "physical":
                L1 = self.src.layer("ne_admin1")
                for i in L1.where(lambda x: (x["adm0_a3"], x["name"]) in highlight):
                    for r in mb.poly_paths(L1.geometry(i)):
                        mb.thumb_polys.append(("outline", r))
                        mb.body.append(f'<path d="{mb._d([r])}" fill="none" stroke="#b0413e" stroke-width="1.4" stroke-dasharray="6 3"/>')
            svg, H = mb.svg(self.footer(mb))
            desc = [f"{variant.title()} map of {title}" + (f", {cname}" if a is not None else "") + "."]
            if a is not None:
                cap = None
                Lp = self.src.layer("ne_places")
                for i in Lp.where(lambda x: x["adm0_a3"] == c3 and x["adm1name"] == title and x["featurecla"] in ("Admin-1 capital", "Admin-0 capital")):
                    cap = Lp.attrs[i]["name"]
                    break
                if cap:
                    desc.append(f"Capital: {cap}.")
                if a.get("area_sqkm"):
                    pass
            else:
                desc.append("Includes: " + ", ".join(member_names) + ".")
            if note:
                desc.append(note)
            meta = {"id": mid, "title": f"{title} - {variant.title()}", "subtitle": sub, "kind": "subnational",
                    "kind_order": 4, "variant": variant, "group": set_name, "region": cname, "country": cname,
                    "a3": c3, "description": " ".join(desc),
                    "keywords": [title.lower(), cname.lower(), set_name.lower(), variant] + [m.lower() for m in member_names]}
            self.write("subnational", mid, mb, meta, svg, H)
            print(f"  {mid}: {time.time() - t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", default=os.path.expanduser("~/piratebox-atlas-sources/data"))
    ap.add_argument("--out", default="atlas-build")
    ap.add_argument("--only", default="world,continent,region,country,subnational")
    ap.add_argument("--ids", default="")
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    only = set(args.only.split(","))
    ids = {x.strip().lower() for x in args.ids.split(",") if x.strip()} or None
    at = Atlas(args.src, args.out, resume=args.resume)
    t0 = time.time()
    try:
        if "world" in only:
            print("world maps", flush=True)
            at.world()
        if "continent" in only:
            print("continents", flush=True)
            at.continents()
        if "region" in only:
            print("regions", flush=True)
            at.regions()
        if "country" in only:
            print("countries", flush=True)
            at.countries(ids)
        if "subnational" in only:
            print("subnational", flush=True)
            at.subnational(ids)
    finally:
        at.save_catalog()
    print(f"done: {at.count_new} maps written, {len(at.catalog)} in catalog, {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
