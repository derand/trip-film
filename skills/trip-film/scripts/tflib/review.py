"""The rendered film on sheets, so that the agent sees what it made before the user does."""
import pathlib
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageDraw, ImageFont

from . import edl, ff, sheets, verify
from .project import Project, TfError, read_tsv

COLS, ROWS, LABEL_H = 4, 6, 22
NEAR_S, STEP_S = 1.5, 0.2  # around --at


def seconds(text: str) -> float:
    if not re.fullmatch(r"(\d+:)?\d+(\.\d+)?", text.strip()):
        raise TfError(f"'{text}' is not a time like 1:23")
    m, _, s = text.strip().rpartition(":")
    return int(m or 0) * 60 + float(s)


def moments(plan: list[dict], length: float) -> list[tuple[float, str]]:
    """(time, label): every row once, when its caption and small map are on the screen; maps and numbers also near the end."""
    out, at = [], [seconds(r["at"]) for r in plan]
    for r, a, z in zip(plan, at, at[1:] + [length]):
        name = f"row {r['row']}  {edl.stamp(a)}  {r['clip'].rsplit('/', 1)[-1]}"
        out.append((a + min(3.2, 0.6 * (z - a)), name))
        if r["clip"].startswith("map:") or r["clip"] in edl.PAGES:
            out.append((max(a, z - 1.5), name + "  (end)"))
    return out


def run(pr: Project, file: str = "", at: str = "") -> str:
    path = pathlib.Path(file).expanduser().resolve() if file else verify.newest(pr)
    plan = read_tsv(path.with_suffix(".tsv"))
    if not path.is_file() or not plan:
        raise TfError(f"no film with its list of times: {path}")
    length = float(ff.probe(path, "-show_entries", "format=duration")["format"]["duration"])
    if at:
        t = seconds(at)
        if t > length:
            raise TfError(f"the film is only {edl.stamp(length)} long")
        n = round(2 * NEAR_S / STEP_S) + 1
        todo = [(x, edl.stamp(x)) for x in (t - NEAR_S + k * STEP_S for k in range(n)) if 0 <= x < length - 0.05]
        rows = [r for r, z in zip(plan, [seconds(r["at"]) for r in plan[1:]] + [length]) if seconds(r["at"]) <= t + NEAR_S and z >= t - NEAR_S]
    else:
        todo, rows = moments(plan, length), []
    w = sheets.WIDTH // COLS
    font = ImageFont.truetype(str(sheets.FONT), 14)
    dst = pr.root / "look"
    dst.mkdir(exist_ok=True)
    name = f"{path.stem}-{'at' if at else 'rows'}"
    for old in dst.glob(f"{name}-*.jpg"):
        old.unlink()
    with tempfile.TemporaryDirectory() as td:
        def grab(k: int) -> pathlib.Path:
            f = pathlib.Path(td) / f"{k}.png"
            ff.ffmpeg("-ss", f"{max(0, min(todo[k][0], length - 0.1)):.3f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={w}:-2", str(f))
            return f
        with ThreadPoolExecutor(4) as pool:
            files = list(pool.map(grab, range(len(todo))))
        made = []
        for p in range(0, len(todo), COLS * ROWS):
            part = range(p, min(len(todo), p + COLS * ROWS))
            tiles = []
            for k in part:
                with Image.open(files[k]) as im:
                    tiles.append(im.convert("RGB"))
            h = tiles[0].height + LABEL_H
            page = Image.new("RGB", (COLS * w, -(-len(tiles) // COLS) * h), (24, 24, 24))
            d = ImageDraw.Draw(page)
            for i, (k, im) in enumerate(zip(part, tiles)):
                x, y = i % COLS * w, i // COLS * h
                page.paste(im, (x, y))
                d.text((x + 5, y + im.height + 2), todo[k][1][:52], fill=(255, 196, 110), font=font)
            made.append(dst / f"{name}-{len(made) + 1}.jpg")
            page.save(made[-1], quality=90)
    out = ["look at: " + ", ".join(map(str, made))]
    out += [f"row {r['row']} from {r['at']}: {r['clip']}  {r['note']}" for r in rows]
    return "\n".join(out)
