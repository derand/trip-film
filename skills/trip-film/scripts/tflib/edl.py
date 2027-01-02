"""The edit list: edl.tsv in the project, one row per shot in film order, tab-separated, with a header line.

  clip        file, as in shots.tsv; or a map of places.tsv: map:all (the whole trip), map:2-7 (this part of it),
              map:3 (a flight from the place before to place 3); or stats: the numbers of the trip, see 'tf.py stats';
              or credits: authors and licences in large letters, 6 to 10 s, the very last row
  start, end  seconds in the clip; for a photo or a map 0 and the seconds on screen (a map: 5 to 10,
              a flight to another region 9 or more)
  chapter     name of the chapter; a new name starts a new chapter
  note        anything, for people
  sound       the clip's own sound, 0..1; empty: quiet under the music
  transition  into this shot; empty: cross-fade; black: through black, for a new chapter; or any name from
              'tf.py transitions', with @easing and :seconds when wanted (smoothleft:0.8, slideleft@cubic-in-out)
  caption     title, or title|subtitle
  fx          several are separated by ';'
              rotl, rotr            turn a clip filmed sideways
              x1.5                  faster (0.25 to 4)
              zoom=0.3,0.6,1.5      photo: move towards a point (0..1 of width and height), at most this much larger
              horizon=0.1,0.52|0.9,0.58   panorama: points on the horizon (0..1 of width and height), which becomes
                                    straight and level; find and try them with 'tf.py horizon'
              map=3                 a small map in the corner: the way to place 3, for the first shot there (6 s or longer)
              pin=3                 a small map that only shows where place 3 is, together with the caption: no way is drawn
              collage=b.jpg|c.jpg   photo: one or two more photos (as in shots.tsv) on the same screen
              split=0.6             collage of two: share of the first photo
              at=0.4,0.3,1.2        collage: what the first photo is cropped around, and how much closer
"""
import functools
import pathlib
import re

from . import caption, ff, geo, level, maps
from .project import Project, TfError, read_tsv

COLS = ["clip", "start", "end", "chapter", "note", "sound", "transition", "caption", "fx"]
HEARD = 0.4  # a clip sound of this level is listened to, so a cut voice would be noticed
CROSS_S, BLACK_S, CAPTION_S, CARD_S, CARD_LEAST_S, PIN_LEAST_S = 1.0, 1.6, 5.0, 7.0, 4.0, 3.0
PAUSE_S = 0.7  # between the end of a voice and the change to the next picture; less feels cut off
PAGES = ("stats", "credits")  # their caption is the headline
NEXT_VOICE_S = 3  # a voice so soon after the end may be the one that was wanted
MAP_EVERY_S = 20  # a small map sooner after the map before is one too many
WAY_SEEN = 0.25  # of the small map's height: a shorter way looks like two dots side by side
CARD_SHAPE = maps.CARD[0] / maps.CARD[1] * 16 / 9
EXPR = pathlib.Path(__file__).resolve().parents[2] / "assets/xfade-easing"
GL, EASE = "transitions-yuv420p.txt", "easings.txt"


@functools.cache
def expressions(name: str) -> dict[str, str]:
    out, key = {}, None
    for ln in (EXPR / name).read_text(encoding="utf-8").splitlines():
        if re.fullmatch(r"[A-Z0-9_-]+", ln):
            key = ln
        elif key and ln and not ln.startswith("#"):
            if ln != "NATIVE":  # those need a patched ffmpeg
                out[key.lower()] = ln
            key = None
    return out


def transition(spec: str) -> tuple[str, float]:
    name, _, sec = spec.strip().partition(":")
    name = name.strip().lower() or "fade"
    try:
        d = float(sec) if sec else (BLACK_S if name == "black" else CROSS_S)
    except ValueError:
        raise ValueError(f"transition '{spec}': the part after ':' must be seconds") from None
    if name == "black":
        return "fadeblack", d
    base, _, ease = name.partition("@")
    if base not in ff.transitions() and base not in expressions(GL):
        raise ValueError(f"unknown transition '{base}' (see: tf.py transitions)")
    if ease and ease not in expressions(EASE):
        raise ValueError(f"unknown easing '{ease}' (see: tf.py transitions)")
    if ease and base not in expressions(GL):
        raise ValueError(f"transition '{base}' cannot take an easing")
    return name, d


