"""Upright JPGs, small video copies, calm spans and contact sheets. Done files are kept, a stopped run goes on."""
import os
import pathlib
import subprocess
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

from PIL import Image, ImageOps

from . import calm, ff, scan, sheets
from .project import Project, read_tsv, write_text, write_tsv

TURN = {2: "hflip", 3: "hflip,vflip", 4: "vflip", 5: "transpose=0", 6: "transpose=1", 7: "transpose=3", 8: "transpose=2"}
MAX_SIDE = 8000
# every tile gets its own decoder: with the default thread count a panorama takes 4.4 GB instead of 1.2 and twice the time
ONE = ("-threads", "1", "-filter_complex_threads", "1")
CALM_COLS = ["file", "start", "end", "seconds", "speed"]


def fresh(out: pathlib.Path, src: pathlib.Path) -> bool:
    return out.is_file() and out.stat().st_size > 0 and out.stat().st_mtime >= src.stat().st_mtime


def heic(src: pathlib.Path, dst: pathlib.Path, orient: int) -> None:
    """An iPhone photo is a grid of tiles; ffmpeg has to be told how they fit together."""
    groups = [g for g in ff.probe(src, "-show_stream_groups").get("stream_groups", []) if g.get("type") == "Tile Grid"]
    turn = TURN.get(orient)
    if not groups:
        ff.ffmpeg(*ONE, "-i", str(src), *(["-vf", turn] if turn else []), "-frames:v", "1", "-q:v", "2", str(dst))
        return
    grid = groups[0]["components"][0]
    tiles = grid["subcomponents"]
    fc = "".join(f"[0:{t['stream_index']}]" for t in tiles) + (
        f"xstack=inputs={len(tiles)}:layout=" + "|".join(f"{t['tile_horizontal_offset']}_{t['tile_vertical_offset']}" for t in tiles)
        if len(tiles) > 1 else "null") + f",crop={grid['width']}:{grid['height']}:0:0" + (f",{turn}" if turn else "")
    ff.ffmpeg(*ONE, "-i", str(src), "-filter_complex", fc + "[v]", "-map", "[v]", "-frames:v", "1", "-q:v", "2", str(dst))


def photo(src: pathlib.Path, dst: pathlib.Path, orient: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(".part-" + dst.name)
    try:
        if src.suffix.lower() in (".heic", ".heif"):
            try:
                heic(src, part, orient)
            except ff.Killed:
                raise
            except RuntimeError:
                # some 2019 iPhone panoramas are refused for their thumbnail; without the reference to it they open
                with tempfile.TemporaryDirectory() as td:
                    tmp = pathlib.Path(td) / "photo.heic"
                    tmp.write_bytes(src.read_bytes().replace(b"thmb", b"xxxx"))
                    heic(tmp, part, orient)
        else:
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode in ("RGBA", "LA", "P"):
                    im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im.convert("RGBA"))
                im = im.convert("RGB")
                im.thumbnail((MAX_SIDE, MAX_SIDE))
                im.save(part, "JPEG", quality=93)  # without EXIF: no position travels with the copy
        os.replace(part, dst)
    finally:
        part.unlink(missing_ok=True)


