"""Render the edit list.

Every row becomes a clip with an exact number of frames. The film is then made in short pieces: the undisturbed middle
of each clip, and each transition. A piece carries its colours and captions; the film is the pieces put one after
another without encoding again. So memory does not grow with the film, a stopped render goes on where it was, and
changing one caption renders a few seconds.
"""
import hashlib
import json
import multiprocessing
import os
import pathlib
import shutil
from concurrent.futures import ProcessPoolExecutor

from . import caption, edl, ff, jobs, maps, shots, sound
from . import music as tunes
from .project import Project, TfError, read_tsv, write_text, write_tsv

VERSION = "2"  # part of every cache key: raise it when the same edit list gives another picture
# every look: what happens to a colour, and what happens to the picture after it
GRADES = {
    "none": ("", ""),
    "balanced": ("eq=contrast=1.0:saturation=0.97,vibrance=intensity=0.10,colorbalance=rm=0.025:bm=-0.025,"
                 "curves=all='0/0.02 0.25/0.245 0.5/0.51 0.75/0.775 1/0.98'", "unsharp=5:5:0.25,vignette=angle=PI/6.5"),
    "nostalgic": ("eq=saturation=0.82:contrast=0.94:brightness=0.01,colorbalance=rm=0.05:gm=0.01:bm=-0.05,"
                  "curves=all='0/0.04 0.5/0.52 1/0.96'", "vignette=angle=PI/6"),
    "vivid": ("eq=contrast=1.05:saturation=1.10,vibrance=intensity=0.18,curves=all='0/0 0.25/0.23 0.75/0.78 1/1'",
              "unsharp=5:5:0.35,vignette=angle=PI/7")}
LEVEL = 6  # of the colour table: LEVEL² = 36 steps of red, green and blue
FADE_IN, FADE_OUT = 1.0, 2.0


def key(*parts) -> str:
    return hashlib.sha1(json.dumps([VERSION, *parts], default=str, ensure_ascii=False).encode()).hexdigest()[:16]


def made(dst: pathlib.Path, make) -> None:
    """make(temporary path) unless dst is there; a stopped run never leaves a broken file under the real name."""
    if dst.exists():
        return
    tmp = dst.with_name("part-" + dst.name)
    try:
        make(tmp)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def look(name: str, cache: pathlib.Path) -> str:
    """The filters of a grade. The colour part is worked out once, for a table of colours: four times faster."""
    colour, picture = GRADES[name]
    if not colour:
        return picture
    table = cache / f"grade-{key(colour, LEVEL)}.cube"

    def make(tmp: pathlib.Path) -> None:
        ff.ffmpeg("-f", "lavfi", "-i", f"haldclutsrc=level={LEVEL}", "-frames:v", "1", "-vf",
                  f"scale=out_color_matrix=bt709:out_range=tv,format=yuv444p,{shots.BT709},{colour},"
                  "scale=in_color_matrix=bt709,format=rgb24", "-f", "rawvideo", str(tmp))
        raw = tmp.read_bytes()
        write_text(tmp, f"LUT_3D_SIZE {LEVEL ** 2}\n" + "".join(
            "%.5f %.5f %.5f\n" % tuple(v / 255 for v in raw[i:i + 3]) for i in range(0, len(raw), 3)))
    made(table, make)
    return f"lut3d=file={table.name}" + ("," + picture if picture else "")


def stop(bad: dict[int, str], what: list[str]) -> None:
    if bad:
        raise TfError("not finished:\n  " + "\n  ".join(f"{what[i]}: {e}" for i, e in sorted(bad.items()))
                      + "\nwhat is done is kept; correct the row and run the same command again")


def label(r: dict) -> str:
    return f"row {r['row']} ({r['clip']})"


