"""Animated lower third: an accent line grows, a dark plate slides out of it, title and subtitle follow."""
import pathlib
import subprocess

from PIL import Image, ImageDraw, ImageFont

from . import ff

FONTS = pathlib.Path(__file__).resolve().parents[2] / "assets/fonts"
BOLD, REGULAR = str(FONTS / "Cantarell-Bold.otf"), str(FONTS / "Cantarell-Regular.otf")
ACCENT = (255, 154, 60)


def missing(text: str, font: str = BOLD) -> str:
    """Characters the font cannot draw (they would appear as empty boxes)."""
    f = ImageFont.truetype(font, 40)
    box = lambda c: (f.getmask(c).getbbox(), bytes(f.getmask(c)))
    none = box("\U000fffff")
    return "".join(sorted({c for c in text if not c.isspace() and box(c) == none}))


def ease_out(t: float) -> float:
    return 1 - (1 - min(max(t, 0.0), 1.0)) ** 3


def ease(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def render(out: pathlib.Path, title: str, sub: str, film: tuple[int, int], frames: int, fps: int,
           bold: str = BOLD, regular: str = REGULAR) -> None:
    """A clip with alpha of the size of the lower third; place() says where it goes."""
    fw, fh = film
    s = 2  # drawn twice as large, for smooth edges
    u = fh / 1080 * s
    dur = frames / fps
    limit = (fw * 0.82) * s
    size = 58.0
    while True:  # a long title gets smaller instead of leaving the picture
        tf, sf = ImageFont.truetype(bold, int(size * u)), ImageFont.truetype(regular, int(size * 0.55 * u))
        tw, sw = (tf.getbbox(title)[2] if title else 0), (sf.getbbox(sub)[2] if sub else 0)
        if max(tw, sw) <= limit or size < 24:
            break
        size *= 0.93
    pad, line, gap = int(28 * u), max(2, int(7 * u)), int(10 * u)
    th, sh = (int(size * 1.2 * u) if title else 0), (int(size * 0.74 * u) if sub else 0)
    pw, h = max(tw, sw) + 2 * pad + int(20 * u), th + sh + 2 * int(16 * u)
    w, h = (line + pw + int(10 * u)) // (2 * s) * (2 * s), h // (2 * s) * (2 * s)
    plate0 = Image.new("RGBA", (pw, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(plate0)
    for x in range(0, pw, s):
        d.rectangle([x, 0, x + s, h], fill=(12, 16, 22, int(175 - 70 * x / pw)))
    text0 = Image.new("RGBA", (pw, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(text0)
    if title:
        d.text((pad, int(20 * u)), title, font=tf, fill=(255, 255, 255, 255))
    if sub:
        d.text((pad, int(16 * u) + th), sub, font=sf, fill=(235, 225, 210, 255))
    phase = lambda t, a, b: (t - a) / (b - a)
    p = subprocess.Popen([ff.tool("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s",
                          f"{w // s}x{h // s}", "-r", str(fps), "-i", "-", "-c:v", "qtrle", "-pix_fmt", "argb", str(out)],
                         stdin=subprocess.PIPE)
    try:
        for i in range(frames):
            t = i / fps
            img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            lp = ease_out(phase(t, 0, .3)) * (1 - ease(phase(t, dur - .3, dur)))
            pp = ease_out(phase(t, .25, .8)) * (1 - ease(phase(t, dur - .75, dur - .3)))
            if pp > 0:
                plate, tp = plate0.copy(), ease_out(phase(t, .55, 1.05)) * (1 - ease(phase(t, dur - 1, dur - .7)))
                if tp > 0:
                    txt = text0.copy()
                    txt.putalpha(text0.getchannel("A").point(lambda v: int(v * tp)))
                    k = int((1 - tp) * 30 * u)
                    plate.alpha_composite(txt.crop((k, 0, pw, h)))
                img.alpha_composite(plate.crop((0, 0, int(pw * pp), h)), (line + gap // 2, 0))
            if lp > 0:
                lh = int(h * lp)
                ImageDraw.Draw(img).rectangle([0, (h - lh) // 2, line - 1, (h + lh) // 2], fill=ACCENT + (255,))
            p.stdin.write(img.resize((w // s, h // s), Image.LANCZOS).tobytes())
    finally:
        p.stdin.close()
        code = p.wait()
    if code:
        raise RuntimeError(f"caption '{title}' failed")


def place(film: tuple[int, int]) -> str:
    """Overlay position: lower left, inside the area every screen shows."""
    return f"x={int(film[0] * 0.055)}:y=main_h-overlay_h-{int(film[1] * 0.09)}"
