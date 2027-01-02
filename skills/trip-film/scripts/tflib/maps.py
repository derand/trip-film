"""Animated maps: a flight from one place to the next, or a whole trip drawing itself; full picture or a small card.

Land, lakes, glaciers and borders come from assets/map/world.npz (Natural Earth, public domain; made by tools/world.py
of the repository for 1:10 million, so close to a town the coast is rough). Roads and the route come from geo.py.
Everything is calculated in Mercator units: x is the longitude in radians, y grows to the north.
"""
import functools
import math
import pathlib
import subprocess
from datetime import date

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import caption, ff, geo, shots
from .project import Project, TfError, read_tsv

WORLD = pathlib.Path(__file__).resolve().parents[2] / "assets/map/world.npz"
SEA, LAND = (22, 38, 56), (206, 198, 172)
LIGHT = {"sea": SEA, "shoal": (33, 56, 78), "land": LAND, "edge": (240, 236, 222), "ice": (238, 244, 250), "road": (163, 142, 108),
         "border": (150, 128, 118)}
DARK = {"sea": (14, 22, 33), "shoal": (20, 31, 45), "land": (50, 60, 71), "edge": (98, 110, 121), "ice": (84, 98, 112),
        "road": (77, 87, 97), "border": (112, 118, 126)}  # under the numbers at the end of the film
TRAIL, LEG, PIN, INK, CASE = (255, 255, 255), (255, 134, 38), (255, 110, 34), (12, 16, 22), (104, 80, 62)
# a road class is drawn while the picture is less than this many km high; it fades over a factor of two
SHOWN = {"motorway": 2400, "trunk": 1200, "primary": 700, "secondary": 260, "tertiary": 120, "unclassified": 45,
         "residential": 16, "living_street": 16, "track": 22, "path": 12}
WIDE = {"motorway": 2.4, "trunk": 2.2, "primary": 1.8, "secondary": 1.4, "track": 0.8, "path": 0.7}
VERSION = 8  # part of the cache keys: raise it when the same map looks different
S = 2  # drawn twice as large, for smooth edges
CARD = (0.25, 0.33)  # share of the film's width and height
OSM = "© OpenStreetMap contributors"


def merc(lon, lat):
    lat = np.clip(np.asarray(lat, float), -85, 85)
    return np.stack([np.radians(np.asarray(lon, float)), np.arcsinh(np.tan(np.radians(lat)))], -1)


def km_high(view) -> float:
    return view[2] * 6371 / math.cosh(view[1])


def ease(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return t * t * t * (t * (6 * t - 15) + 10)


def mix(a, b, k: float) -> tuple:
    return tuple(round(x + (y - x) * k) for x, y in zip(a, b))


@functools.cache
def world() -> dict[str, tuple]:
    """layer -> (list of rings or lines, their corners, which are holes)"""
    out = {}
    with np.load(WORLD) as z:
        for k in ("land", "lake", "ice", "border"):
            d, n = z[k + "_xy"].astype(np.int64), z[k + "_n"]
            end = np.cumsum(n)
            c = np.cumsum(d, axis=0)
            c -= np.repeat(np.concatenate([[[0, 0]], c[end[:-1] - 1]]), n, axis=0)  # every line starts from zero
            xy = merc(c[:, 0] / 1e4, c[:, 1] / 1e4)
            first = end - n
            corners = np.hstack([np.minimum.reduceat(xy, first), np.maximum.reduceat(xy, first)])
            out[k] = np.split(xy, end[:-1]), corners, z[k + "_hole"]
    return out


def clip_ring(p: np.ndarray, w: float, h: float) -> np.ndarray:
    """Sutherland-Hodgman, so that a continent costs as much as what is seen of it."""
    for axis, limit, sign in ((0, 0, 1), (0, w, -1), (1, 0, 1), (1, h, -1)):
        if len(p) < 3:
            return p[:0]
        d = (p[:, axis] - limit) * sign
        q, e = np.roll(p, -1, 0), np.roll(d, -1)
        cross = (d >= 0) != (e >= 0)
        with np.errstate(divide="ignore", invalid="ignore"):
            cut = p + (q - p) * (d / (d - e))[:, None]
        both = np.stack([p, cut], 1).reshape(-1, 2)
        p = both[np.stack([d >= 0, cross], 1).ravel()]
    return p


def thin(p: np.ndarray, step: float = 1.0) -> np.ndarray:
    """Points that fall on the same dot as the one before add nothing."""
    if len(p) < 3:
        return p
    q = np.round(p / step)
    keep = np.append(True, (q[1:] != q[:-1]).any(1))
    keep[-1] = True
    return p[keep]


def joined(ways: list) -> list[np.ndarray]:
    """Pieces of road that continue each other become one line."""
    return [merc(a[:, 0], a[:, 1]) for a in (np.array(w, float) / 1e5 for w in geo.chained(ways))]


def inside(p: list, b: tuple) -> list[list]:
    """The parts of a line that lie in the box (west, south, east, north)."""
    out: list[list] = []
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        t0, t1 = 0.0, 1.0
        for d, a in ((x0 - x1, x0 - b[0]), (x1 - x0, b[2] - x0), (y0 - y1, y0 - b[1]), (y1 - y0, b[3] - y0)):
            if d == 0:
                if a < 0:
                    t0 = 2.0
            elif d < 0:
                t0 = max(t0, a / d)
            else:
                t1 = min(t1, a / d)
        if t0 >= t1:
            continue
        s, e = (x0 + (x1 - x0) * t0, y0 + (y1 - y0) * t0), (x1, y1) if t1 == 1 else (x0 + (x1 - x0) * t1, y0 + (y1 - y0) * t1)
        if t0 == 0 and out and out[-1][-1] == s:
            out[-1].append(e)
        else:
            out.append([s, e])
    return out


def seas(coast: list, b: tuple) -> list[tuple[list, bool]] | None:
    """Rings of sea (False) and of islands in it (True) inside the box; the land lies to the left of every coast line.
    None when the lines do not fit together."""
    w, s, e, n = b
    rings, open_ = [], []
    lines: dict = {p[0]: p for p in (tuple(map(tuple, c)) for c in coast)}  # a coast never branches and keeps its direction
    while lines:
        line = list(lines.pop(next(iter(lines))))
        while line[-1] in lines:
            line += lines.pop(line[-1])[1:]
        open_.append(line)
    merged: list[list] = []
    for line in open_:  # a line may have been begun in its middle
        for m in merged:
            if m[0] == line[-1]:
                m[:0] = line[:-1]
                break
        else:
            merged.append(line)
    pieces = []
    for line in merged:
        if line[0] == line[-1] and all(w < x < e and s < y < n for x, y in line):
            turn = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(line, line[1:]))
            rings.append((line, turn > 0))
            continue
        cut = inside(line, b)
        if line[0] == line[-1] and len(cut) > 1 and cut[0][0] == line[0] == cut[-1][-1]:
            cut[0] = cut.pop() + cut[0][1:]
        pieces += cut

    def along(p) -> float | None:
        """Where on the edge of the box, clockwise from its north-west corner, 0..4."""
        x, y, near = (p[0] - w) / (e - w), (p[1] - s) / (n - s), 1e-6
        return (x if y > 1 - near else 2 - y if x > 1 - near else 3 - x if y < near else 3 + y if x < near else None)
    ends = [(along(p[0]), along(p[-1])) for p in pieces]
    if any(None in q for q in ends):
        return None
    corner = {1: (e, n), 2: (e, s), 3: (w, s), 4: (w, n)}
    left = set(range(len(pieces)))
    while left:
        i = first = min(left)
        ring: list = []
        while True:
            left.discard(i)
            ring += pieces[i]
            at = ends[i][1]
            i, gap = min(((j, (ends[j][0] - at) % 4) for j in left | {first}), key=lambda t: t[1])
            ring += [corner[(k - 1) % 4 + 1] for k in range(math.floor(at) + 1, math.floor(at + gap) + 1)]
            if i == first:
                break
        rings.append((ring, False))
    if rings and not pieces and all(land for _, land in rings):
        rings.append(([(w, s), (w, n), (e, n), (e, s)], False))  # only islands: the rest is sea
    return rings