def caption_times(rows: list[dict], fps: int) -> tuple[list[dict], list[str]]:
    """When every caption is on screen: gone before the next one, before the picture goes black
    and, when it is long enough, before its own shot ends."""
    out, skipped = [], []
    for i, r in enumerate(rows):
        if not r["title"] or r["clip"] in edl.PAGES:  # there it is the headline
            continue
        a = r["at"] + r["cross"] + round(0.2 * fps) if i else fps
        z = next((x["at"] + (0 if x["transition"] == "fadeblack" else x["cross"]) for x in rows[i + 1:]
                  if (x["title"] and x["clip"] not in edl.PAGES) or x["transition"] == "fadeblack"), edl.length(rows) - round(FADE_OUT * fps))
        own = r["at"] + r["frames"] - (rows[i + 1]["cross"] if i + 1 < len(rows) else 0) - a
        n = min(round(edl.CAPTION_S * fps), z - round(0.3 * fps) - a)
        if own >= 3 * fps:  # leaves together with its shot when there is time to read it
            n = min(n, own)
        if n >= 2.5 * fps:
            out.append({"at": a, "frames": n, "title": r["title"], "sub": r["sub"]})
        else:
            skipped.append(f"{label(r)}: no room for the caption '{r['title']}', it needs about 3 s before the next one or the dark")
    return out, skipped


def pieces(rows: list[dict]) -> list[dict]:
    """The film cut into transitions and the middles between them: at, frames, row index, row index before (or None)."""
    out = []
    for i, r in enumerate(rows):
        if r["cross"]:
            out.append({"at": r["at"], "frames": r["cross"], "row": i, "before": i - 1})
        z = rows[i + 1]["cross"] if i + 1 < len(rows) else 0
        out.append({"at": r["at"] + r["cross"], "frames": r["frames"] - r["cross"] - z, "row": i, "before": None})
    return out


def graph(p: dict, rows: list[dict], caps: list[dict], fps: int, film: tuple[int, int], grade: str) -> tuple[list[str], str]:
    """ffmpeg inputs and filters of one piece."""
    at, n, r = p["at"], p["frames"], rows[p["row"]]

    def tone(src: int, dst: str, a: int, n: int = n) -> str:  # before the transition, so that black between chapters stays black
        return (f"[{src}:v]trim=start_frame={a}:end_frame={a + n},setpts=PTS-STARTPTS,{grade + ',' if grade else ''}"
                f"{shots.OUT},fps={fps},settb=AVTB[{dst}]")

    if p["before"] is None:
        args, g = ["-i", r["file"].name], tone(0, "v", at - r["at"])
    else:
        q = rows[p["before"]]
        args = ["-i", q["file"].name, "-i", r["file"].name]
        if edl.is_expression(r["transition"]):  # these keep notes from pixel to pixel, which threads would mix up
            args += ["-filter_complex_threads", "1"]
        a = at - q["at"]
        if r["transition"] == "fadeblack":  # ffmpeg's own is lopsided and never quite black; this one is, right in the middle
            h = n // 2
            g = (f"{tone(0, 'p', a, h)};{tone(1, 'q', h, n - h)};[p]fade=t=out:start_frame=0:nb_frames={max(1, h - 1)}[p1];"
                 f"[q]fade=t=in:start_frame=0:nb_frames={n - h}[q1];[p1][q1]concat=n=2:v=1,fps={fps},settb=AVTB[v]")
        else:
            g = f"{tone(0, 'p', a)};{tone(1, 'q', 0)};[p][q]{edl.xfade(r['transition'], n / fps)},format=yuv420p[v]"
    end = "v"
    here = [c for c in caps if c["at"] < at + n and c["at"] + c["frames"] > at]
    for k, c in enumerate(here):
        # read inside the graph: as an input it would wait in a queue and lose its first frames
        g += (f";movie=filename={c['file']},trim=start_frame={max(0, at - c['at'])},"
              f"setpts=PTS-STARTPTS+{max(0, c['at'] - at)}/{fps}/TB,scale=out_color_matrix=bt709:out_range=tv,format=yuva420p[c{k}];"
              f"[{end}][c{k}]overlay={c.get('place') or caption.place(film)}:eof_action=pass[o{k}]")
        end = f"o{k}"
    last, fades = pieces(rows)[-1], ""
    if at == 0:
        fades += f",fade=t=in:start_frame=0:nb_frames={min(n, round(FADE_IN * fps))}"
    if at == last["at"]:
        k = min(n, round(FADE_OUT * fps))
        fades += f",fade=t=out:start_frame={n - k}:nb_frames={k}"
    return args, f"{g};[{end}]null{fades},{shots.BT709}[out]"


