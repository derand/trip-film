"""Contact sheets in capture order for an agent that reads images.

Every tile carries its number; index.tsv says which file and second it is. The agent answers with tile numbers, so a
misread file name cannot get into the film.
  long-NN   one long video per sheet or more, a frame every few seconds
  short-NN  short videos together, at least two frames each
  photo-NN  photos; pano-NN panoramas with large tiles (in a common tile they are an unreadable strip)
"""
import pathlib
import shutil
import tempfile

from PIL import Image, ImageDraw, ImageFont

from . import ff
from .project import write_tsv

FONT = pathlib.Path(__file__).resolve().parents[2] / "assets/fonts/Cantarell-Bold.otf"
WIDTH, COLS, ROWS = 1568, 8, 9  # larger pictures are scaled down by the readers, and labels blur
LABEL_H, LONG_S = 17, 120.0
INDEX = ["sheet", "tile", "file", "second", "date"]


def mmss(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def short(rel: str, n: int) -> str:
    """The end of a long name is what tells files apart."""
    s = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return s if len(s) <= n else "~" + s[-n:]


def frames(path: pathlib.Path, step: float, w: int, h: int) -> list[tuple[float, Image.Image]]:
    with tempfile.TemporaryDirectory() as td:
        ff.ffmpeg("-i", str(path), "-vf", f"fps=1/{step}:start_time=0:round=up,scale={w}:{h}:force_original_aspect_ratio=decrease",
                  td + "/%05d.png")
        out = []
        for i, f in enumerate(sorted(pathlib.Path(td).glob("*.png"))):
            with Image.open(f) as im:
                out.append((i * step, im.convert("RGB")))
        return out


class Sheet:
    def __init__(self, out: pathlib.Path, kind: str, cols: int, rows: int, index: list[dict]):
        self.out, self.kind, self.cols, self.rows, self.index = out, kind, cols, rows, index
        self.w = WIDTH // cols
        self.h = self.w * 9 // 16
        self.n, self.tiles = 0, []
        self.font = ImageFont.truetype(str(FONT), 12)

    def add(self, img: Image.Image, row: dict, second: float) -> None:
        self.tiles.append((img, row, second))
        if len(self.tiles) == self.cols * self.rows:
            self.flush()

    def flush(self) -> None:
        if not self.tiles:
            return
        self.n += 1
        name, ch = f"{self.kind}-{self.n:02d}.jpg", self.h + LABEL_H
        used = -(-len(self.tiles) // self.cols)
        page = Image.new("RGB", (self.cols * self.w, used * ch), (24, 24, 24))
        d = ImageDraw.Draw(page)
        for k, (img, row, second) in enumerate(self.tiles):
            x, y = k % self.cols * self.w, k // self.cols * ch
            page.paste(img, (x + (self.w - img.width) // 2, y + (self.h - img.height) // 2))
            tail = mmss(second) if row["kind"] == "video" else row["date"][11:16]
            num = f"{k + 1}"
            d.text((x + 4, y + self.h + 1), num, fill=(255, 176, 60), font=self.font)
            d.text((x + 10 + d.textlength(num, font=self.font), y + self.h + 1),
                   f"{short(row['file'], 16)} {tail}", fill=(235, 235, 235), font=self.font)
            self.index.append({"sheet": name, "tile": k + 1, "file": row["file"], "second": f"{second:g}", "date": row["date"]})
        page.save(self.out / name, quality=90)
        print(f"  {name}", flush=True)
        self.tiles = []


def build(rows: list[dict], photos: pathlib.Path, proxy: pathlib.Path, dst: pathlib.Path) -> int:
    """rows: media.tsv rows to show, in capture order. Written to a side folder first, so dst is always complete."""
    out = dst.with_name(".sheets-new")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    index: list[dict] = []
    vids = [r for r in rows if r["kind"] == "video"]
    long, few = Sheet(out, "long", COLS, ROWS, index), Sheet(out, "short", COLS, ROWS, index)
    for r in vids:
        sec = float(r["seconds"])
        s = long if sec >= LONG_S else few
        step = 5.0 if s is long else round(min(3.0, max(sec / 2, 0.4)), 2)
        for t, img in frames(proxy / (r["file"] + ".mp4"), step, s.w, s.h):
            s.add(img, r, t)
        long.flush()  # a long video never shares a sheet with the next one
    few.flush()
    pics, pano = Sheet(out, "photo", COLS, ROWS, index), Sheet(out, "pano", 3, 5, index)
    for r in rows:
        if r["kind"] != "photo":
            continue
        with Image.open(photos / (r["file"] + ".jpg")) as im:
            s = pano if max(im.size) >= 1.9 * min(im.size) else pics
            im.draft("RGB", (s.w * 2, s.h * 2))  # quick decoding at a smaller size
            im = im.convert("RGB")
            im.thumbnail((s.w, s.h))
            s.add(im, r, 0)
    pics.flush()
    pano.flush()
    write_tsv(out / "index.tsv", INDEX, index)
    shutil.rmtree(dst, ignore_errors=True)
    out.rename(dst)
    return long.n + few.n + pics.n + pano.n