class Water:
    """Real water of one region, drawn over the coarse world map."""

    def __init__(self, d: dict):
        s, w, n, e = d["box"]
        near = lambda p: [(x / 1e5 + (360 if x / 1e5 < w - 180 else 0), y / 1e5) for x, y in p]
        ring = lambda p: merc(*np.array(p, float).T)
        sea = seas([near(p) for p in d["coast"]], (w, s, e, n))
        self.box = None if sea is None else ring([(w, s), (w, n), (e, n), (e, s)])
        every = [(ring(p), "land" if land else "sea") for p, land in sea or []]
        every += [(ring(near(p)), "shoal" if k == "water" else "land") for k in ("water", "hole") for p in d[k]]
        size = lambda p: abs(float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - p[:, 1] * np.roll(p[:, 0], -1))))
        self.rings = sorted(every, key=lambda r: -size(r[0]))  # an island in a lake on an island
        self.corners = np.array([[*p.min(0), *p.max(0)] for p, _ in self.rings]).reshape(-1, 4)
        rivers = [ring(near(p)) for p in geo.chained(d["river"])]
        self.rivers = (np.concatenate(rivers), np.array([len(r) for r in rivers]),
                       np.array([[*r.min(0), *r.max(0)] for r in rivers])) if rivers else None


class Trip:
    """What all maps of one film share."""

    def __init__(self, pr: Project):
        self.stops, r = geo.places(pr), geo.route(pr)
        self.by = {s["place"]: s for s in self.stops}
        pts = np.array(r["points"], float)
        pts[:, 0] = np.unwrap(pts[:, 0], period=360)  # across the date line without going round the world
        self.pts, self.pins, self.legs = merc(pts[:, 0], pts[:, 1]), r["pins"], r["legs"]
        # class -> all points, points of each line, corners of each line
        self.roads = {k: (np.concatenate(v), np.array([len(a) for a in v]), np.array([[*a.min(0), *a.max(0)] for a in v]))
                      for k, w in geo.load_roads(pr).items() if (v := joined(w))}
        self.water = [Water(d) for d in geo.load_water(pr)]
        self.osm = bool(self.roads or self.water)
        font = pr.conf.get("font")
        self.bold, self.regular = font or caption.BOLD, font or caption.REGULAR

    def at(self, place: int) -> np.ndarray:
        return self.pts[self.pins[place]]

    def pieces(self, a: int, b: int) -> list[tuple[str, np.ndarray]]:
        """The route between two points as (kind, line); a flight is an arc."""
        out = []
        for i, j, kind in self.legs:
            i, j = max(i, a), min(j, b)
            if i >= j:
                continue
            p = self.pts[i:j + 1]
            if kind == "air":
                (x0, y0), (x1, y1) = p[0], p[-1]
                bend = 0.2 if x1 >= x0 else -0.2  # always upwards
                c = np.array([(x0 + x1) / 2 - (y1 - y0) * bend, (y0 + y1) / 2 + (x1 - x0) * bend])
                t = np.linspace(0, 1, 90)[:, None]
                p = (1 - t) ** 2 * p[0] + 2 * t * (1 - t) * c + t * t * p[-1]
            if out and out[-1][0] == kind:
                out[-1] = kind, np.vstack([out[-1][1], p[1:]])
            else:
                out.append((kind, p))
        return out

    def share(self, a: int, p: int, b: int) -> float:
        """How much of the way from a to b is behind when p is reached."""
        long = [sum(float(np.hypot(*np.diff(q, axis=0).T).sum()) for _, q in self.pieces(a, z)) for z in (p, b)]
        return long[0] / max(long[1], 1e-12)

    # -- where the camera stands: (x, y of the middle, height) ---------------------------------------------------
    def least(self, y: float) -> float:
        """Closer than this there is nothing to see: the coast is rough, and without roads the land is empty."""
        return (5 if "residential" in self.roads else 45) / 6371 * math.cosh(y)

    def fit(self, p: np.ndarray, ratio: float, room: float = 1.45) -> tuple[float, float, float]:
        lo, hi = p.min(0), p.max(0)
        x, y = (lo + hi) / 2
        return x, y, min(max((hi[1] - lo[1]) * room, (hi[0] - lo[0]) * room / ratio, self.least(y)), 4.5)

    def region(self, place: int, ratio: float, ways: bool = False) -> tuple[float, float, float] | None:
        """All stops of the region a place lies in, and the whole island when it is not much larger; None for a lone place.
        ways: also the roads between these stops, which may lead far around."""
        here = self.by[place]["at"]
        g = next(g for g in geo.groups([s["at"] for s in self.stops]) if any(self.stops[i]["at"] == here for i in g))
        pts, p = np.array([self.at(self.stops[i]["place"]) for i in g]), self.at(place)
        if ways:
            pins = [self.pins[self.stops[i]["place"]] for i in g]
            pts = np.vstack([pts] + [q for i, j, a, b in zip(g, g[1:], pins, pins[1:]) if j == i + 1
                                     for kind, q in self.pieces(a, b) if kind != "air"])
        view = self.fit(pts, ratio)
        shapes, corners, hole = world()["land"]
        for t in (-2 * math.pi, 0, 2 * math.pi):
            c = corners + [t, 0, t, 0]
            for i in np.flatnonzero((c[:, 0] <= p[0]) & (c[:, 2] >= p[0]) & (c[:, 1] <= p[1]) & (c[:, 3] >= p[1]) & ~hole):
                whole = self.fit(np.vstack([pts, c[i].reshape(2, 2)]), ratio, 1.25)
                if view[2] < whole[2] < 3 * view[2]:
                    view = whole
        return view if len(g) > 1 else None

    def near(self, place: int, ratio: float) -> tuple[float, float, float]:
        """Around one place: a part of the region it lies in."""
        here = self.by[place]["at"]
        g = next(g for g in geo.groups([s["at"] for s in self.stops]) if any(self.stops[i]["at"] == here for i in g))
        x, y = self.at(place)
        whole = self.fit(np.array([self.at(self.stops[i]["place"]) for i in g]), ratio)[2]
        alone = 500 / 6371 * math.cosh(y) if len(g) == 1 and len(self.stops) > 1 else 0  # show the country around it
        return x, y, max(whole * 0.45, self.least(y), alone)

    def seen(self, spec: str, ratio: float) -> float:
        """How long the way of a map looks, as a share of the picture's height; 1 when it surely shows."""
        a, b, one = choose([s["place"] for s in self.stops], spec)
        if not one or a == b or geo.km(self.by[a]["at"], self.by[b]["at"]) > geo.FAR:
            return 1.0
        way = np.vstack([p for _, p in self.pieces(self.pins[a], self.pins[b])] or [self.at(b)[None]])
        return float(np.hypot(*np.ptp(way, axis=0)) / self.near(b, ratio)[2])