def is_expression(name: str) -> bool:
    return "@" in name or name not in ff.transitions()


def xfade(name: str, seconds: float) -> str:
    if not is_expression(name):
        return f"xfade=transition={name}:duration={seconds:.6f}:offset=0"
    base, _, ease = name.partition("@")
    expr = expressions(GL)[base]
    if ease:  # the easing leaves its result in ld(0), which then stands for the progress P
        expr = expressions(EASE)[ease] + ";" + re.sub(r"(?<![A-Za-z_])P(?![A-Za-z_(])", "ld(0)", expr)
    return f"xfade=duration={seconds:.6f}:offset=0:transition=custom:expr='{expr}'"


def effects(text: str) -> dict:
    out = {"turn": "", "speed": 1.0, "zoom": None, "collage": [], "split": 0.5, "at": None, "horizon": [], "map": "", "pin": ""}

    def point(v: str, third: float) -> tuple[float, float, float]:
        p = [float(x) for x in v.split(",")]
        if len(p) not in (2, 3) or not (0 <= p[0] <= 1 and 0 <= p[1] <= 1) or (len(p) == 3 and not 1 <= p[2] <= 4):
            raise ValueError
        return p[0], p[1], p[2] if len(p) == 3 else third

    for tok in filter(None, (t.strip() for t in text.split(";"))):
        key, _, val = tok.partition("=")
        try:
            if tok in ("rotl", "rotr"):
                out["turn"] = "transpose=2," if tok == "rotl" else "transpose=1,"
            elif re.fullmatch(r"x\d+(\.\d+)?", tok) and 0.25 <= float(tok[1:]) <= 4:
                out["speed"] = float(tok[1:])
            elif key == "zoom":
                out["zoom"] = point(val, 1.5)
            elif key == "horizon":
                out["horizon"] = level.points(val)
            elif key == "map" and val:
                out["map"] = val
            elif key == "pin" and val.isdigit():
                out["pin"] = val
            elif key == "at":
                out["at"] = point(val, 1.0)
            elif key == "split" and 0.2 <= float(val) <= 0.8:
                out["split"] = float(val)
            elif key == "collage" and 1 <= len(val.split("|")) <= 2:
                out["collage"] = [x.strip() for x in val.split("|")]
            else:
                raise ValueError
        except ValueError:
            raise ValueError(f"fx '{tok}' is not understood") from None
    return out


def stamp(t: float) -> str:
    t = round(t, 1)
    return f"{int(t) // 60}:{t % 60:04.1f}"


