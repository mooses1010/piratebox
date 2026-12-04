#!/usr/bin/env python3
"""
Geometry helpers for the offline atlas generator (docs/MAP-ATLAS-DESIGN.md):
projections, a pixel frame, rectangle clipping, line simplification and
graticule generation. Stdlib only.

Projections (spherical; Natural Earth data is WGS84 lon/lat degrees -
the ellipsoid/sphere difference is far below what these small-scale
reference maps can show):
  - Equirect: world maps (x = lon, y = lat). Matches the existing
    world reference map. Not equal-area; labelled as such on the map.
  - LAEA: Lambert azimuthal equal-area, centred on each regional/
    country/subnational map. Areas are true everywhere; shape and scale
    are best near the centre. Continuous everywhere except the
    antipode, so maps that cross the 180th meridian (Russia, Fiji,
    Oceania, Alaska) and polar maps need no special case.
"""
import math

D2R = math.pi / 180.0
R2D = 180.0 / math.pi
EARTH_KM = 6371.0088


class Equirect:
    name = "Equirectangular (plate carrée)"
    equal_area = False

    def __init__(self, lon0=0.0):
        self.lon0 = lon0

    def fwd(self, lon, lat):
        return (lon - self.lon0) * D2R, lat * D2R

    def inv(self, x, y):
        return x * R2D + self.lon0, y * R2D

    def far_side(self, lon, lat):
        return False

    def describe(self):
        return self.name


class LAEA:
    name = "Lambert azimuthal equal-area"
    equal_area = True

    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.sp0 = math.sin(lat0 * D2R)
        self.cp0 = math.cos(lat0 * D2R)

    def cos_c(self, lon, lat):
        p = lat * D2R
        return self.sp0 * math.sin(p) + self.cp0 * math.cos(p) * math.cos((lon - self.lon0) * D2R)

    def fwd(self, lon, lat):
        p = lat * D2R
        dl = (lon - self.lon0) * D2R
        sp, cp, cdl = math.sin(p), math.cos(p), math.cos(dl)
        denom = 1.0 + self.sp0 * sp + self.cp0 * cp * cdl
        if denom < 1e-9:
            denom = 1e-9  # antipode: callers drop far-side rings first
        k = math.sqrt(2.0 / denom)
        return k * cp * math.sin(dl), k * (self.cp0 * sp - self.sp0 * cp * cdl)

    def inv(self, x, y):
        rho = math.hypot(x, y)
        if rho < 1e-12:
            return self.lon0, self.lat0
        c = 2.0 * math.asin(min(1.0, rho / 2.0))
        sc, cc = math.sin(c), math.cos(c)
        lat = math.asin(max(-1.0, min(1.0, cc * self.sp0 + y * sc * self.cp0 / rho)))
        lon = self.lon0 * D2R + math.atan2(x * sc, rho * self.cp0 * cc - y * self.sp0 * sc)
        lon = lon * R2D
        lon = (lon + 540.0) % 360.0 - 180.0
        return lon, lat * R2D

    def far_side(self, lon, lat):
        # Within ~25 degrees of the antipode: projection blows up there.
        return self.cos_c(lon, lat) < -0.9

    def describe(self):
        ns = "N" if self.lat0 >= 0 else "S"
        ew = "E" if self.lon0 >= 0 else "W"
        return f"{self.name}, centred {abs(self.lat0):.1f}°{ns} {abs(self.lon0):.1f}°{ew}"


