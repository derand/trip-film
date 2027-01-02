"""Music for the film: music.tsv in the project says which track starts at which chapter. Tab-separated, header line first:

  from    chapter where the track starts, as in edl.tsv, or the number of a row; empty: the start of the film
  track   file in the music folder of the project, or a full path
  start   second of the track to begin with (it then enters on a beat); empty: its beginning;
          end: its last part, so that the track ends by itself together with the section
  seam    2, 3 ...: the second, third best place for the inner cut, when the user does not like the first one
  credit  author, title and licence; shown on the closing picture

A track longer than its section loses whole bars where the music on both sides is most alike, a shorter one repeats
bars, so it keeps its own ending. All tracks are brought to the same loudness first: some are mastered 13 dB louder.
"""
import pathlib
import re
import subprocess

import numpy as np

from . import edl, ff
from .project import Project, TfError, read_tsv

VERSION = 3  # raise it when the result changes: finished music is kept in the cache
SR, HOP, NFFT, OUT = 22050, 512, 2048, 48000  # the first three are for the analysis
WINDOW = 8  # beats compared on each side of a cut
WEAK = 0.8  # cuts of 0.89 and more were not noticed by a listener, one of 0.75 was
SKIPS, SKIP = 8, 0.005  # at most so many bars of the beginning may be skipped; what each one costs
LUFS = -14.5
SEAM_S, EASE_S = 0.04, 3.0  # cross-fade at a cut; time in which a change of loudness there evens out
HEAD_S, TAIL_S = 8.0, 12.0  # no cut this close to the start and the end of a track
QUIET_DB, FADING_DB, DECAY_S = -45.0, 14.0, 1.2  # a track is over when it is this much softer than usual, not when it is silent
FADE_IN, FADE_OUT, LONG_FADE = 0.3, 0.9, 4.0
COLS = ["from", "track", "start", "seam", "credit"]
SOUNDS = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".oga", ".opus", ".aif", ".aiff"}


def pcm(path: pathlib.Path, rate: int, channels: int) -> np.ndarray:
    r = subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "f32le", "-ac", str(channels),
                        "-ar", str(rate), "-"], capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode or not r.stdout:
        raise TfError(f"{path.name} cannot be read as music: {r.stderr.decode(errors='replace').strip()[-200:]}")
    return np.frombuffer(r.stdout, np.float32).reshape(-1, channels)


