"""The film's sound: clips with cross-fades, music under them, made in blocks so a long film fits in memory."""
import pathlib
import subprocess

import numpy as np

from . import ff

SR = 48000
QUIET = 0.15  # clip sound under music when the edit list does not say
MUSIC = 0.56  # level of the music; more buries the sound of the place itself
LOUD_ROW, DUCK, RAMP_S = 0.6, 0.35, 0.5  # rows at least this loud (people talking) push the music down to DUCK
CLIP_IN, CLIP_OUT, MUSIC_IN, MUSIC_OUT = 0.6, 2.0, 1.5, 5.0


def wav(path: pathlib.Path) -> np.ndarray:
    """16-bit stereo samples of a WAV written by ffmpeg, read only where they are used."""
    with path.open("rb") as f:
        k = f.read(4096).index(b"data") + 8
    return np.memmap(path, np.int16, "r", k)[:(path.stat().st_size - k) // 4 * 2].reshape(-1, 2)


def fade(pos: np.ndarray, total: int, a: float, z: float) -> np.ndarray:
    return np.clip(np.minimum((pos + 1) / (a * SR), (total - pos) / (z * SR)), 0, 1)


def ducking(rows: list[dict], fps: int, total: int) -> np.ndarray:
    """The music's level for every film frame, with ramps."""
    level = np.ones(total + 1)
    for r in rows:
        if (r["sound"] or 0) >= LOUD_ROW and r["wav"]:
            level[max(0, r["at"]):r["at"] + r["frames"]] = DUCK
    k = int(RAMP_S * fps) * 2 + 1
    return np.convolve(np.pad(level, k // 2, mode="edge"), np.ones(k) / k, "valid")


def mix(rows: list[dict], fps: int, f0: int, f1: int, total: int, music: pathlib.Path | None, level: float, dst: pathlib.Path) -> None:
    """Film frames f0..f1 as AAC. rows carry 'at', 'frames', 'cross' (frames), 'sound' and 'wav' (or None)."""
    per = SR // fps
    track = wav(music) if music else None
    duck = ducking(rows, fps, total)
    p = subprocess.Popen([ff.tool("ffmpeg"), "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", "-af",
                          "alimiter=limit=0.89:attack=5:release=80:level=disabled", "-c:a", "aac", "-b:a", "192k", str(dst)],
                         stdin=subprocess.PIPE)
    try:
        for b0 in range(f0 * per, f1 * per, 10 * SR):
            b1 = min(f1 * per, b0 + 10 * SR)
            out, pos = np.zeros((b1 - b0, 2)), np.arange(b0, b1)
            for i, r in enumerate(rows):
                a, z = r["at"] * per, (r["at"] + r["frames"]) * per
                x, y = max(a, b0), min(z, b1)
                if x >= y or not r["wav"]:
                    continue
                t, g = np.arange(x - a, y - a), np.ones(y - x)
                if r["cross"]:  # equal power: two unrelated sounds keep their loudness while they change over
                    g *= np.sin(np.pi / 2 * np.clip(t / (r["cross"] * per), 0, 1))
                if i + 1 < len(rows):
                    g *= np.sin(np.pi / 2 * np.clip((z - a - t) / (rows[i + 1]["cross"] * per), 0, 1))
                vol = r["sound"] if r["sound"] is not None else QUIET if music else 1.0
                out[x - b0:y - b0] += np.asarray(wav(r["wav"])[x - a:y - a], float) / 32768 * (g * vol)[:, None]
            out *= fade(pos, total * per, CLIP_IN, CLIP_OUT)[:, None]
            if track is not None and b0 < len(track):
                m = np.asarray(track[b0:b1], float) / 32768
                q = pos[:len(m)]
                g = level * np.interp(q / per, np.arange(len(duck)), duck) * fade(q, total * per, MUSIC_IN, MUSIC_OUT)
                out[:len(m)] += m * g[:, None]
            p.stdin.write(out.astype("<f4").tobytes())
    finally:
        p.stdin.close()
        code = p.wait()
    if code:
        raise RuntimeError("the sound could not be written")
