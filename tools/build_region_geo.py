#!/usr/bin/env python3
"""Build a PirateBox regional map pack (docs/OFFLINE-MAPS-DESIGN.md).

Input: US Census TIGER/Line 2024 shapefiles (public domain), downloaded once
into a cache directory OUTSIDE the web root (see the design doc for the exact
file list and URLs). Output: one compact JSON vector pack under
var/www/html/public/assets/geo/ plus an entry in assets/geo/packs.json.

Pure standard library: a minimal shapefile (.shp polyline/polygon) and .dbf
reader, Douglas-Peucker simplification and fixed-point quantisation. Runs on
the Pi in well under a minute and a few tens of MB of RAM.

Usage:
  tools/build_region_geo.py <cache-dir> [--out var/www/html/public/assets/geo]

Coordinates are stored as integers in 1/UNIT degrees with latitude negated
(the same convention as assets/basemap.json), as SVG path strings, so the
browser draws them with one scale() transform and no parsing in JavaScript.
"""
import json
import math
import os
import struct
import sys
import time

UNIT = 10000                     # 1e-4 degree ~ 11 m: below the display resolution at the deepest zoom
PACK_ID = 'pnw-portland'
PACK_NAME = 'Portland metro, NW Oregon and SW Washington'
# Full-detail area (roads below interstate level, water bodies, city limits, local names)
DETAIL = (-123.55, 44.75, -121.45, 46.30)
# Regional area (interstates and US highways, big water, town names)
REGIONAL = (-124.8, 41.9, -116.4, 49.1)
STATES = {'41': 'OR', '53': 'WA'}


# ---------------------------------------------------------------- readers
def read_dbf(path):
    with open(path, 'rb') as f:
        data = f.read()
    n, hlen, rlen = struct.unpack('<IHH', data[4:12])
    fields, pos = [], 32
    while data[pos] != 0x0D:
        name = data[pos:pos + 11].split(b'\0')[0].decode('ascii')
        flen = data[pos + 16]
        fields.append((name, flen))
        pos += 32
    rows, off = [], hlen
    for _ in range(n):
        rec, p = {}, off + 1
        for name, flen in fields:
            rec[name] = data[p:p + flen].decode('utf-8', 'replace').strip()
            p += flen
        rows.append(rec)
        off += rlen
    return rows


def read_shp(path):
    """Yield list-of-parts (each a list of (lon, lat)) per record; None for null shapes."""
    with open(path, 'rb') as f:
        data = f.read()
    pos = 100
    while pos < len(data):
        _, clen = struct.unpack('>II', data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + clen * 2]
        pos += 8 + clen * 2
        stype = struct.unpack('<i', body[:4])[0]
        if stype == 0:
            yield None
            continue
        if stype not in (3, 5, 13, 15, 23, 25):
            raise ValueError('unsupported shape type %d' % stype)
        nparts, npts = struct.unpack('<ii', body[36:44])
        parts = list(struct.unpack('<%di' % nparts, body[44:44 + 4 * nparts]))
        p0 = 44 + 4 * nparts
        coords = struct.unpack('<%dd' % (2 * npts), body[p0:p0 + 16 * npts])
        pts = list(zip(coords[0::2], coords[1::2]))
        parts.append(npts)
        yield [pts[parts[i]:parts[i + 1]] for i in range(nparts)]


def records(base):
    return zip(read_dbf(base + '.dbf'), read_shp(base + '.shp'))