def choose(only: str, count: int) -> tuple[int, int]:
    if not only:
        return 0, count - 1
    a, _, b = only.partition("-")
    if not (a.isdigit() and (b or a).isdigit() and 1 <= int(a) <= int(b or a) <= count):
        raise TfError(f"--only takes rows like 5 or 5-9, the film has {count}")
    return int(a) - 1, int(b or a) - 1


def output(pr: Project, final: bool, only: str) -> pathlib.Path:
    folder = pr.root / ("final" if final else "drafts")
    folder.mkdir(exist_ok=True)
    if only:
        return folder / f"rows-{only}.mp4"
    if final:
        return folder / "film.mp4"
    old = [int(p.stem[6:]) for p in folder.glob("draft-*.mp4") if p.stem[6:].isdigit()]
    return folder / f"draft-{max(old, default=0) + 1:02d}.mp4"


def run(pr: Project, final: bool, only: str = "", size: str = "", music: str = "", level: float | None = None, workers: int = 0) -> int:
    rows, bad, _ = edl.load(pr)
    if bad:
        raise TfError("the edit list has errors, see: tf.py check")
    fps, total = pr.conf["fps"], edl.length(rows)
    w, _, h = (size or ("1920x1080" if final else "854x480")).lower().partition("x")
    if not (w.isdigit() and h.isdigit()) or int(w) % 2 or int(h) % 2 or int(w) < 320 or int(h) < 180:
        raise TfError(f"size must look like 1920x1080, not '{size}'")
    film = int(w), int(h)
    first, last = choose(only, len(rows))
    sections = [] if music == "none" else tunes.plan(pr, rows, music)  # a mistake there is said before the long work
    cache = pr.root / "cache" / f"{w}x{h}{'' if final else '-draft'}"
    cache.mkdir(parents=True, exist_ok=True)
    need = total / fps / 60 * (0.6 if final else 0.1) * film[0] * film[1] / (1920 * 1080 if final else 854 * 480) + 1
    if (free := shutil.disk_usage(cache).free / 1e9) < need:
        raise TfError(f"the render needs about {need:.0f} GB, {free:.0f} GB are free")
    workers = workers or max(1, min(3 if final else 4, jobs.CORES // 2))

    trip = maps.Trip(pr) if any(r["kind"] == "map" and r["clip"] != "credits" or r["fx"]["map"] or r["fx"]["pin"] for r in rows[first:last + 1]) else None
    known = key(maps.VERSION, [(s["place"], s["name"], s["at"]) for s in trip.stops], trip.pts.tolist(), sorted(trip.roads), [w.corners.sum() for w in trip.water],
                trip.bold) if trip else ""
    pool = ProcessPoolExecutor(workers, multiprocessing.get_context("spawn")) if trip else None  # starts with the first map

    # 1. the clips
    page = any(r["clip"] == "credits" for r in rows)
    faces = tuple(pr.conf.get("font") or f for f in (caption.BOLD, caption.REGULAR))
    for r in rows:
        if r["clip"] == "credits":
            r["said"] = maps.credits(pr), r["title"], r["sub"]
            r["file"], r["wav"] = cache / f"shot-{key('credits', maps.VERSION, film, fps, final, faces, r['said'], r['frames'])}.mp4", None
            continue
        if r["kind"] == "map":
            r["said"] = ([x for x in maps.numbers(pr) if not page or x[0] != "credit"], r["title"], r["sub"]) if r["clip"] == "stats" else r["clip"][4:].strip()
            r["file"], r["wav"] = cache / f"shot-{key('map', known, film, fps, final, r['said'], r['frames'])}.mp4", None
            continue
        photo = r["kind"] == "photo"
        r["src"] = pr.jpg(r["clip"]) if photo else pr.file(r["clip"]) if final else pr.mp4(r["clip"])
        r["more"] = [pr.jpg(x) for x in r["fx"]["collage"]]
        for p in (r["src"], *r["more"]):
            if not p.exists():
                raise TfError(f"{p} is missing; run prep again")
        k = key("shot", film, fps, final, r["clip"], r["start"], r["end"], r["frames"], r["fx"],
                [p.stat().st_mtime_ns for p in (r["src"], *r["more"])])
        r["file"], r["wav"] = cache / f"shot-{k}.mp4", None if photo else cache / f"sound-{k}.wav"

    def shot(r: dict) -> None:
        def draw(tmp: pathlib.Path) -> None:
            if r["clip"] == "credits":
                maps.credits_shot(r["said"], faces, r["frames"], fps, film, tmp, not final)
            elif r["kind"] == "map":
                what = ("stats", *r["said"]) if r["clip"] == "stats" else ("shot", r["said"])
                pool.submit(maps.work, str(pr.root), known, *what, r["frames"], fps, film, tmp, not final).result()
            elif r["more"]:
                shots.collage([r["src"], *r["more"]], r["fx"], r["frames"], fps, film, tmp, not final)
            elif r["kind"] == "photo":
                shots.photo(r["src"], r["clip"], r["fx"], r["frames"], fps, film, tmp, not final)
            else:
                shots.video(r["src"], r, fps, film, tmp, not final)
            if (n := ff.frames(tmp)) != r["frames"]:
                raise RuntimeError(f"{n} frames instead of {r['frames']}")
        made(r["file"], draw)
        if r["wav"]:
            if ff.video_info(r["src"])["sound"]:
                made(r["wav"], lambda tmp: shots.sound(r["src"], r, fps, tmp))
            else:
                r["wav"] = None

    part = rows[first:last + 1]
    stop(jobs.each("shots", part, workers, shot, after=3), [label(r) for r in part])  # the pieces take about three times as long

    # 2. the captions
    f0 = rows[first]["at"] + (rows[first]["cross"] if first else 0)
    f1 = rows[last]["at"] + rows[last]["frames"] - (rows[last + 1]["cross"] if last + 1 < len(rows) else 0)
    caps, skipped = caption_times(rows, fps)
    for s in skipped:
        print("  " + s)
    caps = [c for c in caps if c["at"] < f1 and c["at"] + c["frames"] > f0]
    bold, regular = pr.conf.get("font") or caption.BOLD, pr.conf.get("font") or caption.REGULAR
    for c in caps:
        c["file"] = f"caption-{key(c['title'], c['sub'], c['frames'], film, fps, bold)}.mov"
    stop(jobs.each("captions", caps, workers, lambda c: made(
        cache / c["file"], lambda tmp: caption.render(tmp, c["title"], c["sub"], film, c["frames"], fps, bold, regular))),
        [c["title"] for c in caps])

    cards = []
    for i, r in enumerate(rows):
        if spec := r["fx"]["map"] or r["fx"]["pin"] and "pin=" + r["fx"]["pin"]:
            a = r["at"] + r["cross"] + (round(0.2 * fps) if r["fx"]["pin"] else 0)  # a pin comes and goes with the caption
            n = min(round((edl.CAPTION_S if r["fx"]["pin"] else edl.CARD_S) * fps), r["at"] + r["frames"] - (rows[i + 1]["cross"] if i + 1 < len(rows) else 0) - a)
            if a < f1 and a + n > f0:
                cards.append({"at": a, "frames": n, "spec": spec, "place": maps.place(film),
                              "file": f"card-{key(known, film, fps, spec, n)}.mov"})
    if cards:
        stop(jobs.each("small maps", cards, workers, lambda c: made(
            cache / c["file"], lambda tmp: pool.submit(maps.work, str(pr.root), known, "card", c["spec"], c["frames"], fps, film, tmp).result())), [c["spec"] if "=" in c["spec"] else f"map={c['spec']}" for c in cards])
    caps += cards
    if pool:
        pool.shutdown()

    # 3. the pieces
    enc = ["-c:v", "libx264", "-preset", "medium" if final else "veryfast", "-crf", "18" if final else "26", "-pix_fmt", "yuv420p",
           "-g", str(fps * 2), "-video_track_timescale", "90000", "-color_range", "tv", "-colorspace", "bt709",
           "-color_primaries", "bt709", "-color_trc", "bt709"]
    todo = [p for p in pieces(rows) if f0 <= p["at"] < f1]
    grade = look(pr.conf["grade"], cache)
    for p in todo:
        p["args"], p["graph"] = graph(p, rows, caps, fps, film, grade)
        p["file"] = cache / f"piece-{key(p['args'], p['graph'], enc)}.mp4"

    def piece(p: dict) -> None:
        def draw(tmp: pathlib.Path) -> None:
            ff.ffmpeg(*p["args"], "-filter_complex", p["graph"], "-map", "[out]", "-frames:v", str(p["frames"]), "-r", str(fps),
                      *enc, "-threads", str(max(1, jobs.CORES // workers)), tmp.name, cwd=cache)
            if (n := ff.frames(tmp)) != p["frames"]:
                raise RuntimeError(f"{n} frames instead of {p['frames']}")
        made(p["file"], draw)

    stop(jobs.each("pieces", todo, workers, piece), [label(rows[p["row"]]) for p in todo])

    # 4. sound, and everything into one file
    print("sound and assembly", flush=True)
    track = None
    if sections:
        track = cache / f"music-{key(tunes.VERSION, total, fps, [(str(s['file']), s['file'].stat().st_mtime_ns, s['at'], s['start'], s['seam']) for s in sections])}.wav"
        made(track, lambda tmp: print(tunes.build(sections, total, fps, tmp), flush=True))
    for r in rows:
        if r["wav"] and not r["wav"].exists():
            r["wav"] = None
    sound.mix(rows, fps, f0, f1, total, track, sound.MUSIC if level is None else level, cache / "film.m4a")
    write_text(cache / "pieces.txt", "".join(f"file '{p['file'].name}'\n" for p in todo))
    dst = output(pr, final, only)
    tmp = dst.with_name(".part.mp4")
    ff.ffmpeg("-f", "concat", "-safe", "0", "-i", "pieces.txt", "-i", "film.m4a", "-map", "0:v", "-map", "1:a", "-c", "copy",
              "-map_metadata", "-1", "-metadata", f"title={pr.conf['title']}", "-movflags", "+faststart", str(tmp), cwd=cache)
    if (n := ff.frames(tmp)) != f1 - f0:
        raise RuntimeError(f"the film has {n} frames instead of {f1 - f0}: {tmp}")
    os.replace(tmp, dst)
    # the edit list as it was, with the time of every row: "at 2:31 ..." leads to the row
    raw = read_tsv(pr.root / "edl.tsv")
    write_tsv(dst.with_suffix(".tsv"), ["row", "at", *edl.COLS],
              [raw[r["row"] - 1] | {"row": r["row"], "at": edl.stamp(max(0, r["at"] - f0) / fps)} for r in part])
    print(f"{dst}: {edl.stamp((f1 - f0) / fps)}, {dst.stat().st_size / 1e6:.0f} MB")
    return 0


def tidy(pr: Project) -> float:
    """Delete rendered parts; films, drafts and the edit list stay. Returns the freed GB."""
    d = pr.root / "cache"
    size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) if d.is_dir() else 0
    shutil.rmtree(d, ignore_errors=True)
    return size / 1e9
