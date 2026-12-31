"""One edit list row -> a clip with an exact number of frames in one common format, and its sound as WAV."""
import hashlib
import math
import pathlib
import subprocess

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from . import ff, level

# every part of the film carries the same colour description; mixed ones made some shots pale
BT709 = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
OUT = f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1,{BT709}"
TILE_STEP, TILE_IN = 0.9, 0.7  # collage: seconds between photos, and of each one's arrival


def codec(fast: bool) -> list[str]:
    return ["-c:v", "libx264", "-preset", "ultrafast" if fast else "veryfast", "-crf", "20" if fast else "14", "-g", "25"]


def on_blur(w: int, h: int) -> str:
    """Fit the whole picture over a blurred copy of itself (upright and 4:3 material)."""
    sw, sh = w // 16 * 2, h // 16 * 2  # blurring a small copy looks the same and is many times faster
    return (f"split[a][b];[a]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},gblur=sigma={sh / 27:.1f},"
            f"scale={w}:{h},setsar=1,eq=brightness=-0.06[bg];"
            f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2")


def photo(src: pathlib.Path, name: str, fx: dict, n: int, fps: int, size: tuple[int, int], dst: pathlib.Path, fast: bool) -> None:
    if fx["horizon"]:
        flat = dst.with_suffix(".level.jpg")
        try:
            level.straighten(src, fx["horizon"]).save(flat, "JPEG", quality=95)
            return photo(flat, name, fx | {"horizon": []}, n, fps, size, dst, fast)
        finally:
            flat.unlink(missing_ok=True)
    w, h = size
    with Image.open(src) as im:
        iw, ih = im.size
    k = 2 if fast else 3  # zoompan moves in whole pixels: on a larger picture the steps are too small to see
    bw, bh, e = w * k, h * k, f"(0.5-0.5*cos(PI*on/{n}))"

    def move(z: str, x: str, y: str = "ih/2-(ih/zoom/2)") -> str:
        return f"zoompan=z='{z}':d={n}:x='{x}':y='{y}':s={w}x{h}:fps={fps}"

    middle = "iw/2-(iw/zoom/2)"
    cover = f"scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
    if fx["zoom"]:
        cx, cy, z = fx["zoom"]
        v = cover + move(f"1+{z - 1:.3f}*{e}", f"max(0,min(iw-iw/zoom,{cx:.4f}*iw-iw/zoom/2))",
                         f"max(0,min(ih-ih/zoom,{cy:.4f}*ih-ih/zoom/2))")
    elif level.panorama(iw, ih):  # panorama: a slow look from left to right
        pw = max(bw + 2, round(bh * iw / ih) // 2 * 2)
        # scaled once, then repeated: scaling a panorama for every frame took ten times longer
        ff.ffmpeg("-i", str(src), "-filter_complex",
                  f"[0:v]scale={pw}:{bh},format=yuv420p,loop=loop=-1:size=1,setpts=N/{fps}/TB,fps={fps},"
                  f"crop=w={bw}:h={bh}:x='(iw-{bw})*(0.5-0.5*cos(PI*n/{n}))':y=0,scale={w}:{h},{OUT}[v]",
                  "-map", "[v]", "-frames:v", str(n), "-r", str(fps), *codec(fast), str(dst))
        return
    elif iw < 1.2 * ih:
        v = on_blur(bw, bh) + "," + move(f"1+0.05*{e}", middle)
    else:
        kind = int(hashlib.sha1(name.encode()).hexdigest(), 16) % 4  # differs between photos, stays the same for one
        v = cover + [move(f"1+0.14*{e}", middle), move("1.12", f"(iw-iw/zoom)*{e}"),
                     move(f"1.14-0.14*{e}", middle), move("1.12", f"(iw-iw/zoom)*(1-{e})")][kind]
    ff.ffmpeg("-i", str(src), "-filter_complex", f"[0:v]{v},{OUT}[v]", "-map", "[v]", "-frames:v", str(n), "-r", str(fps),
              *codec(fast), str(dst))


def boxes(sizes: list[tuple[int, int]], split: float, w: int, h: int) -> list[tuple[int, int, int, int]]:
    """Two columns; three columns when most photos are upright, else a large one and two stacked."""
    g = max(4, round(w * 0.012))
    if len(sizes) == 2:
        a = int((w - 3 * g) * split)
        return [(g, g, a, h - 2 * g), (2 * g + a, g, w - 3 * g - a, h - 2 * g)]
    if sum(y > x for x, y in sizes) >= 2:
        a = (w - 4 * g) // 3
        return [(g + k * (a + g), g, a if k < 2 else w - 4 * g - 2 * a, h - 2 * g) for k in range(3)]
    a = round((w - 3 * g) * 0.6)
    b, c = w - 3 * g - a, (h - 3 * g) // 2
    return [(g, g, a, h - 2 * g), (2 * g + a, g, b, c), (2 * g + a, 2 * g + c, b, h - 3 * g - c)]


def collage(srcs: list[pathlib.Path], fx: dict, n: int, fps: int, size: tuple[int, int], dst: pathlib.Path, fast: bool) -> None:
    w, h = size
    ims = []
    for p in srcs:
        with Image.open(p) as im:
            ims.append(im.convert("RGB"))
    places = boxes([im.size for im in ims], fx["split"], w, h)
    if fx["at"]:
        (iw, ih), ratio, (cx, cy, z) = ims[0].size, places[0][2] / places[0][3], fx["at"]
        cw = min(iw, ih * ratio) / z
        x, y = min(max(0, cx * iw - cw / 2), iw - cw), min(max(0, cy * ih - cw / ratio / 2), ih - cw / ratio)
        ims[0] = ims[0].crop((round(x), round(y), round(x + cw), round(y + cw / ratio)))
    back = Image.eval(ImageOps.fit(ims[0], (w, h)).filter(ImageFilter.GaussianBlur(w / 40)), lambda v: v // 2)
    tiles = []
    for im, (x, y, tw, th) in zip(ims, places):
        mask = Image.new("L", (tw, th), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, tw - 1, th - 1), max(3, round(w * 0.006)), fill=255)
        tiles.append((ImageOps.fit(im, (round(tw * 1.1), round(th * 1.1)), Image.LANCZOS), mask, x, y, tw, th))

    def soft(u: float) -> float:
        return 0.5 - 0.5 * math.cos(math.pi * min(1.0, max(0.0, u)))

    p = subprocess.Popen([ff.tool("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                          "-r", str(fps), "-i", "-", "-vf", OUT, *codec(fast), str(dst)], stdin=subprocess.PIPE)
    try:
        for f in range(n):
            page, u = back.copy(), soft(f / n)
            for k, (big, mask, x, y, tw, th) in enumerate(tiles):
                a = 1.0 if k == 0 else soft((f / fps - k * TILE_STEP) / TILE_IN)
                if a <= 0:
                    continue
                z = (1.1 - 0.08 * u if k % 2 == 0 else 1.02 + 0.08 * u) / 1.1  # closer, farther, closer
                bw, bh = big.size
                cw, ch = min(bw, bw * z), min(bh, bh * z)
                tile = big.resize((tw, th), Image.BILINEAR, box=((bw - cw) / 2, (bh - ch) / 2, (bw + cw) / 2, (bh + ch) / 2))
                page.paste(tile, (x, y + round((1 - a) * h * 0.05)), mask if a >= 1 else mask.point([int(v * a) for v in range(256)]))
            p.stdin.write(page.tobytes())
    finally:
        p.stdin.close()
        code = p.wait()
    if code:
        raise RuntimeError("the collage could not be drawn")


def video(src: pathlib.Path, r: dict, fps: int, size: tuple[int, int], dst: pathlib.Path, fast: bool) -> None:
    (w, h), n, fx = size, r["frames"], r["fx"]
    info = ff.video_info(src)
    iw, ih = (info["height"], info["width"]) if fx["turn"] else (info["width"], info["height"])
    near = abs(iw / ih / (w / h) - 1) < 0.08
    v = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}" if near else on_blur(w, h)
    # a clip may end a frame early: its last picture is held, so the row always has its exact length
    ff.ffmpeg("-ss", f"{r['start']:.3f}", "-t", f"{r['end'] - r['start'] + 0.5:.3f}", "-i", str(src), "-filter_complex",
              f"[0:v:0]{fx['turn']}{ff.to_sdr(info)}setpts=(PTS-STARTPTS)/{fx['speed']},fps={fps},{v},{OUT},"
              f"tpad=stop_mode=clone:stop_duration=3[v]", "-map", "[v]", "-frames:v", str(n), "-r", str(fps), *codec(fast), str(dst))


def sound(src: pathlib.Path, r: dict, fps: int, dst: pathlib.Path) -> None:
    """The clip's sound, brought to one loudness and to the exact length of its picture."""
    sp, tempo = r["fx"]["speed"], ""
    while sp > 2 or sp < 0.5:
        k = 2 if sp > 2 else 0.5
        tempo, sp = tempo + f"atempo={k},", sp / k
    tempo += f"atempo={sp}," if sp != 1 else ""
    ff.ffmpeg("-ss", f"{r['start']:.3f}", "-t", f"{r['end'] - r['start']:.3f}", "-i", str(src), "-map", "0:a:0", "-af",
              f"{tempo}aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-18:TP=-2,aresample=48000,apad,"
              f"atrim=end_sample={r['frames'] * 48000 // fps}", "-c:a", "pcm_s16le", str(dst))