# ---------------------------------------------------------------- geometry
def dp(pts, tol):
    """Douglas-Peucker (iterative)."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    t2 = tol * tol
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]
        bx, by = pts[b]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        best, bi = -1.0, -1
        for i in range(a + 1, b):
            px, py = pts[i]
            if L == 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
                d = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d > best:
                best, bi = d, i
        if best > t2:
            keep[bi] = True
            stack.append((a, bi))
            stack.append((bi, b))
    return [p for p, k in zip(pts, keep) if k]


def bbox_of(parts):
    xs = [x for p in parts for x, _ in p]
    ys = [y for p in parts for _, y in p]
    return min(xs), min(ys), max(xs), max(ys)


def intersects(b, box):
    return not (b[2] < box[0] or b[0] > box[2] or b[3] < box[1] or b[1] > box[3])


def q(v):
    return int(round(v * UNIT))


def path(parts, tol, closed=False, min_pts=2):
    out = []
    for p in parts:
        s = dp(p, tol)
        pts, last = [], None
        for x, y in s:
            c = (q(x), -q(y))
            if c != last:
                pts.append(c)
                last = c
        if len(pts) < (3 if closed else min_pts):
            continue
        out.append('M' + ' '.join('%d,%d' % c for c in pts) + ('z' if closed else ''))
    return ''.join(out)


def ring_area(r):
    a = 0.0
    for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1]):
        a += x1 * y2 - x2 * y1
    return a / 2


def label_point(parts):
    """Area-weighted centroid of the largest ring (good enough for city labels)."""
    r = max(parts, key=lambda p: abs(ring_area(p)))
    A = ring_area(r)
    if abs(A) < 1e-12:
        x0, y0, x1, y1 = bbox_of([r])
        return (x0 + x1) / 2, (y0 + y1) / 2
    cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1]):
        f = x1 * y2 - x2 * y1
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    return cx / (6 * A), cy / (6 * A)


def anchors(parts, step):
    """Points every `step` degrees along a line, for route labels."""
    out = []
    for p in parts:
        acc = step / 2
        for (x1, y1), (x2, y2) in zip(p, p[1:]):
            seg = math.hypot(x2 - x1, y2 - y1)
            while seg > 0 and acc <= seg:
                t = acc / seg
                out.append((x1 + t * (x2 - x1), y1 + t * (y2 - y1)))
                acc += step
            acc -= seg
    return out


# ---------------------------------------------------------------- build
def build(cache):
    x = os.path.join(cache, 'x')
    sub = lambda name: os.path.join(x, name, name)  # noqa: E731
    layers = {}

    # --- roads: S1100 primary (interstates, some US routes), S1200 secondary
    hwy, hwy_d, sec, route_lbl = [], [], [], {}
    for st in STATES:
        for rec, parts in records(sub('tl_2024_%s_prisecroads' % st)):
            if not parts:
                continue
            b = bbox_of(parts)
            m, rt, name = rec['MTFCC'], rec['RTTYP'], rec['FULLNAME']
            if m == 'S1100' and intersects(b, REGIONAL):
                hwy.append(parts)
                if intersects(b, DETAIL):
                    hwy_d.append(parts)
                if rt in ('I', 'U') and name:
                    ref = name.replace('I- ', 'I-').replace('US Hwy ', 'US ').replace('Interstate ', 'I-')
                    if ref.startswith(('I-', 'US ')) and len(ref) <= 7:
                        route_lbl.setdefault(ref, []).extend(parts)
            elif m == 'S1200' and intersects(b, DETAIL):
                sec.append(parts)
    layers['hwy'] = {'z': 0, 'max_w': 9, 'cls': 'hwy',
                     'd': ''.join(path(p, 0.004) for p in hwy)}
    layers['hwy_d'] = {'z': 1, 'max_w': 1.6, 'cls': 'hwy', 'replaces': 'hwy',
                       'd': ''.join(path(p, 0.0004) for p in hwy_d)}
    layers['road'] = {'z': 1, 'max_w': 1.6, 'cls': 'road',
                      'd': ''.join(path(p, 0.0005) for p in sec)}
    labels = []
    for ref, parts in route_lbl.items():
        seen = []
        for lx, ly in anchors(parts, 0.45):
            if any(abs(lx - a) + abs(ly - b) < 0.3 for a, b in seen):
                continue
            seen.append((lx, ly))
            labels.append([ref, q(lx), -q(ly), 'route'])

    # --- water: area water (rivers, lakes, reservoirs) and named rivers
    wat_big, wat_small, rivers = [], [], []
    for fn in sorted(os.listdir(x)):
        if fn.endswith('_areawater'):
            for rec, parts in records(sub(fn)):
                if not parts:
                    continue
                aw = int(rec.get('AWATER') or 0)
                if aw >= 2_000_000:
                    wat_big.append(parts)
                elif aw >= 60_000:
                    wat_small.append(parts)
        elif fn.endswith('_linearwater'):
            for rec, parts in records(sub(fn)):
                n = rec.get('FULLNAME', '')
                if parts and (n.endswith(' River') or n.endswith(' Riv') or n.endswith(' Slough')):
                    rivers.append(parts)
    layers['water_big'] = {'z': 0, 'max_w': 9, 'cls': 'water', 'fill': True,
                           'd': ''.join(path(p, 0.0006, closed=True) for p in wat_big)}
    layers['water'] = {'z': 1, 'max_w': 1.0, 'cls': 'water', 'fill': True,
                       'd': ''.join(path(p, 0.0003, closed=True) for p in wat_small)}
    layers['river'] = {'z': 1, 'max_w': 2.5, 'cls': 'river',
                       'd': ''.join(path(p, 0.0006) for p in rivers)}

    # --- places: incorporated city limits (detail area) and names (whole region)
    lim = []
    for st, ab in STATES.items():
        for rec, parts in records(sub('cb_2024_%s_place_500k' % st)):
            if not parts:
                continue
            b = bbox_of(parts)
            city = rec.get('LSAD') in ('25', '43', '47')     # city, town, village (incorporated)
            aland = int(rec.get('ALAND') or 0)
            if city and intersects(b, DETAIL):
                lim.append(parts)
            if not intersects(b, REGIONAL):
                continue
            if not city and not intersects(b, DETAIL):
                continue                                     # CDPs only near home
            lx, ly = label_point(parts)
            # rank: bigger land area labels first (TIGER has no population column)
            labels.append([rec['NAME'], q(lx), -q(ly), 'city' if city else 'cdp', round(aland / 1e6, 1)])
    layers['limits'] = {'z': 1, 'max_w': 0.9, 'cls': 'limits',
                        'd': ''.join(path(p, 0.0004, closed=True) for p in lim)}

    labels.sort(key=lambda l: (l[3] == 'route', -(l[4] if len(l) > 4 else 0)))
    order = ['water_big', 'water', 'river', 'limits', 'road', 'hwy', 'hwy_d']
    return {
        'schema': 1,
        'id': PACK_ID,
        'name': PACK_NAME,
        'unit': UNIT,
        'detail_bbox': DETAIL,
        'bbox': REGIONAL,
        'built': time.strftime('%Y-%m-%d'),
        'source': 'US Census Bureau TIGER/Line 2024 (primary & secondary roads, area & linear hydrography) '
                  'and 2024 cartographic boundary places (1:500,000)',
        'license': 'Public domain (US Government work). Courtesy attribution: US Census Bureau.',
        'layers': [dict(id=k, **layers[k]) for k in order],
        'labels': labels,
    }


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cache = sys.argv[1]
    out = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == '--out' else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), '..', 'var', 'www', 'html', 'public', 'assets', 'geo')
    os.makedirs(out, exist_ok=True)
    pack = build(cache)
    # Two files: the core (z 0 layers + labels) loads with any map that shows this
    # region; the detail file (z 1 layers) only once a view zooms into detail_bbox.
    detail = [L for L in pack['layers'] if L['z'] >= 1]
    pack['layers'] = [L for L in pack['layers'] if L['z'] == 0]
    pack['detail_file'] = PACK_ID + '-detail.json'
    fn = os.path.join(out, PACK_ID + '.json')
    with open(fn, 'w') as f:
        json.dump(pack, f, separators=(',', ':'))
    dfn = os.path.join(out, pack['detail_file'])
    with open(dfn, 'w') as f:
        json.dump({'schema': 1, 'id': PACK_ID, 'unit': UNIT, 'layers': detail}, f, separators=(',', ':'))
    pack['layers'] = pack['layers'] + detail
    manifest_fn = os.path.join(out, 'packs.json')
    man = {'schema': 1, 'packs': []}
    if os.path.exists(manifest_fn):
        with open(manifest_fn) as f:
            man = json.load(f)
    man['packs'] = [p for p in man['packs'] if p['id'] != PACK_ID] + [{
        'id': PACK_ID, 'name': PACK_NAME, 'file': PACK_ID + '.json', 'bbox': pack['bbox'],
        'detail_bbox': pack['detail_bbox'], 'built': pack['built'], 'source': pack['source'],
        'license': pack['license'], 'bytes': os.path.getsize(fn), 'detail_bytes': os.path.getsize(dfn)}]
    with open(manifest_fn, 'w') as f:
        json.dump(man, f, indent=1)
    for L in pack['layers']:
        print('%-10s %8d bytes' % (L['id'], len(L['d'])))
    print('labels', len(pack['labels']), ' core', os.path.getsize(fn), 'detail', os.path.getsize(dfn), 'bytes ->', out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