def one_row(pr: Project, n: int, raw: dict, media: dict, first: bool) -> tuple[dict | None, list[str]]:
    r, bad = {c: (raw.get(c) or "").strip() for c in COLS} | {"row": n}, []
    fps = pr.conf["fps"]
    try:
        r["start"], r["end"] = float(r["start"]), float(r["end"])
        r["fx"] = effects(r["fx"])
        r["transition"], sec = transition(r["transition"])
        r["sound"] = float(r["sound"]) if r["sound"] else None
    except ValueError as e:
        return None, [str(e)]
    if r["sound"] is not None and not 0 <= r["sound"] <= 1:
        bad.append("sound must be between 0 and 1")
    drawn = r["clip"].startswith("map:")
    if r["fx"]["map"] and r["fx"]["pin"]:
        bad.append("map and pin would stand in the same corner, take one of them")
    for spec in filter(None, (r["clip"][4:].strip() if drawn else "", r["fx"]["map"], r["fx"]["pin"])):
        try:
            stops = geo.places(pr)
            maps.choose([s["place"] for s in stops], spec)
            if gone := caption.missing("".join(s["name"] for s in stops), pr.conf.get("font") or caption.BOLD):
                bad.append(f"the caption font has no '{gone}' of the names in places.tsv; choose another one: tf.py set <project> font=<file>")
        except (ValueError, TfError) as e:
            bad.append(f"map: {e}")
    if r["clip"] == "stats":
        drawn = True
        try:
            text = "".join(a + b for a, b in maps.numbers(pr) if a != "credit") + "".join(b for a, b in maps.numbers(pr) if a == "credit")
            geo.places(pr)
            if gone := caption.missing(text, pr.conf.get("font") or caption.BOLD):
                bad.append(f"the caption font has no '{gone}' of stats.tsv; choose another one: tf.py set <project> font=<file>")
        except TfError as e:
            bad.append(str(e))
    if r["clip"] == "credits":
        drawn = True
        try:
            lines = maps.credits(pr)
            if gone := caption.missing("".join(lines), pr.conf.get("font") or caption.BOLD):
                bad.append(f"the caption font has no '{gone}' of the credits; choose another one: tf.py set <project> font=<file>")
        except TfError as e:
            bad.append(str(e))
    if drawn:
        if r["clip"] == "map:" or any(v for k, v in r["fx"].items() if k not in ("speed", "split")) or r["fx"]["speed"] != 1:
            bad.append("a map row is map:all, map:3 or map:2-5, and neither it nor stats nor credits takes fx")
        if r["end"] - r["start"] < 4:
            bad.append("a map, stats or credits row needs at least 4 s")
    for k, f in enumerate([] if drawn else [r["clip"], *r["fx"]["collage"]]):
        m = media.get(f)
        if pr.excluded(f):
            bad.append(f"'{f}' is excluded")
        elif not m:
            bad.append(f"there is no file '{f}'")
        elif m["state"] != "ok":
            bad.append(f"'{f}' cannot be used: {m['state']}")
        elif k and m["kind"] != "photo":
            bad.append(f"'{f}' in the collage is not a photo")
    if bad:
        return None, bad
    m, fx = {"kind": "map", "seconds": 0} if drawn else media[r["clip"]], r["fx"]
    r["kind"], a, z, long = m["kind"], r["start"], r["end"], float(m["seconds"])
    if a < 0 or z <= a:
        bad.append(f"end ({z:g}) must be after start ({a:g})")
    elif drawn:
        r["start"], r["end"] = 0.0, z - a
    elif r["kind"] == "photo":
        r["start"], r["end"] = 0.0, z - a
        if fx["turn"] or fx["speed"] != 1:
            bad.append("rotl, rotr and x are for videos only")
        if fx["horizon"] and (fx["collage"] or not level.panorama(int(m["width"] or 0), int(m["height"] or 0))):
            bad.append("horizon is for panoramas only, and not inside a collage")
    else:
        r["end"] = min(z, long)
        if z > long + 0.1:
            bad.append(f"the clip is only {long:g} s long")
        if fx["zoom"] or fx["collage"] or fx["horizon"]:
            bad.append("zoom, collage and horizon are for photos only")
    r["frames"] = round((r["end"] - r["start"]) / fx["speed"] * fps)
    r["cross"] = 0 if first else max(2, round(sec * fps))
    title, _, sub = r["caption"].partition("|")
    r["title"], r["sub"] = title.strip(), sub.strip()
    if gone := caption.missing(title + sub, pr.conf.get("font") or caption.BOLD):
        bad.append(f"the caption font has no '{gone}'; choose another one: tf.py set <project> font=<file>")
    return r, bad