def spot(trip: Trip, place: int, n: int, fps: int, size: tuple[int, int], unit: float):
    """Where a place is: the region with all stops as dots, and a pin that falls and goes on sending waves. No way, no names."""
    pic, ratio = Picture(trip, size, unit), size[0] / size[1]
    v, t0 = trip.region(place, ratio) or trip.near(place, ratio), 0.55
    here, rest = pic.px(trip.at(place), v), [pic.px(trip.at(s["place"]), v) for s in trip.stops if s["at"] != trip.by[place]["at"]]
    for f in range(n):
        im, k = pic.ground(v), (f / fps - t0) / 0.45
        d = ImageDraw.Draw(im, "RGBA")
        for q in rest:
            pic.dot(d, q, 0.7)
        if k > 0:
            if k > 1:
                wave = (f / fps - t0 - 0.45) % 1.5 / 1.5
                r = 18 * pic.u * (1 + 2.6 * wave)
                d.ellipse([here[0] - r, here[1] - r * 0.5, here[0] + r, here[1] + r * 0.5], outline=(*PIN, round(230 * (1 - wave))), width=round(4 * pic.u))
            pic.pin(d, here, 1.35, drop=0 if k >= 1 else abs(math.cos(k * math.pi * 1.5)) * (1 - k) ** 2 * pic.h * 0.3)
        yield pic.finish(im, d)


def choose(trip_places: list[int], spec: str) -> tuple[int, int, bool]:
    """'all', '3' (from the place before it) or '2-5' -> first and last place, and whether it is one flight."""
    if spec == "all":
        return trip_places[0], trip_places[-1], False
    a, dash, b = spec.partition("-")
    if not a.isdigit() or (dash and not b.isdigit()):
        raise ValueError(f"'{spec}' must look like all, 3 or 2-5")
    a, b = int(a), int(b or a)
    for x in (a, b):
        if x not in trip_places:
            raise ValueError(f"places.tsv has no visible place {x}")
    i, j = trip_places.index(a), trip_places.index(b)
    if i == j:
        return trip_places[max(0, i - 1)], b, True
    if j < i:
        raise ValueError(f"place {b} comes before place {a}")
    return a, b, j == i + 1