def loudness(path: pathlib.Path) -> float:
    """Integrated loudness in LUFS (EBU R 128)."""
    r = subprocess.run([ff.tool("ffmpeg"), "-nostats", "-i", str(path), "-map", "0:a:0", "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL)
    found = re.findall(r"I:\s*(-?[0-9.]+) LUFS", r.stderr)
    return float(found[-1]) if found else LUFS


def spectrum(x: np.ndarray) -> np.ndarray:
    x = np.pad(x, (0, max(0, NFFT - len(x))))
    win, n = np.hanning(NFFT).astype(np.float32), 1 + (len(x) - NFFT) // HOP
    parts = [np.abs(np.fft.rfft(x[np.arange(NFFT)[None] + HOP * np.arange(a, min(n, a + 2000))[:, None]] * win, axis=1)).astype(np.float32)
             for a in range(0, n, 2000)]
    return np.concatenate(parts)


def beats(flux: np.ndarray) -> np.ndarray:
    """A regular beat grid in analysis frames: tempo by autocorrelation (60 to 180 a minute), then the best phase."""
    f, fps = (flux - flux.mean()) / (flux.std() + 1e-9), SR / HOP
    lags = np.arange(int(fps * 60 / 180), int(fps) + 1)
    if len(f) < lags[-1] * 4:
        return np.zeros(0)
    ac = np.array([f[:-k] @ f[k:] for k in lags]) * np.exp(-0.5 * np.log2(60 * fps / lags / 90) ** 2)  # near 90 between octaves
    lag, best = int(lags[ac.argmax()]), (-1e9, 0.0, 0.0)
    for p in np.linspace(lag - 1, lag + 1, 81):
        for phase in np.arange(0, p, 1.0):
            best = max(best, (float(f[np.arange(phase, len(f) - 1, p).astype(int)].sum()), p, phase))
    return np.arange(best[2], len(f) - 1, best[1])


def features(mono: np.ndarray, S: np.ndarray, b: np.ndarray) -> list[np.ndarray]:
    """What every beat sounds like, as three sets of unit vectors whose products say how alike two beats are:
    the notes by name (a change of key or chord), the notes with their octaves, and the loudness from bass to treble."""
    n, freq = 8192, np.fft.rfftfreq(NFFT, 1 / SR)  # long windows: short ones cannot tell low notes apart
    win, pitch = np.hanning(n), 69 + 12 * np.log2(np.maximum(np.fft.rfftfreq(n, 1 / SR), 1) / 440)
    ok = (pitch > 35.5) & (pitch < 95.5)
    to_note, to_band, edges = np.zeros((ok.sum(), 60)), np.zeros((len(freq), 20)), np.geomspace(40, 10000, 21)
    to_note[np.arange(ok.sum()), np.round(pitch[ok]).astype(int) - 36] = 1
    for k in range(20):
        to_band[(freq >= edges[k]) & (freq < edges[k + 1]), k] = 1
    x, notes, bands, energy = np.pad(mono, n), [], [], np.log1p(S @ to_band)
    for a, z in zip(b[:-1], b[1:]):
        m = int((a + z) / 2 * HOP) + n // 2
        e = np.abs(np.fft.rfft(x[m:m + n] * win))[ok]
        e[1:-1] *= (e[1:-1] >= e[:-2]) & (e[1:-1] >= e[2:])  # drums have no peaks of their own
        notes.append(np.sqrt(e @ to_note))
        bands.append(energy[int(a):int(z)].mean(0))
    notes, bands = np.array(notes), np.array(bands)
    names = notes.reshape(-1, 5, 12).sum(1)
    unit = lambda v: v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9)
    return [unit(names - names.mean(1, keepdims=True)), unit(notes), unit(bands - bands.mean(1, keepdims=True))]


def analyse(path: pathlib.Path) -> dict:
    mono = pcm(path, SR, 1)[:, 0]
    S = spectrum(mono)
    n = SR // 20
    db = 20 * np.log10([np.sqrt(np.mean(mono[i:i + n] ** 2)) + 1e-9 for i in range(0, max(1, len(mono) - n), n)])
    loud = np.where(db >= min(QUIET_DB, db.max() - 20))[0]
    flux = np.maximum(0, np.diff(np.log1p(S), axis=0)).sum(1) if len(S) > 1 else np.zeros(1)
    b = beats(flux)
    return {"mono": mono, "S": S, "flux": flux, "beats": b, "at": b * HOP / SR, "seconds": len(mono) / SR, "lufs": loudness(path),
            "period": float(b[1] - b[0]) * HOP / SR if len(b) > 1 else 0.0,
            "from": max(0.0, loud[0] * 0.05 - 0.05), "to": min(len(mono) / SR, (np.where(db >= np.median(db[loud]) - FADING_DB)[0][-1] + 1) * 0.05 + DECAY_S)}


def cuts(a: dict, t0: float, lengths: dict[int, int], after: int = 0) -> list[tuple[float, int, int, int]]:
    """Places where the music can jump between two beats unheard, best first: (score, beat, beat, bars to skip).
    lengths: bars between the two beats -> bars of the beginning to skip then."""
    if "F" not in a:
        a["F"], a["level"] = features(a["mono"], a["S"], a["beats"]), np.log1p(a["S"]).mean(1)
    level, b, out, n = a["level"], a["beats"].astype(int), [], len(a["beats"]) - 1
    for bars, skip in lengths.items():
        length, t = 4 * bars, t0 + skip * 4 * a["period"]
        if n - length < 2 * WINDOW:
            continue
        same = sum((f[:n - length] * f[length:]).sum(1) for f in a["F"]) / 3
        for i in range(WINDOW, n - length - WINDOW):
            j = i + length
            if a["at"][i] < t + HEAD_S or a["at"][j] > a["to"] - TAIL_S or j <= after:
                continue
            step = abs(level[b[i - WINDOW]:b[i]].mean() - level[b[j]:b[j + WINDOW]].mean())
            out.append((float(same[i - WINDOW:i + WINDOW].mean() - 0.5 * step - SKIP * skip), i, j, skip))
    picked = []
    for c in sorted(out, reverse=True):
        if all(abs(c[1] - p[1]) >= WINDOW or c[3] != p[3] for p in picked):
            picked.append(c)
        if len(picked) == 6:
            break
    return picked


def jumps(a: dict, t0: float, target: float, seam: int, free: bool = True) -> tuple[float, list[tuple[int, int]] | None, float]:
    """Where to start, and beats to jump from and to, so that the track lasts target seconds, give or take half a bar.
    Music goes round in phrases of 4 or 8 bars, and only whole phrases can be taken out without a change of harmony;
    with free, bars skipped at the beginning make up the rest. None: this track cannot be cut on its beats.
    The last number says how well the worst of the cuts fits, 1 is best."""
    if not a["period"]:
        return t0, None, 1.0
    bar, long = 4 * a["period"], a["to"] - t0
    bars, first = round((target - long) / bar), int(np.searchsorted(a["at"], t0 - 1e-3))
    begin = lambda skip: float(a["at"][first + 4 * skip]) if skip else t0
    some = range(SKIPS + 1 if free else 1)
    if bars < 0:
        found = cuts(a, t0, {-bars - s: s for s in some if -bars - s > 0})
        if not found:
            return t0, None, 1.0
        score, i, j, skip = found[min(seam, len(found)) - 1]
        return begin(skip), [(i, j)], score
    if not bars:
        return t0, [], 1.0
    if found := cuts(a, t0, {bars + s: s for s in some}):
        score, i, j, skip = found[min(seam, len(found)) - 1]
        return begin(skip), [(j, i)], score
    for times in range(2, bars + 1):  # as few repeats as possible: long passages are noticed least
        q, more = divmod(bars, times)
        found = cuts(a, t0, {q + bool(more): 0})
        if not found:
            continue
        score, i, j, _ = found[min(seam, len(found)) - 1]
        if not more:
            return t0, [(j, i)] * times, score
        if rest := cuts(a, t0, {q: 0}, after=i + WINDOW):
            return t0, [(j, i)] * more + [(rest[0][2], rest[0][1])] * (times - more), min(score, rest[0][0])
    return t0, None, 1.0


def onset(a: dict, some: range) -> float:
    """Seconds by which the real beats there differ from the regular grid."""
    b, r = a["beats"][[k for k in some if 0 <= k < len(a["beats"])]], int(0.2 * SR / HOP)
    return max(range(-r, r + 1), key=lambda o: a["flux"][np.clip((b + o).astype(int), 0, len(a["flux"]) - 1)].sum()) * HOP / SR


def attacks(x: np.ndarray, at: float, half: float) -> np.ndarray:
    """How suddenly the sound gets louder, every 2 ms, from at - half to at + half seconds."""
    a, z, n = int(round((at - half) * OUT)), int(round((at + half) * OUT)), OUT // 500
    y = np.pad(x[max(0, a):max(0, z)].mean(1), (max(0, -a), max(0, z - max(len(x), a))))
    e = np.log1p(200 * np.sqrt((np.diff(y, prepend=y[:1])[:len(y) // n * n].reshape(-1, n) ** 2).mean(1)))
    return np.maximum(0, np.diff(e, prepend=e[:1]))


def match(x: np.ndarray, stop: float, go: float, half: float) -> float:
    """go moved a little (up to 0.15 s), so that the beats around it fall exactly on those around stop."""
    p, q, r = attacks(x, stop, half), attacks(x, go, half), 75
    return go + 0.002 * max(range(-r, r + 1), key=lambda d: (p[r:-r] @ q[r + d:len(q) - r + d], -abs(d)))


def join(x: np.ndarray, y: np.ndarray, seconds: float) -> np.ndarray:
    n = min(int(seconds * OUT), len(x), len(y))
    w = np.linspace(0, np.pi / 2, n)[:, None]
    return np.concatenate([x[:len(x) - n], x[len(x) - n:] * np.cos(w) + y[:n] * np.sin(w), y[n:]])


def fit(path: pathlib.Path, a: dict, start: str, target: float, seam: int) -> tuple[np.ndarray, list[float], str]:
    """The track made target seconds long; when in it the inner cuts are; what was done."""
    t0, sample = a["from"], lambda t: int(round(t * OUT))
    if start:
        t0 = max(t0, a["to"] - target if start == "end" else float(start))
        later = a["at"][a["at"] >= t0 - 1e-3]
        t0 = float(later[0]) if len(later) and t0 > a["from"] else t0
    if t0 > a["to"] - 2:
        raise TfError(f"music.tsv: {path.name} is only {a['to']:.0f} s long, it cannot start at {start}")
    pcm48 = pcm(path, OUT, 2)
    asked, (t0, todo, score) = t0, jumps(a, t0, target, seam, free=not start)
    whole, at = pcm48[sample(t0):sample(a["to"])], []
    did, out_s, silence = "whole", FADE_OUT, 0.0
    if todo:
        x = None
        for i, j in todo:
            stop = a["at"][i] + onset(a, range(i - WINDOW, i))
            go = match(pcm48, stop, a["at"][j], WINDOW * a["period"] / 2)
            head = pcm48[sample(t0):sample(stop)] if x is None else x[:len(x) - sample(a["to"]) + sample(stop)]
            tail = pcm48[sample(go - SEAM_S):sample(a["to"])].copy()  # the cross-fade is over when the beat comes
            rms = [float(np.sqrt(np.mean(p ** 2))) + 1e-9 for p in (head[-2 * OUT:], tail[:2 * OUT])]
            r, k = min(1.6, max(0.6, rms[0] / rms[1])), min(len(tail), int(EASE_S * OUT))
            tail[:k] *= (r + (1 - r) * (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, k))))[:, None]
            at.append(len(head) / OUT)
            x = join(head, tail, SEAM_S)
        bars = [round(abs(i - j) / 4) for i, j in todo]
        late = f", starts {t0 - asked:.0f} s into the track" if t0 > asked else ""
        did = f"{bars[0]} bars left out" if todo[0][1] > todo[0][0] else f"{' + '.join(map(str, bars))} bars repeated"
        did += late
        if score < WEAK:
            did += (f"; WEAK JOIN, it will probably be heard: a track that does not fit this length. Without any cut it lasts "
                    f"{a['to'] - asked:.0f} s here, and {target:.0f} s are needed: make the chapters that long, change to another track on the way, or take another one")
    elif todo is None:
        x, out_s = whole, LONG_FADE
        while len(x) < sample(target):  # no beat to work with: once more from the beginning, softly
            at.append(len(x) / OUT)
            x = join(x, whole, min(2.0, len(whole) / OUT / 3))
        did = "faded out" if not at else "started again"
    else:
        x = whole
    n = sample(target)
    if len(x) < n:
        silence = (n - len(x)) / OUT
        x = np.pad(x, ((0, n - len(x)), (0, 0)))
    x = x[:n].copy()
    if t0 > a["from"]:
        k = min(n, int(FADE_IN * OUT))
        x[:k] *= np.sin(np.linspace(0, np.pi / 2, k))[:, None]
    k = min(n, int(out_s * OUT))
    x[-k:] *= np.cos(np.linspace(0, np.pi / 2, k))[:, None]
    return x * 10 ** ((LUFS - a["lufs"]) / 20), at, did + (f", then {silence:.1f} s of silence" if silence > 1 else "")


def find(pr: Project, name: str) -> pathlib.Path:
    for p in (pr.root / "music" / name, pathlib.Path(name).expanduser()):
        if name and p.is_file():
            return p.resolve()
    raise TfError(f"there is no music file '{name}' in {pr.root / 'music'}")


def plan(pr: Project, rows: list[dict] | None = None, one: str = "") -> list[dict]:
    """The sections: track, start, seam, credit, and with rows also 'at' in frames. [] = no music is planned."""
    path = pr.root / "music.tsv"
    if one:
        raw = [{"track": one}]
    elif path.is_file():
        head = path.read_text(encoding="utf-8").split("\n", 1)[0].split("\t")
        if "track" not in head or set(head) - set(COLS):
            raise TfError(f"the first line of music.tsv must name the columns: {' '.join(COLS)} (tab-separated)")
        raw = read_tsv(path)
    else:
        return []
    out = []
    for n, r in enumerate(raw, 1):
        s = {c: (r.get(c) or "").strip() for c in COLS}
        try:
            s["seam"] = max(1, int(s["seam"] or 1))
            if s["start"] != "end" and s["start"] and float(s["start"]) < 0:
                raise ValueError
        except ValueError:
            raise TfError(f"music.tsv, row {n}: start is a number of seconds or 'end', seam a number from 1") from None
        s["file"] = find(pr, s["track"])
        if rows is not None:
            row = rows[0] if not s["from"] else next((x for x in rows if s["from"] in (x["chapter"], str(x["row"]))), None)
            if row is None:
                raise TfError(f"music.tsv, row {n}: the edit list has no chapter '{s['from']}'")
            s["at"] = row["at"] + row["cross"] // 2 if row is not rows[0] else 0  # the middle of the transition
        out.append(s)
    if rows is not None and out:
        if out[0]["at"]:
            raise TfError("music.tsv: the first row must start at the start of the film (leave 'from' empty)")
        if any(b["at"] <= a["at"] for a, b in zip(out, out[1:])):
            raise TfError("music.tsv: every row must start later in the film than the one before")
    return out


def credits(pr: Project) -> list[str]:
    try:
        return list(dict.fromkeys(s["credit"] for s in plan(pr) if s["credit"]))
    except TfError:
        return []  # said where the music itself is asked for


def build(sections: list[dict], total: int, fps: int, dst: pathlib.Path) -> str:
    """All sections as one WAV of the film's length, and beside it (.txt) what was done, for the user."""
    parts, said = [], []
    for s, end in zip(sections, [x["at"] for x in sections[1:]] + [total]):
        x, at, did = fit(s["file"], analyse(s["file"]), s["start"], (end - s["at"]) / fps, s["seam"])
        parts.append(x)
        when = ", ".join(edl.stamp(s["at"] / fps + t) for t in at)
        said.append(f"{edl.stamp(s['at'] / fps):>7}  {edl.stamp(end / fps):>7}  {s['track']}: {did}" + (f"; cut to listen to: {when}" if at else ""))
    p = subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-y", "-f", "f32le", "-ar", str(OUT), "-ac", "2", "-i", "-", "-af",
                        "alimiter=limit=0.95:attack=5:release=80:level=disabled", "-c:a", "pcm_s16le", "-f", "wav", str(dst)],
                       input=np.concatenate(parts).astype("<f4").tobytes(), capture_output=True)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace")[-300:])
    return "\n".join(said)


def text(pr: Project) -> str:
    """What there is to choose from, or how the plan falls onto the film."""
    rows, bad, _ = edl.load(pr)
    if bad:
        raise TfError("the edit list has errors, see: tf.py check")
    fps, sections = pr.conf["fps"], plan(pr, rows)
    if sections:
        cache = pr.root / "cache"
        cache.mkdir(exist_ok=True)
        tmp = cache / "part-music.wav"
        try:
            said = build(sections, edl.length(rows), fps, tmp)
        finally:
            tmp.unlink(missing_ok=True)
        out = [said, "", "Nobody but the user can hear whether it fits: ask to listen to the draft at the cuts and changes above."]
        if lines := credits(pr):
            out += ["", "For the description, where the film is published:", *lines, "The music was edited to fit the film."]
        if missing := [s["track"] for s in sections if not s["credit"]]:
            out += ["", "no credit: " + ", ".join(dict.fromkeys(missing)) + " (needed for Creative Commons music; the user's own needs none)"]
        return "\n".join(out)
    folder, out = pr.root / "music", ["tracks:"]
    files = sorted(p for p in folder.glob("*") if p.suffix.lower() in SOUNDS) if folder.is_dir() else []
    for p in files:
        a = analyse(p)
        out.append(f"  {p.name}: {edl.stamp(a['seconds'])}, " + (f"{60 / a['period']:.0f} beats a minute, " if a["period"] else "") + f"{a['lufs']:.0f} LUFS")
    if not files:
        out = [f"There is no music yet: put the user's own tracks into {folder}, or search: tf.py findmusic"]
    return "\n".join(out + ["", "chapters:", edl.report(pr, rows, [], []), "", f"Then write {pr.root / 'music.tsv'}.", "", __doc__.strip()])
