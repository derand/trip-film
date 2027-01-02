"""The shot log: the agent looks at every contact sheet and writes down what is on it, by tile number.

look/<sheet>.tsv, one line per scene, tab-separated, no header:
  tiles    12 or 12-17 (tiles that follow each other); every tile of the sheet exactly once
  what     subjects, movement, light, weather; people without naming or judging them
  place    kind of place, and a name only when it is certain
  quality  good, soft, dark, tilted, obstructed or duplicate (nearly the same as the line before)
  score    1..5, how much it deserves a place in the film
A line may span several photos when they show the same; then each photo gets that text.
"""
import hashlib
import random
import re

from PIL import Image, ImageDraw, ImageFont

from . import caption, jobs, level
from .project import Project, TfError, read_tsv, write_tsv

QUALITY = {"good", "soft", "dark", "tilted", "obstructed", "duplicate"}
COLS = ["shot", "file", "kind", "date", "from", "to", "what", "place", "quality", "score", "calm", "sound", "shape", "lat", "lon"]

EYES = """First show that you can see pictures: open {picture} and run
  tf look <project> --eyes <the number on it>
The tool you read files with usually opens pictures too: try it before you say that you cannot. Does it say that this model takes no images, or is there no number to see? Then stop here and tell the user: with this
model, or the way it is connected, you cannot see their pictures, so the film needs another one that can. Do not try other ways
to find out the number, and never describe a picture you have not seen."""


def eyes(pr: Project, said: str = "") -> str:
    """What the agent must do before the shot log; empty once it has read a number from a picture. A model without eyes
    otherwise invents the whole log, and nobody notices before the film is there."""
    picture, known = pr.sheets / "eyes.png", pr.conf.get("eyes", "")
    if known == "ok" or (pr.root / "shots.tsv").is_file():
        return ""
    right = bool(said) and known == mark(pr, re.sub(r"\D", "", said))
    if right:
        pr.conf["eyes"] = "ok"
        picture.unlink(missing_ok=True)
    elif said or not known or not picture.is_file():
        n = str(random.SystemRandom().randint(10000, 99999))
        im = Image.effect_noise((720, 300), 60).convert("RGB")
        ImageDraw.Draw(im).text((360, 150), " ".join(n), font=ImageFont.truetype(caption.BOLD, 110), fill=(255, 190, 40),
                                anchor="mm", stroke_width=5, stroke_fill=(20, 20, 20))
        im.save(picture)
        pr.conf["eyes"] = mark(pr, n)
    else:
        return EYES.format(picture=picture)
    pr.save()
    return "" if right else ("That is not the number; there is a new one now.\n" if said else "") + EYES.format(picture=picture)


def mark(pr: Project, number: str) -> str:
    return hashlib.sha256(f"{pr.root.name} {number}".encode()).hexdigest()


def tiles(text: str) -> list[int]:
    m = re.fullmatch(r"(\d+)(?:\s*[-–]\s*(\d+))?", text.strip())
    if not m or int(m[2] or m[1]) < int(m[1]):
        raise ValueError(f"tiles must look like 12 or 12-17, not '{text}'")
    return list(range(int(m[1]), int(m[2] or m[1]) + 1))


def read(pr: Project, sheet: str, index: dict[int, dict]) -> tuple[list[dict], list[str]]:
    """Rows of one sheet's log and what is wrong with it."""
    path, rows, bad, seen = pr.root / "look" / (sheet.rsplit(".", 1)[0] + ".tsv"), [], [], {}
    if not path.is_file():
        return [], ["not looked at yet"]
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        f = [x.strip() for x in line.split("\t")]
        if len(f) != 5:
            bad.append(f"line {n}: {len(f)} columns instead of 5 (tiles, what, place, quality, score)")
            continue
        try:
            t = tiles(f[0])
        except ValueError as e:
            bad.append(f"line {n}: {e}")
            continue
        if f[3] not in QUALITY:
            bad.append(f"line {n}: quality '{f[3]}' is not one of {', '.join(sorted(QUALITY))}")
        if f[4] not in ("1", "2", "3", "4", "5"):
            bad.append(f"line {n}: score '{f[4]}' is not 1..5")
        for x in t:
            if x not in index:
                bad.append(f"line {n}: there is no tile {x}, the sheet has {len(index)}")
            elif x in seen:
                bad.append(f"line {n}: tile {x} is already in line {seen[x]}")
            seen.setdefault(x, n)
        rows.append({"tiles": [x for x in t if x in index], "what": f[1], "place": f[2], "quality": f[3], "score": f[4]})
    left = sorted(set(index) - set(seen))
    if left:
        bad.append("tiles without a line: " + ", ".join(map(str, left)))
    return rows, bad