class Picture:
    def __init__(self, trip: Trip, size: tuple[int, int], unit: float, colours: dict = LIGHT):
        self.colours = colours
        self.trip, self.w, self.h = trip, size[0] * S, size[1] * S
        self.u = unit * S  # one point of a 1080p picture
        self.last: tuple = (None, None)
        self.big, self.small = (ImageFont.truetype(trip.bold, round(k * self.u)) for k in (34, 26))
        self.tiny = ImageFont.truetype(trip.regular, max(round(15 * self.u), 11 * S))

    def px(self, p: np.ndarray, v) -> np.ndarray:
        k = self.h / v[2]
        return np.stack([(p[..., 0] - v[0]) * k + self.w / 2, (v[1] - p[..., 1]) * k + self.h / 2], -1)

    def seen(self, corners: np.ndarray, v, margin: float = 1.1) -> np.ndarray:
        hx, hy = v[2] * self.w / self.h / 2 * margin, v[2] / 2 * margin
        return np.flatnonzero((corners[:, 0] < v[0] + hx) & (corners[:, 2] > v[0] - hx) & (corners[:, 1] < v[1] + hy)
                              & (corners[:, 3] > v[1] - hy))

    def ground(self, v) -> Image.Image:
        if self.last[0] == v:
            return self.last[1].copy()
        c = self.colours
        im = Image.new("RGB", (self.w, self.h), c["sea"])
        d, u, edge = ImageDraw.Draw(im), self.u, 30 * self.u
        turns = [t for t in (-2 * math.pi, 0, 2 * math.pi) if abs(v[0] - t) < math.pi + v[2] * self.w / self.h]

        def rings(layer: str):
            shapes, corners, hole = world()[layer]
            for t in turns:
                w = (v[0] - t, *v[1:])
                for i in self.seen(corners, w):
                    p = clip_ring(thin(self.px(shapes[i], w)) + edge, self.w + 2 * edge, self.h + 2 * edge) - edge
                    if len(p) > 2:
                        yield p.ravel().tolist(), bool(hole[i])
        land = list(rings("land"))
        for p, _ in land:
            d.line(p + p[:2], fill=c["shoal"], width=round(13 * u), joint="curve")
        for p, hole in land:
            d.polygon(p, fill=c["sea"] if hole else c["land"])
            d.line(p + p[:2], fill=c["edge"], width=max(1, round(1.4 * u)))
        for p, hole in rings("ice"):
            d.polygon(p, fill=c["land"] if hole else c["ice"])
        for p, hole in rings("lake"):
            d.polygon(p, fill=c["land"] if hole else c["shoal"])
        for water in self.trip.water:
            for t in turns:
                self.real_water(d, water, (v[0] - t, *v[1:]))
        high = km_high(v)
        for kind in [*reversed(geo.PATHS), *reversed(geo.CLASSES)]:
            k = min(1.0, math.log2(max(1.0, 2 * SHOWN[kind] / high)))
            if kind in self.trip.roads and k > 0:
                self.lines(d, self.trip.roads[kind], v, mix(c["land"], c["road"], k), WIDE.get(kind, 1.1) * u)
        shapes, corners, _ = world()["border"]
        for t in turns:
            w = (v[0] - t, *v[1:])
            for i in self.seen(corners, w):
                self.dashes(d, thin(self.px(shapes[i], w)), c["border"], 2 * u, 9 * u, 6 * u)
        self.last = v, im
        return im.copy()

    def real_water(self, d, water: Water, v) -> None:
        c, edge = self.colours, 30 * self.u

        def fill(p, colour):
            p = clip_ring(thin(self.px(p, v)) + edge, self.w + 2 * edge, self.h + 2 * edge) - edge
            if len(p) > 2:
                d.polygon(p.ravel().tolist(), fill=c[colour])
        if water.box is not None:
            fill(water.box, "land")
        dot = v[2] / self.h * 1.5
        big = (water.corners[:, 2:] - water.corners[:, :2]).max(1) > dot
        for i in self.seen(water.corners, v):
            if big[i]:
                fill(*water.rings[i])
        if water.rivers:
            k = min(1.0, math.log2(max(1.0, 2 * 160 / km_high(v))))
            if k > 0:
                self.lines(d, water.rivers, v, mix(c["land"], c["shoal"], k), 2.2 * self.u)

    def dashes(self, d, p: np.ndarray, fill, width: float, on: float, off: float) -> None:
        if len(p) < 2:
            return
        s = np.append(0, np.cumsum(np.hypot(*np.diff(p, axis=0).T)))
        a = np.arange(0, s[-1], on + off)
        q = np.stack([np.interp(t, s, p[:, k]) for t in (a, np.minimum(a + on, s[-1])) for k in (0, 1)], 1)
        q = q[(q[:, 0] > -50) & (q[:, 0] < self.w + 50) & (q[:, 1] > -50) & (q[:, 1] < self.h + 50)]
        for x in q.tolist():
            d.line(x, fill=fill, width=max(1, round(width)))

    def lines(self, d, roads: tuple, v, fill, width: float) -> None:
        """All roads of one class at once: there are thousands of them in every picture."""
        flat, n, corners = roads
        show = np.zeros(len(n), bool)
        show[self.seen(corners, v)] = True
        if not show.any():
            return
        p, n = self.px(flat[np.repeat(show, n)], v), n[show]
        first = np.cumsum(n) - n
        keep = np.append(True, (np.round(p[1:]) != np.round(p[:-1])).any(1))
        keep[first] = keep[first + n - 1] = True
        n = np.add.reduceat(keep.astype(int), first)
        xy, at, width = p[keep].ravel().tolist(), 0, max(1, round(width))
        for k in (2 * n).tolist():
            d.line(xy[at:at + k], fill=fill, width=width, joint="curve" if width > 3 else None)
            at += k

    def way(self, d, pieces, v, part: float, fill, width: float, casing=None) -> None:
        """The first part (0..1) of the route."""
        lines = [(k, self.px(p, v)) for k, p in pieces]
        long = [float(np.hypot(*np.diff(p, axis=0).T).sum()) for _, p in lines]
        left = part * sum(long)
        for (kind, p), n in zip(lines, long):
            if left <= 0:
                break
            if left < n:
                s = np.append(0, np.cumsum(np.hypot(*np.diff(p, axis=0).T)))
                i = min(max(1, int(np.searchsorted(s, left))), len(s) - 1)
                f = min(1.0, (left - s[i - 1]) / max(s[i] - s[i - 1], 1e-9))
                p = np.vstack([p[:i], p[i - 1] + (p[i] - p[i - 1]) * f])
            left -= n
            p = thin(p)
            if kind == "air":
                self.dashes(d, p, fill, width, 5 * width, 3 * width)
                continue
            flat = p.ravel().tolist()
            if casing:
                d.line(flat, fill=casing, width=round(width * 2.3), joint="curve")
            d.line(flat, fill=fill, width=max(1, round(width)), joint="curve")

    def dot(self, d, p, k: float = 1.0) -> None:
        r = 6.5 * self.u * k
        d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=(255, 255, 255), outline=INK, width=round(2.2 * self.u))

    def pin(self, d, p, k: float = 1.0, drop: float = 0.0) -> None:
        r, x, y = 15 * self.u * k, p[0], p[1] - drop
        d.ellipse([x - r * 0.7, p[1] - r * 0.25, x + r * 0.7, p[1] + r * 0.25], fill=(0, 0, 0, 90))
        d.polygon([(x, y), (x - r * 0.87, y - r * 1.6), (x + r * 0.87, y - r * 1.6)], fill=PIN)
        d.ellipse([x - r, y - r * 3.1, x + r, y - r * 1.1], fill=PIN)
        d.ellipse([x - r * 0.42, y - r * 2.52, x + r * 0.42, y - r * 1.68], fill=(255, 255, 255))

    def label_box(self, text: str, font, x: float, y: float) -> tuple[float, float, float, float]:
        """Around text whose middle is at x and whose top is at y, inside the picture."""
        w, h = font.getlength(text) + 20 * self.u, font.size * 1.45
        x = min(max(x - w / 2, 14 * self.u), self.w - w - 14 * self.u)
        y = min(max(y, 14 * self.u), self.h - h - 14 * self.u)
        return x, y, x + w, y + h

    @staticmethod
    def write(im: Image.Image, at, text: str, font, colour, k: float = 1.0, anchor: str = "la") -> None:
        """Text that can be faint: Pillow's own ignores the transparency of its colour."""
        if k <= 0 or not text:
            return
        x0, y0, x1, y1 = font.getbbox(text, anchor=anchor)
        mask = Image.new("L", (math.ceil(x1 - x0) + 4, math.ceil(y1 - y0) + 4), 0)
        ImageDraw.Draw(mask).text((2 - x0, 2 - y0), text, font=font, fill=round(255 * min(1.0, k)), anchor=anchor)
        im.paste(colour, (round(at[0] + x0) - 2, round(at[1] + y0) - 2), mask)

    def label(self, im, d, text: str, font, box, k: float) -> None:
        if text and k > 0:
            d.rounded_rectangle(box, radius=7 * self.u, fill=(*INK, round(185 * k)))
            self.write(im, ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), text, font, (255, 255, 255), k, "mm")

    def finish(self, im: Image.Image, d) -> Image.Image:
        if self.trip.osm:  # the licence of the road data asks for it on the picture
            d.text((self.w - 10 * self.u, self.h - 8 * self.u), OSM, font=self.tiny, fill=(255, 255, 255, 215), anchor="rs",
                   stroke_width=round(1.5 * self.u), stroke_fill=(*INK, 150))
        return im.reduce(S)


