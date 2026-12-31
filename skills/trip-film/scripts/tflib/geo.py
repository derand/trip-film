"""Where the trip went: places from the positions in the media, roads of the region, the route along them.

places.tsv, one row per stop in the order of the trip; the agent fills in the names and may add, move or delete rows:
  place     number, used in the edit list (map:3)
  name      shown on the map; empty: only a dot
  lat, lon  of the pin
  from, to  time of the first and the last file here; empty for a row written by hand
  files     how many
  hide      yes: not on any map and not part of the route (home, a hotel, a friend's house)

Only 'roads' uses the network, and only after the user agreed: it sends the corners of the region, rounded outwards to
a tenth of a degree (about 10 km), to a public OpenStreetMap server. No file, name, time or exact position is sent.
"""
import gzip
import heapq
import json
import math
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from .project import Project, TfError, read_tsv, write_text, write_tsv

COLS = ["place", "name", "lat", "lon", "from", "to", "files", "hide"]
SERVER = "https://overpass-api.de/api/interpreter"
# road classes with the price of a kilometre on each: a route prefers the main road a little
COST = {"motorway": 1.0, "trunk": 1.0, "primary": 1.0, "secondary": 1.05, "tertiary": 1.1, "unclassified": 1.2,
        "residential": 1.35, "living_street": 1.5}
CLASSES = list(COST)
# area of the region in thousands of km² -> how many classes: about 10 to 40 MB on the way whatever the size
DETAIL = [(1.5, 8), (12, 6), (45, 5), (120, 4), (500, 3), (1500, 2)]
FAR = 250.0  # km: a longer way between regions is a flight
MOST_MB = 150


def km(a, b) -> float:
    """Between (lat, lon) points."""
    la, lb = math.radians(a[0]), math.radians(b[0])
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(h)))