def load(pr: Project) -> tuple[list[dict], list[str], list[str]]:
    """(rows ready for rendering, errors, remarks). Errors stop the render, remarks are for the editor's judgement."""
    path = pr.root / "edl.tsv"
    if not path.is_file():
        raise TfError(f"no edit list yet: write {path}")
    head = path.read_text(encoding="utf-8").split("\n", 1)[0].split("\t")
    if not {"clip", "start", "end"} <= set(head) or set(head) - set(COLS):
        raise TfError(f"the first line of edl.tsv must name the columns: {' '.join(COLS)} (tab-separated)")
    media, fps = {r["file"]: r for r in read_tsv(pr.table)}, pr.conf["fps"]
    if not media:
        raise TfError("run prep first")
    unseen = not (pr.root / "shots.tsv").is_file()
    if unseen and pr.conf.get("eyes", "ok") != "ok":
        raise TfError("nobody has looked at the pictures yet, so this list is guesswork: finish look first. If you really cannot "
                      "see pictures, stop here and tell the user that the film needs another model")
    logged: dict[str, list[dict]] = {}
    for s in read_tsv(pr.root / "shots.tsv"):
        logged.setdefault(s["file"], []).append(s)
    heard: dict[str, list[dict]] = {}
    for s in read_tsv(pr.sound):
        heard.setdefault(s["file"], []).append(s)
    rows, bad, remarks, used = [], [], ["there is no shot log: run look, or the film is made blindly"] if unseen else [], {}
    for n, raw in enumerate(read_tsv(path), 1):
        r, errors = one_row(pr, n, raw, media, first=not rows)
        bad += [f"row {n} ({raw.get('clip')}): {e}" for e in errors]
        if r is None:
            continue
        rows.append(r)
        overlap = lambda x, y: min(r["end"], y) - max(r["start"], x)  # noqa: B023
        for f in [] if r["kind"] == "map" else [r["clip"], *r["fx"]["collage"]]:
            for a, z, q in used.get(f, []):
                if r["kind"] == "photo" or overlap(a, z) > 0.5:
                    remarks.append(f"row {n}: {f} is also in row {q}")
            used.setdefault(f, []).append((r["start"], r["end"], n))
        secret = [s for f in [r["clip"], *r["fx"]["collage"]] for s in logged.get(f, []) if s["quality"] == "private" and f not in pr.conf.get("allowed", [])
                  and (s["kind"] == "photo" or overlap(float(s["from"]), float(s["to"])) > 0)]
        if secret:
            bad.append(f"row {n}: {secret[0]['file']} was logged as private ({secret[0]['what']}): take something else; only if the user wants it "
                       f"in the film: tf look <project> --allow '{secret[0]['file']}'")
        weak = next((s for s in logged.get(r["clip"], []) if s["quality"] != "good" and
                     (r["kind"] == "photo" or overlap(float(s["from"]), float(s["to"])) > 0.5)), None)
        if r["transition"] == "dissolve":
            remarks.append(f"row {n}: 'dissolve' breaks the picture into grains; a smooth cross-fade is an empty transition")
        if weak:
            remarks.append(f"row {n}: {r['clip']} was logged as {weak['quality']}")
        for s in heard.get(r["clip"], []) if r["kind"] == "video" and (r["sound"] or 0) >= HEARD else []:
            a, z = float(s["start"]), float(s["end"])
            if s["what"] == "voice":
                if a + 0.1 < r["start"] < z - 0.1:
                    remarks.append(f"row {n}: starts inside a voice ({a:g}-{z:g} s); start before {a:g} or after {z:g}")
                if a + 0.1 < r["end"]:
                    r["last_voice"] = (a, z)
                if 0 <= a - r["end"] <= NEXT_VOICE_S:
                    remarks.append(f"row {n}: one more voice at {a:g}-{z:g} s, just after the end; look at the picture there: which one is meant?")
            elif s["what"] == "loud" and overlap(a, z) > 0.1:
                remarks.append(f"row {n}: something loud at {a:g}-{z:g} s (wind, a shout, a knock?)")
    if not rows and not bad:
        bad.append("the edit list has no rows")
    at = 0
    for r, after in zip(rows, rows[1:] + [None]):
        need = r["cross"] + (after["cross"] if after else 0)
        if r["frames"] < need + 2:
            bad.append(f"row {r['row']} ({r['clip']}): {r['frames'] / fps:.1f} s is too short for its transitions ({need / fps:.1f} s)")
        if r["fx"]["map"] and r["frames"] - need < CARD_LEAST_S * fps:
            bad.append(f"row {r['row']} ({r['clip']}): too short for its small map, it needs {(need / fps) + CARD_LEAST_S:.1f} s")
        if r["fx"]["pin"] and r["frames"] - need < PIN_LEAST_S * fps:
            bad.append(f"row {r['row']} ({r['clip']}): too short for its pin, it needs {(need / fps) + PIN_LEAST_S:.1f} s")
        r["at"] = at - r["cross"]  # when the row starts in the film, in frames
        at = r["at"] + r["frames"]
        if "last_voice" in r:
            (a, z), fade = r["last_voice"], fading(r, after, fps)
            if r["end"] - fade < z + PAUSE_S - 0.05:
                what = "ends inside a voice" if r["end"] < z else "changes to the next picture too soon after a voice"
                remarks.append(f"row {r['row']}: {what} ({a:g}-{z:g} s); end at {z + PAUSE_S + fade:.1f} or later, or before {a:g}")
    page = any(r["clip"] == "credits" for r in rows)
    if not bad and not page and any(r["clip"] == "stats" for r in rows) and len(maps.credits(pr)) > 3:
        remarks.append("more than three credits are hard to read on the closing picture: give them a row of their own, 'credits', after stats")
    if not bad:
        remarks += small_maps(pr, rows)
    return rows, bad, remarks


