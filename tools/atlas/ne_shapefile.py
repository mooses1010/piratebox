#!/usr/bin/env python3
"""
Minimal, read-only ESRI shapefile (.shp + .dbf) reader for the offline
atlas generator (docs/MAP-ATLAS-DESIGN.md). Stdlib only: this project
does not install packages (pyshp/fiona/GDAL are not available on the
Pi and are not needed for this subset).

Supported: shape types 1 (Point), 3 (PolyLine), 5 (Polygon), plus their
Z/M variants (11/13/15, 21/23/25 - the extra dimensions are ignored),
and dBASE III attribute tables with C/N/F/L/D fields. Natural Earth
ships UTF-8 attribute text (.cpg says so); we decode UTF-8 and fall
back to latin-1 per field rather than failing a whole layer.

Memory: geometry is read lazily. Opening a layer reads only the record
index (offset + bounding box from each record header) and the
attributes; parts/points are decoded on demand by `geometry(i)`, so a
40 MB admin-1 layer never needs to be held in RAM as Python objects on
a 1 GB Raspberry Pi.
"""
import struct
import sys
from array import array
from pathlib import Path

POINT_TYPES = {1, 11, 21}
LINE_TYPES = {3, 13, 23}
POLY_TYPES = {5, 15, 25}


class Layer:
    def __init__(self, shp_path):
        shp_path = Path(shp_path)
        self.name = shp_path.stem
        self._shp = open(shp_path, "rb")
        self.records = []   # list of (offset, shape_type, bbox or None)
        self._read_index()
        self.attrs = _read_dbf(shp_path.with_suffix(".dbf"))
        if len(self.attrs) != len(self.records):
            raise ValueError(f"{self.name}: {len(self.records)} shapes but {len(self.attrs)} attribute rows")

    def __len__(self):
        return len(self.records)

    def _read_index(self):
        f = self._shp
        head = f.read(100)
        if len(head) < 100 or struct.unpack(">i", head[:4])[0] != 9994:
            raise ValueError(f"{self.name}: not a shapefile")
        file_len = struct.unpack(">i", head[24:28])[0] * 2
        pos = 100
        while pos + 8 <= file_len:
            f.seek(pos)
            rec_hdr = f.read(12)
            if len(rec_hdr) < 12:
                break
            _num, clen = struct.unpack(">ii", rec_hdr[:8])
            stype = struct.unpack("<i", rec_hdr[8:12])[0]
            bbox = None
            if stype in POINT_TYPES:
                x, y = struct.unpack("<2d", f.read(16))
                bbox = (x, y, x, y)
            elif stype in LINE_TYPES or stype in POLY_TYPES:
                bbox = struct.unpack("<4d", f.read(32))
            self.records.append((pos + 8, stype, bbox))
            pos += 8 + clen * 2

    def geometry(self, i):
        """Point -> (x, y); PolyLine/Polygon -> list of parts, each a list
        of (x, y). Null shapes -> None."""
        off, stype, _bbox = self.records[i]
        f = self._shp
        if stype == 0:
            return None
        if stype in POINT_TYPES:
            f.seek(off + 4)
            return struct.unpack("<2d", f.read(16))
        f.seek(off + 4 + 32)
        nparts, npoints = struct.unpack("<2i", f.read(8))
        parts = array("i")
        parts.frombytes(f.read(4 * nparts))
        pts = array("d")
        pts.frombytes(f.read(16 * npoints))
        if parts.itemsize != 4 or pts.itemsize != 8:
            raise RuntimeError("unexpected array item sizes")
        if sys.byteorder != "little":
            parts.byteswap()
            pts.byteswap()
        out = []
        bounds = list(parts) + [npoints]
        for p in range(nparts):
            a, b = bounds[p], bounds[p + 1]
            seg = pts[2 * a:2 * b]
            out.append(list(zip(seg[0::2], seg[1::2])))
        return out

    def where(self, pred=None, bbox=None):
        """Indices of records whose attributes satisfy pred (dict -> bool)
        and whose bounding box intersects bbox (minx, miny, maxx, maxy)."""
        for i, (_o, _t, rb) in enumerate(self.records):
            if bbox is not None and rb is not None:
                if rb[2] < bbox[0] or rb[0] > bbox[2] or rb[3] < bbox[1] or rb[1] > bbox[3]:
                    continue
            if pred is not None and not pred(self.attrs[i]):
                continue
            yield i


def _read_dbf(path):
    data = Path(path).read_bytes()
    nrec, hlen, rlen = struct.unpack("<IHH", data[4:12])
    fields = []
    pos = 32
    while data[pos] != 0x0D:
        d = data[pos:pos + 32]
        name = d[:11].split(b"\0")[0].decode("ascii", "replace")
        ftype = chr(d[11])
        flen = d[16]
        fields.append((name, ftype, flen))
        pos += 32
    rows = []
    for r in range(nrec):
        base = hlen + r * rlen
        rec = data[base:base + rlen]
        off = 1  # deletion flag
        row = {}
        for name, ftype, flen in fields:
            raw = rec[off:off + flen]
            off += flen
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                txt = raw.decode("latin-1")
            txt = txt.strip().strip("\0").strip()
            if ftype in ("N", "F"):
                if txt in ("", "*" * len(txt)):
                    val = None
                else:
                    try:
                        val = float(txt) if ("." in txt or "e" in txt.lower()) else int(txt)
                    except ValueError:
                        val = None
            elif ftype == "L":
                val = txt.upper() in ("Y", "T")
            else:
                val = txt
            row[name] = val
        rows.append(row)
    return rows