def frames(trip: Trip, spec: str, n: int, fps: int, size: tuple[int, int], unit: float):
    order = [s["place"] for s in trip.stops]
    a, b, one = choose(order, spec)
    pic, ratio, dur = Picture(trip, size, unit), size[0] / size[1], n / fps
    ia, ib = trip.pins[a], trip.pins[b]
    before, now = trip.pieces(0, ia), trip.pieces(ia, ib)
    t0, t1 = min(1.2, dur * 0.17), dur - min(2.6, dur * 0.38)
    name = lambda p: trip.by[p]["name"]
    everything = np.vstack([p for _, p in now]) if now else trip.at(b)[None]

    if one:
        end, need = trip.near(b, ratio), trip.fit(everything, ratio, 1.35)[2]
        if a == b:  # the first map of a film: from the whole trip to where it begins
            start = trip.fit(trip.pts, ratio)
            start = (*start[:2], max(start[2], end[2] * 1.8))
        else:
            start = trip.near(a, ratio)
            start = (*start[:2], max(start[2], end[2], need * 0.4 if geo.km(trip.by[a]["at"], trip.by[b]["at"]) > geo.FAR else 0))
        bump = max(0.0, math.log(need / math.sqrt(start[2] * end[2]))) if a != b else 0.0
        past = order[:order.index(a)]
        # after a flight to another region: land over all of it, look around, then come closer
        land = trip.region(b, ratio) if a != b and geo.km(trip.by[a]["at"], trip.by[b]["at"]) > geo.FAR else None
        if land and land[2] < end[2] * 1.3:
            land = None
        stay, down = 0.0, 0.0
        if land:
            t0 = min(1.2, dur * 0.12)
            t1, stay, down = t0 + (dur - t0) * 0.48, dur * 0.09, dur * 0.2
            bump = max(0.0, math.log(need / math.sqrt(start[2] * land[2])))
        # the name goes to the side the route does not come from
        tail = everything[-max(2, len(everything) // 6):, 1].mean() if a != b else math.inf
        above = -(62 * pic.u + pic.big.size * 1.45) if tail < trip.at(b)[1] else 12 * pic.u
        for f in range(n):
            t = f / fps
            c = ease((t - t0) / (t1 - t0))
            goal = land or end
            v = tuple(p + (q - p) * c for p, q in zip(start[:2], goal[:2])) + (
                math.exp(math.log(start[2]) * (1 - c) + math.log(goal[2]) * c + bump * math.sin(math.pi * c)),)
            if land and t > t1 + stay:
                k = ease((t - t1 - stay) / down)
                high = math.exp(math.log(land[2]) * (1 - k) + math.log(end[2]) * k)
                k = (land[2] - high) / (land[2] - end[2])  # moving sideways as fast as closer: the place glides to the middle
                v = land[0] + (end[0] - land[0]) * k, land[1] + (end[1] - land[1]) * k, high
            im = pic.ground(v)
            d = ImageDraw.Draw(im, "RGBA")
            pic.way(d, before, v, 1, TRAIL, 3.2 * pic.u)
            for p in past:
                pic.dot(d, pic.px(trip.at(p), v), 0.75)
            if a != b:
                pic.way(d, now, v, c, LEG, 6 * pic.u, CASE)
                q = pic.px(trip.at(a), v)
                k = 1 - ease((t - t0) / 0.6)
                pic.dot(d, q)
                if k > 0.02:
                    pic.pin(d, q, k)
                pic.label(im, d, name(a), pic.big, pic.label_box(name(a), pic.big, q[0], q[1] + 12 * pic.u), k)
            q, k = pic.px(trip.at(b), v), (t - t1 + 0.25) / 0.45
            if k > 0:
                fall = 0 if k >= 1 else abs(math.cos(k * math.pi * 1.5)) * (1 - k) ** 2
                if k > 1:
                    wave = (t - t1) % 1.5 / 1.5
                    r = 15 * pic.u * (1 + 2.4 * wave)
                    d.ellipse([q[0] - r, q[1] - r * 0.45, q[0] + r, q[1] + r * 0.45], outline=(*PIN, round(220 * (1 - wave))),
                              width=round(3 * pic.u))
                pic.pin(d, q, drop=fall * pic.h * 0.25)
            pic.label(im, d, name(b), pic.big, pic.label_box(name(b), pic.big, q[0], q[1] + above), ease((t - t1) / 0.4))
            yield pic.finish(im, d)
        return

    # several places: the picture stands still and the route draws itself
    v = trip.fit(everything, ratio)
    long = np.append(0, np.cumsum([np.hypot(*np.diff(p, axis=0).T).sum() for _, p in now]))
    inside = order[order.index(a):order.index(b) + 1]
    when, taken, labels = {}, [], {}
    for p in inside:  # how much of the route is drawn when it reaches the place
        done = trip.pieces(ia, trip.pins[p])
        when[p] = sum(np.hypot(*np.diff(q, axis=0).T).sum() for _, q in done) / max(long[-1], 1e-12)
    first = {p: min(when[q] for q in inside if name(q) == name(p)) if name(p) else when[p] for p in inside}  # a place seen twice
    dots = {p: pic.px(trip.at(p), v) for p in inside}
    r = 9 * pic.u
    blocked = [(q[0] - r, q[1] - r, q[0] + r, q[1] + r) for q in dots.values()]
    hit = lambda x, y: x[0] < y[2] and y[0] < x[2] and x[1] < y[3] and y[1] < x[3]
    for p in sorted(inside, key=lambda p: -int(trip.by[p]["files"] or 10 ** 6)):  # the places with most pictures first
        if not name(p) or name(p) in {name(x) for x in labels}:
            continue
        w, h = pic.small.getlength(name(p)) / 2 + 10 * pic.u, pic.small.size * 1.45
        x, y = dots[p]
        for dx, dy in ((0, 13), (0, -13 - h / pic.u), (w / pic.u + 14, -h / pic.u / 2), (-w / pic.u - 14, -h / pic.u / 2)):
            box = pic.label_box(name(p), pic.small, x + dx * pic.u, y + dy * pic.u)
            if not any(hit(box, o) for o in taken + blocked):
                taken.append(box)
                labels[p] = box
                break
    for f in range(n):
        t = f / fps
        c = ease((t - t0 * 0.6) / (t1 - t0 * 0.6))
        im = pic.ground(v)
        d = ImageDraw.Draw(im, "RGBA")
        pic.way(d, now, v, c, LEG, 6 * pic.u, CASE)
        for p in inside:
            if c >= when[p] - 1e-6:
                pic.dot(d, dots[p])
        speed = dur * 0.5
        for p, box in labels.items():
            pic.label(im, d, name(p), pic.small, box, min(1.0, max(0.0, (c - first[p]) * speed * 2.5 + (0.35 if c >= 1 else 0)
                                                               + (max(0, t - t1) * 3 if c >= first[p] else 0))))
        yield pic.finish(im, d)


def number(v: float) -> str:
    return f"{round(v):,}".replace(",", "\u202f")


def facts(pr: Project) -> dict[str, float]:
    """What can be counted without asking anyone."""
    ok = [r for r in read_tsv(pr.table) if r["state"] == "ok" and not pr.excluded(r["file"])]
    days = {r["date"][:10] for r in ok if r["date"]}
    out = {"photos": sum(r["kind"] == "photo" for r in ok), "videos": sum(r["kind"] == "video" for r in ok),
           "days with pictures": len(days)}
    if days:
        out["days from the first to the last"] = (date.fromisoformat(max(days)) - date.fromisoformat(min(days))).days + 1
    try:
        r = geo.route(pr)
        out |= {"km": round(r["km"]), "places with a name": len({p["name"] for p in geo.places(pr) if p["name"]}),
                "km by air": round(sum(geo.km(r["points"][i][::-1], r["points"][j][::-1]) for i, j, k in r["legs"] if k == "air"))}
    except TfError:
        pass
    return out


def numbers(pr: Project) -> list[tuple[str, str]]:
    """stats.tsv: value, label; value may be km, and credit for a small line below. Checked."""
    from . import music  # it needs the edit list, which needs this module
    path = pr.root / "stats.tsv"
    if not path.is_file():
        raise TfError("there is no stats.tsv; see: tf.py stats")
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            v, tab, label = line.partition("\t")
            v, label = v.strip(), label.strip()
            if not tab or not v or not label:
                raise TfError(f"stats.tsv, line {n}: write a value, a tab and a label")
            out.append((number(geo.route(pr)["km"]) if v == "km" else v, label))
    out += [("credit", c) for c in music.credits(pr) if ("credit", c) not in out]
    if not 1 <= sum(v != "credit" for v, _ in out) <= 6 or sum(v == "credit" for v, _ in out) > 8:
        raise TfError("stats.tsv: 1 to 6 numbers and at most 8 credits fit on the picture")
    return out


def credits(pr: Project) -> list[str]:
    """The lines 'credit' of stats.tsv, the music, and the source of the roads."""
    from . import music
    path = pr.root / "stats.tsv"
    lines = [ln.partition("\t") for ln in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
    out = [b.strip() for a, _, b in lines if a.strip() == "credit" and b.strip()] + music.credits(pr)
    if any((pr.root / "map").glob("roads_*")):
        out.append(OSM)
    if not out:
        raise TfError("credits: there is nobody to name; write lines 'credit', tab, text into stats.tsv")
    return list(dict.fromkeys(out))


def credits_shot(said: tuple[list[str], str, str], fonts: tuple[str, str], n: int, fps: int, size: tuple[int, int], dst: pathlib.Path, fast: bool) -> None:
    """A dark page: what stands before the first ': ' of a credit small above it, the rest large. Everything gets smaller until it fits."""
    lines, title, sub = said
    w, h, u = size[0] * S, size[1] * S, size[1] / 1080 * S
    points, room = 54.0, 0.8 * w
    while True:
        font = lambda path, p: ImageFont.truetype(path, max(8, round(p * u)))
        small, big, head = font(fonts[1], points * 0.6), font(fonts[0], points), font(fonts[0], points * 1.3)
        rows = [(title, head, (255, 255, 255), 1.35)] * bool(title) + [(sub, small, (205, 210, 215), 1.5)] * bool(sub) + [("", head, LEG, 0.9)] * bool(title or sub)
        for text in lines:
            what, colon, who = text.partition(": ")
            if not colon:
                what, who = "", text
            rows.append((what, small, LEG, 1.5 if what else 0.6))
            words, line = who.split(), ""
            for word in words:
                if line and big.getlength(line + " " + word) > room:
                    rows.append((line, big, (255, 255, 255), 1.22))
                    line = word
                else:
                    line = (line + " " + word).strip()
            rows.append((line, big, (255, 255, 255), 1.22))
            rows.append(("", small, LEG, 0.9))
        high = sum(f.size * k for _, f, _, k in rows[:-1])
        if high < 0.84 * h and all(f.getlength(t) <= 0.9 * w for t, f, _, _ in rows) or points < 16:
            break
        points *= 0.95
    page, y = Image.new("RGB", (w, h), DARK["sea"]), (h - high) / 2
    d = ImageDraw.Draw(page)
    for text, f, colour, k in rows:
        d.text((w / 2, y + f.size * k / 2), text, font=f, fill=colour, anchor="mm")
        y += f.size * k
    page, empty = page.reduce(S), Image.new("RGB", size, DARK["sea"])
    pipe(dst, size, fps, "rgb24", ["-vf", shots.OUT, *shots.codec(fast)],
         (page if f > fps else Image.blend(empty, page, ease(f / fps)) for f in range(n)))


def stats_text(pr: Project) -> str:
    return "\n".join(f"{number(v):>8}  {k}" for k, v in facts(pr).items()) + f"""

For the closing picture write {pr.root / 'stats.tsv'}, one line per number: value, tab, label in the language of the film
and in the right form for that number. 3 to 5 numbers that tell something about this trip are best; the value km is
filled in by itself. The credits of music.tsv stand below by themselves; a line
'credit', tab, text adds one more. They are small there: more than two, or authors who ask to be named, are better read on
a page of their own, the row 'credits' after stats, 6 to 10 s; its caption becomes the headline.
Then add the row 'stats' to edl.tsv with 0 and 10 seconds; its caption (title|subtitle) becomes the headline."""


def stats(trip: Trip, values: list[tuple[str, str]], title: str, sub: str, n: int, fps: int, size: tuple[int, int]):
    """The trip draws itself once more, dark, while the numbers count up beside it."""
    pic = Picture(trip, size, size[1] / 1080, DARK)
    w, h, u, dur = pic.w, pic.h, pic.u, n / fps
    group = max(geo.groups([s["at"] for s in trip.stops]), key=len)  # the region most of the trip was in
    here = [trip.stops[i]["place"] for i in group]
    v = trip.region(here[0], 0.6 * w / h, ways=True) or trip.near(here[0], 0.6 * w / h)
    v = v[0] + v[2] * 0.92 * w / h * 0.17, v[1], v[2] * 0.92  # the region stands in the left part
    ends = [trip.pins[p] for p in here]
    now = trip.pieces(min(ends), max(ends))
    reached = {p: trip.share(min(ends), trip.pins[p], max(ends)) for p in here}
    base = pic.ground(v)
    veil = np.clip((np.arange(w) / w - 0.56) / 0.12, 0, 1) * 235
    base.paste(DARK["sea"], (0, 0, w, h), Image.fromarray(np.broadcast_to(veil.astype(np.uint8), (h, w))))
    x, room = 0.67 * w, 0.29 * w

    def fitting(path: str, text: str, points: float):
        while ImageFont.truetype(path, round(points * u)).getlength(text) > room and points > 14:
            points *= 0.94
        return ImageFont.truetype(path, round(points * u))
    counted, credits = [(a, b) for a, b in values if a != "credit"], [b for a, b in values if a == "credit"]
    head, below = fitting(trip.bold, title, 84), fitting(trip.regular, sub, 38)
    big, tiny = ImageFont.truetype(trip.bold, round(68 * u)), ImageFont.truetype(trip.regular, round(20 * u))
    right = x + max(big.getlength(a) for a, _ in counted)
    side = min((fitting(trip.regular, b, 34) for _, b in counted), key=lambda f: f.size)
    while max(side.getlength(b) for _, b in counted) > 0.965 * w - right - 18 * u and side.size > 12 * u:
        side = ImageFont.truetype(trip.regular, side.size - 1)
    y0, t0, t1 = 0.13 * h, 0.06 * dur, 0.62 * dur
    grey, white = (205, 210, 215), (255, 255, 255)
    for f in range(n):
        t = f / fps
        c = ease((t - t0) / (t1 - t0))
        im = base.copy()
        d = ImageDraw.Draw(im, "RGBA")
        pic.way(d, now, v, c, LEG, 5 * u, (30, 26, 26))
        for p in here:
            if c >= reached[p] - 1e-6:
                pic.dot(d, pic.px(trip.at(p), v), 0.8)
        k = ease((t - 0.1) / 0.9)
        pic.write(im, (x + (1 - k) * 30 * u, y0), title, head, white, k)
        pic.write(im, (x + (1 - k) * 30 * u, y0 + 104 * u), sub, below, grey, k)
        d.line((x, y0 + 166 * u, x + k * 300 * u, y0 + 166 * u), fill=(*LEG, round(255 * k)), width=round(4 * u))
        for i, (value, text) in enumerate(counted):
            begin = 0.8 + i * 0.4
            k = ease((t - begin) / 0.7)
            if k <= 0:
                continue
            whole = value.replace("\u202f", "")
            if whole.isdigit() and int(whole) >= 100:  # a small number would not fit its label on the way
                value = number(int(whole) * ease((t - begin) / max(0.5, t1 - begin)))
            y = y0 + 268 * u + i * 104 * u
            pic.write(im, (right + (1 - k) * 30 * u, y), value, big, white, k, "rs")
            pic.write(im, (right + (18 + (1 - k) * 30) * u, y), text, side, grey, k, "ls")
        k = ease(t - t1 * 0.45)  # long enough on screen to be read
        for i, text in enumerate(credits + ([OSM] if trip.osm else [])):
            pic.write(im, (0.035 * w, h - (len(credits) + trip.osm - i) * 29 * u - 8 * u), text, tiny, (170, 178, 186), k)
        yield im.reduce(S)


def stats_shot(trip: Trip, values, title, sub, n, fps, size, dst, fast) -> None:
    pipe(dst, size, fps, "rgb24", ["-vf", shots.OUT, *shots.codec(fast)], stats(trip, values, title, sub, n, fps, size))


def pipe(dst: pathlib.Path, size: tuple[int, int], fps: int, pix: str, out: list[str], pictures) -> None:
    p = subprocess.Popen([ff.tool("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pix, "-s", f"{size[0]}x{size[1]}",
                          "-r", str(fps), "-i", "-", *out, str(dst)], stdin=subprocess.PIPE)
    try:
        for im in pictures:
            p.stdin.write(im.tobytes())
    finally:
        p.stdin.close()
        code = p.wait()
    if code:
        raise RuntimeError("the map could not be written")


def shot(trip: Trip, spec: str, n: int, fps: int, size: tuple[int, int], dst: pathlib.Path, fast: bool) -> None:
    pipe(dst, size, fps, "rgb24", ["-vf", shots.OUT, *shots.codec(fast)], frames(trip, spec, n, fps, size, size[1] / 1080))


def card_size(film: tuple[int, int]) -> tuple[int, int]:
    return round(film[0] * CARD[0]) // 2 * 2, round(film[1] * CARD[1]) // 2 * 2


def card(trip: Trip, spec: str, n: int, fps: int, film: tuple[int, int], dst: pathlib.Path) -> None:
    """A clip with alpha that slides in from the right."""
    size = w, h = card_size(film)
    u, dur = film[1] / 1080, n / fps
    mask = Image.new("L", (w * S, h * S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * S - 1, h * S - 1), 16 * u * S, fill=240)
    mask = mask.reduce(S)
    rim = Image.new("RGBA", (w * S, h * S), (255, 255, 255, 0))
    ImageDraw.Draw(rim).rounded_rectangle((0, 0, w * S - 1, h * S - 1), 16 * u * S, outline=(255, 255, 255, 215), width=round(2.5 * u * S))
    rim = rim.reduce(S)

    def pictures():
        for f, im in enumerate(spot(trip, int(spec[4:]), n, fps, size, u * 0.82) if spec.startswith("pin=") else frames(trip, spec, n, fps, size, u * 0.82)):
            k = ease(f / fps / 0.5) * ease((dur - (f + 1) / fps) / 0.5)
            im = im.convert("RGBA")
            im.putalpha(mask)
            im.alpha_composite(rim)
            page = Image.new("RGBA", size, (0, 0, 0, 0))
            shift = round((1 - k) * 24 * u)
            page.paste(im.crop((0, 0, w - shift, h)), (shift, 0))
            if k < 1:
                page.putalpha(page.getchannel("A").point([round(x * k) for x in range(256)]))
            yield page
    pipe(dst, size, fps, "rgba", ["-c:v", "qtrle", "-pix_fmt", "argb"], pictures())


@functools.lru_cache(1)
def trip_of(root: str, known: str) -> Trip:
    return Trip(Project.open(root))


def work(root: str, known: str, what: str, *args) -> None:
    """One map in a process of its own: drawing keeps Python busy, so threads would only wait for each other."""
    {"card": card, "shot": shot, "stats": stats_shot}[what](trip_of(root, known), *args)


def place(film: tuple[int, int]) -> str:
    """Upper right, inside the area every screen shows."""
    return f"x=main_w-overlay_w-{int(film[0] * 0.045)}:y={int(film[1] * 0.07)}"