class Frame:
    """Maps projected coordinates to SVG pixels for one map body."""

    def __init__(self, proj, bounds, width, min_aspect=0.6, max_aspect=1.45):
        self.proj = proj
        minx, miny, maxx, maxy = bounds
        w, h = maxx - minx, maxy - miny
        if w <= 0 or h <= 0:
            raise ValueError("empty frame bounds")
        aspect = h / w
        if aspect < min_aspect:   # too wide: grow vertically
            grow = (w * min_aspect - h) / 2
            miny, maxy = miny - grow, maxy + grow
        elif aspect > max_aspect:  # too tall: grow horizontally
            grow = (h / max_aspect - w) / 2
            minx, maxx = minx - grow, maxx + grow
        self.minx, self.miny, self.maxx, self.maxy = minx, miny, maxx, maxy
        self.width = int(width)
        self.scale = self.width / (maxx - minx)
        self.height = int(round((maxy - miny) * self.scale))

    def px(self, x, y):
        return (x - self.minx) * self.scale, (self.maxy - y) * self.scale

    def unpx(self, X, Y):
        return X / self.scale + self.minx, self.maxy - Y / self.scale

    def lonlat_to_px(self, lon, lat):
        return self.px(*self.proj.fwd(lon, lat))

    def px_to_lonlat(self, X, Y):
        return self.proj.inv(*self.unpx(X, Y))

    def km_per_px(self):
        return EARTH_KM / self.scale

    def geo_query_boxes(self, samples=12):
        """Lon/lat boxes (possibly two, split at the antimeridian, or one
        full-longitude box for polar frames) covering the frame, for
        prefiltering shapefile records."""
        lons, lats = [], []
        for i in range(samples + 1):
            for j in range(samples + 1):
                lon, lat = self.px_to_lonlat(self.width * i / samples, self.height * j / samples)
                lons.append(lon)
                lats.append(lat)
        pad = 1.5
        miny, maxy = max(-90.0, min(lats) - pad), min(90.0, max(lats) + pad)
        if isinstance(self.proj, Equirect):
            # No wrap-around: x maps straight to longitude. (Unwrapping
            # would fold +180 at the right edge back onto -180.)
            return [(max(-180.0, min(lons) - pad), miny, min(180.0, max(lons) + pad), maxy)]
        # Does the frame contain a pole?
        for pole in (90.0, -90.0):
            if isinstance(self.proj, LAEA) and self.proj.cos_c(0.0, pole) > 0:
                X, Y = self.lonlat_to_px(self.proj.lon0, pole)
                if -5 <= X <= self.width + 5 and -5 <= Y <= self.height + 5:
                    return [(-180.0, min(miny, pole), 180.0, max(maxy, pole))]
        # Unwrap longitudes around the projection centre.
        c = getattr(self.proj, "lon0", 0.0)
        un = [((lo - c + 540.0) % 360.0) - 180.0 + c for lo in lons]
        lo, hi = min(un) - pad, max(un) + pad
        if hi - lo >= 359:
            return [(-180.0, miny, 180.0, maxy)]
        if lo < -180:
            return [(-180.0, miny, hi, maxy), (lo + 360.0, miny, 180.0, maxy)]
        if hi > 180:
            return [(lo, miny, 180.0, maxy), (-180.0, miny, hi - 360.0, maxy)]
        return [(lo, miny, hi, maxy)]


def bbox_hits(rb, boxes):
    if rb is None:
        return False
    for b in boxes:
        if not (rb[2] < b[0] or rb[0] > b[2] or rb[3] < b[1] or rb[1] > b[3]):
            return True
    return False


# ---------------------------------------------------------------- clipping

def clip_polygon(pts, xmin, ymin, xmax, ymax):
    """Sutherland-Hodgman against an axis-aligned rectangle. Good enough
    for fills (edges that run along the frame are hidden by the frame)."""
    def clip(points, inside, inter):
        out = []
        if not points:
            return out
        prev = points[-1]
        pin = inside(prev)
        for cur in points:
            cin = inside(cur)
            if cin:
                if not pin:
                    out.append(inter(prev, cur))
                out.append(cur)
            elif pin:
                out.append(inter(prev, cur))
            prev, pin = cur, cin
        return out

    def ix(x0):
        def f(a, b):
            t = (x0 - a[0]) / (b[0] - a[0])
            return (x0, a[1] + t * (b[1] - a[1]))
        return f

    def iy(y0):
        def f(a, b):
            t = (y0 - a[1]) / (b[1] - a[1])
            return (a[0] + t * (b[0] - a[0]), y0)
        return f

    p = clip(pts, lambda q: q[0] >= xmin, ix(xmin))
    p = clip(p, lambda q: q[0] <= xmax, ix(xmax))
    p = clip(p, lambda q: q[1] >= ymin, iy(ymin))
    p = clip(p, lambda q: q[1] <= ymax, iy(ymax))
    return p


