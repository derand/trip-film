"""Builds skills/trip-film/assets/map/world.npz from Natural Earth 1:10m shapefiles (public domain).

  python tools/world.py <folder with ne_10m_*.zip from naturalearthdata.com> <world.npz>

Per layer: <layer>_xy, int32 lon and lat in 1/10000 degree, differences from point to point; <layer>_n, points of each
line; <layer>_hole, whether a ring is a hole. Rings are ordered from large to small, so that drawing them one over
another gives islands in lakes and lakes on islands.

Borders are those of Natural Earth, which draws who controls a place, with one change: the line between Crimea and the
rest of Ukraine, an inner one by international law, is left out.
"""
import pathlib
import struct
import sys
import zipfile

import numpy as np

LAYERS = {"land": ("ne_10m_land", "ne_10m_minor_islands"), "lake": ("ne_10m_lakes",), "ice": ("ne_10m_glaciated_areas",),
          "border": ("ne_10m_admin_0_boundary_lines_land",)}
TOLERANCE = 0.002  # degrees, about 200 m; the source is made for 1:10 000 000


def table(data: bytes) -> list[dict]:
    """The rows of a .dbf file."""
    n, head, size = struct.unpack("<IHH", data[4:12])
    cols, at = [], 32
    while data[at] != 13:
        cols.append((data[at:at + 11].split(b"\0")[0].decode(), data[at + 16]))
        at += 32
    out = []
    for i in range(n):
        p, row = head + i * size + 1, {}
        for name, width in cols:
            row[name] = data[p:p + width].decode("utf-8", "replace").strip(" \0")
            p += width
        out.append(row)
    return out


def wanted(row: dict) -> bool:
    return not row.get("FCLASS_UA", "").startswith("Admin-1")


def parts(data: bytes, rows: list[dict]):
    """Every ring or line of a shapefile with polygons (5) or lines (3)."""
    at, number = 100, -1
    while at < len(data):
        size = struct.unpack(">i", data[at + 4:at + 8])[0] * 2
        rec = data[at + 8:at + 8 + size]
        at, number = at + 8 + size, number + 1
        kind = struct.unpack("<i", rec[:4])[0] % 10
        if kind not in (3, 5) or not wanted(rows[number]):
            continue
        n, m = struct.unpack("<2i", rec[36:44])
        start = list(struct.unpack(f"<{n}i", rec[44:44 + 4 * n])) + [m]
        xy = np.frombuffer(rec, "<f8", 2 * m, 44 + 4 * n).reshape(-1, 2)
        for a, b in zip(start, start[1:]):
            yield xy[a:b]


def simple(p: np.ndarray, ring: bool) -> np.ndarray:
    """Douglas-Peucker."""
    keep = np.zeros(len(p), bool)
    keep[[0, -1]] = True
    todo = [(0, len(p) - 1)]
    if ring:  # both ends are the same point
        far = int(np.hypot(*(p - p[0]).T).argmax())
        keep[far] = True
        todo = [(0, far), (far, len(p) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        d, q = p[b] - p[a], p[a + 1:b] - p[a]
        length = np.hypot(*d)
        off = np.abs(d[0] * q[:, 1] - d[1] * q[:, 0]) / length if length else np.hypot(*q.T)
        k = int(off.argmax())
        if off[k] > TOLERANCE:
            keep[a + 1 + k] = True
            todo += [(a, a + 1 + k), (a + 1 + k, b)]
    return p[keep]


def area(p: np.ndarray) -> float:  # positive: clockwise, an outer ring
    x, y = (p - p[0]).T
    return float((x[1:] * y[:-1] - x[:-1] * y[1:]).sum() / 2)


def main(src: str, dst: str) -> None:
    out = {}
    for layer, names in LAYERS.items():
        lines = []
        for name in names:
            with zipfile.ZipFile(pathlib.Path(src) / f"{name}.zip") as z:
                for p in parts(z.read(f"{name}.shp"), table(z.read(f"{name}.dbf"))):
                    s = area(p)
                    q = np.round(simple(p, layer != "border") * 1e4).astype(np.int32)
                    if len(q) >= (2 if layer == "border" else 4):
                        lines.append((abs(s), s < 0, q))
        if layer != "border":
            lines.sort(key=lambda t: -t[0])
        out[layer + "_xy"] = np.concatenate([np.diff(q, axis=0, prepend=0) for _, _, q in lines])
        out[layer + "_n"] = np.array([len(q) for _, _, q in lines], np.int32)
        out[layer + "_hole"] = np.array([h for _, h, _ in lines])
        print(layer, len(lines), "lines", len(out[layer + "_xy"]), "points,", sum(h for _, h, _ in lines), "holes")
    np.savez_compressed(dst, **out)
    print(pathlib.Path(dst).stat().st_size / 1e6, "MB")


if __name__ == "__main__":
    main(*sys.argv[1:])