def run(pr: Project) -> dict:
    idx = read_tsv(pr.sheets / "index.tsv")
    if not idx:
        at_work = jobs.running(pr)
        raise TfError(f"no contact sheets yet, wait for: {at_work}" if at_work else "no contact sheets yet, run prep first")
    sheets: dict[str, dict[int, dict]] = {}
    for r in idx:
        sheets.setdefault(r["sheet"], {})[int(r["tile"])] = r
    media = {r["file"]: r for r in read_tsv(pr.table)}
    calm: dict[str, list] = {}
    for r in read_tsv(pr.calm):
        calm.setdefault(r["file"], []).append((float(r["start"]), float(r["end"])))
    heard: dict[str, list] = {}
    for r in read_tsv(pr.sound):
        heard.setdefault(r["file"], []).append((float(r["start"]), float(r["end"]), r["what"]))
    (pr.root / "look").mkdir(exist_ok=True)
    todo, wrong, shots = [], {}, []
    for sheet, index in sheets.items():
        rows, bad = read(pr, sheet, index)
        if bad == ["not looked at yet"]:
            todo.append(sheet)
        elif bad:
            wrong[sheet] = bad
        for r in rows:
            by_file: dict[str, list[int]] = {}
            for t in r["tiles"]:
                by_file.setdefault(index[t]["file"], []).append(t)
            for file, ts in by_file.items():
                m = media[file]
                a = z = 0.0
                if m["kind"] == "video":
                    a, end = float(index[ts[0]]["second"]), float(m["seconds"])
                    nxt = index.get(ts[-1] + 1)
                    z = float(nxt["second"]) if nxt and nxt["file"] == file else end
                w, h = int(m["width"] or 0), int(m["height"] or 0)
                shots.append(r | {"file": file, "kind": m["kind"], "date": m["date"], "from": f"{a:g}", "to": f"{z:g}",
                                  "calm": " ".join(f"{x:g}-{y:g}" for x, y in sorted(calm.get(file, [])) if x < z and y > a),
                                  "sound": ", ".join(f"{what} {x:g}-{y:g}" for x, y, what in heard.get(file, []) if x < z and y > a),
                                  "shape": "panorama" if level.panorama(w, h) and m["kind"] == "photo" else
                                  "upright" if h > w else "", "lat": m["lat"], "lon": m["lon"]})
    if not todo and not wrong:
        shots.sort(key=lambda s: (s["date"] or "9999", s["file"], float(s["from"])))
        for n, s in enumerate(shots, 1):
            s["shot"] = n
        write_tsv(pr.root / "shots.tsv", COLS, shots)
    return {"sheets": len(sheets), "todo": todo, "wrong": wrong, "shots": len(shots)}


def text(pr: Project, s: dict) -> str:
    if s["wrong"]:
        return "\n".join(f"{pr.root / 'look' / (k.rsplit('.', 1)[0] + '.tsv')}:\n  " + "\n  ".join(v)
                         for k, v in s["wrong"].items()) + f"\n{len(s['todo'])} sheets not looked at yet"
    if s["todo"]:
        n = s["todo"][0]
        return (f"{s['sheets'] - len(s['todo'])} of {s['sheets']} sheets done. Next: look at {pr.sheets / n} and write "
                f"{pr.root / 'look' / (n.rsplit('.', 1)[0] + '.tsv')}\n" + __doc__.split("\n\n", 1)[1])
    return f"all {s['sheets']} sheets are logged: {s['shots']} shots in {pr.root / 'shots.tsv'}\nnext: write {pr.root / 'edl.tsv'}"
