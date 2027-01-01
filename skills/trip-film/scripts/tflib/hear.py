"""What is heard in a video and when: voices, sudden loud moments, wind. Only numbers, no words are recognised.

A voice has a pitch, its strength changes with the syllables, and it stands out of what sounds around it. Music and animals
can look the same, so it is a hint where to listen and where not to cut, not a fact.
"""
import pathlib
import subprocess

import numpy as np

from . import ff

SR, HOP, WIN, N = 16000, 160, 640, 4096  # 10 ms steps, 40 ms windows
LOW, HIGH = 85, 400  # Hz, the pitch of people
LADDER, GLIDE = 0.38, 0.09  # how clear the overtones must be, 0..1; how far the pitch may move in 10 ms, octaves
LOUD_DB, WIND_SHARE = 14.0, 0.85
STEADY, MAYBE = 0.6, 0.5  # share of steps with a gliding pitch: to find a voice, and to follow it to its ends
CALL, CALL_DB = 0.52, 8.0
JOIN_S, LEAST_S = 0.8, 0.3


def samples(path: pathlib.Path) -> np.ndarray:
    raw = subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True, stdin=subprocess.DEVNULL)
    if raw.returncode:
        raise RuntimeError(raw.stderr.decode(errors="replace").strip()[-200:])
    return np.frombuffer(raw.stdout, np.int16).astype(np.float32) / 32768


def features(x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """For every 10 ms: loudness in dB, share of deep noise, how clear a ladder of overtones is (0..1), its step in Hz."""
    n, f = max(0, (len(x) - WIN) // HOP + 1), np.fft.rfftfreq(N, 1 / SR)
    i0, i1, wide = np.searchsorted(f, 200), np.searchsorted(f, 2000), int(350 * N / SR) | 1
    deep, window = f < 160, np.hanning(WIN).astype(np.float32)
    step = np.fft.rfftfreq(2 * N, SR / N)
    pitch = (step > 1 / HIGH) & (step < 1 / LOW)
    taper, out = np.hanning(i1 - i0), []
    for a in range(0, n, 1000):
        k = np.arange(a, min(n, a + 1000))
        p = np.abs(np.fft.rfft(x[k[:, None] * HOP + np.arange(WIN)] * window, N))
        e = p * p
        total = e.sum(1) + 1e-9
        # what stands out of the spectrum around it: wind and surf are smooth there, a voice has a tooth at every overtone
        v = np.log(p[:, i0:i1] + 1e-4)
        c = np.cumsum(np.pad(np.pad(v, ((0, 0), (wide // 2, wide // 2)), "reflect"), ((0, 0), (1, 0))), 1)
        v = np.maximum(v - (c[:, wide:] - c[:, :-wide]) / wide, -1.5)
        v = (v - v.mean(1, keepdims=True)) * taper
        r = np.abs(np.fft.rfft(v, 2 * N))[:, pitch]
        best = r.argmax(1)
        out.append(np.stack([10 * np.log10(total), e[:, deep].sum(1) / total,
                             r[np.arange(len(k)), best] / (np.sqrt((v * v).sum(1) * v.shape[1] / 2) + 1e-9), 1 / step[pitch][best]]))
    return tuple(np.hstack(out)) if out else (np.zeros(0),) * 4


def joined(mask: np.ndarray, join: float, least: float) -> list[tuple[float, float]]:
    """Runs of True in seconds; short breaks are closed, then short runs dropped."""
    d = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    out: list[list[int]] = []
    for a, z in d.reshape(-1, 2).tolist():
        if out and a - out[-1][1] < join * 100:
            out[-1][1] = z
        else:
            out.append([a, z])
    return [(a / 100, z / 100) for a, z in out if z - a >= least * 100]


def smooth(v: np.ndarray, seconds: float) -> np.ndarray:
    k = int(seconds * 100) | 1
    return np.convolve(np.pad(v, k // 2, mode="edge"), np.ones(k) / k, "valid")


def spans(path: pathlib.Path) -> list[tuple[float, float, str]]:
    """(start, end, voice|loud|wind) in order."""
    level, deep, ladder, pitch = features(samples(path))
    if len(level) < 100:
        return []
    # a voice glides, the best step of noise jumps about
    move = np.diff(np.log2(pitch), prepend=np.log2(pitch[0]))
    still = np.abs(move - np.round(move)) < GLIDE  # the same tone an octave off is a slip of the measure
    steady, ladder, usual = smooth(still.astype(float), 0.09), smooth(ladder, 0.07), np.median(level)
    call = (ladder > CALL) & (smooth(level, 0.07) > usual + CALL_DB)  # a single short word
    sure = joined(((ladder > LADDER) & (steady > STEADY)) | call, 0.15, 0.04)
    out = [(a, z, "voice") for a, z in joined(((ladder > LADDER) & (steady > MAYBE)) | call, 0.2, 0.04)
           if any(z1 > a and a1 < z for a1, z1 in sure)]
    out = [(a, z, "voice") for a, z in joined(at(out, len(level)), JOIN_S, 0.04)
           if z - a >= LEAST_S or call[int(a * 100):int(z * 100)].any()]
    out += [(a, z, "loud") for a, z in joined((smooth(level, 0.1) > usual + LOUD_DB) & (level > 10), 1.0, 0.15)]
    out += [(a, z, "wind") for a, z in joined((smooth(deep, 0.5) > WIND_SHARE) & (smooth(level, 0.5) > 0), 2.0, 2.0)]
    return sorted(out)


def at(found: list, n: int) -> np.ndarray:
    m = np.zeros(n, bool)
    for a, z, _ in found:
        m[round(a * 100):round(z * 100)] = True
    return m
