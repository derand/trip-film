"""A level horizon for panoramas.

In a panorama a tilted camera does not turn the horizon, it bends it into a slope or a wave. Turning the picture would
not help and would make towers lean. Here every column slides up or down along the horizon: the horizon becomes
straight, upright things stay upright, and a little of the top and the bottom is lost.
"""
import pathlib

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from .project import Project, TfError, read_tsv

MOST = 0.25  # of the height that may be lost
STEP = 16  # pixels between the places where the slide is calculated


def panorama(w: int, h: int) -> bool:
    return w >= 1.9 * h > 0


def points(text: str) -> list[tuple[float, float]]:
    """'0.1,0.52|0.9,0.58' -> points from left to right; ValueError when they cannot be a horizon."""
    out = sorted(tuple(float(v) for v in p.split(",")) for p in text.split("|"))
    if len(out) < 2 or any(len(p) != 2 or not (0 <= p[0] <= 1 and 0 <= p[1] <= 1) for p in out):
        raise ValueError
    if any(b[0] - a[0] < 0.02 for a, b in zip(out, out[1:])):
        raise ValueError
    slide = curve(out, np.linspace(0, 1, 200))
    if slide.max() - slide.min() > MOST:
        raise ValueError
    return out


def curve(pts: list[tuple[float, float]], x: np.ndarray) -> np.ndarray:
    """A smooth line through the points; outside of them it goes straight on."""
    px, py = np.array(pts).T
    dx, m = np.diff(px), np.gradient(py, px, edge_order=min(2, len(px) - 1))
    i = np.clip(np.searchsorted(px, x, side="right") - 1, 0, len(dx) - 1)
    d, t = dx[i], (x - px[i]) / dx[i]
    y = ((1 + 2 * t) * (1 - t) ** 2 * py[i] + t * (1 - t) ** 2 * d * m[i]
         + t * t * (3 - 2 * t) * py[i + 1] + t * t * (t - 1) * d * m[i + 1])
    y = np.where(x < px[0], py[0] + (x - px[0]) * m[0], y)
    return np.where(x > px[-1], py[-1] + (x - px[-1]) * m[-1], y)


def straighten(src: pathlib.Path, pts: list[tuple[float, float]]) -> Image.Image:
    with Image.open(src) as im:
        im = im.convert("RGB")
    w, h = im.size
    xs = np.unique(np.append(np.arange(0, w, STEP), w))
    y = curve(pts, xs / w) * h
    top = y - y.min()
    out = int(h - top.max())
    mesh = [((int(a), 0, int(b), out), (a, p, a, p + out, b, q + out, b, q))
            for a, b, p, q in zip(xs.tolist(), xs[1:].tolist(), top.tolist(), top[1:].tolist())]
    return im.transform((w, out), Image.Transform.MESH, mesh, Image.Resampling.BICUBIC)


def run(pr: Project, file: str, text: str) -> str:
    """Write look/horizon.jpg for the agent: the panorama with a ruler, or the levelled one with a level line."""
    m = next((r for r in read_tsv(pr.table) if r["file"] == file), None)
    if pr.excluded(file) or not m or m["state"] != "ok" or m["kind"] != "photo":
        raise TfError(f"'{file}' is not a photo of this project")
    if not panorama(int(m["width"] or 0), int(m["height"] or 0)):
        raise TfError(f"'{file}' is not a panorama")
    if not pr.jpg(file).exists():
        raise TfError("run prep first")
    try:
        pts = points(text) if text else []
    except ValueError:
        raise TfError(f"the points must look like 0.1,0.52|0.9,0.58: at least two, not above each other, "
                      f"and less than {MOST:.0%} of the height apart") from None
    if pts:
        im = straighten(pr.jpg(file), pts)
        h = im.height
        with Image.open(pr.jpg(file)) as old:
            line = min(curve(pts, np.linspace(0, 1, 500))) * old.height / h
            lost = 1 - h / old.height
    else:
        with Image.open(pr.jpg(file)) as old:
            im = old.convert("RGB")
    # stretched upwards: a slope that is easy to miss in a wide picture shows
    big, im = im, im.resize((1600, 1000), Image.Resampling.LANCZOS)
    d = ImageDraw.Draw(im)
    if pts:
        d.line((0, line * 1000, 1600, line * 1000), fill="red")
        # below it the strip around the line, enlarged: 0.03 of the height up and down
        near = big.resize((1600, 480), Image.Resampling.BILINEAR, box=(0, max(0, line - 0.03) * h, big.width, min(1, line + 0.03) * h))
        im = ImageOps.expand(im, (0, 0, 0, 490))
        im.paste(near, (0, 1010))
        d = ImageDraw.Draw(im)
        for i in range(-2, 3):
            y = 1010 + (line + i / 100 - max(0, line - 0.03)) / (min(1, line + 0.03) - max(0, line - 0.03)) * 480
            d.line((0, y, 1600, y), fill="gray" if i else "red")
            d.text((2, y), f"{i / 100:+.2f}" if i else "0", fill="red", font_size=18)
        for i in range(1, 10):
            d.line((i * 160, 1010, i * 160, 1490), fill="gray")
            d.text((i * 160 + 2, 1012), f"{i / 10:.1f}", fill="red", font_size=18)
    else:
        for i in range(1, 20):
            v = i / 20
            d.line((0, v * 1000, 1600, v * 1000), fill="yellow" if i % 2 == 0 else "gray")
            d.line((v * 1600, 0, v * 1600, 1000), fill="yellow" if i % 2 == 0 else "gray")
            if i % 2 == 0:
                for at in ((2, v * 1000), (802, v * 1000), (v * 1600 + 2, 2)):
                    d.text(at, f"{v:.1f}", fill="red", font_size=20)
    out = pr.root / "look" / "horizon.jpg"
    out.parent.mkdir(exist_ok=True)
    im.save(out, "JPEG", quality=88)
    if not pts:
        return (f"look at {out} (stretched upwards, a line every 0.05) and take 2 to 6 points on the far horizon, the sea or a "
                "plain, not mountains or roofs; then run the same command with the points")
    return (f"look at {out}: the horizon should follow the red line; {lost:.0%} of the height is lost\n"
            "the strip below enlarges it: where the horizon is under the line by 0.01, add 0.01 to that point, or put a point there\n"
            f"when it is level, put this into fx in edl.tsv: horizon={'|'.join(f'{x:g},{y:g}' for x, y in pts)}")
