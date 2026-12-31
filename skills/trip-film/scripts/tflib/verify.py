"""Watch the finished file the way a machine can: frames, flashes, black, silence, loudness, private data.

What it cannot judge: whether cuts, music and captions feel right. That is for the user's eyes and ears.
"""
import json
import pathlib
import re
import subprocess

import numpy as np

from . import edl, ff
from .project import Project, TfError, read_tsv

W, H = 64, 36
QUIET_S = 3.5


def newest(pr: Project) -> pathlib.Path:
    files = [p for d in ("final", "drafts") for p in (pr.root / d).glob("*.mp4") if not p.name.startswith(".")]
    if not files:
        raise TfError("nothing is rendered yet")
    return max(files, key=lambda p: p.stat().st_mtime)


def pictures(path: pathlib.Path) -> np.ndarray:
    r = subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough", "-vf",
                        f"scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"], capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace")[-300:])
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H * W).astype(np.float32)


def runs(mask: np.ndarray, least: float) -> list[tuple[int, int]]:
    """(start, end) of stretches of True at least this long."""
    edge = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return [(int(a), int(z)) for a, z in zip(edge[::2], edge[1::2]) if z - a >= least]


def flashes(p: np.ndarray) -> list[int]:
    """1 to 3 pictures unlike both neighbours, while the neighbours are alike: a blink nobody wanted."""
    out = []
    for n in (1, 2, 3):
        if len(p) < n + 2:
            break
        a, z = p[:-n - 1], p[n + 1:]
        inside = np.minimum(np.abs(p[1:len(p) - n] - a).mean(1), np.abs(p[n:len(p) - 1] - z).mean(1))
        around = np.abs(z - a).mean(1)
        out += [int(i) + 1 for i in np.flatnonzero((inside > 6) & (inside > 3 * around + 3))]
    return sorted(i for k, i in enumerate(sorted(set(out))) if not k or i - sorted(set(out))[k - 1] > 3)


def run(pr: Project, file: str, as_json: bool) -> int:
    path = pathlib.Path(file).expanduser().resolve() if file else newest(pr)
    if not path.is_file():
        raise TfError(f"no such file: {path}")
    fps, bad, notes = pr.conf["fps"], [], []
    t = lambda i: edl.stamp(i / fps)
    pts = sorted(float(x["pts_time"]) for x in ff.probe(path, "-select_streams", "v:0", "-show_entries", "packet=pts_time")["packets"])
    gaps = [edl.stamp(a) for a, b in zip(pts, pts[1:]) if abs(b - a - 1 / fps) > 0.002]
    if gaps:
        bad.append(f"uneven or lost pictures at {', '.join(gaps[:8])}")
    pic = pictures(path)
    if len(pic) != len(pts):
        bad.append(f"only {len(pic)} of {len(pts)} pictures can be decoded")
    if f := flashes(pic):
        bad.append("flashes at " + ", ".join(map(t, f[:12])))
    # black is right at both ends and where a row comes in through black
    plan = read_tsv(path.with_suffix(".tsv"))
    planned = [0.0, len(pic) / fps] + [int(r["at"].split(":")[0]) * 60 + float(r["at"].split(":")[1]) for r in plan
                                       if r["transition"].split(":")[0].strip() in ("black", "fadeblack")]
    for a, z in runs(pic.mean(1) < 18, 2):
        if not any(a / fps - 2 <= q <= z / fps + 2 for q in planned):
            bad.append(f"black picture at {t(a)} for {(z - a) / fps:.1f} s")
    for a, z in runs(np.abs(np.diff(pic, axis=0)).mean(1) < 0.02, 2.5 * fps):
        notes.append(f"the picture stands still at {t(a)} for {(z - a) / fps:.1f} s")
    r = subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                       capture_output=True, stdin=subprocess.DEVNULL)
    snd = np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768
    if abs(len(snd) / 8000 - len(pic) / fps) > 0.3:
        bad.append(f"sound is {len(snd) / 8000:.1f} s long, the picture {len(pic) / fps:.1f} s")
    lvl = np.sqrt((snd[:len(snd) // 800 * 800].reshape(-1, 800) ** 2).mean(1)) if len(snd) >= 800 else np.zeros(1)
    silent = [f"{edl.stamp(a / 10)} ({(z - a) / 10:.1f} s)" for a, z in runs(lvl < 0.001, QUIET_S * 10)]
    if silent:
        notes.append("silence at " + ", ".join(silent[:10]))
    log = subprocess.run([ff.tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0", "-af", "ebur128=peak=true",
                          "-f", "null", "-"], capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL).stderr
    end = log[log.rfind("Summary:"):]
    loud, peak = (re.search(p, end) for p in (r"I:\s+(-?[\d.]+|-inf)", r"Peak:\s+(-?[\d.]+|-inf)"))
    if peak and peak[1] != "-inf" and float(peak[1]) > 0:
        bad.append(f"the sound is distorted: peak {peak[1]} dB")
    tags = json.dumps(ff.probe(path, "-show_entries", "format_tags:stream_tags"))
    if re.search(r"location|ISO6709|\"make\"|\"model\"", tags, re.I):
        bad.append("the file carries the position or the camera of a clip")
    res = {"file": str(path), "ok": not bad, "length": t(len(pic)), "problems": bad, "remarks": notes,
           "loudness": loud[1] if loud else "", "peak": peak[1] if peak else ""}
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"{path}\n{res['length']}, loudness {res['loudness']} LUFS, peak {res['peak']} dB")
        print("\n".join(["PROBLEM: " + b for b in bad] + ["remark: " + n for n in notes] + (["no problems found"] if not bad else [])))
    return 1 if bad else 0