def clip_polyline(pts, xmin, ymin, xmax, ymax):
    """Liang-Barsky per segment; returns a list of polylines."""
    out, cur = [], []
    for i in range(len(pts) - 1):
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        dx, dy = x1 - x0, y1 - y0
        t0, t1 = 0.0, 1.0
        ok = True
        for p, q in ((-dx, x0 - xmin), (dx, xmax - x0), (-dy, y0 - ymin), (dy, ymax - y0)):
            if p == 0:
                if q < 0:
                    ok = False
                    break
            else:
                t = q / p
                if p < 0:
                    if t > t1:
                        ok = False
                        break
                    t0 = max(t0, t)
                else:
                    if t < t0:
                        ok = False
                        break
                    t1 = min(t1, t)
        if not ok:
            if len(cur) > 1:
                out.append(cur)
            cur = []
            continue
        a = (x0 + t0 * dx, y0 + t0 * dy)
        b = (x0 + t1 * dx, y0 + t1 * dy)
        if not cur:
            cur = [a]
        elif cur[-1] != a:
            if len(cur) > 1:
                out.append(cur)
            cur = [a]
        cur.append(b)
        if t1 < 1.0:
            out.append(cur)
            cur = []
    if len(cur) > 1:
        out.append(cur)
    return out


# ------------------------------------------------------------ simplification

def simplify(pts, tol):
    """Radial-distance prefilter + iterative Douglas-Peucker, in pixels."""
    if len(pts) < 3 or tol <= 0:
        return pts
    t2 = tol * tol
    rad = [pts[0]]
    for p in pts[1:]:
        q = rad[-1]
        if (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 > t2:
            rad.append(p)
    if rad[-1] != pts[-1]:
        rad.append(pts[-1])
    if len(rad) < 3:
        return rad
    keep = [False] * len(rad)
    keep[0] = keep[-1] = True
    stack = [(0, len(rad) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = rad[a]
        bx, by = rad[b]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        best, bi = -1.0, -1
        for i in range(a + 1, b):
            px, py = rad[i]
            if L2 == 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                cr = dx * (py - ay) - dy * (px - ax)
                d = cr * cr / L2
            if d > best:
                best, bi = d, i
        if bi >= 0 and best > t2:
            keep[bi] = True
            stack.append((a, bi))
            stack.append((bi, b))
    return [p for p, k in zip(rad, keep) if k]


def ring_area(pts):
    s = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


# ----------------------------------------------------------------- graticule

def nice_interval(span_deg):
    for step in (0.5, 1, 2, 5, 10, 15, 30):
        if span_deg / step <= 9:
            return step
    return 30


def graticule_lines(frame, step, lat_limit=85.0):
    """Yields ('lon'|'lat', value, [pixel points]) for meridians/parallels."""
    boxes = frame.geo_query_boxes(8)
    lat_lo = max(-lat_limit, min(b[1] for b in boxes))
    lat_hi = min(lat_limit, max(b[3] for b in boxes))
    lons = set()
    for b in boxes:
        v = math.ceil(b[0] / step) * step
        while v <= b[2] + 1e-9:
            lons.add(round(v, 6))
            v += step
    fine = max(0.25, step / 8.0)
    for lon in sorted(lons):
        if lon <= -180:
            continue
        pts = []
        lat = lat_lo
        while lat <= lat_hi + 1e-9:
            if not frame.proj.far_side(lon, lat):
                pts.append(frame.lonlat_to_px(lon, lat))
            lat += fine
        yield "lon", lon, pts
    v = math.ceil(lat_lo / step) * step
    while v <= lat_hi + 1e-9:
        for b in boxes:  # one polyline per box: never join across a split
            lon = b[0]
            seg = []
            while lon <= b[2] + 1e-9:
                if not frame.proj.far_side(lon, v):
                    seg.append(frame.lonlat_to_px(lon, v))
                lon += fine
            yield "lat", round(v, 6), seg
        v += step


def fmt_lon(v):
    v = round(v, 2)
    if v == 0 or abs(v) == 180:
        return f"{abs(v):g}°"
    return f"{abs(v):g}°{'E' if v > 0 else 'W'}"


def fmt_lat(v):
    v = round(v, 2)
    if v == 0:
        return "0°"
    return f"{abs(v):g}°{'N' if v > 0 else 'S'}"