def video(src: pathlib.Path, dst: pathlib.Path, threads: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(".part-" + dst.name)
    try:
        ff.ffmpeg("-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1", "-threads", str(threads),
                  "-vf", r"fps=25,scale=-2:min(480\,trunc(ih/2)*2),format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", "22", "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", str(part))
        os.replace(part, dst)
    finally:
        part.unlink(missing_ok=True)


def one_calm(args: tuple[str, pathlib.Path]):
    try:
        return args[0], *calm.spans(args[1]), ""
    except (RuntimeError, OSError) as e:
        return args[0], [], "", str(e)


def run(pr: Project, jobs: int = 0) -> int:
    t0 = time.time()
    scan.run(pr)  # always: files may have been added, removed or excluded since the last time
    rows = [r for r in read_tsv(pr.table) if r["state"] == "ok"]
    cores = max(1, (os.cpu_count() or 2) // 2)  # leave the other half to the user
    bad: dict[str, str] = {}

    def each(name: str, todo: list, workers: int, fn) -> None:
        if not todo:
            return
        print(f"{name}: {len(todo)}", flush=True)
        again = []
        with ThreadPoolExecutor(workers) as ex:
            left = {ex.submit(fn, r): r for r in todo}
            try:
                for i, f in enumerate(as_completed(left), 1):
                    if isinstance(f.exception(), ff.Killed) and workers > 1:
                        again.append(left[f])
                    elif e := f.exception():
                        bad[left[f]["file"]] = str(e).strip().split("\n")[-1][:200]
                    if i % max(1, len(todo) // 10) == 0 or i == len(todo):
                        print(f"  {i}/{len(todo)}, {time.time() - t0:.0f} s", flush=True)
            except KeyboardInterrupt:
                ex.shutdown(cancel_futures=True)
                raise
        if again:
            each(name + ", again one at a time", again, 1, fn)

    src = lambda r: source(pr, r["file"])
    jpg, mp4 = (lambda r: pr.photos / (r["file"] + ".jpg")), (lambda r: pr.proxy / (r["file"] + ".mp4"))
    each("photos", [r for r in rows if r["kind"] == "photo" and not fresh(jpg(r), src(r))], jobs or min(cores, 4),
         lambda r: photo(src(r), jpg(r), int(r["orient"] or 1)))
    vids = sorted((r for r in rows if r["kind"] == "video"), key=lambda r: -float(r["seconds"]))
    n = jobs or max(1, min(4, cores // 2))
    each("videos (small copies)", [r for r in vids if not fresh(mp4(r), src(r))], n,
         lambda r: video(src(r), mp4(r), max(1, cores // n)))
    rows = [r for r in rows if r["file"] not in bad]
    vids = [r for r in rows if r["kind"] == "video"]

    stamp = pr.root / ".calm-done"
    want = "\n".join(f"{r['file']}\t{mp4(r).stat().st_mtime_ns}" for r in vids)
    if not (pr.calm.is_file() and stamp.is_file() and stamp.read_text(encoding="utf-8") == want):
        print(f"calm spans: {len(vids)}", flush=True)
        out, strips = [], []
        with ProcessPoolExecutor(jobs or min(cores, 6)) as ex:
            for file, spans, strip, err in ex.map(one_calm, [(r["file"], mp4(r)) for r in vids]):
                if err:  # the video itself is usable, only the hint is missing
                    print(f"  no calm spans for {file}: {err}", flush=True)
                strips.append({"file": file, "motion": strip})
                out += [dict(zip(CALM_COLS, (file, f"{a:.1f}", f"{z:.1f}", f"{z - a:.1f}", f"{v:.1f}"))) for a, z, v in spans]
        write_tsv(pr.calm, CALM_COLS, out)
        write_tsv(pr.root / "motion.tsv", ["file", "motion"], strips)
        write_text(stamp, want)

    shown = {(r["file"], r["date"]) for r in read_tsv(pr.sheets / "index.tsv")}
    if shown != {(r["file"], r["date"]) for r in rows}:
        print("contact sheets", flush=True)
        print(f"  {sheets.build(rows, pr.photos, pr.proxy, pr.sheets)} sheets", flush=True)
    write_tsv(pr.root / "failed.tsv", ["file", "why"], [{"file": f, "why": w} for f, w in sorted(bad.items())])
    for f, w in sorted(bad.items()):
        print(f"FAILED {f}: {w}")
    print(f"done in {time.time() - t0:.0f} s: {len(rows)} files ready, {len(bad)} failed")
    return 1 if bad else 0


def source(pr: Project, rel: str) -> pathlib.Path:
    """media.tsv holds composed names; on disk a name may be decomposed."""
    p = pr.media / rel
    if p.exists():
        return p
    from .project import nfc
    for q in pr.media.rglob("*"):
        if nfc(q.relative_to(pr.media).as_posix()) == rel:
            return q
    return p
