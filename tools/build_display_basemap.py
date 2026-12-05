#!/usr/bin/env python3
"""
Build var/www/html/public/display/basemap.json - the static, offline
basemap for Live Display's World Watch and Regional Watch screens
(docs/LIVE-DISPLAY-DESIGN.md §8).

Source: Natural Earth 1:10m vector data (public domain,
naturalearthdata.com: "No permission is needed to use Natural Earth.
Crediting the authors is unnecessary." - credited anyway). The
shapefiles were already downloaded for the map atlas
(~/piratebox-atlas-sources/data, SHA256SUMS there); this script makes no
network requests and needs only the stdlib + tools/atlas/ne_shapefile.py.

Geometry is stored in plain longitude/latitude (x = lon, y = -lat) as
integers in fixed units (world: 0.1 degree, region: 0.01 degree). The
browser draws it in exactly the same coordinates as the event markers,
so the map and markers cannot disagree. Regional Watch applies a
cos(latitude) horizontal scale on the viewing device.

The region layer covers a bounding box around the configured home area.
It is a build-time choice, not a runtime one; to build for another
region pass --region W,S,E,N. When the configured location falls
outside the box, Regional Watch falls back to the world layer.

Usage:
  python3 tools/build_display_basemap.py [--src DIR] [--region W,S,E,N] [--out PATH]
"""
import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "atlas"))
import ne_shapefile as shp  # noqa: E402
from atlas_geo import clip_polygon, clip_polyline, simplify, ring_area  # noqa: E402

DEFAULT_SRC = Path.home() / "piratebox-atlas-sources" / "data"
DEFAULT_OUT = HERE.parent / "var/www/html/public/display/basemap.json"
DEFAULT_REGION = (-127.5, 40.5, -114.5, 49.8)   # Pacific Northwest around Portland


def layer(src, name):
    return shp.Layer(str(src / name / f"{name}.shp"))


def enc(pts, unit, closed):
    """Integer path data: 'Mx,y x,y ... z' (implicit lineto)."""
    out, last = [], None
    for x, y in pts:
        p = (round(x * unit), round(-y * unit))
        if p != last:
            out.append(f"{p[0]},{p[1]}")
            last = p
    if len(out) < (3 if closed else 2):
        return ""
    return "M" + " ".join(out) + ("z" if closed else "")


def world_layer(src):
    L = layer(src, "ne_10m_admin_0_countries")
    paths = []
    for i in range(len(L)):
        g = L.geometry(i)
        if not g:
            continue
        d = []
        for ring in g:
            if ring_area(ring) < 0.6:          # islands below ~0.25 sq deg vanish at world scale
                continue
            s = simplify(ring, 0.2)
            e = enc(s, 10, True)
            if e:
                d.append(e)
        if d:
            paths.append("".join(d))
    return {"unit": 10, "countries": paths}


def region_layer(src, bbox):
    w, s, e, n = bbox
    pad = 0.5
    cb = (w - pad, s - pad, e + pad, n + pad)
    out = {"unit": 100, "bbox": [w, s, e, n]}

    L = layer(src, "ne_10m_admin_0_countries")
    land = []
    for i in L.where(bbox=cb):
        for ring in L.geometry(i) or []:
            c = clip_polygon(ring, *cb)
            if len(c) < 3 or ring_area(c) < 0.0004:
                continue
            ee = enc(simplify(c, 0.008), 100, True)
            if ee:
                land.append(ee)
    out["land"] = "".join(land)

    L = layer(src, "ne_10m_admin_1_states_provinces_lines")
    lines = []
    for i in L.where(pred=lambda a: a.get("ADM0_A3") in ("USA", "CAN"), bbox=cb):
        for part in L.geometry(i) or []:
            for seg in clip_polyline(part, *cb):
                ee = enc(simplify(seg, 0.008), 100, False)
                if ee:
                    lines.append(ee)
    out["states"] = "".join(lines)

    L = layer(src, "ne_10m_lakes")
    lakes = []
    for i in L.where(pred=lambda a: (a.get("scalerank") or 99) <= 9, bbox=cb):
        for ring in L.geometry(i) or []:
            c = clip_polygon(ring, *cb)
            if len(c) >= 3 and ring_area(c) > 0.002:
                ee = enc(simplify(c, 0.006), 100, True)
                if ee:
                    lakes.append(ee)
    out["lakes"] = "".join(lakes)

    L = layer(src, "ne_10m_rivers_lake_centerlines")
    rivers = []
    for i in L.where(pred=lambda a: (a.get("scalerank") or 99) <= 8 and a.get("featurecla") != "Lake Centerline", bbox=cb):
        d = []
        for part in L.geometry(i) or []:
            for seg in clip_polyline(part, *cb):
                ee = enc(simplify(seg, 0.008), 100, False)
                if ee:
                    d.append(ee)
        if d:
            rivers.append({"n": L.attrs[i].get("name_en") or L.attrs[i].get("name") or "", "d": "".join(d)})
    out["rivers"] = rivers

    L = layer(src, "ne_10m_populated_places_simple")
    places = []
    for i in L.where(bbox=(w, s, e, n)):
        a = L.attrs[i]
        pop = a.get("pop_max") or 0
        cap = (a.get("adm0cap") or 0) or (a.get("featurecla") or "").startswith("Admin-1 capital")
        if pop < 40000 and not cap:
            continue
        x, y = L.geometry(i)
        places.append([a.get("nameascii") or a.get("name"), round(x, 3), round(y, 3), int(pop), 1 if cap else 0])
    places.sort(key=lambda p: -p[3])
    out["places"] = places[:60]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(DEFAULT_SRC))
    ap.add_argument("--region", default=",".join(str(v) for v in DEFAULT_REGION))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    a = ap.parse_args()
    src = Path(a.src)
    bbox = tuple(float(v) for v in a.region.split(","))
    data = {
        "schema": 1,
        "source": "Natural Earth 1:10m (admin 0 countries, admin 1 lines, lakes, rivers, populated places)",
        "license": "Public domain - naturalearthdata.com",
        "built": time.strftime("%Y-%m-%d"),
        "world": world_layer(src),
        "region": region_layer(src, bbox),
    }
    Path(a.out).write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {a.out} ({Path(a.out).stat().st_size} bytes), "
          f"{len(data['world']['countries'])} countries, {len(data['region']['places'])} places, "
          f"{len(data['region']['rivers'])} rivers")


if __name__ == "__main__":
    main()