def hours(a: str, b: str) -> float:
    return abs((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()) / 3600


def points(pr: Project) -> list[tuple[str, float, float]]:
    """time, lat, lon of every usable file, in order, without lone positions nobody could have reached in time."""
    p = sorted((r["date"], float(r["lat"]), float(r["lon"])) for r in read_tsv(pr.table)
               if r["state"] == "ok" and r["lat"] and r["date"] and not pr.excluded(r["file"]))

    def jump(a, b) -> bool:  # phones sometimes write an old position
        return km(a[1:], b[1:]) > 20 and km(a[1:], b[1:]) > 160 * (hours(a[0], b[0]) + 0.05)
    return [q for i, q in enumerate(p) if not (0 < i < len(p) - 1 and jump(p[i - 1], q) and jump(q, p[i + 1])
                                              and not jump(p[i - 1], p[i + 1]))]


def groups(pts: list[tuple[float, float]]) -> list[list[int]]:
    """Indexes of points that belong to one region: chains with no gap longer than FAR."""
    out: list[list[int]] = []
    for i, p in enumerate(pts):
        near = [g for g in out if any(km(p, pts[j]) < FAR for j in g)]
        out = [g for g in out if g not in near] + [[j for g in near for j in g] + [i]]
    return sorted(out, key=min)


def box(pts: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    """south, west, north, east; may pass 180° east when the region lies across the date line."""
    lat, lon = [p[0] for p in pts], [p[1] for p in pts]
    if max(lon) - min(lon) > 180:
        lon = [x % 360 for x in lon]
    return min(lat), min(lon), max(lat), max(lon)


def find(pr: Project, again: bool = False) -> list[dict]:
    path = pr.root / "places.tsv"
    if path.is_file() and not again:
        return read_tsv(path)
    pts = points(pr)
    if not pts:
        raise TfError(f"no file has a position. Ask the user where they went, and write {path} yourself:\n"
                      + __doc__.split("\n\n")[1])
    radius = {}
    for g in groups([p[1:] for p in pts]):
        s, w, n, e = box([pts[i][1:] for i in g])
        r = min(15.0, max(0.4, 0.04 * km((s, w), (n, e))))
        radius |= dict.fromkeys(g, r)
    stops: list[list[int]] = []
    for i, p in enumerate(pts):
        if stops and km(pts[stops[-1][0]][1:], p[1:]) < radius[i]:
            stops[-1].append(i)
        else:
            stops.append([i])
    rows = []
    for n, s in enumerate(stops, 1):
        here = [pts[i] for i in s]
        mid = sorted(p[1] for p in here)[len(here) // 2], sorted(p[2] for p in here)[len(here) // 2]
        pin = min(here, key=lambda p: km(p[1:], mid))
        rows.append({"place": n, "name": "", "lat": f"{pin[1]:.5f}", "lon": f"{pin[2]:.5f}", "from": here[0][0],
                     "to": here[-1][0], "files": len(here), "hide": ""})
    write_tsv(path, COLS, rows)
    return read_tsv(path)


def places(pr: Project) -> list[dict]:
    """The rows of places.tsv, checked; those with 'hide' are left out."""
    out, seen = [], set()
    for n, r in enumerate(read_tsv(pr.root / "places.tsv"), 2):
        try:
            r = {c: (r.get(c) or "").strip() for c in COLS}
            r["place"], r["at"] = int(r["place"]), (float(r["lat"]), float(r["lon"]))
            if not (abs(r["at"][0]) <= 85 and abs(r["at"][1]) <= 180) or r["place"] in seen:
                raise ValueError
            if r["from"] and r["to"]:
                hours(r["from"], r["to"])
        except ValueError:
            raise TfError(f"places.tsv, line {n}: every row needs its own number in 'place', and lat and lon in degrees") from None
        seen.add(r["place"])
        if r["hide"].lower() not in ("yes", "y", "1", "true"):
            out.append(r)
    if not out:
        raise TfError("no places yet, run: tf.py places")
    return out


def regions(pr: Project) -> list[dict]:
    """Where roads are wanted: 'stops', the corners of the places, and 'ask', what a picture around them shows, rounded
    outwards so that it says little; 'file' is the answer kept from before, when it holds all the stops."""
    pts, out = [r["at"] for r in places(pr)], []
    kept = [(tuple(float(x) for x in p.name[:-8].split("_")[1:]), p) for p in sorted((pr.root / "map").glob("roads_*.json.gz"))]
    for g in groups(pts):
        s, w, n, e = box([pts[i] for i in g])
        if len(g) < 2 or km((s, w), (n, e)) < 3:  # nothing to drive between
            continue
        flat = math.cos(math.radians((s + n) / 2))
        high = max(n - s, (e - w) * flat * 9 / 16, 0.05) * 1.7  # as wide as the screen, with room for a look at the edge
        y, x, wide = (s + n) / 2, (w + e) / 2, high * 16 / 9 / flat
        ask = (max(-85.0, math.floor((y - high / 2) * 10) / 10), math.floor((x - wide / 2) * 10) / 10,
               min(85.0, math.ceil((y + high / 2) * 10) / 10), math.ceil((x + wide / 2) * 10) / 10)
        out.append({"stops": (s, w, n, e), "ask": ask,
                    "file": next((p for b, p in kept if b[0] < s and b[1] < w and b[2] > n and b[3] > e), None)})
    return out


def classes(b: tuple) -> list[str]:
    area = km((b[0], b[1]), (b[2], b[1])) * km(((b[0] + b[2]) / 2, b[1]), ((b[0] + b[2]) / 2, b[3])) / 1000
    return CLASSES[:next((n for most, n in DETAIL if area <= most), 0)]


def query(b: tuple) -> str:
    west, east = ((x + 180) % 360 - 180 for x in (b[1], b[3]))
    parts = [(west, east)] if west < east else [(west, 180), (-180, east)]
    kinds = "|".join(classes(b))
    return "[out:json][timeout:170];(" + "".join(
        f'way[highway~"^({kinds})(_link)?$"]({b[0]:.1f},{x:.1f},{b[2]:.1f},{y:.1f});' for x, y in parts) + ");out tags geom qt;"


def cache(pr: Project, b: tuple) -> pathlib.Path:
    return pr.root / "map" / ("roads" + "".join(f"_{x:.1f}" for x in b) + ".json.gz")


def fetch(q: str) -> bytes:
    ask = urllib.request.Request(SERVER, urllib.parse.urlencode({"data": q}).encode(),
                                 {"User-Agent": "trip-film (one film, one region)", "Accept-Encoding": "gzip"})
    for wait in (15, 45, 0):
        try:
            with urllib.request.urlopen(ask, timeout=200) as r:
                data = b""
                while block := r.read(1 << 20):
                    data += block
                    if len(data) > MOST_MB * 1_000_000:
                        raise TfError(f"the roads of this region are more than {MOST_MB} MB; the map works without them")
                return gzip.decompress(data) if r.headers.get("Content-Encoding") == "gzip" else data
        except urllib.error.HTTPError as e:
            if e.code not in (429, 502, 503, 504) or not wait:
                raise TfError(f"the road server answered {e.code}; try again later, the map works without roads too") from None
        except OSError as e:
            if not wait:
                raise TfError(f"the road server cannot be reached ({e}); the map works without roads too") from None
        print(f"  the server is busy, trying again in {wait} s", flush=True)
        time.sleep(wait)
    raise AssertionError


def compact(data: bytes) -> dict[str, list]:
    """class -> lines of (lon, lat) in 1/100000 degree."""
    try:
        found = json.loads(data)
    except ValueError:
        raise TfError("the road server sent something that is not map data; try again later") from None
    if "remark" in found and "error" in found["remark"]:
        raise TfError(f"the road server gave up: {found['remark'][:200]}")
    out: dict[str, list] = {}
    for w in found.get("elements", []):
        kind = w.get("tags", {}).get("highway", "").removesuffix("_link")
        line = [(round(g["lon"] * 1e5), round(g["lat"] * 1e5)) for g in w.get("geometry", []) if g]
        if kind in COST and len(line) > 1:
            out.setdefault(kind, []).append(line)
    return out


def roads(pr: Project, agreed: bool = False, file: str = "") -> str:
    todo = [r for r in regions(pr) if r["file"] or classes(r["ask"])]
    left = [r["ask"] for r in todo if not r["file"]]
    if not todo:
        return "no roads are needed: the places are single or too far apart; the map draws straight lines"
    if left and file:
        if len(left) > 1:
            raise TfError("--file works for one region")
        write_roads(cache(pr, left[0]), compact(pathlib.Path(file).read_bytes()))
    elif left and not agreed:
        return ("the map can show real roads. This would be sent to overpass-api.de (OpenStreetMap), once:\n"
                + "\n".join(f"  the rectangle {b[0]:.1f}..{b[2]:.1f} N, {b[1]:.1f}..{b[3]:.1f} E" for b in left)
                + "\nand, as with every website, the internet address. No photos, names, times or exact positions.\n"
                  "ask the user; when they agree run the same command with --yes; without roads the route is drawn in straight lines")
    else:
        for b in left:
            print(f"roads {b[0]:.1f}..{b[2]:.1f} N, {b[1]:.1f}..{b[3]:.1f} E: {', '.join(classes(b))}", flush=True)
            write_roads(cache(pr, b), compact(fetch(query(b))))
    r = route(pr)
    how = [k for _, _, k in r["legs"]]
    return (f"route: {r['km']:.0f} km on the ground, {how.count('road')} parts along roads, {how.count('line')} straight, "
            f"{how.count('air')} by air\nthe maps carry \"© OpenStreetMap contributors\" in the corner, the licence asks for it")


def write_roads(path: pathlib.Path, lines: dict) -> None:
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(".part-" + path.name)
    tmp.write_bytes(gzip.compress(json.dumps(lines, separators=(",", ":")).encode(), 6))
    tmp.replace(path)


def load_roads(pr: Project) -> dict[str, list]:
    out: dict[str, list] = {}
    try:
        for file in sorted({r["file"] for r in regions(pr) if r["file"]}):
            for k, v in json.loads(gzip.decompress(file.read_bytes())).items():
                out.setdefault(k, []).extend(v)
    except (OSError, ValueError, EOFError) as e:
        raise TfError(f"the saved roads are damaged ({e}); delete the folder {pr.root / 'map'} and run roads again") from None
    return out


# -- the shortest way ---------------------------------------------------------------------------------------------
class Net:
    CELL = 2000  # 1/100000 degree

    def __init__(self, lines: dict[str, list]):
        self.near: dict[tuple, list] = {}
        self.next: dict[tuple, list] = {}
        for kind, ways in lines.items():
            for w in ways:
                for a, b in zip(w, w[1:]):
                    a, b = tuple(a), tuple(b)
                    d = self.dist(a, b) * COST[kind]
                    self.next.setdefault(a, []).append((b, d))
                    self.next.setdefault(b, []).append((a, d))
        # only the largest connected part: from a lone piece of road there is no way anywhere
        seen: set = set()
        best: set = set()
        for start in self.next:
            if start in seen:
                continue
            part, todo = {start}, [start]
            while todo:
                for m, _ in self.next[todo.pop()]:
                    if m not in part:
                        part.add(m)
                        todo.append(m)
            seen |= part
            if len(part) > len(best):
                best = part
        for n in best:
            self.near.setdefault((n[0] // self.CELL, n[1] // self.CELL), []).append(n)

    @staticmethod
    def dist(a, b) -> float:
        x = (b[0] - a[0]) * math.cos((a[1] + b[1]) * 8.7266e-8)
        return math.hypot(x, b[1] - a[1]) * 0.00111195  # km

    def snap(self, p):
        cx, cy, best = p[0] // self.CELL, p[1] // self.CELL, (3.0, None)  # km: farther from a road there is no road
        for r in range(4):
            for i in range(cx - r, cx + r + 1):
                for j in range(cy - r, cy + r + 1):
                    if max(abs(i - cx), abs(j - cy)) == r:
                        best = min([best] + [(self.dist(p, n), n) for n in self.near.get((i, j), ())], key=lambda t: t[0])
            if best[1] and best[0] < r * 1.1:
                break
        return best[1]

    def way(self, a, b) -> list | None:
        """a, b in 1/100000 degree; the points between them, or None when the way is unreasonable."""
        s, t = self.snap(a), self.snap(b)
        if not s or not t:
            return None
        direct = self.dist(a, b)
        queue, came, cost = [(0.0, s)], {s: None}, {s: 0.0}
        most = 4 * direct + 5
        while queue:
            f, n = heapq.heappop(queue)
            if f > most:
                return None
            if n == t:
                out = [b]
                while n is not None:
                    out.append(n)
                    n = came[n]
                return [*out, a][::-1]
            for m, d in self.next[n]:
                c = cost[n] + d
                if c < cost.get(m, math.inf):
                    cost[m], came[m] = c, n
                    heapq.heappush(queue, (c + self.dist(m, t), m))
        return None


def route(pr: Project) -> dict:
    """{points: [lon, lat], pins: {place: index of its point}, legs: [first point, last point, road|line|air], km}.

    Kept in map/route.json until the places, the media or the roads change."""
    stops, media = places(pr), points(pr) if pr.table.is_file() else []
    saved = pr.root / "map/route.json"
    stamp = json.dumps([[(r["place"], r["at"], r["from"], r["to"]) for r in stops], media,
                        [r["file"].name for r in regions(pr) if r["file"]], 1])
    try:
        old = json.loads(saved.read_text(encoding="utf-8"))
        if old["stamp"] == stamp:
            return old | {"pins": {int(k): v for k, v in old["pins"].items()}}
    except (OSError, ValueError, KeyError):
        pass
    walk: list[tuple[str, float, float, int]] = []  # time, lat, lon, place whose pin this is
    for r in stops:
        here = [p for p in media if r["from"] and r["from"] <= p[0] <= r["to"]] if r["from"] else []
        pin = min(range(len(here)), key=lambda i: km(here[i][1:], r["at"]), default=None)
        if pin is None or km(here[pin][1:], r["at"]) > 0.05:  # written or moved by hand
            here, pin = [(r["from"], *r["at"])], 0
        for i, p in enumerate(here):
            if i == pin or not walk or km(walk[-1][1:3], p[1:]) > 0.3:
                walk.append((*p, r["place"] if i == pin else 0))
    lines = load_roads(pr)
    net = Net(lines) if lines else None
    to = lambda p: (round(p[2] * 1e5), round(p[1] * 1e5))
    pts, pins, legs, total = [to(walk[0])], {}, [], 0.0
    if walk[0][3]:
        pins[walk[0][3]] = 0
    for a, b in zip(walk, walk[1:]):
        far = km(a[1:3], b[1:3])
        fast = a[0] and b[0] and far > 100 and far / max(hours(a[0], b[0]), 0.01) > 160
        way = net.way(to(a), to(b)) if net and far > 0.15 and not fast and far < 4 * FAR else None
        kind = "road" if way else "air" if fast or far > FAR else "line"
        first = len(pts) - 1
        pts += [p for p in (way or [to(a), to(b)])[1:]]
        if kind != "air":
            total += sum(Net.dist(p, q) for p, q in zip(pts[first:], pts[first + 1:]))
        legs.append([first, len(pts) - 1, kind])
        if b[3]:
            pins[b[3]] = len(pts) - 1
    out = {"stamp": stamp, "points": [[x / 1e5, y / 1e5] for x, y in pts], "pins": pins, "legs": legs, "km": round(total, 1)}
    saved.parent.mkdir(exist_ok=True)
    write_text(saved, json.dumps(out, separators=(",", ":")))
    return out


def text(pr: Project, rows: list[dict]) -> str:
    out = []
    for i, r in enumerate(rows):
        gap = ""
        if i and (d := km((float(rows[i - 1]["lat"]), float(rows[i - 1]["lon"])), (float(r["lat"]), float(r["lon"])))) > FAR:
            gap = f"  <- {d:.0f} km from the last one: a flight?"
        out.append(f"{r['place']:>3}  {(r.get('from') or '')[:16]:16}  {r.get('files') or '':>4} files  {float(r['lat']):8.3f} "
                   f"{float(r['lon']):8.3f}  {r.get('name') or '-'}{'  (hidden)' if r.get('hide') else ''}{gap}")
    return "\n".join(out) + (
        f"\n{pr.root / 'places.tsv'}: write the names as they should appear on the map, delete rows that are only a photo from the road.\n"
        "Show the user the first and the last places and ask whether one of them is a home: put yes into 'hide' there.\n"
        "Then: tf.py roads")