def fading(r: dict, after: dict | None, fps: int) -> float:
    """Seconds of the clip that are already mixed with the next row."""
    return after["cross"] / fps * r["fx"]["speed"] if after else 0.0


def small_maps(pr: Project, rows: list[dict]) -> list[str]:
    """Small maps that confuse: the way on them is too short to be seen, or the last map was a moment ago."""
    out, last, trip, fps = [], None, None, pr.conf["fps"]
    for r in rows:
        whole = r["clip"].startswith("map:")
        if r["fx"]["map"]:
            trip = trip or maps.Trip(pr)
            if trip.seen(r["fx"]["map"], CARD_SHAPE) < WAY_SEEN:
                out.append(f"row {r['row']}: on its small map the two places lie side by side and no way is seen; leave the map out, a caption is enough")
            if last is not None and (r["at"] - last) / fps < MAP_EVERY_S:
                out.append(f"row {r['row']}: a small map {(r['at'] - last) / fps:.0f} s after the map before; keep one of them")
        if whole or r["fx"]["map"]:
            last = r["at"] + (r["frames"] if whole else 0)
    return out


def length(rows: list[dict]) -> int:
    return rows[-1]["at"] + rows[-1]["frames"] if rows else 0


def report(pr: Project, rows: list[dict], bad: list[str], remarks: list[str]) -> str:
    if bad:
        return "\n".join(["errors:"] + ["  " + b for b in bad])
    fps, parts = pr.conf["fps"], []
    for r in rows:
        if not parts or (r["chapter"] and r["chapter"] != parts[-1][0]):
            parts.append([r["chapter"] or "(no name)", r["at"], 0])
        parts[-1][2] += 1
    out, ends = [], [p[1] for p in parts[1:]] + [length(rows)]
    for (name, a, count), z in zip(parts, ends):
        out.append(f"{stamp(a / fps):>7}  {(z - a) / fps:6.1f} s  {count:3} shots  {name}")
    out.append(f"film: {stamp(length(rows) / fps)}, {len(rows)} shots"
               + (f", wanted {pr.conf['minutes']:g} min" if pr.conf["minutes"] else ""))
    return "\n".join(out + (["remarks:"] + ["  " + x for x in remarks] if remarks else []))
